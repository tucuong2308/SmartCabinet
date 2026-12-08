"""
Logic Phiên của Tủ, tách khỏi giao diện.

Module thuần Python: không import Tkinter, phần cứng hay HTTP. Đồng hồ (giây, đơn điệu) được truyền vào.
Lớp ngoài (gui.py) chuyển sự kiện phần cứng vào đây rồi thực hiện quyết định trả về
(hiện thông báo, gửi giao dịch, gửi lệnh mở khóa, kết thúc Phiên).
"""
import time
from dataclasses import dataclass

BORROW = "BORROW"
RETURN = "RETURN"
_UNKNOWN = object()


@dataclass
class ScanDecision:
    """Kết quả một lượt Quẹt thiết bị. accepted -> lớp ngoài gửi giao dịch `action` cho `device`."""
    accepted: bool
    reason: str = ""
    action: str = None
    device: dict = None


def _norm(code):
    return str(code or "").strip().upper()


class SessionLogic:
    """
    Trạng thái và quy tắc của Phiên (hành vi hiện tại của tủ):
      - Quẹt thẻ khi chưa có Phiên -> xác thực -> open(). Trong Phiên, thẻ khác bị chặn.
      - Trong Phiên, Ô lệch DB thành ô đỏ chờ Quẹt thiết bị: thiết bị sẵn sàng bị lấy ra -> MƯỢN,
        thiết bị đang mượn được đặt vào -> TRẢ; đặt lại / lấy lại thì hủy.
      - sensor_enforce=True: chỉ chấp nhận quẹt khi Ô của thiết bị đang đỏ; còn ô đỏ thì không kết thúc Phiên.
        sensor_enforce=False (demo) hoặc thiết bị không có Cảm biến ô: mượn/trả theo trạng thái DB.
      - Ngoài Phiên, Ô lệch DB là "anomaly" (cảnh báo); mở Phiên thì chuyển thành ô đỏ.
      - Phiên kết thúc khi cửa đóng (hoặc HOÀN TẤT, hết giờ mở khóa mà cửa chưa mở, admin giải phóng).
    Các hàm sự kiện trả về quyết định; khi quyết định là "end", lớp ngoài gọi end(reason).
    """

    def __init__(self, sensor_enforce, clock=time.monotonic, repeat_ignore_s=5, admin_cards=()):
        self.sensor_enforce = sensor_enforce
        self.repeat_ignore_s = repeat_ignore_s
        self._clock = clock
        self._admin_cards = {_norm(c) for c in admin_cards if _norm(c)}

        self._by_tag = {}           # Tem -> thiết bị {id, sensor, status, name}
        self._by_sensor = {}        # Ô -> thiết bị
        self._sensors = {}          # Ô -> 0/1 (đã lọc nhiễu; 1 = có vật)
        self._anomalies = set()     # Ô lệch DB khi chưa có Phiên
        self._fw_reports_door = False   # firmware có báo trạng thái cửa / relay không
        self._recent_tx = {}        # Tem -> giờ (clock) giao dịch xong, để bỏ qua đọc lặp

        # --- trạng thái Phiên ---
        self._user = None
        self._pending = {}          # Ô -> BORROW/RETURN (ô đỏ)
        self._door_opened = False   # cửa đã thực sự mở trong Phiên này chưa
        self._processing = None     # (Tem, action) của giao dịch đang gửi
        self._pending_reminded = False

    # ------------------------------------------------------------ truy vấn cho hiển thị
    @property
    def in_session(self):
        return self._user is not None

    @property
    def user(self):
        return dict(self._user) if self._user else None

    @property
    def pending(self):
        """Ô -> BORROW/RETURN: Ô lệch DB trong Phiên, đang chờ Quẹt thiết bị (ô đỏ)."""
        return dict(self._pending)

    @property
    def anomalies(self):
        """Ô lệch DB khi chưa có Phiên."""
        return set(self._anomalies)

    @property
    def processing_tag(self):
        return self._processing[0] if self._processing else None

    def sensor_value(self, sensor):
        return self._sensors.get(sensor)

    # ------------------------------------------------------------ dữ liệu thiết bị
    def set_devices(self, devices):
        """Danh sách thiết bị của Tủ (sau mỗi lần tải DB). Trả về tập Ô vừa thành anomaly."""
        self._by_tag = {}
        self._by_sensor = {}
        for d in devices:
            dev = {"id": d.get("id"), "sensor": d.get("sensor") or "",
                   "status": d.get("status") or "available", "name": d.get("name")}
            if dev["id"]:
                self._by_tag[dev["id"]] = dev
            if dev["sensor"]:
                self._by_sensor[dev["sensor"]] = dev   # một Ô gán cho nhiều thiết bị: cái sau thắng
        # Bỏ ô đỏ / anomaly của Ô không còn gán thiết bị nào
        self._anomalies &= set(self._by_sensor)
        for sensor in [s for s in self._pending if s not in self._by_sensor]:
            del self._pending[sensor]
        return self._reconcile()

    def has_sensor(self, sensor):
        return sensor in self._by_sensor

    # ------------------------------------------------------------ Cảm biến ô
    def sensor_changed(self, sensor, value):
        """Giá trị Cảm biến ô đã lọc nhiễu. Trả về tập Ô vừa thành anomaly (ngoài Phiên)."""
        before = set(self._anomalies)
        self._sensors[sensor] = value
        self._apply_sensor(sensor)
        return self._anomalies - before

    def forget_sensor_readings(self):
        """Mất kết nối Mega: không còn biết trạng thái Ô. Ô đỏ trong Phiên vẫn giữ (an toàn)."""
        self._sensors.clear()
        self._anomalies.clear()

    def _evaluate(self, sensor):
        """BORROW / RETURN nếu Ô lệch DB, None nếu khớp, _UNKNOWN nếu chưa có tín hiệu hoặc chưa gán."""
        dev = self._by_sensor.get(sensor)
        value = self._sensors.get(sensor)
        if dev is None or value is None:
            return _UNKNOWN
        if dev["status"] == "available" and value == 0:
            return BORROW
        if dev["status"] == "borrowed" and value == 1:
            return RETURN
        return None

    def _apply_sensor(self, sensor):
        action = self._evaluate(sensor)
        if action is _UNKNOWN:
            return
        if self.in_session:
            self._anomalies.discard(sensor)
            if action:
                self._pending[sensor] = action
            else:
                self._pending.pop(sensor, None)
        elif action:
            self._anomalies.add(sensor)
        else:
            self._anomalies.discard(sensor)

    def _reconcile(self):
        before = set(self._anomalies)
        for sensor in list(self._by_sensor):
            self._apply_sensor(sensor)
        return self._anomalies - before

    # ------------------------------------------------------------ Quẹt thẻ & vòng đời Phiên
    def card_swiped(self, card_code):
        """
        Quẹt thẻ (chưa xác thực). Trả về:
          verify        : không có Phiên -> lớp ngoài xác thực thẻ rồi gọi open(user)
          resend_unlock : cùng người, cửa chưa mở -> gửi lại lệnh mở khóa
          admin_release : thẻ admin khi Phiên còn ô đỏ -> lớp ngoài gọi end("admin_force")
          busy          : đang có Phiên (người khác, hoặc cửa đã mở) -> từ chối
        """
        code = _norm(card_code)
        if not self.in_session:
            return "verify"
        if code in self._admin_cards and self._pending:
            return "admin_release"
        if code == _norm(self._user.get("card_code")) and not self._door_opened:
            return "resend_unlock"
        return "busy"

    def open(self, user):
        """Mở Phiên cho người dùng đã xác thực (lệnh mở khóa đã gửi được). Anomaly chuyển thành ô đỏ."""
        self._user = dict(user)
        self._pending.clear()
        self._door_opened = False
        self._processing = None
        self._pending_reminded = False
        self._reconcile()

    def end(self, reason):
        """
        Kết thúc Phiên. Trả về {"reason", "user", "pending", "new_anomalies"}:
        ô đỏ còn lại (VD admin giải phóng, chế độ demo) trở thành anomaly ngoài Phiên.
        """
        ended = {"reason": reason, "user": self.user, "pending": self.pending}
        self._user = None
        self._pending.clear()
        self._door_opened = False
        self._processing = None
        self._pending_reminded = False
        ended["new_anomalies"] = self._reconcile()
        return ended

    def _blocked_by_pending(self):
        return bool(self._pending) and self.sensor_enforce

    def door_changed(self, is_open):
        """
        Trả về:
          opened          : cửa mở trong Phiên (lớp ngoài hủy hẹn giờ mở khóa)
          no_session      : cửa đổi trạng thái khi không có Phiên
          ignored         : tín hiệu đóng khi cửa chưa từng mở trong Phiên (báo lại trạng thái / nhiễu)
          blocked_pending : cửa đóng nhưng còn ô đỏ (sensor_enforce) -> Phiên tiếp tục
          end             : cửa đóng -> kết thúc Phiên
        """
        if is_open:
            self._fw_reports_door = True
        if not self.in_session:
            return "no_session"
        if is_open:
            self._door_opened = True
            return "opened"
        if self._fw_reports_door and not self._door_opened:
            return "ignored"
        return "blocked_pending" if self._blocked_by_pending() else "end"

    def relay_changed(self, is_on):
        """Khóa nhả (relay tắt) mà cửa chưa mở trong Phiên -> xử lý như hết giờ mở khóa."""
        self._fw_reports_door = True
        if is_on or not self.in_session or self._door_opened:
            return None
        return self.unlock_timed_out()

    def unlock_timed_out(self):
        """Đã gửi lệnh mở khóa mà cửa không mở. "end" -> kết thúc Phiên để quét thẻ lại được."""
        if not self.in_session or self._door_opened:
            return None
        if not self._fw_reports_door:
            return None   # firmware cũ không báo cửa mở -> không biết cửa đã mở hay chưa
        if self._blocked_by_pending():
            return None
        return "end"

    def finish_requested(self):
        """Nút HOÀN TẤT: no_session / blocked_pending / end."""
        if not self.in_session:
            return "no_session"
        return "blocked_pending" if self._blocked_by_pending() else "end"

    def session_timed_out(self):
        """
        Hết giờ không thao tác. Phiên không tự kết thúc, chỉ nhắc:
          remind_pending_first / remind_pending : còn ô đỏ (lần đầu -> lớp ngoài ghi audit)
          remind_close_door                     : nhắc đóng cửa
          no_session
        """
        if not self.in_session:
            return "no_session"
        if self._blocked_by_pending():
            first = not self._pending_reminded
            self._pending_reminded = True
            return "remind_pending_first" if first else "remind_pending"
        return "remind_close_door"

    # ------------------------------------------------------------ lưu / khôi phục
    def snapshot(self):
        """
        Trạng thái Phiên cần lưu xuống đĩa (dict JSON được), hoặc None nếu không cần lưu.
        Chỉ lưu khi Phiên còn ô đỏ ở chế độ có cảm biến: app khởi động lại không mất dấu thiết bị chưa quẹt.
        """
        if not (self.in_session and self._blocked_by_pending()):
            return None
        return {"user": dict(self._user), "pending": dict(self._pending)}

    def restore(self, state):
        """Khôi phục Phiên từ snapshot(). Trả về True nếu đã khôi phục."""
        if not self.sensor_enforce or not isinstance(state, dict):
            return False
        user, pending = state.get("user"), state.get("pending")
        if not isinstance(user, dict) or not isinstance(pending, dict):
            return False
        pending = {str(k).upper(): v for k, v in pending.items() if v in (BORROW, RETURN)}
        if not pending:
            return False
        self._user = dict(user)
        self._pending = pending
        self._door_opened = False
        self._processing = None
        self._pending_reminded = False
        return True

    # ------------------------------------------------------------ Quẹt thiết bị
    def device_scanned(self, tag):
        """
        Lượt Quẹt thiết bị. Chấp nhận -> Phiên ghi nhận giao dịch đang gửi cho tới transaction_done().
        Lý do từ chối: no_session, same_tag_processing, busy, unknown_tag, repeat_read,
        take_out_first, place_first, already_borrowed, not_borrowed.
        """
        if self._user is None:
            return ScanDecision(False, "no_session")
        if self._processing is not None:
            same = self._processing[0] == tag
            return ScanDecision(False, "same_tag_processing" if same else "busy")
        dev = self._by_tag.get(tag)
        if dev is None:
            return ScanDecision(False, "unknown_tag")
        # Đầu đọc UHF bắn lại cùng Tem vài lần/giây: không để lần đọc sau TRẢ ngay thiết bị vừa MƯỢN.
        last = self._recent_tx.get(tag)
        if last is not None and self._clock() - last < self.repeat_ignore_s:
            return ScanDecision(False, "repeat_read", device=dict(dev))

        if dev["sensor"] and self.sensor_enforce:
            action = self._pending.get(dev["sensor"])
            if action is None:   # bắt buộc phải lấy/đặt thật (ô đỏ) rồi mới quẹt
                reason = "take_out_first" if dev["status"] == "available" else "place_first"
                return ScanDecision(False, reason, device=dict(dev))
        else:   # không có Cảm biến ô hoặc chế độ demo: mượn/trả theo trạng thái DB
            action = BORROW if dev["status"] == "available" else RETURN

        if action == BORROW and dev["status"] != "available":
            return ScanDecision(False, "already_borrowed", device=dict(dev))
        if action == RETURN and dev["status"] != "borrowed":
            return ScanDecision(False, "not_borrowed", device=dict(dev))

        self._processing = (tag, action)
        return ScanDecision(True, action=action, device=dict(dev))

    def transaction_done(self, tag, action, ok):
        """
        Giao dịch `action` cho Tem `tag` đã có kết quả (có thể về sau khi Phiên đã kết thúc).
        ok=False: trạng thái thiết bị không đổi.
        """
        if self._processing is not None and self._processing[0] == tag:
            self._processing = None
        if not ok:
            return
        self._recent_tx[tag] = self._clock()
        dev = self._by_tag.get(tag)
        if dev is None:
            return
        dev["status"] = "borrowed" if action == BORROW else "available"
        if dev["sensor"]:
            self._pending.pop(dev["sensor"], None)
            self._apply_sensor(dev["sensor"])   # VD quét trước khi lấy ra (demo) -> ô vẫn đỏ đến khi lấy
