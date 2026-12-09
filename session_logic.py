"""
Logic Phiên của Tủ, tách khỏi giao diện.

Module thuần Python: không import Tkinter, phần cứng hay HTTP. Đồng hồ được truyền vào.
Lớp ngoài (gui.py) chuyển sự kiện phần cứng vào đây rồi thực hiện quyết định trả về
(hiện thông báo, gửi lệnh mở khóa, kết thúc Phiên, gửi các dòng lịch sử).
"""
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
NG_TAKEN_WITHOUT_SCAN = "Taken without scan"
NG_RETURNED_BY_ANOTHER_PERSON = "Returned by another person"
NG_RETURNED_WITHOUT_SCAN = "Returned without scan"
NG_WRONG_RETURN_POSITION = "Wrong return position"

_UNKNOWN = object()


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


def _status_of(row):
    return "borrowed" if row["kind"] == ROW_BORROW else "available"


def _last_of_kind(indexed_rows, kind):
    """(thứ tự, dòng) của lượt quẹt cuối cùng loại `kind`."""
    return [x for x in indexed_rows if x[1]["kind"] == kind][-1]


class SessionLogic:
    """
    Trạng thái và quy tắc của Phiên:
      - Quẹt thẻ khi chưa có Phiên -> xác thực -> open().
      - Mượn: lấy thiết bị ra rồi Quẹt thiết bị. Ô vẫn có vật -> từ chối ("hãy lấy ra trước"), không ghi gì.
        Trả: Quẹt thiết bị đang mượn trước, rồi đặt vào Ô. Tới khi Ô báo có thiết bị, thiết bị "chờ đặt"
          (awaiting_put, ô cam hướng dẫn): quẹt lại không thành Mượn (put_first), quẹt thiết bị khác bị từ chối
          (put_other_first) - mỗi lần trả một thiết bị (Q45).
      - Lượt quẹt chỉ ghi nhận Ý ĐỊNH (thiết bị có được quẹt hay không). Lịch sử chốt một lần khi Phiên kết thúc
        bằng TRƯỚC / SAU (_settle, Q45): trạng thái DB lúc mở Phiên so với Ô lúc kết thúc; lấy ra đặt vào nhiều lần
        hay cảm biến nhiễu giữa chừng không sinh dòng. Phiên không mượn / trả gì -> một dòng "mở tủ".
      - Thiết bị ảo (không có Cảm biến ô) nằm ngoài phạm vi: lượt quẹt bị từ chối ("no_sensor").
      - Ô lệch DB (so với trạng thái lúc mở Phiên), thiết bị chưa quẹt: trong Phiên là ô chờ quẹt (pending, tím);
        ngoài Phiên là "anomaly" (tím).
      - Mốc 5 phút (door_limit_s) tính từ lúc cửa mở trong Phiên (firmware cũ không báo cửa mở: từ lúc mở Phiên). Qua mốc mà cửa còn mở: Phiên bị NG
        "Door not closed" (ghi vào cuối NGName của mọi dòng) nhưng vẫn tiếp tục.
      - Cửa đóng mà còn Ô "Đã lấy" chưa quẹt (Ô người của Phiên lấy): Phiên chờ quẹt bù tối đa late_scan_s (3 phút),
        chỉ quẹt được thiết bị của các Ô đó. Quẹt hết -> kết thúc không lỗi; hết giờ hoặc người khác Quẹt thẻ ->
        kết thúc, Ô còn lại ghi Taken without scan cho người đã lấy. Mốc 5 phút xét tại lúc cửa đóng.
      - Cửa đang mở thì người khác Quẹt thẻ không được nhận (close_door_first): phải đóng cửa rồi quẹt lại (Q44).
        Người của Phiên quẹt lại (gia hạn) và thẻ admin giải phóng ô đỏ vẫn dùng được khi cửa mở.
      - Phiên kết thúc khi cửa đóng, hoặc khi người khác Quẹt thẻ (lúc cửa đã đóng: đang chờ quẹt bù / chưa mở cửa).
        Cùng người quẹt lại: trước mốc thì gia hạn thêm 5 phút kể từ lúc quẹt; đã quá mốc thì Phiên cũ kết thúc
        (có lỗi cửa) và mở Phiên mới cho chính người đó, mốc tính lại từ đầu.
        (Ngoài ra: HOÀN TẤT, hết giờ mở khóa mà cửa chưa mở, admin giải phóng.)
    Các hàm sự kiện trả về quyết định; khi quyết định là "end", lớp ngoài gọi end(reason).
    """

    def __init__(self, clock=time.monotonic, wall_clock=wall_time, repeat_ignore_s=5,
                 admin_cards=(), door_limit_s=300, late_scan_s=180):
        self.repeat_ignore_s = repeat_ignore_s
        self.door_limit_s = door_limit_s
        self.late_scan_s = late_scan_s   # đóng cửa mà còn Ô "Đã lấy" chưa quẹt: chờ quẹt bù bao lâu
        self._clock = clock            # giây, đơn điệu: chống đọc lặp, mốc 5 phút
        self._wall_clock = wall_clock  # chuỗi giờ ghi vào dòng lịch sử
        self._admin_cards = {_norm(c) for c in admin_cards if _norm(c)}

        self._by_tag = {}           # Tem -> thiết bị {id, sensor, status, name}
        self._by_sensor = {}        # Ô -> thiết bị
        self._sensors = {}          # Ô -> 0/1 (đã lọc nhiễu; 1 = có vật)
        self._anomalies = set()     # Ô lệch DB khi chưa có Phiên
        self._fw_reports_door = False   # firmware có báo trạng thái cửa / relay không
        self._door_open_seen = False    # đã từng nhận tín hiệu cửa mở (không có: mốc tính từ lúc mở Phiên)
        self._relay_on = None           # khóa đang hút (True) / đã nhả (False) / chưa biết (None)
        self._door_is_open = False      # cửa đang mở (theo tín hiệu cuối cùng)
        self._recent_tx = {}        # Tem -> giờ (clock) lượt quẹt được chấp nhận, để bỏ qua đọc lặp

        self._reset_phien(user=None)

    def _reset_phien(self, user, opened_at=None, rows=(), door_opened=False, door_not_closed=False,
                     slot_at_open=None, at_open=None):
        """Trạng thái riêng của một Phiên (user=None: không có Phiên)."""
        self._user = dict(user) if user else None
        # Mốc 5 phút (clock); chỉ có khi cửa đã mở. Phiên khôi phục sau khi khởi động lại: tính lại 5 phút.
        self._door_deadline = None
        if user and (door_opened or not self._door_open_seen):
            # Firmware cũ không báo cửa mở: tính mốc từ lúc mở Phiên; có tín hiệu cửa mở thì tính lại từ đó
            self._restart_door_deadline()
        self._door_ng_at = self._clock() if door_not_closed else None   # lúc Phiên bị Door not closed
        self._takeover_swipe_at = None   # lúc người khác Quẹt thẻ (đang chờ xác thực)
        self._opened_at = opened_at     # giờ mở tủ (wall clock)
        self._rows = [dict(r) for r in rows]   # dòng mượn / trả của Phiên, theo thứ tự quẹt
        self._door_opened = door_opened  # cửa đã thực sự mở trong Phiên này chưa
        self._pending = {}              # Ô -> BORROW/RETURN (ô đỏ)
        # "Trước" của Phiên (Q45): lịch sử được chốt khi Phiên kết thúc bằng cách so trạng thái lúc mở Phiên với lúc
        # kết thúc, không theo từng lần Ô đổi (cảm biến nhiễu, người dùng lấy ra đặt vào nhiều lần).
        self._slot_at_open = dict(slot_at_open or {})   # Ô -> 0/1 lúc mở Phiên (None: chưa có tín hiệu -> lần đầu)
        self._at_open = dict(at_open or {})             # Tem -> (status, borrower) trong DB lúc mở Phiên
        self._pending_reminded = False
        # Quẹt bù: cửa đã đóng mà còn Ô "Đã lấy" chưa quẹt -> Phiên chờ tới _late_deadline (clock)
        self._late_closed_at = None     # lúc cửa đóng (clock); mốc 5 phút xét tại lúc này
        self._late_deadline = None
        # Tem vừa quẹt trả mà Ô của nó chưa báo "có vật": quẹt lại lúc này là đầu đọc bắt lại Tem khi đang đem
        # thiết bị đi đặt, không phải Mượn
        self._awaiting_put = set()

    # ------------------------------------------------------------ truy vấn cho hiển thị
    @property
    def in_session(self):
        return self._user is not None

    @property
    def user(self):
        return dict(self._user) if self._user else None

    @property
    def pending(self):
        """Ô -> BORROW/RETURN: Ô lệch DB trong Phiên mà thiết bị chưa được quẹt (ô đỏ)."""
        return dict(self._pending)

    @property
    def door_is_open(self):
        """Cửa Tủ đang mở (theo tín hiệu cuối cùng)."""
        return self._door_is_open

    @property
    def late_scan(self):
        """Cửa đã đóng, Phiên đang chờ quẹt bù các Ô "Đã lấy"."""
        return self.in_session and self._late_deadline is not None

    @property
    def late_scan_left_s(self):
        """Số giây còn lại để quẹt bù (0 nếu không chờ)."""
        return max(0, int(self._late_deadline - self._clock() + 0.999)) if self.late_scan else 0

    def taken_unscanned(self):
        """Ô "Đã lấy" chưa quẹt sẽ bị quy Taken without scan cho người của Phiên (chỉ Ô người đó lấy)."""
        return sorted(s for s, action in self._pending.items() if action == BORROW and self._charges_unscanned(s))

    @property
    def awaiting_put(self):
        """Tem đã quẹt trả trong Phiên mà Ô của nó chưa báo có thiết bị (chờ đặt vào Ô)."""
        return set(self._awaiting_put)

    @property
    def anomalies(self):
        """Ô lệch DB khi chưa có Phiên."""
        return set(self._anomalies)

    @property
    def door_not_closed(self):
        """Phiên đang mở đã bị NG Door not closed (cảnh báo đỏ)."""
        return self.in_session and self._door_ng_at is not None

    @property
    def rows(self):
        """Dòng mượn / trả đã ghi nhận trong Phiên đang mở (chưa gửi)."""
        return [dict(r) for r in self._rows]

    def device(self, tag):
        """Thiết bị theo Tem (bản sao: status, borrower...), hoặc None."""
        dev = self._by_tag.get(tag)
        return dict(dev) if dev else None

    def sensor_value(self, sensor):
        return self._sensors.get(sensor)

    # ------------------------------------------------------------ dữ liệu thiết bị
    def set_devices(self, devices):
        """
        Danh sách thiết bị của Tủ (sau mỗi lần tải DB). Các lượt quẹt của Phiên đang mở được áp lên trạng thái DB.
        Trả về tập Ô vừa thành anomaly.
        """
        self._by_tag = {}
        self._by_sensor = {}
        # Trong Phiên: "trước" của thiết bị đã có giữ nguyên; thiết bị mới thêm lấy theo DB (chưa áp lượt quẹt)
        for d in devices:
            if self.in_session and d.get("id") and d["id"] not in self._at_open \
                    and not any(r.get("tag") == d["id"] for r in self._rows):
                self._at_open[d["id"]] = (d.get("status", "available"), d.get("borrower"))
            if self.in_session and (d.get("sensor") or "") and d["sensor"] not in self._slot_at_open:
                self._slot_at_open[d["sensor"]] = self._sensors.get(d["sensor"])
        for d in devices:
            tag = d.get("id")
            dev = {"id": tag, "sensor": d.get("sensor") or "", "name": d.get("name"),
                   "status": status_after(self._rows, tag, d.get("status", "available")),
                   "borrower": borrower_after(self._rows, tag, d.get("borrower"))}
            if tag:
                self._by_tag[tag] = dev
            if dev["sensor"]:
                self._by_sensor[dev["sensor"]] = dev   # một Ô gán cho nhiều thiết bị: cái sau thắng
        # Bỏ ô đỏ / anomaly của Ô không còn gán thiết bị nào
        self._anomalies &= set(self._by_sensor)
        for sensor in [s for s in self._pending if s not in self._by_sensor]:
            del self._pending[sensor]
        return self._reconcile()

    # ------------------------------------------------------------ Cảm biến ô
    def sensor_changed(self, sensor, value):
        """Giá trị Cảm biến ô đã lọc nhiễu. Trả về tập Ô vừa thành anomaly (ngoài Phiên)."""
        before = set(self._anomalies)
        self._sensors[sensor] = value
        if self.in_session and sensor in self._slot_at_open and self._slot_at_open[sensor] is None:
            self._slot_at_open[sensor] = value   # Ô chưa có tín hiệu lúc mở Phiên: tín hiệu đầu tiên là "trước"
        if value == 1:
            dev = self._by_sensor.get(sensor)
            if dev is not None:
                self._awaiting_put.discard(dev["id"])   # đã đặt vào Ô
        self._apply_sensor(sensor)
        return self._anomalies - before

    def forget_sensor_readings(self):
        """Mất kết nối Mega: không còn biết trạng thái Ô. Ô đỏ trong Phiên vẫn giữ."""
        self._sensors.clear()
        self._anomalies.clear()

    @staticmethod
    def _mismatch(status, value):
        """Trạng thái DB lệch Ô: sẵn sàng mà Ô trống, hoặc đang mượn mà Ô có vật."""
        return (status, value) in (("available", 0), ("borrowed", 1))

    def _status_at_open(self, dev):
        return self._at_open.get(dev["id"], (dev["status"], dev.get("borrower")))[0]

    def _evaluate(self, sensor):
        """BORROW / RETURN nếu Ô lệch DB, None nếu khớp, _UNKNOWN nếu chưa có tín hiệu hoặc chưa gán."""
        dev = self._by_sensor.get(sensor)
        value = self._sensors.get(sensor)
        if dev is None or value is None:
            return _UNKNOWN
        if dev["id"] in self._awaiting_put:
            return None   # vừa quẹt trả, đang chờ đặt vào (ô cam): chưa xét lệch
        if self.in_session:
            if any(r.get("tag") == dev["id"] for r in self._rows):
                return None   # đã quẹt: kết quả chốt theo trước / sau khi Phiên kết thúc, không phải ô chờ quẹt
            status = self._status_at_open(dev)
        else:
            status = dev["status"]
        if not self._mismatch(status, value):
            return None
        return BORROW if status == "available" else RETURN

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
          verify        : không có Phiên, hoặc người khác quẹt -> lớp ngoài xác thực thẻ; hợp lệ thì
                          (nếu đang có Phiên) end("other_card") rồi open(user)
          extend        : cùng người, trước mốc -> gia hạn thêm door_limit_s, khóa còn hút
          extend_unlock : như extend, và gửi lại lệnh mở khóa (khóa đã nhả / chưa biết)
          renew         : cùng người, đã quá mốc -> lớp ngoài gọi end("same_card_renew") rồi open(cùng người):
                          phần trước khi quẹt lại mang Door not closed, Phiên mới tính mốc lại từ đầu
          renew_unlock  : như renew, và gửi lại lệnh mở khóa
          admin_release : thẻ admin khi Phiên còn ô đỏ -> lớp ngoài gọi end("admin_force")
          close_door_first : cửa Tủ đang mở mà người khác (không phải người của Phiên) quẹt thẻ -> không nhận,
                          phải đóng cửa rồi quẹt lại (Q44)
        """
        code = _norm(card_code)
        if not self.in_session:
            return "close_door_first" if self._door_is_open else "verify"
        if code in self._admin_cards and self._pending:
            return "admin_release"
        if code == _norm(self._user.get("card_code")):
            if self._door_ng_at_time(self._clock()):
                return "renew" if self._relay_on else "renew_unlock"
            if self._door_deadline is not None:
                self._restart_door_deadline()
            return "extend" if self._relay_on else "extend_unlock"
        if self._door_is_open:
            return "close_door_first"   # người khác chỉ quẹt được khi cửa đã đóng
        if self._takeover_swipe_at is None:
            # mốc của Phiên cũ xét tại lúc quẹt (không phải lúc xác thực xong); lượt quẹt sau không ghi đè
            self._takeover_swipe_at = self._clock()
        return "verify"

    def takeover_failed(self):
        """Người khác quẹt nhưng không nhận được Phiên (thẻ không hợp lệ, không gửi được lệnh mở, bị bỏ qua)."""
        self._takeover_swipe_at = None

    def _restart_door_deadline(self):
        self._door_deadline = self._clock() + self.door_limit_s

    def tick(self):
        """
        Thời gian trôi qua (lớp ngoài gọi mỗi giây):
          door_alarm   : đúng một lần khi Phiên vừa bị Door not closed
          late_done    : đang chờ quẹt bù mà không còn Ô "Đã lấy" chưa quẹt -> lớp ngoài end("late_scan_done")
          late_timeout : hết thời gian quẹt bù -> lớp ngoài end("late_scan_timeout")
        """
        if self.late_scan:
            if not self.taken_unscanned():
                return "late_done"
            if self._clock() >= self._late_deadline:
                return "late_timeout"
            return None
        if not self.in_session or self._door_ng_at is not None or self._door_deadline is None:
            return None
        if self._takeover_swipe_at is not None and self._takeover_swipe_at < self._door_deadline:
            return None   # người khác đã quẹt trước mốc, đang chờ xác thực
        if self._clock() >= self._door_deadline:
            self._door_ng_at = self._door_deadline
            return "door_alarm"
        return None

    def _door_ng_at_time(self, at):
        """Phiên đã bị Door not closed tính đến thời điểm `at` chưa (cửa đã đóng chờ quẹt bù: xét tại lúc đóng)."""
        if self._late_closed_at is not None:
            at = min(at, self._late_closed_at)
        if self._door_ng_at is not None and self._door_ng_at <= at:
            return True
        return self._door_deadline is not None and at >= self._door_deadline

    def open(self, user):
        """
        Mở Phiên cho người dùng đã xác thực (lệnh mở khóa đã gửi được). Anomaly chuyển thành ô đỏ.
        Nhận tủ khi cửa vẫn đang mở (người trước chưa đóng): mốc 5 phút tính từ lúc này.
        """
        self._reset_phien(user, opened_at=self._wall_clock(), door_opened=self._door_is_open,
                          slot_at_open={s: self._sensors.get(s) for s in self._by_sensor},
                          at_open={t: (d["status"], d.get("borrower")) for t, d in self._by_tag.items()})
        self._recent_tx.clear()   # chống đọc lặp chỉ trong một Phiên: người sau quẹt ngay được
        self._reconcile()

    def end(self, reason):
        """
        Kết thúc Phiên. Trả về {"reason", "user", "pending", "rows", "errors", "new_anomalies"}.
        errors: các Kiểu lỗi của Phiên (để hiện ở NOTICE).
        rows: các dòng lịch sử cần ghi, theo thứ tự; Phiên không mượn / trả gì -> một dòng "mở tủ".
        reason "door_not_opened" (tủ chưa từng mở) -> không ghi dòng nào.
        Ô đỏ còn lại trở thành anomaly ngoài Phiên.
        """
        writes_rows = self.in_session and reason != "door_not_opened"   # tủ chưa từng mở: không ghi gì
        # PIC giải phóng: Ô chưa quẹt để lại kiểm tra, không quy lỗi "without scan"
        rows = self._settle(charge_unscanned=reason != "admin_force") if writes_rows else []
        if self.in_session:
            self._apply_settled(rows)
        if writes_rows and not rows:
            rows = [{"kind": ROW_OPEN, "tag": None, "control_no": None, "user": dict(self._user),
                     "time": self._opened_at, "ng_name": ""}]
        at = self._clock()
        if reason == "other_card" and self._takeover_swipe_at is not None:
            at = self._takeover_swipe_at
        if self.in_session and self._door_ng_at_time(at):
            for r in rows:
                r["ng_name"] = join_ng(r["ng_name"], NG_DOOR_NOT_CLOSED)
        errors = [e for e in join_ng(*(r["ng_name"] for r in rows)).split(", ") if e]
        ended = {"reason": reason, "user": self.user, "pending": self.pending, "rows": rows, "errors": errors}
        self._reset_phien(user=None)
        ended["new_anomalies"] = self._reconcile()
        return ended

    def _settle(self, charge_unscanned=True):
        """
        Chốt lịch sử của Phiên bằng TRƯỚC / SAU (Q45). Với mỗi thiết bị có Cảm biến ô, so trạng thái DB lúc mở Phiên
        với Ô lúc kết thúc, cộng với việc thiết bị có được quẹt trong Phiên không:
          - sẵn sàng, Ô kết thúc trống : có quẹt -> Mượn; không quẹt, Ô lúc mở có vật -> Mượn + Taken without scan
          - đang mượn, Ô kết thúc có vật: có quẹt -> Trả; không quẹt, Ô lúc mở trống -> Trả + Returned without scan
          - Ô không khác lúc mở (lấy ra đặt vào bao nhiêu lần, cảm biến nhiễu): không ghi gì
          - đang mượn, quẹt trả mà Ô của nó kết thúc trống: so số thiết bị như vậy (n) với số Ô của thiết bị đang mượn
            bị lấp mà không quẹt (m). m >= n -> đã đặt vào tủ, sai ô: Trả + Wrong return position, các Ô bị lấp không
            quy Returned without scan. m < n -> chưa trả: không ghi dòng, thiết bị vẫn đang mượn; Ô bị lấp để PIC xem.
        Ô lúc mở đã lệch DB thì không quy lỗi cho người của Phiên. Dòng có quẹt giữ giờ / người / lỗi của lượt quẹt.
        """
        scans = {}
        for i, r in enumerate(self._rows):
            scans.setdefault(r.get("tag"), []).append((i, r))
        out, wrong_place, filled = [], [], []
        for tag, dev in self._by_tag.items():
            sensor = dev["sensor"]
            if not sensor or tag not in self._at_open:
                continue
            status0 = self._at_open[tag][0]
            tag_scans = scans.get(tag, [])
            before, after = self._slot_at_open.get(sensor), self._sensors.get(sensor)
            if after is None:   # không biết Ô lúc kết thúc (mất Mega): theo lượt quẹt cuối
                if tag_scans and _status_of(tag_scans[-1][1]) != status0:
                    out.append(tag_scans[-1])
                continue
            if status0 == "available":
                if after == 0:
                    if tag_scans:
                        out.append(_last_of_kind(tag_scans, ROW_BORROW))
                    elif charge_unscanned and before == 1:
                        out.append((None, self._device_row(ROW_BORROW, dev, NG_TAKEN_WITHOUT_SCAN)))
            elif after == 1:
                if tag_scans:
                    out.append(_last_of_kind(tag_scans, ROW_RETURN))
                elif charge_unscanned and before == 0:
                    filled.append(dev)
            elif tag_scans and tag_scans[-1][1]["kind"] == ROW_RETURN:
                wrong_place.append(tag_scans[-1])
        if wrong_place:
            if len(filled) >= len(wrong_place):
                out += [(i, dict(r, ng_name=join_ng(r["ng_name"], NG_WRONG_RETURN_POSITION))) for i, r in wrong_place]
            filled = []   # các Ô bị lấp có thể là thiết bị vừa trả nhầm ô: không đoán, để PIC kiểm tra
        out += [(None, self._device_row(ROW_RETURN, dev, NG_RETURNED_WITHOUT_SCAN)) for dev in filled]
        last = len(self._rows)
        return [dict(r) for _, r in sorted(out, key=lambda x: last if x[0] is None else x[0])]

    def _apply_settled(self, rows):
        """Trạng thái thiết bị sau Phiên = trạng thái lúc mở Phiên + các dòng đã chốt (lượt quẹt bị bỏ không còn tác dụng)."""
        for tag, (status, borrower) in self._at_open.items():
            dev = self._by_tag.get(tag)
            if dev is not None:
                dev["status"] = status_after(rows, tag, status)
                dev["borrower"] = borrower_after(rows, tag, borrower)

    def _charges_unscanned(self, sensor):
        """Ô chưa quẹt có thể quy lỗi "without scan": Ô lúc mở Phiên khớp DB (không lệch sẵn) và đang có tín hiệu."""
        dev = self._by_sensor.get(sensor)
        before = self._slot_at_open.get(sensor)
        return (dev is not None and before is not None and self._sensors.get(sensor) is not None
                and not self._mismatch(self._status_at_open(dev), before))

    def _mark_borrowed(self, dev):
        dev["status"], dev["borrower"] = "borrowed", self._user.get("code")

    @staticmethod
    def _mark_returned(dev):
        dev["status"], dev["borrower"] = "available", None   # Trả xong: không còn Người mượn

    def _device_row(self, kind, dev, ng_name=""):
        return {"kind": kind, "tag": dev["id"], "control_no": dev["name"], "user": dict(self._user),
                "time": self._wall_clock(), "ng_name": ng_name}

    def door_changed(self, is_open):
        """
        Trả về:
          opened     : cửa mở trong Phiên (lớp ngoài hủy hẹn giờ mở khóa)
          no_session : cửa đổi trạng thái khi không có Phiên
          ignored    : tín hiệu đóng khi cửa chưa từng mở trong Phiên (báo lại trạng thái / nhiễu), hoặc đã đang chờ quẹt bù
          late_scan  : cửa đóng mà còn Ô "Đã lấy" chưa quẹt -> Phiên chờ quẹt bù tối đa late_scan_s
                       (chỉ quẹt được thiết bị của các Ô đó; người khác Quẹt thẻ thì chốt lỗi ngay)
          end        : cửa đóng -> kết thúc Phiên
        """
        if is_open:
            self._fw_reports_door = True
            self._door_open_seen = True
        self._door_is_open = is_open
        if not self.in_session:
            return "no_session"
        if is_open:
            if not self._door_opened:
                self._restart_door_deadline()   # mốc bắt đầu khi cửa mở
                self._door_ng_at = None         # lỗi theo mốc dự phòng (từ lúc mở Phiên) không còn đúng
            if self._late_closed_at is not None:
                # mở lại khi đang chờ quẹt bù: thời gian cửa đóng không tính vào mốc 5 phút
                if self._door_deadline is not None:
                    self._door_deadline += self._clock() - self._late_closed_at
                self._late_closed_at = self._late_deadline = None
            self._door_opened = True
            return "opened"
        if self._fw_reports_door and not self._door_opened:
            return "ignored"
        if self.late_scan:
            return "ignored"
        if self.late_scan_s > 0 and self.taken_unscanned():
            self._late_closed_at = self._clock()
            self._late_deadline = self._late_closed_at + self.late_scan_s
            return "late_scan"
        return "end"

    def relay_changed(self, is_on):
        """Khóa nhả (relay tắt) mà cửa chưa mở trong Phiên -> xử lý như hết giờ mở khóa."""
        self._fw_reports_door = True
        self._relay_on = is_on
        if is_on or not self.in_session or self._door_opened:
            return None
        return self.unlock_timed_out()

    def unlock_timed_out(self):
        """Đã gửi lệnh mở khóa mà cửa không mở. "end" -> kết thúc Phiên ("door_not_opened")."""
        if not self.in_session or self._door_opened:
            return None
        if not self._fw_reports_door:
            return None   # firmware cũ không báo cửa mở -> không biết cửa đã mở hay chưa
        return "end"

    def finish_requested(self):
        """Nút HOÀN TẤT: no_session / end."""
        return "end" if self.in_session else "no_session"

    def session_timed_out(self):
        """
        Hết giờ không thao tác. Phiên không tự kết thúc, chỉ nhắc:
          remind_pending_first / remind_pending : còn ô đỏ ở chế độ có cảm biến (lần đầu -> lớp ngoài ghi audit)
          remind_close_door                     : nhắc đóng cửa
          no_session
        """
        if not self.in_session:
            return "no_session"
        if self._pending:
            first = not self._pending_reminded
            self._pending_reminded = True
            return "remind_pending_first" if first else "remind_pending"
        return "remind_close_door"

    # ------------------------------------------------------------ lưu / khôi phục
    def snapshot(self):
        """Trạng thái Phiên đang mở (dict JSON được) để lưu xuống đĩa, hoặc None nếu không có Phiên."""
        if not self.in_session:
            return None
        return {"user": dict(self._user), "opened_at": self._opened_at, "rows": self.rows,
                "door_opened": self._door_opened, "door_not_closed": self._door_ng_at is not None,
                "slot_at_open": dict(self._slot_at_open),
                "at_open": {t: list(v) for t, v in self._at_open.items()}}

    def restore(self, state):
        """Khôi phục Phiên từ snapshot(). Trả về True nếu đã khôi phục."""
        if not isinstance(state, dict):
            return False
        user, rows = state.get("user"), state.get("rows")
        if not isinstance(user, dict) or not isinstance(rows, list):
            return False
        if not all(isinstance(r, dict) and r.get("kind") in (ROW_BORROW, ROW_RETURN) for r in rows):
            return False
        # "Trước" của Phiên: theo snapshot; snapshot cũ (chưa có) -> DB hiện tại (chưa áp lượt quẹt) và Ô đã lệch lúc mở
        at_open = {t: (d["status"], d.get("borrower")) for t, d in self._by_tag.items()}
        for t, v in (state.get("at_open") or {}).items():
            if isinstance(v, list) and len(v) == 2 and v[0] in ("available", "borrowed"):
                at_open[t] = (v[0], v[1])
        slot_at_open = state.get("slot_at_open")
        if not isinstance(slot_at_open, dict):
            old_mismatch = set(state.get("mismatch_at_open", state.get("empty_at_open")) or [])
            slot_at_open = {}
            for s, d in self._by_sensor.items():
                expected = 1 if at_open.get(d["id"], ("available",))[0] == "available" else 0
                slot_at_open[s] = 1 - expected if s in old_mismatch else expected
        self._reset_phien(user, opened_at=state.get("opened_at"), rows=rows,
                          door_opened=bool(state.get("door_opened")),
                          door_not_closed=bool(state.get("door_not_closed")),
                          slot_at_open={s: v for s, v in slot_at_open.items() if v in (0, 1, None)},
                          at_open=at_open)
        last_kind = {r.get("tag"): r["kind"] for r in self._rows}
        self._awaiting_put = {tag for tag, kind in last_kind.items()
                              if kind == ROW_RETURN and tag in self._by_tag
                              and self._sensors.get(self._by_tag[tag]["sensor"]) != 1}
        for dev in self._by_tag.values():
            dev["status"] = status_after(self._rows, dev["id"], dev["status"])
            dev["borrower"] = borrower_after(self._rows, dev["id"], dev.get("borrower"))
        self._reconcile()
        return True

    # ------------------------------------------------------------ Quẹt thiết bị
    def device_scanned(self, tag):
        """
        Lượt Quẹt thiết bị. Chấp nhận -> ghi nhận ngay trong Phiên (dòng lịch sử gửi khi Phiên kết thúc).
        Lý do từ chối: no_session, unknown_tag, no_sensor, repeat_read, door_closed, put_first, sensor_unknown,
        take_out_first.
          door_closed: đang chờ quẹt bù mà thiết bị không thuộc Ô "Đã lấy" chưa quẹt.
          put_first: vừa quẹt trả mà chưa đặt vào Ô -> không tính là Mượn lại.
          put_other_first: đang có thiết bị vừa quẹt trả chờ đặt vào Ô (ô cam) -> đặt xong mới quẹt thiết bị khác (Q45).
        """
        if not self.in_session:
            return ScanDecision(False, "no_session")
        dev = self._by_tag.get(tag)
        if dev is None:
            return ScanDecision(False, "unknown_tag")
        if not dev["sensor"]:
            return ScanDecision(False, "no_sensor", device=dict(dev))   # Thiết bị ảo: ngoài phạm vi
        if self.late_scan and dev["sensor"] not in self.taken_unscanned():
            return ScanDecision(False, "door_closed", device=dict(dev))   # cửa đã đóng: chỉ quẹt bù thiết bị đã lấy
        # Đầu đọc UHF bắn lại cùng Tem vài lần/giây: không để lần đọc sau TRẢ ngay thiết bị vừa MƯỢN.
        # Mỗi lần đọc lặp gia hạn cửa sổ: thiết bị còn nằm trước đầu đọc thì vẫn bị bỏ qua.
        last = self._recent_tx.get(tag)
        if last is not None and self._clock() - last < self.repeat_ignore_s:
            self._recent_tx[tag] = self._clock()
            return ScanDecision(False, "repeat_read", device=dict(dev))

        if self._awaiting_put and tag not in self._awaiting_put:
            return ScanDecision(False, "put_other_first", device=dict(dev))   # mỗi lần trả một thiết bị
        action = BORROW if dev["status"] == "available" else RETURN
        if action == BORROW and tag in self._awaiting_put:
            return ScanDecision(False, "put_first", device=dict(dev))
        if action == BORROW:
            value = self._sensors.get(dev["sensor"])
            if value is None:
                return ScanDecision(False, "sensor_unknown", device=dict(dev))   # chưa có tín hiệu Cảm biến ô
            if value == 1:
                return ScanDecision(False, "take_out_first", device=dict(dev))   # Ô vẫn có vật

        self._recent_tx[tag] = self._clock()
        if action == BORROW:
            self._rows.append(self._device_row(ROW_BORROW, dev))
            self._mark_borrowed(dev)
        else:
            # Trả: người quẹt khác Người mượn -> vẫn nhận trả, dòng đứng tên người thực sự trả
            borrower = _norm(dev.get("borrower"))
            other = bool(borrower) and borrower != _norm(self._user.get("code"))
            self._rows.append(self._device_row(ROW_RETURN, dev, NG_RETURNED_BY_ANOTHER_PERSON if other else ""))
            self._mark_returned(dev)
            if self._sensors.get(dev["sensor"]) != 1:
                self._awaiting_put.add(tag)
        self._apply_sensor(dev["sensor"])
        return ScanDecision(True, action=action, device=dict(dev))
