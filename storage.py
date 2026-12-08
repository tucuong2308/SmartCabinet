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

from config import PENDING_STATE_FILE, AUDIT_LOG_FILE, OUTBOX_FILE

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


def save_pending_state(state):
    """state = dict để lưu, hoặc None để xóa."""
    try:
        with _lock:
            if not state:
                if os.path.exists(PENDING_STATE_FILE):
                    os.remove(PENDING_STATE_FILE)
                return
            tmp = PENDING_STATE_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=2)
            os.replace(tmp, PENDING_STATE_FILE)  # ghi nguyên tử, không hỏng file khi mất điện giữa chừng
    except OSError as e:
        print(f"[STORAGE] Không lưu được trạng thái Phiên: {e}")


def load_pending_state():
    try:
        with _lock, open(PENDING_STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        print(f"[STORAGE] File trạng thái Phiên bị lỗi, bỏ qua: {e}")
        return None

    # Nội dung Phiên do SessionLogic.restore() kiểm tra
    return state if isinstance(state, dict) else None


def save_outbox(entries):
    """Ghi nguyên tử danh sách dòng lịch sử chờ gửi (rỗng -> xóa file)."""
    try:
        with _lock:
            if not entries:
                if os.path.exists(OUTBOX_FILE):
                    os.remove(OUTBOX_FILE)
                return
            tmp = OUTBOX_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(entries, f, ensure_ascii=False, indent=2)
            os.replace(tmp, OUTBOX_FILE)
    except OSError as e:
        print(f"[STORAGE] Không lưu được outbox: {e}")


def load_outbox():
    try:
        with _lock, open(OUTBOX_FILE, "r", encoding="utf-8") as f:
            entries = json.load(f)
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        print(f"[STORAGE] File outbox bị lỗi, bỏ qua: {e}")
        return []
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
