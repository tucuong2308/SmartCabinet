"""
Test theo thao tác, đầu cuối: Quẹt thẻ -> cửa -> lấy / đặt / Quẹt thiết bị -> đóng cửa -> outbox -> API (server giả lập).

Mỗi Phiên chạy trên dữ liệu đọc lại từ server (như gui.py làm sau mỗi Phiên), nên các Phiên nối tiếp nhau
kiểm tra được cả bảng lịch sử lẫn bảng current. Quy tắc: issue #1, docs/grilling/2026-12-case-logic.md (Q1–Q45).
"""
import os
import threading

import pytest
import requests

import api_service
from mock_server.server import BASE_PATH, Store, make_server
from outbox import Outbox
from session_logic import SessionLogic

os.environ["MOCK_SERVER_QUIET"] = "1"

CAB = "SmartCabinet1"
VERIFIER = "175885"
CARD_A, CARD_B = "22001", "22002"     # 136392 Trần Văn Bình, 100001 Lê Thị Cúc
CODE_A, CODE_B = "136392", "100001"

# NGName cố định theo spec (Q30), viết tay để test không tin vào hằng số của chính module
DNC = "Door not closed"
TWS = "Taken without scan"
WRP = "Wrong return position"
RWS = "Returned without scan"
RBAP = "Returned by another person"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Cabinet:
    """Tủ chạy như gui.py: đọc DB từ server, logic Phiên, outbox gửi dòng lên server khi Phiên kết thúc."""

    def __init__(self, base, monkeypatch):
        for name, path in (("API_GET_URL", "apiGet"), ("API_POST_URL", "apiPost"), ("API_PUT_URL", "apiPut")):
            monkeypatch.setattr(api_service, name, f"{base}/{path}")
        self.base = base
        self.clock = Clock()
        self.minute = 0
        self.logic = SessionLogic(clock=self.clock, wall_clock=self._wall)
        self.outbox = Outbox()
        self.ended = []
        self.sensors = {}
        self.reload()
        for dev in self.items:                      # Ô có vật đúng như DB
            if dev["sensor"]:
                self.sensors[dev["sensor"]] = 1 if dev["status"] == "available" else 0
                self.logic.sensor_changed(dev["sensor"], self.sensors[dev["sensor"]])
        self.logic.door_changed(False)

    def _wall(self):
        self.minute += 1
        return f"2026-12-09 08:{self.minute:02d}:00"

    # ------------------------------------------------------------------ dữ liệu
    def reload(self):
        items, _, err, _ = api_service.fetch_cabinet_data(CAB)
        assert not err
        self.items = items
        self.logic.set_devices([dict(d, borrower=(d["raw_data"].get("LENDING_Requester")
                                                   if d["status"] == "borrowed" else None)) for d in items])

    def history(self):
        return requests.get(f"{self.base}/apiGet/getHistory", timeout=5).json()["data"]

    def equipment(self, rfid):
        rows = requests.get(f"{self.base}/apiGet/getEquipment_table", params={"Cabinet": CAB}, timeout=5).json()
        return next(r for r in rows["data"] if r["RFID_codes"] == rfid)

    # ------------------------------------------------------------------ thao tác
    def swipe(self, card):
        decision = self.logic.card_swiped(card)
        if decision == "verify":
            ok, user = api_service.verify_employee(card)
            assert ok, user
            if self.logic.in_session:
                self._end("other_card")
            self.logic.open(user)
            self.logic.relay_changed(True)
        elif decision.startswith("renew"):
            user = self.logic.user
            self._end("same_card_renew")
            self.logic.open(user)
            self.logic.relay_changed(True)
        return decision

    def door_open(self):
        self.logic.door_changed(True)

    def take(self, sensor):
        self.sensors[sensor] = 0
        self.logic.sensor_changed(sensor, 0)

    def put(self, sensor):
        self.sensors[sensor] = 1
        self.logic.sensor_changed(sensor, 1)

    def scan(self, rfid):
        decision = self.logic.device_scanned(rfid)
        self.clock.t += 6                           # qua cửa sổ đọc lặp
        return decision

    def wait(self, seconds):
        result = None
        for _ in range(int(seconds)):
            self.clock.t += 1
            result = self.logic.tick() or result
            if result in ("late_timeout", "late_done"):
                self._end("late_scan_timeout" if result == "late_timeout" else "late_scan_done")
                return result
        return result

    def close(self):
        decision = self.logic.door_changed(False)
        if decision == "end":
            self._end("door_closed")
        return decision

    def _end(self, reason):
        ended = self.logic.end(reason)
        self.ended.append(ended)
        self.outbox.add([dict(r, cabinet=CAB) for r in ended["rows"]])
        result = self.outbox.flush(lambda r: api_service.send_history_row(r, VERIFIER)[0])
        assert result.kept == 0 and not result.dropped, result
        self.reload()
        return ended


@pytest.fixture
def cab(monkeypatch):
    server = make_server(Store(":memory:"), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}{BASE_PATH}"
    yield Cabinet(base, monkeypatch)
    server.shutdown()
    server.server_close()


def summary(history):
    """(kiểu dòng, RFID, người, NGName) theo thứ tự ghi."""
    out = []
    for h in history:
        kind = "open" if h["controlNo"] is None else ("return" if h["returnStatus"] == "Returned" else "borrow")
        out.append((kind, h.get("RFID_codes") or h["controlNo"], h["borrower"], h["NGName"] or ""))
    return out


def rfid_of(cab, h):
    return next((d["id"] for d in cab.items if d["name"] == h["controlNo"]), None)


def rows(cab):
    return [(k, rfid_of(cab, h) if c else None, who, ng)
            for (k, c, who, ng), h in zip(summary(cab.history()), cab.history())]


# =========================================================================== một ngày dùng Tủ
def test_a_day_of_borrow_and_return_through_the_api(cab):
    # Phiên 1 — A mượn RFID0001 đúng quy trình (Mượn 1)
    cab.swipe(CARD_A); cab.door_open(); cab.take("S1")
    assert cab.scan("RFID0001").accepted
    assert cab.close() == "end"
    eq = cab.equipment("RFID0001")
    assert eq["Using_Status"] == "Lending" and eq["LENDING_Requester"] == CODE_A

    # Phiên 2 — B trả hộ RFID0001: quẹt trước (ô cam), rồi đặt vào Ô (Trả 5)
    cab.swipe(CARD_B); cab.door_open()
    assert cab.scan("RFID0001").accepted
    assert "RFID0001" in cab.logic.awaiting_put
    cab.put("S1")
    assert cab.close() == "end"
    eq = cab.equipment("RFID0001")
    assert eq["Using_Status"] == "In Use" and eq["RETURN_Requester"] == CODE_B
    assert eq["LENDING_Requester"] is None          # Q39: trả thì xóa LENDING_*

    # Phiên 3 — A mở tủ, nhìn rồi đóng (dòng mở tủ)
    cab.swipe(CARD_A); cab.door_open(); cab.close()

    assert rows(cab) == [
        ("borrow", "RFID0001", CODE_A, ""),
        ("return", "RFID0001", CODE_B, RBAP),
        ("open", None, CODE_A, ""),
    ]
    ret = cab.history()[1]
    assert ret["returnVerifier"] == VERIFIER and ret["borrowDate"] is None and ret["returnDate"]
    assert ret["Borrow_Name"] == "Lê Thị Cúc" and ret["Location"] == CAB
    assert cab.history()[2]["borrowDate"] and cab.history()[2]["equipmentName"] is None


def test_taken_without_scan_then_returned_without_scan_next_day(cab):
    # Mượn 3: lấy không quẹt, đóng cửa, không quẹt bù trong 3 phút
    cab.swipe(CARD_A); cab.door_open(); cab.take("S2")
    assert cab.close() == "late_scan"
    assert cab.wait(cab.logic.late_scan_s + 1) == "late_timeout"
    assert cab.equipment("RFID0002")["LENDING_Requester"] == CODE_A

    # flow: B đặt lại không quẹt -> Trả + Returned without scan, đứng tên B (Q41), không gắn RBAP
    cab.swipe(CARD_B); cab.door_open(); cab.put("S2"); cab.close()
    assert rows(cab) == [("borrow", "RFID0002", CODE_A, TWS), ("return", "RFID0002", CODE_B, RWS)]
    assert cab.equipment("RFID0002")["Using_Status"] == "In Use"


def test_late_scan_after_closing_the_door_is_a_clean_borrow(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.take("S3")
    assert cab.close() == "late_scan"
    cab.clock.t += 60
    assert cab.scan("RFID0003").accepted
    assert cab.wait(1) == "late_done"
    assert rows(cab) == [("borrow", "RFID0003", CODE_A, "")]


def test_during_late_scan_only_taken_devices_can_be_scanned(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.take("S3")
    cab.close()
    assert cab.scan("RFID0004").reason == "door_closed"


def test_other_card_during_late_scan_charges_the_taker_and_opens_for_the_newcomer(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.take("S5")
    assert cab.close() == "late_scan"
    assert cab.swipe(CARD_B) == "verify"            # cửa đóng -> B nhận tủ ngay (Q43, Q44)
    cab.door_open(); cab.close()
    assert rows(cab) == [("borrow", "RFID0005", CODE_A, TWS), ("open", None, CODE_B, "")]


# =========================================================================== Q44: cửa đang mở
def test_other_card_is_refused_while_the_door_is_open(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.take("S1")
    assert cab.swipe(CARD_B) == "close_door_first"
    assert cab.logic.user["code"] == CODE_A          # Phiên của A vẫn tiếp tục
    assert cab.scan("RFID0001").accepted
    cab.close()
    assert cab.swipe(CARD_B) == "verify"
    assert cab.logic.user["code"] == CODE_B
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]


def test_door_open_past_5_minutes_marks_every_row_of_the_Phiên(cab):
    cab.swipe(CARD_A); cab.door_open()
    cab.take("S1"); cab.scan("RFID0001")
    cab.take("S2")                                   # không quẹt
    cab.wait(301)
    assert cab.logic.door_not_closed
    assert cab.swipe(CARD_B) == "close_door_first"   # người khác không "cứu" được nữa
    cab.close()
    cab.wait(cab.logic.late_scan_s + 1)
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, DNC),
                         ("borrow", "RFID0002", CODE_A, f"{TWS}, {DNC}")]


def test_same_person_swiping_again_before_5_minutes_extends(cab):
    cab.swipe(CARD_A); cab.door_open()
    cab.wait(250)
    assert cab.swipe(CARD_A).startswith("extend")
    cab.wait(250)                                    # 500 s từ khi mở cửa, nhưng chỉ 250 s từ khi gia hạn
    cab.close()
    assert rows(cab) == [("open", None, CODE_A, "")]


def test_same_person_swiping_after_5_minutes_starts_a_new_Phiên(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.take("S1"); cab.scan("RFID0001")
    cab.wait(301)
    assert cab.swipe(CARD_A).startswith("renew")
    cab.take("S2"); cab.scan("RFID0002")
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, DNC), ("borrow", "RFID0002", CODE_A, "")]


# =========================================================================== Q45: trước / sau
def test_borrow_and_return_several_devices_in_one_Phiên(cab):
    cab.swipe(CARD_A); cab.door_open()
    for s, t in (("S1", "RFID0001"), ("S2", "RFID0002"), ("S3", "RFID0003")):
        cab.take(s); assert cab.scan(t).accepted
    cab.close()

    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("RFID0001").accepted
    assert cab.scan("RFID0002").reason == "put_other_first"   # ô cam: đặt xong mới quẹt tiếp
    cab.put("S1")
    assert cab.scan("RFID0002").accepted
    cab.put("S2")
    cab.close()

    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("borrow", "RFID0002", CODE_A, ""),
                         ("borrow", "RFID0003", CODE_A, ""),
                         ("return", "RFID0001", CODE_A, ""), ("return", "RFID0002", CODE_A, "")]
    assert cab.equipment("RFID0003")["Using_Status"] == "Lending"


def test_return_scanned_but_not_put_in_stays_borrowed(cab):          # Trả 3 (Q45)
    cab.swipe(CARD_A); cab.door_open(); cab.take("S1"); cab.scan("RFID0001"); cab.close()
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("RFID0001").accepted
    cab.close()
    assert rows(cab)[-1] == ("open", None, CODE_A, "")
    assert cab.equipment("RFID0001")["LENDING_Requester"] == CODE_A


def test_returned_into_another_borrowed_devices_Ô_is_wrong_return_position(cab):
    cab.swipe(CARD_A); cab.door_open()
    cab.take("S1"); cab.scan("RFID0001"); cab.take("S2"); cab.scan("RFID0002")
    cab.close()
    cab.swipe(CARD_A); cab.door_open()
    cab.scan("RFID0001"); cab.put("S2")              # đặt nhầm vào Ô của RFID0002
    cab.close()
    assert rows(cab)[-1] == ("return", "RFID0001", CODE_A, WRP)
    assert cab.equipment("RFID0002")["Using_Status"] == "Lending"   # Ô kia không sinh thêm dòng
    assert "S2" in cab.logic.anomalies and "S1" in cab.logic.anomalies   # tím cho PIC kiểm tra


def test_borrowing_then_returning_in_the_same_Phiên_writes_nothing(cab):
    cab.swipe(CARD_A); cab.door_open()
    cab.take("S1"); cab.scan("RFID0001")
    cab.put("S1")
    cab.take("S4"); cab.put("S4")                    # lấy ra xem rồi đặt lại
    cab.close()
    assert rows(cab) == [("open", None, CODE_A, "")]
    assert cab.equipment("RFID0001")["Using_Status"] == "In Use"


def test_scan_still_in_its_Ô_is_refused(cab):
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("RFID0001").reason == "take_out_first"


def test_device_without_sensor_cannot_be_borrowed(cab):
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("RFID0031").reason == "no_sensor"


def test_lock_released_without_opening_the_door_writes_nothing(cab):   # Mượn 0 / Trả 0
    cab.swipe(CARD_A)
    assert cab.logic.relay_changed(False) == "end"
    cab._end("door_not_opened")
    assert cab.history() == []


# =========================================================================== khởi động lại / mất mạng
def test_restart_mid_Phiên_gives_the_same_rows(cab, monkeypatch):
    cab.swipe(CARD_B); cab.door_open(); cab.take("S1"); cab.scan("RFID0001"); cab.take("S2")
    state = cab.logic.snapshot()

    fresh = SessionLogic(clock=cab.clock, wall_clock=cab._wall)
    cab.logic = fresh
    cab.reload()
    for s, v in cab.sensors.items():
        fresh.sensor_changed(s, v)
    fresh.door_changed(True)
    assert fresh.restore(state)
    cab.close()
    cab.wait(fresh.late_scan_s + 1)
    assert rows(cab) == [("borrow", "RFID0001", CODE_B, ""), ("borrow", "RFID0002", CODE_B, TWS)]


def test_rows_wait_in_the_outbox_while_the_server_is_down_and_keep_their_order(cab, monkeypatch):
    real = api_service.API_POST_URL
    monkeypatch.setattr(api_service, "API_POST_URL", "http://127.0.0.1:9/down")
    monkeypatch.setattr(api_service, "API_PUT_URL", "http://127.0.0.1:9/down")
    cab.swipe(CARD_A); cab.door_open(); cab.take("S1"); cab.scan("RFID0001")
    ended = cab.logic.end("door_closed")
    cab.logic.door_changed(False)
    cab.outbox.add([dict(r, cabinet=CAB) for r in ended["rows"]])
    assert cab.outbox.flush(lambda r: api_service.send_history_row(r, VERIFIER)[0]).kept == 1
    assert cab.history() == []

    monkeypatch.setattr(api_service, "API_POST_URL", real)
    monkeypatch.setattr(api_service, "API_PUT_URL", real.replace("apiPost", "apiPut"))
    assert cab.outbox.flush(lambda r: api_service.send_history_row(r, VERIFIER)[0]).sent == 1
    assert [h["NGName"] for h in cab.history()] == [None]
    assert cab.equipment("RFID0001")["Using_Status"] == "Lending"
