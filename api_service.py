"""
Giao tiếp với API Smart Cabinet (Node.js/Express chạy sau IIS).

Quy ước Using_Status trên server:
    'Lending'            = đang có người mượn
    'In Use' / 'Returned' / khác = đang ở trong tủ, sẵn sàng cho mượn

Dòng lịch sử của Phiên (docs/api-contract.md): send_history_row -> POST /apiPost/borrowEquipment,
PUT /apiPut/updateStatusReturned, POST /apiPost/openCabinet. Server chưa có endpoint mới -> giữ trong outbox.
"""
import time

import requests

from config import API_GET_URL, API_POST_URL, API_PUT_URL, DEFAULT_CABINET_ID, API_TIMEOUT
import outbox
from cabinet_layout import place_devices

CONN_ERROR_MSG = "Cannot connect to the API server!\nPlease check the LAN."
# verify_employee: thẻ chưa đăng ký (server không có nhân viên với Code_Solenoid này) -> GUI hiện mã thẻ
CARD_NOT_REGISTERED = "Card not registered"


# =================================================================== tiện ích
def _s(value, default=""):
    """Chuyển về chuỗi đã strip, an toàn với None."""
    return default if value is None else str(value).strip()


def _json(res):
    """Body JSON dạng dict, hoặc None nếu không phải JSON (VD trang lỗi HTML của IIS)."""
    try:
        body = res.json()
    except ValueError:
        return None
    return body if isinstance(body, (dict, list)) else None


def _extract_list(body):
    """API có lúc trả {"data": [...]}, có lúc trả thẳng list, có lúc data = null."""
    data = body.get("data") if isinstance(body, dict) else body
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    if isinstance(data, dict):
        return [data]
    return []


def _error_text(res):
    """Thông báo lỗi dễ hiểu từ response lỗi."""
    body = _json(res)
    if isinstance(body, dict) and body.get("message"):
        return str(body["message"])
    if res.status_code == 405 and body is None:
        return "Server blocked the method (405) - check web.config / WebDAV on IIS"
    return f"HTTP {res.status_code}"


def _route_missing(res):
    """Server chưa có route (bản cũ): Express trả 404 "Cannot POST ..." dạng HTML (server giả lập: dạng JSON)."""
    if res is None or res.status_code != 404:
        return False
    body = _json(res)
    return body is None or str(body.get("message", "") if isinstance(body, dict) else "").startswith("Cannot ")


def _call(method, url, *, params=None, payload=None, retries=0):
    """
    Gọi HTTP. Trả về (response hoặc None, chuỗi lỗi kết nối).
    retries chỉ dùng cho thao tác gửi lại an toàn (GET, PUT); POST để 0 để tránh ghi trùng.
    Thử lại khi lỗi mạng hoặc 5xx.
    """
    res, err = None, ""
    for attempt in range(retries + 1):
        try:
            res = requests.request(method, url, params=params, json=payload, timeout=API_TIMEOUT)
            err = ""
            if res.status_code < 500:
                break
        except requests.exceptions.RequestException as e:
            res, err = None, str(e)
        if attempt < retries:
            time.sleep(0.5)

    if res is not None and res.status_code != 200:
        print(f"[API {method}] {url} -> {res.status_code} | Allow: {res.headers.get('Allow', '-')} | "
              f"payload={payload} | body={res.text[:300]!r}")
    elif res is None:
        print(f"[API {method}] {url} -> lỗi kết nối: {err}")
    return res, err


# =================================================================== đọc dữ liệu
def fetch_cabinets():
    """Trả về (cabinets_list, error_msg)."""
    res, err = _call("GET", f"{API_GET_URL}/CabinetCount", retries=1)
    if res is None:
        return [], CONN_ERROR_MSG
    if res.status_code != 200:
        return [], f"Cabinet list API error: {_error_text(res)}"
    body = _json(res)
    if body is None:
        return [], "The server returned invalid cabinet data!"
    data = _extract_list(body)
    return (data or [{"Cabinet": DEFAULT_CABINET_ID, "TotalEquipment": 0}]), ""


def _parse_item(item):
    using_status = _s(item.get("Using_Status")).lower()
    return {
        "id": _s(item.get("RFID_codes")).upper(),
        "name": _s(item.get("controlNo")) or "N/A",
        "vn_name": _s(item.get("VietNamese_Name") or item.get("NameOf_Equipment")),
        "slot": _s(item.get("Cabinet_Slot")),       # vị trí "Lx-S0y"; "cell" được gán sau khi xếp chỗ
        "status": "borrowed" if using_status == "lending" else "available",
        "raw_data": item,
    }


def _assign_cells(items):
    """Gán cho mỗi thiết bị "cell" = (tầng, số Ô) theo Cabinet_Slot, hoặc None nếu nằm "ngoài sơ đồ"."""
    placement = place_devices(items)
    for layer in placement.layers:
        for cell in layer.cells:
            if cell.device is not None:
                cell.device["cell"] = (layer.number, cell.number)
    for item in placement.outside:
        item["cell"] = None
    for problem in placement.problems:
        print(f"[Cabinet_Slot] cảnh báo, thiết bị ngoài sơ đồ - {problem}")


def fetch_cabinet_data(cabinet_id):
    """
    Trả về (items_data, lending_data, error_msg, warning_msg)
        error_msg  : lỗi nghiêm trọng (không có dữ liệu thiết bị) -> khóa thao tác
        warning_msg: lỗi phụ (tủ trống, không tải được danh sách mượn) -> vẫn cho thao tác
    """
    cabinet_id = cabinet_id or DEFAULT_CABINET_ID
    warnings = []

    res, _ = _call("GET", f"{API_GET_URL}/getEquipment_table", params={"Cabinet": cabinet_id}, retries=1)
    if res is None:
        return [], [], CONN_ERROR_MSG, ""
    if res.status_code == 404:          # server trả 404 khi tủ không có thiết bị
        items_data = []
    elif res.status_code != 200:
        return [], [], f"Cabinet API error ({cabinet_id}): {_error_text(res)}", ""
    else:
        body = _json(res)
        if body is None:
            return [], [], "The server returned invalid device data!", ""
        items_data = [_parse_item(it) for it in _extract_list(body)]
        _assign_cells(items_data)

    if not items_data:
        warnings.append(f"No devices in cabinet {cabinet_id}!")

    lending_data = []
    res, _ = _call("GET", f"{API_GET_URL}/getEquipment_lending", params={"Cabinet": cabinet_id}, retries=1)
    if res is None:
        warnings.append("Could not load the borrowing list.")
    elif res.status_code == 200:
        lending_data = _extract_list(_json(res) or {})
    elif res.status_code != 404:        # 404 = không có thiết bị nào đang mượn
        warnings.append(f"Borrowing history API error: {_error_text(res)}")

    return items_data, lending_data, "", "\n".join(warnings)


def verify_employee(card_code):
    """Kiểm tra mã thẻ nhân viên (Code_Solenoid). Trả về (is_valid, user_info_dict hoặc error_msg)."""
    res, _ = _call("GET", f"{API_GET_URL}/getUser", params={"Code_Solenoid": card_code}, retries=1)
    if res is None:
        return False, "Cannot connect to the server!"
    if res.status_code == 404:
        return False, CARD_NOT_REGISTERED
    if res.status_code != 200:
        return False, f"Server response error: {_error_text(res)}"

    body = _json(res)
    if not isinstance(body, dict) or body.get("result") != "OK":
        return False, CARD_NOT_REGISTERED
    users = _extract_list(body)
    if not users:
        return False, CARD_NOT_REGISTERED
    u = users[0]

    return True, {
        "code": _s(u.get("Code") or u.get("EmployeeCode") or u.get("EmpCode") or u.get("UserID") or card_code),
        "name": _s(u.get("FullName") or u.get("Name")) or "N/A",
        "dept": _s(u.get("Dept") or u.get("Department") or u.get("DeptName")) or "N/A",
        "card_code": _s(u.get("Code_Solenoid") or card_code),
    }


# =================================================================== dòng lịch sử của Phiên (hợp đồng API mới)
def send_history_row(row, return_verifier):
    """
    Gửi một dòng lịch sử của Phiên đã kết thúc (session_logic: kind borrow / return / open) lên server.
    row có thêm "cabinet" (tên Tủ). Trả về (outbox.OK | outbox.RETRY | outbox.DROP, thông báo):
      OK    : đã ghi
      RETRY : mất mạng, 5xx, hoặc server chưa có endpoint mới -> giữ lại để gửi sau
      DROP  : server từ chối hẳn (400 / 404 / 409) -> không gửi lại
    """
    user = row.get("user") or {}
    payload = {
        "Code": user.get("code"),
        "Borrow_Name": user.get("name"),
        "Code_Solenoid": user.get("card_code"),
        "Dept": user.get("dept"),
        "Location": row.get("cabinet"),
        "time": row.get("time"),
        "NGName": row.get("ng_name") or None,
    }
    kind = row.get("kind")
    if kind == "borrow":
        method, url = "POST", f"{API_POST_URL}/borrowEquipment"
        payload["RFID_codes"] = row.get("tag")
    elif kind == "return":
        method, url = "PUT", f"{API_PUT_URL}/updateStatusReturned"
        payload["RFID_codes"] = row.get("tag")
        payload["returnVerifier"] = return_verifier
    elif kind == "open":
        method, url = "POST", f"{API_POST_URL}/openCabinet"
    else:
        return outbox.DROP, f"Invalid row kind: {kind!r}"

    # Không tự thử lại ở đây: outbox gửi lại sau; nếu lần trước thực ra đã ghi, server trả 409 -> DROP
    res, err = _call(method, url, payload=payload)
    if res is None:
        return outbox.RETRY, f"Connection error: {err}"
    if res.status_code == 200:
        return outbox.OK, "OK"
    if res.status_code >= 500 or _route_missing(res):
        return outbox.RETRY, _error_text(res)
    return outbox.DROP, _error_text(res)
