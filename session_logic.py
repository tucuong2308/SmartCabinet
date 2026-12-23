"""
Logic Phiên của Tủ, bản chỉ RFID (không có Cảm biến ô), tách khỏi giao diện.

Module thuần Python: không import Tkinter, phần cứng hay HTTP. Đồng hồ được truyền vào.
Lớp ngoài (gui.py) chuyển sự kiện phần cứng vào đây rồi thực hiện quyết định trả về
(hiện thông báo, gửi lệnh mở khóa, kết thúc Phiên, gửi các dòng lịch sử).
"""
import math
import time
from dataclasses import dataclass
from datetime import datetime

BORROW = "BORROW"
RETURN = "RETURN"

# Kiểu dòng lịch sử (ADR 0001: mượn, trả, và Phiên không lấy thiết bị là các dòng riêng)
ROW_BORROW = "borrow"
ROW_RETURN = "return"
ROW_OPEN = "open"            # Phiên mở tủ mà không mượn / trả gì

# Kiểu lỗi (giá trị cố định của NGName)
NG_DOOR_NOT_CLOSED = "Door not closed"
NG_RETURNED_BY_ANOTHER_PERSON = "Returned by another person"


@dataclass
class ScanDecision:
    """Kết quả một lượt Quẹt thiết bị. accepted -> đã ghi nhận `action` cho `device` trong Phiên."""
    accepted: bool
    reason: str = ""
    action: str = None
    device: dict = None


def wall_time():
    """Giờ địa phương của Tủ, theo định dạng của hợp đồng API."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _norm(code):
    return str(code or "").strip().upper()


def join_ng(*names):
    """NGName: các lỗi nối bằng ", " theo thứ tự truyền vào (lỗi thiết bị trước, Door not closed sau cùng)."""
    out = []
    for group in names:
        for name in str(group or "").split(", "):
            if name and name not in out:
                out.append(name)
    return ", ".join(out)


def status_after(rows, tag, status):
    """Trạng thái của thiết bị `tag` sau khi áp các dòng lịch sử `rows` (theo thứ tự) lên `status`."""
    for r in rows:
        if r.get("tag") == tag and r.get("kind") in (ROW_BORROW, ROW_RETURN):
            status = "borrowed" if r["kind"] == ROW_BORROW else "available"
    return status


def borrower_after(rows, tag, borrower):
    """
    Người mượn (mã) của thiết bị `tag` sau khi áp các dòng `rows` lên `borrower` (LENDING_Requester của bảng current).
    Chỉ áp các dòng bảng current chưa biết (chưa gửi), như status_after; còn lại vẫn theo bảng current (ADR 0001).
    """
    for r in rows:
        if r.get("tag") == tag and r.get("kind") in (ROW_BORROW, ROW_RETURN):
            borrower = (r.get("user") or {}).get("code") if r["kind"] == ROW_BORROW else None
    return borrower


class SessionLogic:
    """
    Trạng thái và quy tắc của Phiên, bản chỉ RFID:
      - Quẹt thẻ khi chưa có Phiên -> xác thực -> open().
      - Quẹt thiết bị trong Phiên: thiết bị đang sẵn sàng -> Mượn, đang được mượn -> Trả (Người dùng khác Người
        mượn -> kèm Returned by another person). Mỗi lượt được nhận là một dòng lịch sử, chốt khi Phiên kết thúc.
        Phiên không mượn / trả gì -> một dòng "mở tủ". Tủ chưa từng mở -> không ghi gì.
      - Mốc 5 phút (door_limit_s) tính từ lúc cửa mở trong Phiên. Qua mốc mà cửa còn mở: Phiên bị NG
        "Door not closed" (ghi vào cuối NGName của mọi dòng) nhưng vẫn tiếp tục.
      - Cửa đang mở thì không ai Quẹt thẻ được, kể cả chính Người dùng của Phiên (close_door_first).
        Cửa đóng thì Quẹt thẻ (của ai cũng được, kể cả lúc đếm ngược) mở Phiên mới; không có gia hạn.
      - Cửa đóng (sau khi đã mở): tủ khóa, Phiên còn đếm ngược countdown_s (1 phút). Trong lúc đếm ngược chỉ
        Mượn được, quẹt thiết bị đang được mượn bị từ chối (return_after_close). Mốc 5 phút xét tại lúc cửa đóng.
      - Phiên kết thúc khi hết đếm ngược, khi có người Quẹt thẻ (cửa đóng), hoặc hết giờ mở khóa
        mà cửa chưa mở (không có nút kết thúc bằng tay). Phiên mà cửa chưa từng mở thì không ghi gì, dù kết thúc vì lý do nào.
    Các hàm sự kiện trả về quyết định; khi quyết định là "end", lớp ngoài gọi end(reason).
    """

    def __init__(self, clock=time.monotonic, wall_clock=wall_time, repeat_ignore_s=5, door_limit_s=300,
                 countdown_s=60):
        self.repeat_ignore_s = repeat_ignore_s
        self.door_limit_s = door_limit_s
        self.countdown_s = countdown_s
        self._clock = clock            # giây, đơn điệu: chống đọc lặp, mốc 5 phút
        self._wall_clock = wall_clock  # chuỗi giờ ghi vào dòng lịch sử

        self._by_tag = {}               # Tem -> thiết bị {id, cell (tầng, số Ô) hoặc None, status, borrower, name}
        self._door_is_open = False      # cửa đang mở (theo tín hiệu cuối cùng)
        self._recent_tx = {}            # Tem -> giờ (clock) lượt quẹt gần nhất, để bỏ qua đọc lặp

        self._reset_phien(user=None)

    def _reset_phien(self, user, opened_at=None, rows=(), door_opened=False, door_not_closed=False,
                     counting_down=False, door_closed=False, sent=0):
        """Trạng thái riêng của một Phiên (user=None: không có Phiên)."""
        self._user = dict(user) if user else None
        # Mốc 5 phút (clock); chỉ có khi cửa đang mở. Phiên khôi phục sau khi khởi động lại: tính lại 5 phút.
        self._door_deadline = None
        # Hết đếm ngược sau khi đóng cửa (clock). Khôi phục sau khi khởi động lại: đếm lại đủ countdown_s.
        self._countdown_deadline = None
        self._door_left_s = None        # thời gian còn lại tới mốc 5 phút lúc cửa đóng (cửa mở lại thì tính tiếp)
        if user and counting_down:
            self._countdown_deadline = self._clock() + self.countdown_s
        elif user and door_opened:
            self._restart_door_deadline()
        self._door_ng_at = self._clock() if door_not_closed else None   # lúc Phiên bị Door not closed
        self._opened_at = opened_at     # giờ mở tủ (wall clock)
        self._rows = [dict(r) for r in rows]   # dòng mượn / trả của Phiên, theo thứ tự quẹt
        self._sent = max(0, min(int(sent or 0), len(self._rows)))   # số dòng đầu đã gửi lúc cửa đóng
        self._door_opened = door_opened  # cửa đã thực sự mở trong Phiên này chưa
        # cửa đã đóng (sau khi mở) trong Phiên này chưa: từ lúc đó hết Ô vàng, kể cả khi cửa mở lại
        self._door_closed = bool(user) and (door_closed or counting_down)
        self._before = {}               # Tem -> (status, borrower) trước lượt quẹt đầu tiên trong Phiên

    # ------------------------------------------------------------ truy vấn cho hiển thị
    @property
    def in_session(self):
        return self._user is not None

    @property
    def user(self):
        return dict(self._user) if self._user else None

    @property
    def door_is_open(self):
        """Cửa Tủ đang mở (theo tín hiệu cuối cùng)."""
        return self._door_is_open

    @property
    def door_not_closed(self):
        """Phiên đang mở đã bị NG Door not closed (cảnh báo đỏ)."""
        return self.in_session and self._door_ng_at is not None

    @property
    def waiting_for_door(self):
        """Đã có lượt quẹt mà cửa chưa mở trong Phiên: lượt quẹt chỉ được lưu nếu cửa mở."""
        return self.in_session and not self._door_opened and bool(self._rows)

    @property
    def countdown_remaining(self):
        """Số giây còn lại của đếm ngược sau khi đóng cửa (làm tròn lên), hoặc None nếu không đếm ngược."""
        if not self.in_session or self._countdown_deadline is None:
            return None
        return max(0, math.ceil(self._countdown_deadline - self._clock()))

    @property
    def rows(self):
        """Dòng mượn / trả đã ghi nhận trong Phiên đang mở (chưa gửi)."""
        return [dict(r) for r in self._rows]

    @property
    def return_cells(self):
        """
        Ô vàng: Ô của các thiết bị đã quẹt Trả trong Phiên đang mở (theo thứ tự quẹt), để Người dùng biết đặt
        thiết bị vào đâu. Thiết bị "ngoài sơ đồ" (không có Ô theo Cabinet_Slot) thì không có.
        Cửa đóng (kể cả lúc còn đếm ngược, hay cửa mở lại mà không Quẹt thẻ) hoặc Phiên kết thúc -> rỗng.
        """
        cells = []
        if self._door_closed:
            return cells
        for r in self._rows:
            dev = self._by_tag.get(r.get("tag"))
            if r["kind"] == ROW_RETURN and dev and dev["cell"] and dev["cell"] not in cells:
                cells.append(dev["cell"])
        return cells

    def returned_here(self, tag):
        """Thiết bị `tag` đã quẹt Trả trong Phiên đang mở, có Ô, và cửa chưa đóng: Ô của nó sáng vàng."""
        dev = self._by_tag.get(tag)
        return not self._door_closed and bool(dev and dev["cell"]) and any(
            r["kind"] == ROW_RETURN and r.get("tag") == tag for r in self._rows)

    def device(self, tag):
        """Thiết bị theo Tem (bản sao: status, borrower...), hoặc None."""
        dev = self._by_tag.get(tag)
        return dict(dev) if dev else None

    # ------------------------------------------------------------ dữ liệu thiết bị
    def set_devices(self, devices):
        """Danh sách thiết bị của Tủ (sau mỗi lần tải DB). Các lượt quẹt của Phiên đang mở được áp lên trạng thái DB."""
        self._by_tag = {}
        for d in devices:
            tag = d.get("id")
            if not tag:
                continue
            if any(r.get("tag") == tag for r in self._rows):
                self._before.setdefault(tag, (d.get("status", "available"), d.get("borrower")))   # DB chưa có lượt quẹt
            self._by_tag[tag] = {"id": tag, "cell": d.get("cell"), "name": d.get("name"),
                                 "status": status_after(self._rows, tag, d.get("status", "available")),
                                 "borrower": borrower_after(self._rows, tag, d.get("borrower"))}

    # ------------------------------------------------------------ Quẹt thẻ & vòng đời Phiên
    def card_swiped(self, card_code):
        """
        Quẹt thẻ (chưa xác thực), của bất kỳ ai, kể cả chính Người dùng của Phiên: quyết định không phụ thuộc
        card_code (giữ tham số cho lớp ngoài). Trả về:
          verify           : cửa đóng -> lớp ngoài xác thực thẻ; hợp lệ thì (nếu đang có Phiên) end("card_swiped")
                             rồi open(user). Phiên cũ ghi đủ dòng nếu cửa đã mở, không ghi gì nếu cửa chưa từng mở.
          close_door_first : cửa Tủ đang mở -> không nhận, phải đóng cửa rồi quẹt lại; Phiên (nếu có) tiếp tục
        """
        return "close_door_first" if self._door_is_open else "verify"

    def _restart_door_deadline(self):
        self._door_deadline = self._clock() + self.door_limit_s

    def tick(self):
        """
        Thời gian trôi qua (lớp ngoài gọi mỗi giây):
          door_alarm     : đúng một lần khi Phiên vừa bị Door not closed
          countdown_over : hết đếm ngược sau khi đóng cửa -> lớp ngoài gọi end("countdown_over")
        """
        if self.in_session and self._countdown_deadline is not None:
            return "countdown_over" if self._clock() >= self._countdown_deadline else None
        if not self.in_session or self._door_ng_at is not None or self._door_deadline is None:
            return None
        if self._clock() >= self._door_deadline:
            self._door_ng_at = self._door_deadline
            return "door_alarm"
        return None

    def _door_ng_at_time(self, at):
        """Phiên đã bị Door not closed tính đến thời điểm `at` chưa."""
        if self._door_ng_at is not None and self._door_ng_at <= at:
            return True
        return self._door_deadline is not None and at >= self._door_deadline

    def open(self, user):
        """
        Mở Phiên cho người dùng đã xác thực (lệnh mở khóa đã gửi được).
        Nhận tủ khi cửa vẫn đang mở (người trước chưa đóng): mốc 5 phút tính từ lúc này.
        """
        self._reset_phien(user, opened_at=self._wall_clock(), door_opened=self._door_is_open)
        self._recent_tx.clear()   # chống đọc lặp chỉ trong một Phiên: người sau quẹt ngay được

    def end(self, reason):
        """
        Kết thúc Phiên. Trả về {"reason", "user", "rows", "errors"}.
        errors: các Kiểu lỗi của Phiên (để hiện ở NOTICE).
        rows: các dòng lịch sử cần ghi, theo thứ tự quẹt; Phiên không mượn / trả gì -> một dòng "mở tủ".
        Cửa chưa từng mở trong Phiên (VD "door_not_opened", hoặc có người Quẹt thẻ trước khi mở) -> không ghi gì.
        """
        writes_rows = self.in_session and self._door_opened   # tủ chưa từng mở: không ghi gì
        rows = self._rows_with_ng(self._rows) if writes_rows else []
        if writes_rows and not rows:
            rows = self._rows_with_ng([{"kind": ROW_OPEN, "tag": None, "control_no": None,
                                        "user": dict(self._user), "time": self._opened_at, "ng_name": ""}])
        errors = [e for e in join_ng(*(r["ng_name"] for r in rows)).split(", ") if e]
        # các dòng đã gửi lúc cửa đóng (take_rows_to_send) không gửi lại; lỗi vẫn tính cho cả Phiên
        ended = {"reason": reason, "user": self.user, "rows": rows[self._sent:], "errors": errors}
        if not writes_rows:
            self._undo_scans()
        self._reset_phien(user=None)
        return ended

    def _rows_with_ng(self, rows):
        """Bản sao các dòng, có thêm Door not closed nếu Phiên đã bị lỗi cửa tính tới lúc này."""
        rows = [dict(r) for r in rows]
        if self.in_session and self._door_ng_at_time(self._clock()):
            for r in rows:
                r["ng_name"] = join_ng(r["ng_name"], NG_DOOR_NOT_CLOSED)
        return rows

    def take_rows_to_send(self):
        """
        Cửa vừa đóng (door_changed -> "countdown"): các dòng chưa gửi của Phiên, để gửi ngay thay vì chờ hết
        đếm ngược (lỗi cửa đã chốt lúc cửa đóng). Các dòng này không có trong end() nữa, nhưng vẫn tính để
        chặn quẹt lại và để hiện trạng thái thiết bị. Lượt Mượn lúc đếm ngược được gửi khi Phiên kết thúc.
        """
        if not self.in_session or not self._door_opened:
            return []
        rows = self._rows_with_ng(self._rows[self._sent:])
        self._sent = len(self._rows)
        return rows

    def _undo_scans(self):
        """Lượt quẹt không được ghi: thiết bị trở về trạng thái trước Phiên."""
        for tag, before in self._before.items():
            dev = self._by_tag.get(tag)
            if dev is not None:
                dev["status"], dev["borrower"] = before

    def _device_row(self, kind, dev, ng_name=""):
        return {"kind": kind, "tag": dev["id"], "control_no": dev["name"], "user": dict(self._user),
                "time": self._wall_clock(), "ng_name": ng_name}

    def door_changed(self, is_open):
        """
        Trả về:
          opened     : cửa mở trong Phiên (lớp ngoài hủy hẹn giờ mở khóa)
          no_session : cửa đổi trạng thái khi không có Phiên
          ignored    : tín hiệu đóng khi cửa chưa từng mở trong Phiên (báo lại trạng thái / nhiễu),
                       hoặc tín hiệu lặp lại trạng thái đang đếm ngược
          countdown  : cửa đóng -> tủ khóa, Phiên đếm ngược countdown_s rồi kết thúc (tick -> countdown_over)
        """
        self._door_is_open = is_open
        if not self.in_session:
            return "no_session"
        if is_open:
            if self._countdown_deadline is not None:
                # cửa lại mở trong lúc đếm ngược: Phiên tiếp tục như cửa mở, mốc 5 phút tính tiếp phần còn lại
                self._countdown_deadline = None
                if self._door_ng_at is None and self._door_left_s is not None:
                    self._door_deadline = self._clock() + self._door_left_s
                elif self._door_ng_at is None:
                    self._restart_door_deadline()   # Phiên khôi phục sau khởi động lại: tính lại 5 phút
            elif not self._door_opened:
                self._restart_door_deadline()   # mốc bắt đầu khi cửa mở
            self._door_opened = True
            return "opened"
        if not self._door_opened or self._countdown_deadline is not None:
            return "ignored"
        # Mốc 5 phút xét tại lúc cửa đóng, thời gian đếm ngược không tính
        if self._door_ng_at is None and self._door_ng_at_time(self._clock()):
            self._door_ng_at = self._door_deadline
        self._door_left_s = self._door_deadline - self._clock() if self._door_ng_at is None else None
        self._door_deadline = None
        self._countdown_deadline = self._clock() + self.countdown_s
        self._door_closed = True
        return "countdown"

    def relay_changed(self, is_on):
        """Khóa nhả (relay tắt) mà cửa chưa mở trong Phiên -> xử lý như hết giờ mở khóa."""
        if is_on or not self.in_session or self._door_opened:
            return None
        return self.unlock_timed_out()

    def unlock_timed_out(self):
        """Đã gửi lệnh mở khóa mà cửa không mở. "end" -> kết thúc Phiên ("door_not_opened")."""
        if not self.in_session or self._door_opened:
            return None
        return "end"

    def session_timed_out(self):
        """
        Hết giờ không thao tác. Phiên không tự kết thúc, chỉ nhắc: remind_close_door / no_session /
        counting_down (cửa đã đóng, đang đếm ngược: không nhắc gì).
        """
        if not self.in_session:
            return "no_session"
        return "counting_down" if self._countdown_deadline is not None else "remind_close_door"

    # ------------------------------------------------------------ lưu / khôi phục
    def snapshot(self):
        """Trạng thái Phiên đang mở (dict JSON được) để lưu xuống đĩa, hoặc None nếu không có Phiên."""
        if not self.in_session:
            return None
        return {"user": dict(self._user), "opened_at": self._opened_at, "rows": self.rows,
                "door_opened": self._door_opened, "door_not_closed": self._door_ng_at is not None,
                "counting_down": self._countdown_deadline is not None, "door_closed": self._door_closed,
                "sent": self._sent}

    def restore(self, state):
        """
        Khôi phục Phiên từ snapshot(). Trả về True nếu đã khôi phục.
        Gọi sau set_devices(): trạng thái DB (chưa áp lượt quẹt của Phiên) là "trước" của các lượt quẹt.
        """
        if not isinstance(state, dict):
            return False
        user, rows = state.get("user"), state.get("rows")
        if not isinstance(user, dict) or not isinstance(rows, list):
            return False
        if not all(isinstance(r, dict) and r.get("kind") in (ROW_BORROW, ROW_RETURN) for r in rows):
            return False
        self._reset_phien(user, opened_at=state.get("opened_at"), rows=rows,
                          door_opened=bool(state.get("door_opened")),
                          door_not_closed=bool(state.get("door_not_closed")),
                          # cửa đang mở lúc khởi động: Phiên tiếp tục như cửa mở, không đếm ngược
                          counting_down=bool(state.get("counting_down")) and not self._door_is_open,
                          door_closed=bool(state.get("door_closed") or state.get("counting_down")),
                          sent=state.get("sent") if isinstance(state.get("sent"), int) else 0)
        self._before = {r["tag"]: (self._by_tag[r["tag"]]["status"], self._by_tag[r["tag"]].get("borrower"))
                        for r in self._rows if r.get("tag") in self._by_tag}
        for dev in self._by_tag.values():
            dev["status"] = status_after(self._rows, dev["id"], dev["status"])
            dev["borrower"] = borrower_after(self._rows, dev["id"], dev.get("borrower"))
        return True

    # ------------------------------------------------------------ Quẹt thiết bị
    def device_scanned(self, tag):
        """
        Lượt Quẹt thiết bị. Chấp nhận -> ghi nhận ngay trong Phiên (dòng lịch sử gửi khi Phiên kết thúc):
        thiết bị đang sẵn sàng -> Mượn, đang được mượn -> Trả.
        Lý do từ chối: no_session, unknown_tag, repeat_read,
          already_scanned: thiết bị đã được quẹt trong Phiên này (mỗi Thiết bị chỉ một lần mỗi Phiên);
                           action là lượt đã ghi, để lớp ngoài báo lại cho Người dùng.
          return_after_close: cửa đã đóng, đang đếm ngược -> chỉ Mượn được; muốn Trả phải Quẹt thẻ mở Phiên mới.
        """
        if not self.in_session:
            return ScanDecision(False, "no_session")
        dev = self._by_tag.get(tag)
        if dev is None:
            return ScanDecision(False, "unknown_tag")
        # Đầu đọc UHF bắn lại cùng Tem vài lần/giây: không để lần đọc sau TRẢ ngay thiết bị vừa MƯỢN.
        # Mỗi lần đọc lặp gia hạn cửa sổ: thiết bị còn nằm trước đầu đọc thì vẫn bị bỏ qua.
        last = self._recent_tx.get(tag)
        if last is not None and self._clock() - last < self.repeat_ignore_s:
            self._recent_tx[tag] = self._clock()
            return ScanDecision(False, "repeat_read", device=dict(dev))

        self._recent_tx[tag] = self._clock()
        done = next((r for r in self._rows if r.get("tag") == tag), None)
        if done is not None:
            action = BORROW if done["kind"] == ROW_BORROW else RETURN
            return ScanDecision(False, "already_scanned", action=action, device=dict(dev))
        if self._countdown_deadline is not None and dev["status"] != "available":
            return ScanDecision(False, "return_after_close", action=RETURN, device=dict(dev))
        self._before.setdefault(tag, (dev["status"], dev.get("borrower")))
        if dev["status"] == "available":
            action, row = BORROW, self._device_row(ROW_BORROW, dev)
            dev["status"], dev["borrower"] = "borrowed", self._user.get("code")
        else:
            # Trả: người quẹt khác Người mượn -> vẫn nhận trả, dòng đứng tên người thực sự trả
            borrower = _norm(dev.get("borrower"))
            other = bool(borrower) and borrower != _norm(self._user.get("code"))
            action, row = RETURN, self._device_row(ROW_RETURN, dev, NG_RETURNED_BY_ANOTHER_PERSON if other else "")
            dev["status"], dev["borrower"] = "available", None   # Trả xong: không còn Người mượn
        self._rows.append(row)
        return ScanDecision(True, action=action, device=dict(dev))
