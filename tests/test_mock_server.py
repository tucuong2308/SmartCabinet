"""Kiểm tra server giả lập qua HTTP, đúng như app gọi (hợp đồng trong docs/api-contract.md)."""
import os
import threading

import pytest
import requests

from mock_server.server import BASE_PATH, Store, make_server

os.environ["MOCK_SERVER_QUIET"] = "1"

CAB = "SmartCabinet1"
A = {"Code": "136392", "Borrow_Name": "Trần Văn Bình", "Code_Solenoid": "22001", "Dept": "TL IJP PE1"}
B = {"Code": "100001", "Borrow_Name": "Lê Thị Cúc", "Code_Solenoid": "22002", "Dept": "TL IJP PE2"}
VERIFIER = "175885"


@pytest.fixture
def api():
    server = make_server(Store(":memory:"), port=0)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{server.server_address[1]}{BASE_PATH}"
    yield base
    server.shutdown()
    server.server_close()


def get(api, route, **params):
    return requests.get(f"{api}{route}", params=params, timeout=5)


def borrow(api, rfid, who, t="2026-12-08 08:00:00", ng=None):
    return requests.post(f"{api}/apiPost/borrowEquipment", timeout=5,
                         json={"RFID_codes": rfid, **who, "Location": CAB, "time": t, "NGName": ng})


def return_(api, rfid, who, t="2026-12-08 09:00:00", ng=None):
    return requests.put(f"{api}/apiPut/updateStatusReturned", timeout=5,
                        json={"RFID_codes": rfid, **who, "Location": CAB, "time": t,
                              "returnVerifier": VERIFIER, "NGName": ng})


def history(api):
    return get(api, "/apiGet/getHistory").json()["data"]


def equipment(api, rfid):
    rows = get(api, "/apiGet/getEquipment_table", Cabinet=CAB).json()["data"]
    return next(r for r in rows if r["RFID_codes"] == rfid)


def test_read_endpoints_serve_seed_data(api):
    cabs = get(api, "/apiGet/CabinetCount").json()["data"]
    assert cabs == [{"Cabinet": CAB, "TotalEquipment": 34}]
    rows = get(api, "/apiGet/getEquipment_table", Cabinet=CAB).json()["data"]
    assert rows[0]["controlNo"] == "ENG-00060" and rows[0]["Cabinet_Slot"] == "L1-S01"
    assert get(api, "/apiGet/getEquipment_lending", Cabinet=CAB).status_code == 404
    user = get(api, "/apiGet/getUser", Code_Solenoid="22001").json()
    assert user["result"] == "OK" and user["data"][0]["Code"] == "136392"
    assert get(api, "/apiGet/getUser", Code_Solenoid="99999").status_code == 404


def test_borrow_then_return_writes_two_history_rows(api):
    assert borrow(api, "RFID0001", A).status_code == 200
    eq = equipment(api, "RFID0001")
    assert eq["Using_Status"] == "Lending" and eq["LENDING_Requester"] == "136392"
    lending = get(api, "/apiGet/getEquipment_lending", Cabinet=CAB).json()["data"]
    assert [r["controlNo"] for r in lending] == ["ENG-00060"] and lending[0]["Borrow_Name"] == "Trần Văn Bình"

    assert return_(api, "RFID0001", A).status_code == 200
    eq = equipment(api, "RFID0001")
    assert eq["Using_Status"] == "In Use" and eq["RETURN_Requester"] == "136392"
    assert (eq["LENDING_Requester"], eq["LENDING_requestDept"], eq["LENDING_requestDate"],
            eq["LENDING_verifyDate"]) == (None, None, None, None)

    rows = history(api)
    assert len(rows) == 2
    b, r = rows
    assert b["controlNo"] == r["controlNo"] == "ENG-00060"
    assert b["borrowDate"] == "2026-12-08 08:00:00" and b["returnStatus"] is None and b["returnDate"] is None
    assert r["borrowDate"] is None and r["returnStatus"] == "Returned"
    assert r["returnDate"] == "2026-12-08 09:00:00" and r["returnVerifier"] == VERIFIER
    assert b["NGName"] is None and r["NGName"] is None


def test_return_by_another_person_names_the_returner(api):
    borrow(api, "RFID0002", A)
    res = return_(api, "RFID0002", B, ng="Returned by another person")
    assert res.status_code == 200
    r = history(api)[-1]
    assert (r["borrower"], r["Borrow_Name"], r["NGName"]) == ("100001", "Lê Thị Cúc", "Returned by another person")
    assert equipment(api, "RFID0002")["RETURN_Requester"] == "100001"


def test_ngname_is_stored_as_sent(api):
    borrow(api, "RFID0003", A, ng="Taken without scan, Door not closed")
    assert history(api)[-1]["NGName"] == "Taken without scan, Door not closed"


def test_open_cabinet_row_has_no_device(api):
    res = requests.post(f"{api}/apiPost/openCabinet", timeout=5,
                        json={**A, "Location": CAB, "time": "2026-12-08 10:00:00", "NGName": "Door not closed"})
    assert res.status_code == 200
    r = history(api)[-1]
    assert r["controlNo"] is None and r["equipmentName"] is None
    assert (r["borrower"], r["borrowDate"], r["Location"], r["NGName"]) == (
        "136392", "2026-12-08 10:00:00", CAB, "Door not closed")


def test_rejects_invalid_transitions(api):
    assert return_(api, "RFID0004", A).status_code == 409        # chưa được mượn
    borrow(api, "RFID0004", A)
    assert borrow(api, "RFID0004", B).status_code == 409         # đang được mượn
    assert borrow(api, "NOPE", A).status_code == 404
    assert requests.post(f"{api}/apiPost/borrowEquipment", json={}, timeout=5).status_code == 400


def test_app_api_service_talks_to_mock(api, monkeypatch):
    """api_service của app (đọc dữ liệu, xác thực thẻ) chạy được với server giả lập; gửi dòng lịch sử: test_api_history_rows."""
    import api_service
    monkeypatch.setattr(api_service, "API_GET_URL", f"{api}/apiGet")
    monkeypatch.setattr(api_service, "API_POST_URL", f"{api}/apiPost")
    monkeypatch.setattr(api_service, "API_PUT_URL", f"{api}/apiPut")

    ok, user = api_service.verify_employee("22001")
    assert ok and user["code"] == "136392"
    assert api_service.verify_employee("99999") == (False, api_service.CARD_NOT_REGISTERED)   # thẻ chưa đăng ký
    items, lending, err, _ = api_service.fetch_cabinet_data(CAB)
    assert not err and len(items) == 34 and lending == []
    cells = {i["id"]: i["cell"] for i in items}
    assert cells["RFID0005"] == (1, 5) and cells["RFID0033"] == (4, 9) and cells["RFID0034"] is None
