"""
Lưu trạng thái Phiên xuống đĩa và ghi nhật ký sự kiện (audit log).
- Trạng thái Phiên đang mở (SessionLogic.snapshot()) được lưu để khi app khởi động lại
  không mất các lượt quẹt chưa gửi.
- Outbox: dòng lịch sử của các Phiên đã kết thúc mà chưa gửi được lên server.
- Audit log (JSON Lines) để admin tra cứu các sự kiện bất thường / giao dịch ghi thiếu.
"""
import json
import os
import threading
from datetime import datetime

from config import PENDING_STATE_FILE, AUDIT_LOG_FILE, OUTBOX_FILE, EMPLOYEE_NAMES_FILE

_lock = threading.Lock()


def audit(event, **data):
    record = {"time": datetime.now().isoformat(timespec="seconds"), "event": event}
    record.update(data)
    print(f"[AUDIT] {record}")
    try:
        with _lock, open(AUDIT_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except OSError as e:
        print(f"[AUDIT] Không ghi được file log: {e}")


def _write_json(path, data, what):
    """Ghi nguyên tử (không hỏng file khi mất điện giữa chừng); data rỗng -> xóa file."""
    try:
        with _lock:
            if not data:
                if os.path.exists(path):
                    os.remove(path)
                return
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
    except OSError as e:
        print(f"[STORAGE] Không lưu được {what}: {e}")


def _read_json(path, what):
    try:
        with _lock, open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        print(f"[STORAGE] File {what} bị lỗi, bỏ qua: {e}")
        return None


def save_pending_state(state):
    """state = dict Phiên đang mở để lưu, hoặc None để xóa."""
    _write_json(PENDING_STATE_FILE, state, "trạng thái Phiên")


def load_pending_state():
    state = _read_json(PENDING_STATE_FILE, "trạng thái Phiên")
    return state if isinstance(state, dict) else None   # nội dung Phiên do SessionLogic.restore() kiểm tra


def save_outbox(entries):
    """Danh sách dòng lịch sử chờ gửi (rỗng -> xóa file)."""
    _write_json(OUTBOX_FILE, entries, "outbox")


def load_outbox():
    entries = _read_json(OUTBOX_FILE, "outbox")
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def save_employee_names(names):
    """Mã NV -> tên (dict)."""
    _write_json(EMPLOYEE_NAMES_FILE, names, "tên nhân viên")


def load_employee_names():
    names = _read_json(EMPLOYEE_NAMES_FILE, "tên nhân viên")
    if not isinstance(names, dict):
        return {}
    return {str(k).strip().upper(): str(v).strip() for k, v in names.items() if str(k).strip() and str(v or "").strip()}
