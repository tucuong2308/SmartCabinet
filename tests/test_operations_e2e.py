"""
Test theo thao tác, đầu cuối, bản chỉ RFID: Quẹt thẻ -> cửa -> Quẹt thiết bị -> đóng cửa -> outbox -> API
(server giả lập). Tủ không có Cảm biến ô: Mượn / Trả chỉ dựa vào lượt Quẹt thiết bị.

Mỗi Phiên chạy trên dữ liệu đọc lại từ server (như gui.py làm sau mỗi Phiên), nên các Phiên nối tiếp nhau
kiểm tra được cả bảng lịch sử lẫn bảng current. Quy tắc: spec issue #12, ticket #13 - #17.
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
        self.reload()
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
                self._end("card_swiped")
            self.logic.open(user)
            self.logic.relay_changed(True)
        return decision

    def door_open(self):
        self.logic.door_changed(True)

    def scan(self, rfid):
        decision = self.logic.device_scanned(rfid)
        self.clock.t += 6                           # qua cửa sổ đọc lặp
        return decision

    def wait(self, seconds):
        """Thời gian trôi qua, mỗi giây một tick như gui.py; hết đếm ngược thì Phiên kết thúc."""
        result = None
        for _ in range(int(seconds)):
            self.clock.t += 1
            event = self.logic.tick()
            if event == "countdown_over":
                self._end("countdown_over")
            result = event or result
        return result

    def close_door(self):
        """Đóng cửa: tủ khóa, Phiên còn 1 phút đếm ngược. Như gui.py: dòng đã có được gửi ngay lúc này."""
        decision = self.logic.door_changed(False)
        if decision == "countdown":
            self._send(self.logic.take_rows_to_send())
        return decision

    def close(self):
        """Đóng cửa rồi chờ hết đếm ngược: Phiên kết thúc, dòng lịch sử lên server."""
        decision = self.close_door()
        if decision == "countdown":
            self.wait(60)
        return decision

    def _end(self, reason):
        ended = self.logic.end(reason)
        self.ended.append(ended)
        self._send(ended["rows"])
        return ended

    def _send(self, rows):
        self.outbox.add([dict(r, cabinet=CAB) for r in rows])
        result = self.outbox.flush(lambda r: api_service.send_history_row(r, VERIFIER)[0])
        assert result.kept == 0 and not result.dropped, result
        self.reload()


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


# =========================================================================== Mượn / Trả
def test_scanning_an_available_device_borrows_it(cab):
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("RFID0001").accepted
    assert cab.close() == "countdown"
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]
    eq = cab.equipment("RFID0001")
    assert eq["Using_Status"] == "Lending" and eq["LENDING_Requester"] == CODE_A


def test_scanning_a_borrowed_device_returns_it(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close()
    cab.swipe(CARD_A); cab.door_open()
    decision = cab.scan("RFID0001")
    assert decision.accepted and decision.action == "RETURN"
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("return", "RFID0001", CODE_A, "")]
    eq = cab.equipment("RFID0001")
    assert eq["Using_Status"] == "In Use" and eq["LENDING_Requester"] is None


def test_returning_someone_elses_device_is_returned_by_another_person(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close()
    cab.swipe(CARD_B); cab.door_open()
    assert cab.scan("RFID0001").accepted
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("return", "RFID0001", CODE_B, RBAP)]
    eq = cab.equipment("RFID0001")
    assert eq["Using_Status"] == "In Use" and eq["RETURN_Requester"] == CODE_B
    ret = cab.history()[1]
    assert ret["returnVerifier"] == VERIFIER and ret["borrowDate"] is None and ret["returnDate"]
    assert ret["Borrow_Name"] == "Lê Thị Cúc" and ret["Location"] == CAB


def test_borrow_and_return_several_devices_in_one_Phiên_in_scan_order(cab):
    cab.swipe(CARD_A); cab.door_open()
    cab.scan("RFID0001"); cab.scan("RFID0002")
    cab.close()
    cab.swipe(CARD_A); cab.door_open()
    for tag in ("RFID0003", "RFID0001", "RFID0002"):
        assert cab.scan(tag).accepted
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("borrow", "RFID0002", CODE_A, ""),
                         ("borrow", "RFID0003", CODE_A, ""),
                         ("return", "RFID0001", CODE_A, ""), ("return", "RFID0002", CODE_A, "")]
    assert cab.equipment("RFID0003")["Using_Status"] == "Lending"


def test_a_device_outside_the_layout_can_be_borrowed_and_returned(cab):
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("RFID0034").accepted
    cab.close()
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("RFID0034").action == "RETURN"
    cab.close()
    assert rows(cab) == [("borrow", "RFID0034", CODE_A, ""), ("return", "RFID0034", CODE_A, "")]


def test_opening_the_door_without_scanning_writes_an_open_row(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.close()
    assert rows(cab) == [("open", None, CODE_A, "")]
    assert cab.history()[0]["borrowDate"] and cab.history()[0]["equipmentName"] is None


# =========================================================================== Ô vàng khi Trả
# Seed: RFID0001 ở Cabinet_Slot "L1-S01", RFID0002 "L1-S02", RFID0033 "L4-S09"; RFID0034 không có Cabinet_Slot
OUTSIDE = "RFID0034"


def test_returning_lights_the_device_s_Ô_yellow_until_the_door_closes(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.scan("RFID0002"); cab.close()
    cab.swipe(CARD_A); cab.door_open()
    assert cab.logic.return_cells == []
    cab.scan("RFID0001")
    assert cab.logic.return_cells == [(1, 1)]                        # vàng ngay khi quẹt Trả
    assert cab.logic.returned_here("RFID0001") and not cab.logic.returned_here("RFID0002")
    cab.scan("RFID0003")                                             # Mượn: không vàng
    cab.scan("RFID0002")
    assert cab.logic.return_cells == [(1, 1), (1, 2)]
    cab.close_door()
    assert cab.logic.in_session and cab.logic.return_cells == []     # cửa đóng: hết vàng ngay, dù còn đếm ngược
    assert not cab.logic.returned_here("RFID0001")


def test_yellow_stays_off_when_the_door_opens_again_without_a_card_swipe(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close()
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001")
    cab.close_door()
    cab.door_open()                                                  # khóa không giữ được / cảm biến cửa rung
    assert cab.logic.in_session and cab.logic.return_cells == []
    assert not cab.logic.returned_here("RFID0001")


def test_yellow_stays_off_after_a_restart_during_the_countdown(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close()
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001")
    cab.close_door()
    saved = cab.logic.snapshot()
    cab.logic = SessionLogic(clock=cab.clock, wall_clock=cab._wall)
    cab.reload(); cab.logic.door_changed(False)
    assert cab.logic.restore(saved)
    assert cab.logic.in_session and cab.logic.return_cells == []


def test_the_yellow_Ô_follows_Cabinet_Slot(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0033"); cab.close()
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0033")
    assert cab.logic.return_cells == [(4, 9)] and cab.logic.returned_here("RFID0033")


def test_returning_a_device_outside_the_layout_is_recorded_without_a_yellow_cell(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan(OUTSIDE); cab.close()
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan(OUTSIDE).action == "RETURN"
    assert cab.logic.return_cells == [] and not cab.logic.returned_here(OUTSIDE)
    cab.close()
    assert rows(cab)[-1] == ("return", OUTSIDE, CODE_A, "")


def test_yellow_goes_away_when_the_door_was_never_opened(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close()
    cab.swipe(CARD_A)
    cab.scan("RFID0001")
    assert cab.logic.return_cells == [(1, 1)]
    cab.logic.relay_changed(False); cab._end("door_not_opened")
    assert cab.logic.return_cells == [] and not cab.logic.returned_here("RFID0001")
    assert cab.logic.device("RFID0001")["status"] == "borrowed"


# =========================================================================== lượt quẹt bị từ chối
def test_the_reader_repeating_a_tag_within_5_seconds_is_ignored(cab):
    cab.swipe(CARD_A); cab.door_open()
    assert cab.logic.device_scanned("RFID0001").accepted
    cab.clock.t += 2
    assert cab.logic.device_scanned("RFID0001").reason == "repeat_read"
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]


def test_scans_without_a_Phiên_or_with_an_unknown_tag_are_refused(cab):
    assert cab.scan("RFID0001").reason == "no_session"
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("NOT-IN-DB").reason == "unknown_tag"
    cab.close()
    assert rows(cab) == [("open", None, CODE_A, "")]


def test_scanning_the_same_device_again_in_a_Phiên_is_refused(cab):
    cab.swipe(CARD_A); cab.door_open()
    assert cab.scan("RFID0001").accepted
    decision = cab.scan("RFID0001")                  # sau 5 giây: không còn là đọc lặp
    assert not decision.accepted and decision.reason == "already_scanned"
    assert decision.action == "BORROW"               # lượt đã ghi trong Phiên, để màn hình báo lại
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]
    assert cab.equipment("RFID0001")["Using_Status"] == "Lending"


# =========================================================================== cửa & quẹt thẻ
def test_lock_released_without_opening_the_door_writes_nothing(cab):
    cab.swipe(CARD_A)
    assert cab.logic.relay_changed(False) == "end"
    cab._end("door_not_opened")
    assert cab.history() == []


def test_door_open_past_5_minutes_marks_every_row_of_the_Phiên(cab):
    cab.swipe(CARD_A); cab.door_open()
    cab.scan("RFID0001"); cab.scan("RFID0002")
    cab.wait(301)
    assert cab.logic.door_not_closed
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, DNC), ("borrow", "RFID0002", CODE_A, DNC)]


def test_a_card_swiped_while_the_door_is_open_without_a_Phiên_is_refused(cab):
    cab.door_open()                                  # cửa mở khi không có Phiên
    assert cab.swipe(CARD_A) == "close_door_first"
    assert not cab.logic.in_session
    cab.close_door()
    assert cab.swipe(CARD_A) == "verify" and cab.logic.user["code"] == CODE_A


def test_other_card_is_refused_while_the_door_is_open(cab):
    cab.swipe(CARD_A); cab.door_open()
    assert cab.swipe(CARD_B) == "close_door_first"
    assert cab.logic.user["code"] == CODE_A          # Phiên của A vẫn tiếp tục
    assert cab.scan("RFID0001").accepted
    cab.close()
    assert cab.swipe(CARD_B) == "verify"
    assert cab.logic.user["code"] == CODE_B
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]


def test_the_same_person_cannot_swipe_a_card_while_the_door_is_open(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001")
    assert cab.swipe(CARD_A) == "close_door_first"   # không gia hạn
    cab.wait(301)
    assert cab.swipe(CARD_A) == "close_door_first"   # quá 5 phút cũng không mở Phiên mới
    assert cab.logic.user["code"] == CODE_A and cab.logic.door_not_closed
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, DNC)]


def test_another_person_swiping_during_the_countdown_saves_the_old_Phiên_and_opens_theirs(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close_door()
    cab.wait(20)
    assert cab.swipe(CARD_B) == "verify"
    assert cab.ended[-1]["user"]["code"] == CODE_A
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]
    assert cab.logic.user["code"] == CODE_B and cab.logic.countdown_remaining is None
    cab.door_open()
    assert cab.scan("RFID0001").action == "RETURN"
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("return", "RFID0001", CODE_B, RBAP)]


@pytest.mark.parametrize("card, code", [(CARD_B, CODE_B), (CARD_A, CODE_A)])
def test_swiping_before_the_door_was_opened_starts_a_new_Phiên_and_saves_nothing(cab, card, code):
    cab.swipe(CARD_A)                                # khóa nhả, cửa chưa mở
    assert cab.scan("RFID0001").accepted
    assert cab.swipe(card) == "verify"
    assert cab.ended[-1]["rows"] == []               # Phiên cũ: cửa chưa từng mở -> không ghi gì
    assert cab.logic.user["code"] == code and not cab.logic.rows
    assert cab.logic.device("RFID0001")["status"] == "available"
    cab.door_open(); cab.close()
    assert rows(cab) == [("open", None, code, "")]


def test_a_scan_before_the_door_opens_counts_once_the_door_opens(cab):
    cab.swipe(CARD_A)                                # khóa nhả, cửa chưa mở
    assert cab.scan("RFID0001").accepted
    assert cab.logic.waiting_for_door                # màn hình nhắc "Hãy mở cửa để lưu"
    cab.door_open()
    assert not cab.logic.waiting_for_door
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]


def test_scans_are_dropped_when_the_lock_closes_without_the_door_opening(cab):
    cab.swipe(CARD_A); cab.scan("RFID0001"); cab.door_open(); cab.close()   # A đang mượn RFID0001
    cab.swipe(CARD_B)
    assert cab.scan("RFID0002").accepted and cab.scan("RFID0001").accepted
    assert cab.logic.relay_changed(False) == "end"   # Mega tự khóa lại sau 10 giây
    cab._end("door_not_opened")
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]
    assert cab.equipment("RFID0002")["Using_Status"] == "In Use"
    assert cab.equipment("RFID0001")["LENDING_Requester"] == CODE_A
    assert cab.logic.device("RFID0002")["status"] == "available"
    assert cab.logic.device("RFID0001")["status"] == "borrowed"


# =========================================================================== đếm ngược 1 phút sau khi đóng cửa
def test_closing_the_door_saves_the_rows_at_once_and_keeps_the_Phiên_for_1_minute(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001")
    assert cab.close_door() == "countdown"
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]   # lên server ngay khi cửa đóng
    assert cab.equipment("RFID0001")["Using_Status"] == "Lending"
    assert cab.logic.in_session and cab.logic.countdown_remaining == 60
    cab.wait(59)
    assert cab.logic.in_session and cab.logic.countdown_remaining == 1
    cab.wait(1)
    assert not cab.logic.in_session
    assert cab.ended[-1]["reason"] == "countdown_over" and cab.ended[-1]["rows"] == []
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]   # không gửi lại


def test_borrowing_during_the_countdown_is_recorded(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001")
    cab.close_door()
    cab.wait(20)
    decision = cab.scan("RFID0002")
    assert decision.accepted and decision.action == "BORROW"
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]   # lượt Mượn lúc đếm ngược: gửi khi Phiên kết thúc
    cab.wait(60)
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("borrow", "RFID0002", CODE_A, "")]


def test_a_device_saved_at_door_close_cannot_be_scanned_again_in_the_countdown(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close_door()
    decision = cab.scan("RFID0001")
    assert not decision.accepted and decision.reason == "already_scanned"
    cab.wait(60)
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]


def test_the_5_minute_error_is_on_rows_saved_at_door_close(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001")
    cab.wait(301)
    cab.close_door()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, DNC)]
    cab.wait(60)
    assert cab.ended[-1]["errors"] == [DNC] and rows(cab) == [("borrow", "RFID0001", CODE_A, DNC)]


def test_returning_during_the_countdown_is_refused(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close()
    cab.swipe(CARD_A); cab.door_open(); cab.close_door()
    decision = cab.scan("RFID0001")
    assert not decision.accepted and decision.reason == "return_after_close"
    assert cab.logic.device("RFID0001")["status"] == "borrowed"
    cab.wait(60)
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("open", None, CODE_A, "")]
    assert cab.equipment("RFID0001")["Using_Status"] == "Lending"


def test_5_minute_mark_is_judged_when_the_door_closes_not_after_the_countdown(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001")
    cab.wait(280)
    cab.close_door()
    assert cab.wait(60) != "door_alarm"              # 280 s + 60 s đếm ngược: vẫn không lỗi cửa
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0002")
    cab.wait(301)
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("borrow", "RFID0002", CODE_A, DNC)]


def test_restart_during_the_countdown_resumes_it(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close_door()
    cab.wait(30)
    state = cab.logic.snapshot()

    fresh = SessionLogic(clock=cab.clock, wall_clock=cab._wall)
    cab.logic = fresh
    cab.reload()
    fresh.door_changed(False)
    assert fresh.restore(state)
    assert fresh.countdown_remaining == 60           # khởi động lại: đếm lại đủ 1 phút
    assert fresh.device_scanned("RFID0002").accepted
    cab.wait(60)
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("borrow", "RFID0002", CODE_A, "")]


def test_restart_during_the_countdown_with_the_door_open_keeps_the_Phiên_open(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close_door()
    state = cab.logic.snapshot()

    fresh = SessionLogic(clock=cab.clock, wall_clock=cab._wall)
    cab.logic = fresh
    cab.reload()
    fresh.door_changed(True)                         # lúc khởi động cửa đang mở
    assert fresh.restore(state)
    assert fresh.countdown_remaining is None
    assert cab.wait(120) is None and fresh.in_session
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]


def test_same_person_swiping_during_the_countdown_starts_a_new_Phiên(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close_door()
    cab.logic.relay_changed(False)                   # tủ đã khóa
    cab.wait(10)
    assert cab.swipe(CARD_A) == "verify"             # không gia hạn: Phiên cũ kết thúc, Phiên mới mở
    assert cab.logic.countdown_remaining is None and not cab.logic.waiting_for_door
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, "")]
    cab.door_open()
    assert cab.scan("RFID0001").action == "RETURN"   # Phiên mới: Trả được
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("return", "RFID0001", CODE_A, "")]


def test_door_reopened_during_the_countdown_keeps_the_time_already_used(cab):
    cab.swipe(CARD_A); cab.door_open()
    cab.wait(200)
    cab.close_door(); cab.wait(10)
    assert cab.door_open() is None and cab.logic.countdown_remaining is None
    assert cab.wait(99) is None
    assert cab.wait(2) == "door_alarm"               # 200 s + 101 s cửa mở: quá 5 phút
    cab.close()
    assert rows(cab) == [("open", None, CODE_A, DNC)]


# =========================================================================== khởi động lại / mất mạng
def test_restart_mid_Phiên_gives_the_same_rows(cab):
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.close()
    cab.swipe(CARD_B); cab.door_open(); cab.scan("RFID0001"); cab.scan("RFID0002")
    state = cab.logic.snapshot()

    fresh = SessionLogic(clock=cab.clock, wall_clock=cab._wall)
    cab.logic = fresh
    cab.reload()
    fresh.door_changed(True)
    assert fresh.restore(state)
    assert fresh.device("RFID0002")["status"] == "borrowed"
    cab.close()
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("return", "RFID0001", CODE_B, RBAP),
                         ("borrow", "RFID0002", CODE_B, "")]


def test_rows_wait_in_the_outbox_while_the_server_is_down_and_keep_their_order(cab, monkeypatch):
    real = api_service.API_POST_URL
    monkeypatch.setattr(api_service, "API_POST_URL", "http://127.0.0.1:9/down")
    monkeypatch.setattr(api_service, "API_PUT_URL", "http://127.0.0.1:9/down")
    cab.swipe(CARD_A); cab.door_open(); cab.scan("RFID0001"); cab.scan("RFID0002")
    ended = cab.logic.end("door_closed")
    cab.logic.door_changed(False)
    cab.outbox.add([dict(r, cabinet=CAB) for r in ended["rows"]])
    assert cab.outbox.flush(lambda r: api_service.send_history_row(r, VERIFIER)[0]).kept == 2
    assert cab.history() == []

    monkeypatch.setattr(api_service, "API_POST_URL", real)
    monkeypatch.setattr(api_service, "API_PUT_URL", real.replace("apiPost", "apiPut"))
    assert cab.outbox.flush(lambda r: api_service.send_history_row(r, VERIFIER)[0]).sent == 2
    assert rows(cab) == [("borrow", "RFID0001", CODE_A, ""), ("borrow", "RFID0002", CODE_A, "")]
