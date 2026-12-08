"""
Hàng đợi dòng lịch sử chờ gửi lên server (outbox).

Phiên kết thúc -> các dòng của nó được thêm vào đây, lưu xuống đĩa ngay, rồi gửi lần lượt theo thứ tự.
- Gửi được (OK) hoặc server từ chối hẳn (DROP, VD 4xx): bỏ khỏi hàng đợi; dòng bị từ chối được báo lại để ghi log.
- Lỗi tạm thời (RETRY: mất mạng, 5xx, server chưa có endpoint): dừng, giữ nguyên dòng đó và mọi dòng sau,
  để không gửi trả trước mượn của cùng một thiết bị.
Không biết gì về HTTP: hàm gửi được truyền vào flush(). An toàn khi add() và flush() chạy ở hai luồng khác nhau.
"""
import threading
from dataclasses import dataclass, field

OK = "ok"
RETRY = "retry"
DROP = "drop"


@dataclass
class FlushResult:
    sent: int = 0
    dropped: list = field(default_factory=list)
    kept: int = 0


class Outbox:
    def __init__(self, entries=(), save=lambda entries: None):
        self._entries = [dict(e) for e in entries]
        self._save = save
        self._lock = threading.Lock()
        self._flushing = False

    @property
    def entries(self):
        with self._lock:
            return [dict(e) for e in self._entries]

    def add(self, rows):
        with self._lock:
            self._entries.extend(dict(r) for r in rows)
            self._save([dict(e) for e in self._entries])

    def flush(self, send):
        """Gửi lần lượt bằng send(row) -> OK / RETRY / DROP. Trả về FlushResult, hoặc None nếu đang có lượt gửi khác."""
        with self._lock:
            if self._flushing:
                return None
            self._flushing = True
        result = FlushResult()
        try:
            while True:
                with self._lock:
                    if not self._entries:
                        break
                    row = dict(self._entries[0])
                outcome = send(row)
                if outcome == RETRY:
                    break
                with self._lock:
                    self._entries.pop(0)   # add() chỉ thêm vào cuối -> dòng đầu vẫn là dòng vừa gửi
                    self._save([dict(e) for e in self._entries])
                if outcome == DROP:
                    result.dropped.append(row)
                else:
                    result.sent += 1
        finally:
            with self._lock:
                self._flushing = False
                result.kept = len(self._entries)
        return result
