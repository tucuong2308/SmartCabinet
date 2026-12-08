"""api_service.send_history_row: một dòng của Phiên -> đúng endpoint của hợp đồng API mới (chạy với server giả lập)."""
import os
import threading

import pytest
import requests

import api_service
from mock_server.server import BASE_PATH, Store, make_server
from outbox import DROP, OK, RETRY

os.environ["MOCK_SERVER_QUIET"] = "1"

CAB = "SmartCabinet1"
VERIFIER = "175885"
A = {"code": "136392", "name": "Trần Văn Bình", "dept": "TL IJP PE1", "card_code": "22001"}
B = {"code": "100001", "name": "Lê Thị Cúc", "dept": "TL IJP PE2", "card_code": "22002"}


@pytest.fixture
def api(monkeypatch):
    server = make_server(Store(":memory:"), port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}{BASE_PATH}"
    monkeypatch.setattr(api_service, "API_POST_URL", f"{base}/apiPost")
    monkeypatch.setattr(api_service, "API_PUT_URL", f"{base}/apiPut")
    yield base
    server.shutdown()
    server.server_close()


def row(kind, tag=None, user=A, time="2026-12-08 08:00:00", ng=""):
    return {"kind": kind, "tag": tag, "control_no": None, "user": user, "time": time, "ng_name": ng, "cabinet": CAB}


def send(r):
    outcome, _ = api_service.send_history_row(r, VERIFIER)
    return outcome


def history(api):
    return requests.get(f"{api}/apiGet/getHistory", timeout=5).json()["data"]


def equipment(api, rfid):
    rows = requests.get(f"{api}/apiGet/getEquipment_table", params={"Cabinet": CAB}, timeout=5).json()["data"]
    return next(r for r in rows if r["RFID_codes"] == rfid)


def test_borrow_row_adds_borrow_history_and_marks_device_lending(api):
    assert send(row("borrow", "RFID0001")) == OK

    [h] = history(api)
    assert (h["borrower"], h["Borrow_Name"], h["Code_Solenoid"], h["Dept"], h["Location"]) == \
           ("136392", "Trần Văn Bình", "22001", "TL IJP PE1", CAB)
    assert h["borrowDate"] == "2026-12-08 08:00:00" and h["returnDate"] is None and h["NGName"] is None
    eq = equipment(api, "RFID0001")
    assert eq["Using_Status"] == "Lending" and eq["LENDING_Requester"] == "136392"


def test_return_row_adds_separate_return_history_with_verifier(api):
    send(row("borrow", "RFID0001"))

    assert send(row("return", "RFID0001", user=B, time="2026-12-08 09:00:00")) == OK

    borrow_h, return_h = history(api)
    assert borrow_h["returnDate"] is None                       # dòng mượn không bị sửa
    assert (return_h["borrower"], return_h["returnStatus"], return_h["returnDate"], return_h["returnVerifier"]) == \
           ("100001", "Returned", "2026-12-08 09:00:00", VERIFIER)
    assert return_h["borrowDate"] is None
    assert equipment(api, "RFID0001")["Using_Status"] == "In Use"


def test_open_row_adds_history_without_device(api):
    assert send(row("open")) == OK

    [h] = history(api)
    assert h["controlNo"] is None and h["borrower"] == "136392" and h["borrowDate"] == "2026-12-08 08:00:00"


def test_ng_name_is_sent_as_is(api):
    send(row("borrow", "RFID0001", ng="Taken without scan"))
    assert history(api)[0]["NGName"] == "Taken without scan"


def test_rejected_row_is_dropped(api):
    assert send(row("return", "RFID0001")) == DROP             # 409: chưa được mượn
    assert send(row("borrow", "NO-SUCH-TAG")) == DROP          # 404 JSON: không có RFID


def test_unreachable_server_means_retry(monkeypatch):
    monkeypatch.setattr(api_service, "API_POST_URL", "http://127.0.0.1:9/apiPost")
    assert send(row("borrow", "RFID0001")) == RETRY


def test_server_without_new_route_means_retry(api, monkeypatch):
    monkeypatch.setattr(api_service, "API_POST_URL", f"{api}/apiPostOld")   # Express: 404 HTML "Cannot POST"
    assert send(row("open")) == RETRY
