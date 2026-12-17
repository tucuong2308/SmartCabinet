import queue
import re
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
from collections import Counter
from tkinter import ttk
from datetime import datetime, timedelta

from config import *
import api_service
import storage
import ui_icons
from outbox import DROP, RETRY, Outbox
from cabinet_layout import (CABINET_LAYOUT, GRID_SUBCOLS, GRID_SUBROWS, Slot, display_name,
                            norm_control_no)
from session_logic import BORROW as ACTION_BORROW, RETURN as ACTION_RETURN, SessionLogic, status_after

ACTION_LABEL = {ACTION_BORROW: "MƯỢN", ACTION_RETURN: "TRẢ"}

# Trạng thái hiển thị của 1 ô. Thứ tự ưu tiên (cao -> thấp): taken/placed > anomaly > borrowed/available
CELL_AVAILABLE = "available"
CELL_BORROWED = "borrowed"
CELL_GUIDE = "guide"            # trong phiên: vừa quẹt TRẢ -> ô cam hướng dẫn đặt thiết bị vào đây
CELL_MISMATCH = "mismatch"      # trong phiên: ô không khớp dữ liệu (lấy / đặt mà chưa quẹt, đặt nhầm) -> tím nhấp nháy
CELL_ANOMALY = "anomaly"        # ngoài phiên: ô không khớp dữ liệu -> tím

# state -> màu (nền, viền, chữ/icon, chấm), nhấp nháy, chú thích. Trạng thái chỉ thể hiện bằng MÀU ô.
CELL_STYLES = {
    CELL_AVAILABLE:  {"colors": CELL_AVAILABLE_COLORS, "blink": False, "legend": "Available"},
    CELL_BORROWED:   {"colors": CELL_BORROWED_COLORS, "blink": False, "legend": "Đang mượn"},
    CELL_GUIDE:      {"colors": CELL_GUIDE_COLORS, "blink": True, "legend": "Đặt vào ô này"},
    CELL_MISMATCH:   {"colors": CELL_MISMATCH_COLORS, "blink": True, "legend": "Không khớp dữ liệu"},
    CELL_ANOMALY:    {"colors": CELL_MISMATCH_COLORS, "blink": False, "legend": "Không khớp dữ liệu"},
}
LEGEND_ORDER = (CELL_AVAILABLE, CELL_BORROWED, CELL_GUIDE, CELL_MISMATCH)

HEADER_HEIGHT = 58
FOOTER_HEIGHT = 22
OVERLAY_TIMEOUT_MS = 60000     # cửa sổ Settings / View All tự đóng sau 60 s (kiosk)
# Cột bảng "Current Borrowing List": (tên, rộng px, căn lề)
# Bảng chỉ để mọi người biết AI đang mượn GÌ (không có cột Status) -> dành chỗ cho tên người mượn
LIST_COLUMNS = (("#", 14, "center"), ("Device", 70, "w"), ("Employee", 116, "w"), ("Dept", 32, "w"),
                ("Borrowed", 64, "w"), ("Due Time", 64, "w"))
TIME_COLUMNS = ("Borrowed", "Due Time")
# Trường hạn trả có thể có trong bản ghi mượn (server mới)
DUE_FIELDS = ("LENDING_dueDate", "LENDING_DueDate", "DueDate", "Due_Date", "dueDate", "ReturnDueDate",
              "Plan_Return_Date")
NAME_FIELDS = ("Borrow_Name", "LENDING_RequesterName", "RequesterName", "FullName", "Name")


def _door_limit_minutes():
    return max(1, DOOR_NG_LIMIT_S // 60)


def _requester(item):
    """
    Người mượn (LENDING_Requester) của thiết bị theo bảng current, đã áp các dòng chưa gửi.
    Chỉ tính khi thiết bị đang mượn (server cũ có thể vẫn để LENDING_* sau khi trả).
    """
    if item.get("status") != "borrowed":
        return None
    return (item.get("raw_data") or {}).get("LENDING_Requester")


def _sensor_sort_key(code):
    code = str(code or "")
    digits = "".join(ch for ch in code if ch.isdigit())
    return (int(digits) if digits else 9999, code)


def _fmt_time(raw):
    raw = "" if raw is None else str(raw)
    if "T" in raw:
        date_p, time_p = raw.split("T", 1)
        return f"{date_p[-5:].replace('-', '/')} {time_p[:5]}"
    return raw


def _parse_dt(raw):
    """'2024-11-03T08:20:00.000Z' / '2024-11-03 08:20:00' -> datetime (giờ như server lưu), lỗi -> None."""
    if isinstance(raw, datetime):
        return raw
    text = str(raw or "").strip().replace("T", " ")
    for fmt, n in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(text[:n], fmt)
        except ValueError:
            continue
    return None


def _due_time(rec, borrow):
    """Hạn trả: lấy từ bản ghi nếu có, không thì theo LOAN_DUE_TIME trong config."""
    for field in DUE_FIELDS:
        due = _parse_dt(rec.get(field))
        if due:
            return due
    if borrow is None or not LOAN_DUE_TIME:
        return None
    try:
        hh, mm = (int(x) for x in str(LOAN_DUE_TIME).split(":", 1))
    except ValueError:
        return None
    due = borrow.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if borrow >= due:
        due += timedelta(days=1)
    return due


def _fmt_dt(dt):
    return dt.strftime("%d/%m %H:%M") if dt else ""


def _employee_name(rec, known_names=None):
    """Tên người mượn: trường tên server trả về, không có thì tên Tủ đã biết (người từng quẹt thẻ), cuối cùng là mã NV."""
    for field in NAME_FIELDS:
        value = str(rec.get(field) or "").strip()
        if value:
            return value
    code = str(rec.get("LENDING_Requester") or "").strip()
    return (known_names or {}).get(code.upper()) or code or "N/A"


def _short_name(name):
    """'Nguyễn Thị An' -> 'Nguyễn T. A' (giống bảng trong bản thiết kế)."""
    parts = str(name).split()
    if len(parts) >= 3 and len(name) > 11:
        return f"{parts[0]} {parts[1][0]}. {parts[-1][0]}"
    return str(name)


# Emoji đầu thông báo -> icon vẽ sẵn + tiêu đề (font DejaVu trên Pi không có emoji màu)
_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+[ \t]*")
_SYMBOLS = (("✅", "ok", "THÀNH CÔNG"), ("❌", "error", "LỖI"), ("🚨", "alarm", "CẢNH BÁO"),
            ("⚠", "warn", "CẢNH BÁO"), ("🚪", "door", "CỬA TỦ"), ("🔓", "unlock", "MỞ KHÓA"),
            ("🔒", "lock", "ĐÃ KHÓA"), ("⏳", "wait", "ĐANG XỬ LÝ"), ("🛡", "shield", "ADMIN"))


def _split_symbol(message):
    """'🚨 Cửa tủ MỞ...' -> ('alarm', 'CẢNH BÁO', 'Cửa tủ MỞ...'). Xóa mọi emoji còn lại trong nội dung."""
    head = message.lstrip()
    kind, title = None, "NOTICE"
    for emoji, k, t in _SYMBOLS:
        if head.startswith(emoji):
            kind, title = k, t
            break
    text = "\n".join(_EMOJI_RE.sub("", line).strip() for line in message.split("\n"))
    return kind, title, text


def _blend(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


class SmartCabinetApp:
    """
    Luồng trạng thái:
    1. SELECT_CABINET : Chọn tủ (tự bỏ qua nếu hệ thống chỉ có 1 tủ)
    2. SCAN_CARD      : Chờ quét thẻ nhân viên -> xác thực -> gửi "OPEN" cho Arduino
    3. Phiên mở (self.session.in_session): quy tắc Phiên nằm trong session_logic.SessionLogic;
       lớp này chỉ chuyển sự kiện phần cứng vào đó rồi thực hiện / hiển thị quyết định trả về.

    Mọi sự kiện từ luồng phần cứng/API được đưa vào hàng đợi và xử lý trên luồng Tk chính.
    """
    STATE_SELECT_CABINET = "SELECT_CABINET"
    STATE_SCAN_CARD = "SCAN_CARD"

    def __init__(self, root):
        self.root = root
        self.root.title("Smart Cabinet")
        self.root.attributes("-fullscreen", True)
        self.root.geometry("1024x600")
        self.root.configure(bg=BG_COLOR)

        self._ui_queue = queue.Queue()
        self._admin_cards = {str(c).strip().upper() for c in ADMIN_CARD_CODES if str(c).strip()}

        # --- Dữ liệu ---
        self.cabinets_list = []
        self.selected_cabinet = DEFAULT_CABINET_ID
        self.items_data = []
        self.lending_data = []
        self._employee_names = storage.load_employee_names()   # mã NV -> tên (người từng quẹt thẻ ở Tủ)
        self.api_error_msg = ""
        self.api_warning_msg = ""
        self.cards = {}         # RFID tag -> card
        self.sensor_cards = {}  # Sx -> card
        self.summary_vars = {}

        # --- Phiên ---
        self.session = SessionLogic(clock=time.monotonic, repeat_ignore_s=UHF_REPEAT_IGNORE_S,
                                    admin_cards=ADMIN_CARD_CODES, door_limit_s=DOOR_NG_LIMIT_S,
                                    late_scan_s=LATE_SCAN_S)
        self._last_phien_errors = None   # (người, [Kiểu lỗi]) của Phiên vừa kết thúc -> NOTICE tới Phiên sau
        self.workflow_state = self.STATE_SCAN_CARD   # màn chờ khi KHÔNG có Phiên
        # Dòng lịch sử của các Phiên đã kết thúc, chờ gửi lên server (lưu file, khôi phục khi khởi động lại)
        self.outbox = Outbox(entries=storage.load_outbox(), save=storage.save_outbox)
        self._outbox_timer = None
        self.user_borrowed_count = 0
        self._unassigned_logged = set()
        self._sensor_raw = {}    # Sx -> 0/1 thô mới nhất từ Arduino (chưa qua debounce)
        self._sensor_timers = {} # Sx -> id after() chờ xác nhận giá trị ổn định
        self._card_list = []     # các ô theo đúng thứ tự trên lưới
        self._grid_sig = None    # "chữ ký" bố cục lưới; giống nhau -> cập nhật tại chỗ, không vẽ lại
        self._blink_on = True
        self.session_timer = None
        self.unlock_timer = None
        self.banner_timer = None
        self.verifying_card = False
        self.loading = False
        self.lbl_door_instruction = None

        # --- Giao diện ---
        self._api_checked = False      # đã có kết quả tải API lần đầu chưa (header "Connecting...")
        self._status_view = None       # (mức, tiêu đề, dòng phụ) của trạng thái hệ thống trên header
        self._overlay = None           # cửa sổ nổi Settings / View All
        self._overlay_kind = None
        self._overlay_timer = None
        self._settings_status = None
        self.btn_refresh = None        # nút làm mới (nằm trong Settings)
        self._last_minute = None
        self._door_opened_at = None    # time.monotonic() lúc cửa mở (để nhấp nháy khi mở quá lâu)
        self._door_alarm = False       # cửa mở khi chưa có phiên -> cảnh báo đỏ giữ đến khi đóng cửa

        self.send_arduino_cmd = None

        # --- Trạng thái thiết bị ---
        self.rfid_connected = False
        self.wiegand_connected = False
        self.arduino_connected = False
        self.api_connected = False
        self.door_open = None    # None = chưa biết (chỉ cập nhật từ tín hiệu DOOR= / OPEN / CLOSED của Arduino)

        self.setup_ui()
        self.setup_bindings()
        self._restore_pending_state()
        self._poll_ui_queue()
        self._blink_loop()
        self.refresh_api_data(reset_state=True)
        self._flush_outbox()   # dòng lịch sử còn tồn từ lần chạy trước
        self._session_tick()

    # ================================================================ trạng thái Phiên (chỉ đọc)
    @property
    def current_user(self):
        return self.session.user

    @property
    def pending(self):
        """Sx -> ACTION_BORROW / ACTION_RETURN: ô ĐỎ trong Phiên, chờ quét UHF."""
        return self.session.pending

    @property
    def anomalies(self):
        """Sx lệch với DB khi CHƯA có Phiên (thành ô đỏ khi mở Phiên)."""
        return self.session.anomalies

    def _session_view(self):
        return self.pending, self.anomalies

    def _refresh_session_view(self, before, new_anomalies):
        """Sau khi logic Phiên đổi: vẽ lại ô có ô đỏ / lệch DB thay đổi, lưu Phiên, báo ô lệch mới."""
        pending_before, anomalies_before = before
        pending_after, anomalies_after = self._session_view()
        changed = {s for s in set(pending_before) | set(pending_after)
                   if pending_before.get(s) != pending_after.get(s)} | (anomalies_before ^ anomalies_after)
        for s in changed:
            if s in self.sensor_cards:
                self._paint_card(self.sensor_cards[s])
        if changed:
            self._persist_pending()
            self.update_summary()
            self.render_action_panel()
        self._announce_anomalies(new_anomalies)

    # ================================================================ hàng đợi luồng
    def _post(self, fn, *args):
        """Thread-safe: các luồng nền chỉ được gọi hàm này, không chạm trực tiếp vào Tk / dữ liệu."""
        self._ui_queue.put((fn, args))

    def _poll_ui_queue(self):
        try:
            while True:
                fn, args = self._ui_queue.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    print(f"[UI ERROR] {getattr(fn, '__name__', fn)}")
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.root.after(UI_POLL_MS, self._poll_ui_queue)

    # ================================================================ API cho luồng phần cứng
    def set_arduino_sender(self, sender_func):
        self.send_arduino_cmd = sender_func

    def set_rfid_status(self, connected, detail=""):
        self._post(self._apply_device_status, "rfid", connected)

    def set_wiegand_status(self, connected):
        self._post(self._apply_device_status, "wiegand", connected)

    def set_arduino_status(self, connected, detail=""):
        self._post(self._apply_device_status, "arduino", connected)

    def handle_employee_scan(self, card_code):
        self._post(self._on_employee_card, str(card_code).strip().upper())

    def handle_sensor_change(self, sensor_name, value):
        try:
            value = int(value)
        except (TypeError, ValueError):
            return
        self._post(self._on_sensor, str(sensor_name).strip().upper(), value)

    def handle_door_change(self, is_open):
        self._post(self._on_door, bool(is_open))

    def handle_relay_change(self, is_on):
        self._post(self._on_relay, bool(is_on))

    def handle_uhf_scan(self, uhf_id):
        self._post(self._on_uhf, str(uhf_id).strip().upper())

    def handle_uhf_code(self, code):
        """Mã bất kỳ từ đầu đọc UHF (chưa phân loại). GUI tự quyết định là tem thiết bị hay thẻ nhân viên."""
        self._post(self._on_uhf_code, str(code).strip().upper())

    # ================================================================ phân loại mã từ đầu đọc UHF
    def _find_card_by_tag(self, code):
        """Tìm thiết bị theo tag; chấp nhận khác biệt số 0 ở đầu (VD 05617626 <-> 5617626)."""
        card = self.cards.get(code)
        if card is not None:
            return card
        stripped = code.lstrip("0")
        if not stripped:
            return None
        for tag, c in self.cards.items():
            if tag.lstrip("0") == stripped:
                return c
        return None

    def _on_uhf_code(self, code):
        """
        Thứ tự phân loại:
        1. Trùng tem thiết bị trong tủ đang chọn         -> TEM THIẾT BỊ
        2. Đang mở phiên (trừ thẻ admin)                 -> coi là TEM THIẾT BỊ (báo "không tìm thấy" nếu lạ)
        3. Toàn chữ số, <= 12 ký tự                      -> THẺ NHÂN VIÊN
        4. Còn lại                                       -> tem thiết bị lạ
        """
        if not code:
            return

        card = self._find_card_by_tag(code)
        if card is not None:
            print(f"🎯 [UHF] Tem thiết bị: {code} -> {card['data'].get('name')}")
            self._on_uhf(card["data"]["id"])
            return

        if self.session.in_session and code not in self._admin_cards:
            print(f"🎯 [UHF] Mã lạ trong phiên, xử lý như tem thiết bị: {code}")
            self._on_uhf(code)
            return

        if code.isdigit() and len(code) <= 12:
            print(f"🪪 [UHF] Thẻ nhân viên: {code}")
            self._on_employee_card(code)
            return

        print(f"🎯 [UHF] Tem không thuộc tủ {self.selected_cabinet}: {code}")
        self._on_uhf(code)

    # ================================================================ UI khung
    def setup_ui(self):
        self._cell_font = tkfont.Font(family=FONT_FAMILY, size=9, weight="bold")
        self._cell_sub_font = tkfont.Font(family=FONT_FAMILY, size=7)
        self._cell_small_font = tkfont.Font(family=FONT_FAMILY, size=8, weight="bold")
        self._table_font = tkfont.Font(family=FONT_FAMILY, size=8)
        self._table_small_font = tkfont.Font(family=FONT_FAMILY, size=7)
        self._table_head_font = tkfont.Font(family=FONT_FAMILY, size=7, weight="bold")

        self.create_header()
        self.create_footer()

        self.main_container = tk.Frame(self.root, bg=BG_COLOR, padx=8, pady=8)
        self.main_container.pack(fill=tk.BOTH, expand=True)

        # Cột phải: Overview / Current Borrowing List / NOTICE
        self.right_panel = tk.Frame(self.main_container, bg=BG_COLOR, width=RIGHT_PANEL_WIDTH)
        self.right_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(8, 0))
        self.right_panel.pack_propagate(False)
        self.create_overview(self.right_panel)
        self.action_panel = tk.Frame(self.right_panel, bg=NOTICE_BG, height=NOTICE_HEIGHT)
        self.action_panel.pack(side=tk.BOTTOM, fill=tk.X)
        self.action_panel.pack_propagate(False)
        self.create_borrowing_list(self.right_panel)   # dựng 1 lần, sau đó chỉ cập nhật dữ liệu

        # Cột trái: Cabinet Layout (lưới thiết bị theo tầng)
        self.create_layout_card(self.main_container)

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview.Heading", font=(FONT_FAMILY, 9, "bold"), background="#f1f5f9")
        style.configure("Treeview", font=(FONT_FAMILY, 9), rowheight=25)

        self.update_borrowing_list()
        self.update_summary()
        self.update_system_status_ui()
        self.update_clock()
        self.render_action_panel()

    def _apply_device_status(self, which, connected):
        setattr(self, f"{which}_connected", bool(connected))
        if which == "arduino" and not connected:
            self.door_open = None
            self._door_opened_at = None
            self._forget_sensor_readings()
        self.update_system_status_ui()

    def _forget_sensor_readings(self):
        """Mất Mega -> không còn biết trạng thái ô: hiện '?' thay vì giữ màu cũ (có thể sai).
        Ô đỏ TRONG phiên vẫn giữ (an toàn), chỉ xóa cảnh báo lệch ngoài phiên."""
        for t in self._sensor_timers.values():
            try:
                self.root.after_cancel(t)
            except Exception:
                pass
        self._sensor_timers.clear()
        self._sensor_raw.clear()
        self.session.forget_sensor_readings()
        self._repaint_all_cards()
        self.update_summary()
        self.render_action_panel()

    def update_system_status_ui(self):
        """Ô trạng thái trên header: System Online / Warning / Error (+ chi tiết trong Settings)."""
        if not self._api_checked:
            view = ("warn", "Connecting...", "Đang kết nối máy chủ")
        else:
            problems = []
            if not self.api_connected:
                problems.append(("bad", "Server API mất kết nối"))
            if not self.arduino_connected:
                # có rim lock thì tủ vẫn mở được khi mất Arduino: chỉ cảnh báo
                problems.append(("warn" if RIM_LOCK_GPIO is not None else "bad", "Arduino Mega offline"))
            if not self.rfid_connected:
                problems.append(("warn", "Đầu đọc UHF offline"))
            if not self.wiegand_connected:
                problems.append(("warn", "Đầu đọc thẻ offline"))
            if not problems:
                view = ("ok", "System Online", "All systems operational")
            else:
                bad = any(level == "bad" for level, _ in problems)
                sub = problems[0][1] + (f" (+{len(problems) - 1})" if len(problems) > 1 else "")
                view = ("bad" if bad else "warn", "System Error" if bad else "System Warning", sub)
        self._status_view = view
        self._apply_header_status()
        self._apply_header_door()
        self._render_settings_status()

    # ================================================================ tải dữ liệu
    def refresh_api_data(self, reset_state=False):
        """reset_state=True: sau khi tải xong đưa về màn chờ (chỉ khi KHÔNG có phiên đang mở)."""
        if self.loading:
            return
        self.loading = True
        self._sync_refresh_btn()
        allow_switch = not self.session.in_session
        threading.Thread(
            target=self._fetch_worker,
            args=(self.selected_cabinet, allow_switch, reset_state),
            daemon=True
        ).start()

    def _fetch_worker(self, cabinet, allow_switch, reset_state):
        result = {"cabinets": None, "cabinet": cabinet, "items": [], "lending": [], "error": "", "warning": ""}
        try:
            cabinets, err_cab = api_service.fetch_cabinets()
            if err_cab:
                result["error"] = err_cab
            else:
                result["cabinets"] = cabinets
                names = [c.get("Cabinet") for c in cabinets if c.get("Cabinet")]
                if allow_switch and names and cabinet not in names:
                    cabinet = names[0]
                    result["cabinet"] = cabinet
                items, lending, err, warn = api_service.fetch_cabinet_data(cabinet)
                result.update(items=items, lending=lending, error=err, warning=warn)
        except Exception as e:
            traceback.print_exc()
            result["error"] = f"Lỗi hệ thống không xác định: {e}"
        self._post(self._on_fetch_complete, result, reset_state)

    def _on_fetch_complete(self, result, reset_state):
        self.loading = False
        self._api_checked = True
        self._sync_refresh_btn()
        in_session = self.session.in_session

        if result["error"]:
            self.api_connected = False
            if in_session and self.items_data:
                # Đang có phiên: giữ dữ liệu cũ để không làm hỏng phiên
                self.update_system_status_ui()
                self._show_banner(f"⚠️ Không tải lại được dữ liệu: {result['error']}\n(Tiếp tục dùng dữ liệu cũ)",
                                  NOTICE_TITLE_FG, 3000)
                return
            self.api_error_msg = result["error"]
            self.api_warning_msg = ""
            self.items_data = []
            self.lending_data = []
            if result["cabinets"] is not None:
                self.cabinets_list = result["cabinets"]
        else:
            self.api_connected = True
            self.api_error_msg = ""
            self.api_warning_msg = result["warning"]
            self.cabinets_list = result["cabinets"] or []
            self.selected_cabinet = result["cabinet"]
            self.items_data = self._with_unsent_rows(result["items"])
            self.lending_data = result["lending"]
            if in_session and self.current_user:
                self.user_borrowed_count = self._count_user_borrowed(self.current_user.get("code", ""))

        self.lbl_layout_subtitle.config(
            text=f"Real-time device status  •  {self.selected_cabinet}"
        )
        self.update_system_status_ui()
        self.rebuild_device_and_lending_ui()

        if reset_state and not in_session:
            self._go_idle()
        else:
            self.render_action_panel()

    # ================================================================ phiên làm việc
    def _cancel_session_timer(self):
        if self.session_timer is not None:
            try:
                self.root.after_cancel(self.session_timer)
            except Exception:
                pass
            self.session_timer = None

    def _reset_session_timer(self, timeout_ms=SESSION_TIMEOUT_MS):
        """Luôn đặt lại timer (kể cả khi đang có ô đỏ) để phiên không bao giờ 'mất' timer."""
        self._cancel_session_timer()
        self.session_timer = self.root.after(timeout_ms, self._on_session_timeout)

    def _on_session_timeout(self):
        self.session_timer = None
        decision = self.session.session_timed_out()
        if decision == "no_session":
            self._go_idle()
            return

        if self.session.late_scan:   # ô NOTICE đang đếm ngược thời gian quẹt bù
            self._reset_session_timer(PENDING_REMIND_MS)
            return

        if decision in ("remind_pending_first", "remind_pending"):
            if decision == "remind_pending_first":
                storage.audit("PENDING_TIMEOUT", cabinet=self.selected_cabinet,
                              user=self.current_user, pending=self.pending)
            self._show_banner(
                f"🚨 Ô [{self._pending_text()}] đang MÀU TÍM!\nHãy quẹt thiết bị trước khi đóng cửa, nếu không sẽ bị ghi lỗi.",
                PENDING_BG, 3500)
            self._reset_session_timer(PENDING_REMIND_MS)
            return

        # Không tự đóng phiên theo timeout; chỉ nhắc đóng cửa mỗi 10s cho tới khi nhận được "CLOSED"
        self._show_banner("🚪 Vui lòng ĐÓNG CỬA TỦ để kết thúc phiên.", NOTICE_TITLE_FG, 3000)
        self._reset_session_timer(PENDING_REMIND_MS)

    def _with_unsent_rows(self, items):
        """DB chưa biết các dòng chưa gửi (outbox, Phiên đang mở) -> áp chúng lên trạng thái thiết bị để hiển thị đúng."""
        rows = [r for r in self.outbox.entries if r.get("cabinet") == self.selected_cabinet] + self.session.rows
        for item in items:
            item["status"] = status_after(rows, item.get("id"), item.get("status", "available"))
        for r in rows:   # người mượn hiện trên ô "đang mượn"
            item = next((it for it in items if it.get("id") == r.get("tag")), None)
            if item is not None and r.get("kind") in ("borrow", "return"):
                raw = item.setdefault("raw_data", {})
                raw["LENDING_Requester"] = (r.get("user") or {}).get("code") if r["kind"] == "borrow" else None
        return items

    def _session_tick(self):
        """Thời gian trôi qua: mốc 5 phút của Phiên, thời gian quẹt bù sau khi đóng cửa."""
        decision = self.session.tick()
        if decision == "door_alarm":
            storage.audit("DOOR_NOT_CLOSED", cabinet=self.selected_cabinet, user=(self.current_user or {}).get("code"))
            self._persist_pending()
            self._cancel_banner()   # cảnh báo đỏ ưu tiên hơn mọi banner đang hiện
            self.render_action_panel()
        elif not self._end_late_scan(decision) and self.session.late_scan:
            self.render_action_panel()   # đếm ngược thời gian quẹt bù
        self.root.after(1000, self._session_tick)

    def _end_late_scan(self, decision):
        """Kết thúc Phiên đang chờ quẹt bù khi đã quẹt hết / hết giờ. Trả về True nếu đã kết thúc."""
        if decision == "late_done":
            self.end_session("late_scan_done")
        elif decision == "late_timeout":
            self.end_session("late_scan_timeout")
        else:
            return False
        return True

    def _go_idle(self):
        self._cancel_session_timer()
        valid = [c for c in self.cabinets_list if c.get("Cabinet")]
        if len(valid) > 1:
            self.workflow_state = self.STATE_SELECT_CABINET
        else:
            self.workflow_state = self.STATE_SCAN_CARD
        self.render_action_panel()

    def request_finish(self):
        """Nút HOÀN TẤT."""
        decision = self.session.finish_requested()
        if decision == "no_session":
            self._go_idle()
            return
        self.end_session("user_finish")

    def end_session(self, reason):
        was_in_session = self.session.in_session
        self._cancel_session_timer()
        self._cancel_unlock_timer()
        before = self._session_view()
        ended = self.session.end(reason)
        if was_in_session:
            rows = [dict(r, cabinet=self.selected_cabinet) for r in ended["rows"]]
            storage.audit("SESSION_END", reason=reason, cabinet=self.selected_cabinet,
                          user=(ended["user"] or {}).get("code"),
                          rows=[(r["kind"], r["control_no"]) for r in rows])
            self.outbox.add(rows)   # lưu file trước, rồi mới gửi
            # Lưới theo kết quả đã chốt (trước / sau): lượt quẹt không thành dòng (VD quẹt mượn rồi đặt lại) bị bỏ
            for item in self.items_data:
                dev = self.session.device(item.get("id"))
                if dev is not None:
                    item["status"] = dev["status"]
                    item.setdefault("raw_data", {})["LENDING_Requester"] = dev.get("borrower")
            self._flush_outbox()
            user = ended["user"] or {}
            self._last_phien_errors = (f"{user.get('code', '')} - {user.get('name', '')}", ended["errors"]) \
                if ended["errors"] else None
        self.user_borrowed_count = 0
        self.workflow_state = self.STATE_SCAN_CARD
        self._persist_pending()
        self._refresh_session_view(before, ended["new_anomalies"])   # ô còn lệch (VD admin giải phóng) -> vẫn hiện
        self._repaint_all_cards()
        self.update_summary()
        self._go_idle()

    def on_select_cabinet(self, cabinet_name):
        self.selected_cabinet = cabinet_name
        self.workflow_state = self.STATE_SCAN_CARD
        self._reset_session_timer()
        self.render_action_panel()
        self.refresh_api_data(reset_state=False)

    def _count_user_borrowed(self, emp_code):
        emp = str(emp_code).strip().upper()
        if not emp:
            return 0
        borrowed = set()
        for rec in self.lending_data:
            if str(rec.get("LENDING_Requester") or "").strip().upper() == emp:
                borrowed.add(str(rec.get("controlNo") or rec.get("RFID_codes") or id(rec)))
        for item in self.items_data:
            raw = item.get("raw_data", {}) or {}
            if item.get("status") == "borrowed" and str(raw.get("LENDING_Requester") or "").strip().upper() == emp:
                borrowed.add(item.get("name"))
        return len(borrowed)

    # ---------------------------------------------------------------- lưu / khôi phục Phiên
    def _persist_pending(self):
        state = self.session.snapshot()
        if state:
            storage.save_pending_state({
                "cabinet": self.selected_cabinet,
                "session": state,
                "saved_at": datetime.now().isoformat(timespec="seconds"),
            })
        else:
            storage.save_pending_state(None)

    def _restore_pending_state(self):
        state = storage.load_pending_state()
        if not state:
            return
        if not self.session.restore(state.get("session")):
            storage.save_pending_state(None)
            return
        self.selected_cabinet = state.get("cabinet") or DEFAULT_CABINET_ID
        storage.audit("SESSION_RESTORED", cabinet=self.selected_cabinet, user=self.current_user,
                      rows=len(self.session.rows))
        self._reset_session_timer(PENDING_REMIND_MS)

    # ================================================================ thẻ nhân viên
    def _on_employee_card(self, card_code):
        if not card_code:
            return

        decision = self.session.card_swiped(card_code)
        if decision == "close_door_first":
            # Cửa đang mở: người khác chỉ quẹt thẻ được sau khi đóng cửa (Q44)
            storage.audit("CARD_REJECTED_DOOR_OPEN", card=card_code, cabinet=self.selected_cabinet,
                          user=(self.current_user or {}).get("code"))
            self._show_banner("⚠️ Tủ đang MỞ - chưa nhận thẻ.\nVui lòng ĐÓNG CỬA TỦ rồi quẹt thẻ lại.",
                              NOTICE_TITLE_FG, 3000)
            return
        if decision == "admin_release":
            self._admin_force_release(card_code)
            return
        if decision in ("extend", "extend_unlock"):
            # Cùng người quẹt lại: gia hạn mốc cửa mở; khóa đã nhả thì gửi OPEN lần nữa
            minutes = _door_limit_minutes()
            storage.audit("SESSION_EXTEND", cabinet=self.selected_cabinet, user=(self.current_user or {}).get("code"))
            self._persist_pending()
            if decision == "extend_unlock":
                if self._send_open():
                    self._show_banner(f"🔓 Đã gửi lại lệnh mở khóa, gia hạn thêm {minutes} phút.", BORROW_BTN_BG, 2200)
            else:
                self._show_banner(f"⏳ Đã gia hạn thêm {minutes} phút.", BORROW_BTN_BG, 2200)
            return
        if decision in ("renew", "renew_unlock"):
            self._renew_session(decision == "renew_unlock")
            return
        if not self.session.in_session and self.workflow_state == self.STATE_SELECT_CABINET:
            self._show_banner("⚠️ Vui lòng CHỌN TỦ trước khi quẹt thẻ.", NOTICE_TITLE_FG, 2200)
            return
        if self.verifying_card:
            return   # đang xác thực lượt quẹt trước (lượt đó giữ mốc của nó)
        if self.api_error_msg or self.loading:
            self.session.takeover_failed()
            if self.api_error_msg:
                self._show_banner(f"⚠️ Hệ thống đang lỗi, chưa thể mở tủ.\n{self.api_error_msg}", EXIT_BG, 3000)
            return

        self.verifying_card = True
        self.render_action_panel()
        threading.Thread(target=self._verify_worker, args=(card_code,), daemon=True).start()

    def _renew_session(self, resend_open):
        """Cùng người quẹt lại sau mốc: kết thúc Phiên cũ (có lỗi cửa) rồi mở Phiên mới cho chính người đó."""
        user = dict(self.current_user)
        if resend_open and not self._send_open(user):
            return   # không gửi được lệnh mở: Phiên cũ vẫn tiếp tục (vẫn cảnh báo đỏ)
        self.end_session("same_card_renew")
        self.workflow_state = self.STATE_SCAN_CARD
        self._begin_session(user)
        self._show_banner(f"🔄 Đã mở Phiên mới, thêm {_door_limit_minutes()} phút.", BORROW_BTN_BG, 2200)

    def _awaiting_put_item(self):
        """Thiết bị vừa quẹt trả đang chờ đặt vào ô (ô cam), hoặc None."""
        for tag in self.session.awaiting_put:
            card = self.cards.get(tag)
            if card:
                return card["data"]
        return None

    def _remember_employee_name(self, code, name):
        """Nhớ tên của mã NV (để danh sách đang mượn hiện tên khi server không trả tên)."""
        code, name = str(code or "").strip().upper(), str(name or "").strip()
        if not code or not name or name == "N/A" or self._employee_names.get(code) == name:
            return
        self._employee_names[code] = name
        storage.save_employee_names(self._employee_names)

    def _verify_worker(self, card_code):
        try:
            is_valid, result = api_service.verify_employee(card_code)
        except Exception as e:
            traceback.print_exc()
            is_valid, result = False, f"Lỗi hệ thống: {e}"
        self._post(self._on_verify_result, card_code, is_valid, result)

    def _on_verify_result(self, card_code, is_valid, result):
        self.verifying_card = False
        if not is_valid:
            self.session.takeover_failed()
            storage.audit("AUTH_DENIED", card=card_code, reason=result)
            self._show_banner(f"⚠️ TỪ CHỐI TRUY CẬP\nMã thẻ: {card_code} - {result}", EXIT_BG, 3000)
            return
        self._remember_employee_name(result.get("code"), result.get("name"))
        if self.session.door_is_open:
            # cửa lại mở trong lúc xác thực: người khác chỉ nhận được Tủ khi cửa đã đóng (Q44)
            self.session.takeover_failed()
            storage.audit("CARD_REJECTED_DOOR_OPEN", card=card_code, cabinet=self.selected_cabinet,
                          user=(self.current_user or {}).get("code"))
            self._show_banner("⚠️ Tủ đang MỞ - chưa nhận thẻ.\nVui lòng ĐÓNG CỬA TỦ rồi quẹt thẻ lại.",
                              NOTICE_TITLE_FG, 3000)
            return
        if self.session.in_session:
            # Người khác quẹt thẻ: gửi lệnh mở trước; được thì kết thúc Phiên cũ (lỗi cửa xét tại lúc quẹt)
            # rồi mở Phiên mới, cùng Tủ. Không gửi được -> Phiên cũ vẫn tiếp tục.
            if not self._send_open(result):
                self.session.takeover_failed()
                self.render_action_panel()
                return
            self.end_session("other_card")
            self.workflow_state = self.STATE_SCAN_CARD
            self._begin_session(result)
            return
        if self.workflow_state != self.STATE_SCAN_CARD:   # đã đổi trong lúc chờ API (VD đang chọn tủ)
            self.render_action_panel()
            return
        self._open_session(result)

    def _cancel_unlock_timer(self):
        if self.unlock_timer is not None:
            try:
                self.root.after_cancel(self.unlock_timer)
            except Exception:
                pass
            self.unlock_timer = None

    def _send_open(self, user=None):
        """Gửi OPEN cho Arduino và rim lock. Trả về False nếu KHÔNG mở được khóa nào -> không được mở phiên."""
        if not self.send_arduino_cmd:   # chạy không có Arduino (debug)
            return True
        if not self.send_arduino_cmd(ARDUINO_OPEN_CMD):
            storage.audit("OPEN_CMD_FAILED", cabinet=self.selected_cabinet,
                          user=(user or self.current_user or {}).get("code"), arduino=self.arduino_connected)
            self._show_banner("❌ Không gửi được lệnh mở khóa (mất kết nối Arduino).\nVui lòng thử lại sau vài giây.",
                              EXIT_BG, 3500)
            return False
        self._cancel_unlock_timer()
        self.unlock_timer = self.root.after(DOOR_UNLOCK_TIMEOUT_MS, self._on_unlock_timeout)
        return True

    def _on_unlock_timeout(self):
        """Đã gửi OPEN nhưng không thấy cửa mở -> kết thúc phiên, nếu không sẽ kẹt vĩnh viễn."""
        self.unlock_timer = None
        if self.session.unlock_timed_out() == "end":
            self._end_door_not_opened()

    def _end_door_not_opened(self):
        if self.send_arduino_cmd:
            self.send_arduino_cmd(ARDUINO_CLOSE_CMD)   # khóa lại cả rim lock (nếu Mega tự khóa trước)
        self.end_session("door_not_opened")
        self._show_banner("🔒 Cửa chưa được mở nên tủ đã khóa lại.\nVui lòng quẹt thẻ lại.", NOTICE_TITLE_FG, 3500)

    def _open_session(self, user_info):
        if self.workflow_state == self.STATE_SCAN_CARD and not self._send_open(user_info):
            self.render_action_panel()
            return
        self._begin_session(user_info)

    def _begin_session(self, user_info):
        """Lệnh mở khóa đã gửi (hoặc không cần): mở Phiên mới."""
        before = self._session_view()
        self._last_phien_errors = None   # NOTICE lỗi của Phiên trước hiện tới khi có Phiên mới
        self.session.open(user_info)   # ô đang lệch DB (đã trống từ trước) -> thành ô ĐỎ chờ quét trong Phiên
        self.user_borrowed_count = self._count_user_borrowed(user_info.get("code", ""))
        self._door_alarm = False
        storage.audit("SESSION_OPEN", cabinet=self.selected_cabinet, user=user_info.get("code"),
                      name=user_info.get("name"))
        self._refresh_session_view(before, set())
        self._persist_pending()   # lưu Phiên ngay, kể cả khi chưa quẹt gì (dòng "mở tủ")
        self.render_action_panel()
        self._reset_session_timer()

    def _admin_force_release(self, admin_card):
        storage.audit("ADMIN_FORCE_RELEASE", admin=admin_card, cabinet=self.selected_cabinet,
                      user=self.current_user, pending=dict(self.pending))
        released = self._pending_text()
        self.end_session("admin_force")
        self._show_banner(f"🛡️ Admin đã giải phóng phiên.\nCác ô [{released}] đã được ghi log để kiểm tra.",
                          CABINET_BTN_BG, 3500)
        self.refresh_api_data(reset_state=False)

    # ================================================================ cảm biến & cửa
    def _sync_devices(self):
        """Đưa danh sách thiết bị (DB) đang hiển thị vào logic Phiên."""
        before = self._session_view()
        new_anomalies = self.session.set_devices(
            [dict(card["data"], borrower=_requester(card["data"])) for card in self._card_list])
        self._refresh_session_view(before, new_anomalies)

    def _announce_anomalies(self, new_anomalies):
        if not new_anomalies or self.session.in_session:
            return
        names = ", ".join(f"{s} ({self.sensor_cards[s]['data'].get('name')})"
                          for s in sorted(new_anomalies, key=_sensor_sort_key))
        storage.audit("SENSOR_ANOMALY", sensors=sorted(new_anomalies), door_open=self.door_open,
                      detail={s: {"value": self.session.sensor_value(s),
                                  "db_status": self.sensor_cards[s]["data"].get("status")} for s in new_anomalies})
        self._show_banner(f"🚨 Ô [{names}] lệch với dữ liệu khi chưa mở phiên!\n"
                          f"Vui lòng báo PIC kiểm tra.", PENDING_BG, 4000)

    def _on_sensor(self, sensor_name, value):
        """
        Nhận giá trị THÔ từ Arduino. Không tô màu ngay: chờ giá trị đứng yên SENSOR_DEBOUNCE_MS
        rồi mới chốt (_commit_sensor). Nhờ vậy tiếp điểm nảy 0-1-0 không làm ô nhấp nháy / ghi log rác.
        """
        if value not in (0, 1):
            return
        if self._sensor_raw.get(sensor_name) == value:   # Arduino gửi lại cả tủ liên tục -> bỏ qua
            return
        self._sensor_raw[sensor_name] = value
        old_timer = self._sensor_timers.pop(sensor_name, None)
        if old_timer is not None:
            try:
                self.root.after_cancel(old_timer)
            except Exception:
                pass
        self._sensor_timers[sensor_name] = self.root.after(
            SENSOR_DEBOUNCE_MS, self._commit_sensor, sensor_name)

    def _commit_sensor(self, sensor_name):
        """Giá trị đã ổn định đủ lâu -> áp dụng vào trạng thái ô."""
        self._sensor_timers.pop(sensor_name, None)
        value = self._sensor_raw.get(sensor_name)
        if value is None or self.session.sensor_value(sensor_name) == value:
            return   # nảy rồi quay về giá trị cũ -> coi như không có gì
        before = self._session_view()
        new_anomalies = self.session.sensor_changed(sensor_name, value)

        card = self.sensor_cards.get(sensor_name)
        if not card:
            if sensor_name not in self._unassigned_logged:
                self._unassigned_logged.add(sensor_name)
                print(f"[SENSOR] {sensor_name} chưa gán thiết bị trong DB -> bỏ qua")
            return

        if self.session.in_session:
            self._reset_session_timer()  # có thao tác -> gia hạn phiên

        self._paint_card(card)   # luôn vẽ lại: ký hiệu ■/□ của cảm biến đã đổi
        self._refresh_session_view(before, new_anomalies)

    def _on_relay(self, is_on):
        # Arduino tự khóa lại vì không ai mở cửa -> kết thúc phiên ngay để quét lại được
        if self.session.relay_changed(is_on) == "end":
            self._end_door_not_opened()

    def _on_door(self, is_open):
        changed = self.door_open != is_open
        self.door_open = is_open
        if is_open and (changed or self._door_opened_at is None):
            self._door_opened_at = time.monotonic()
        elif not is_open:
            self._door_opened_at = None
            if self._door_alarm:
                self._door_alarm = False          # cửa đã đóng -> tắt cảnh báo đỏ
                storage.audit("DOOR_CLOSED_AFTER_ALARM", cabinet=self.selected_cabinet)
                self.render_action_panel()
        self.update_system_status_ui()

        decision = self.session.door_changed(is_open)
        if decision == "opened":
            self._cancel_unlock_timer()
            self._persist_pending()
        elif decision == "no_session":
            if is_open and changed:
                storage.audit("DOOR_OPEN_WITHOUT_SESSION", cabinet=self.selected_cabinet)
                self._door_alarm = True
                self._cancel_banner()            # cảnh báo cửa ưu tiên hơn mọi banner đang hiện
                self.render_action_panel()
        elif decision == "late_scan":
            # Còn Ô "Đã lấy" chưa quẹt: chờ quẹt bù, chưa kết thúc Phiên
            storage.audit("DOOR_CLOSED_LATE_SCAN", cabinet=self.selected_cabinet,
                          user=(self.current_user or {}).get("code"), pending=self.pending)
            self._persist_pending()
            self._cancel_banner()
            self.render_action_panel()
        elif decision == "end":
            self.end_session("door_closed")
        # "ignored": "CLOSED" khi cửa chưa từng mở trong phiên = báo lại trạng thái/nhiễu

    # ================================================================ quét UHF thiết bị
    def _on_uhf(self, uhf_id):
        decision = self.session.device_scanned(uhf_id)
        if decision.reason == "no_session":
            print(f"[BỎ QUA UHF] Chưa xác thực mở tủ. Tag: {uhf_id}")
            return

        self._reset_session_timer()
        if not decision.accepted:
            self._show_scan_rejected(decision, uhf_id)
            return

        # Lượt quẹt có hiệu lực ngay; dòng lịch sử được gửi một lần khi Phiên kết thúc
        action = decision.action
        user = self.current_user or {}
        card = self.cards[uhf_id]
        item = card["data"]
        item["status"] = "borrowed" if action == ACTION_BORROW else "available"
        raw = item.setdefault("raw_data", {})   # để ô "đang mượn" hiện đúng người mượn ngay
        raw["LENDING_Requester"] = user.get("code") if action == ACTION_BORROW else None
        self.user_borrowed_count = max(0, self.user_borrowed_count + (1 if action == ACTION_BORROW else -1))
        storage.audit("SCAN", action=action, device=item.get("name"), tag=uhf_id, sensor=item.get("sensor"),
                      user=user.get("code"))
        self._persist_pending()
        self._paint_card(card)
        self.update_summary()
        if action == ACTION_BORROW:
            self._show_banner(f"✅ Mượn thành công: {item.get('name', 'N/A')}", RETURN_BTN_BG, 2200)
        else:
            where = f" vào ô {item['sensor']} (ô MÀU CAM)" if item.get("sensor") else ""
            self._show_banner(f"✅ Trả thành công: {item.get('name', 'N/A')}\nHãy đặt thiết bị{where}.",
                              RETURN_BTN_BG, 2500)
        if self.session.late_scan:
            self._end_late_scan(self.session.tick())   # quẹt bù hết các Ô "Đã lấy" -> kết thúc ngay

    def _show_scan_rejected(self, decision, uhf_id):
        device = decision.device or {}
        if decision.reason == "unknown_tag":
            self._show_banner(f"⚠️ Không tìm thấy thiết bị trong {self.selected_cabinet}\nTag: {uhf_id}", EXIT_BG, 2500)
        elif decision.reason == "no_sensor":
            self._show_banner(f"⚠️ [{device.get('name', 'N/A')}] là thiết bị ảo (chưa có Cảm biến ô).\n"
                              f"Chưa mượn / trả được, vui lòng báo PIC.", WARN_BG, 3000)
        elif decision.reason == "repeat_read":
            print(f"[UHF] Bỏ qua đọc lặp {uhf_id} (vừa quẹt xong)")
        elif decision.reason == "put_other_first":
            waiting = self._awaiting_put_item() or {}
            self._show_banner(f"⚠️ Hãy đặt [{display_name(waiting.get('name', 'N/A'))}] vào ô {waiting.get('sensor', '')} (ô MÀU CAM)\n"
                              f"trước rồi mới quẹt thiết bị khác.", NOTICE_TITLE_FG, 3000)
        elif decision.reason == "door_closed":
            self._show_banner(f"⚠️ Cửa đã đóng: chỉ quẹt bù thiết bị ĐÃ LẤY ra.\n"
                              f"[{device.get('name', 'N/A')}] - muốn trả hãy quẹt thẻ mở tủ lại.", NOTICE_TITLE_FG, 3000)
        elif decision.reason == "put_first":
            print(f"[UHF] Bỏ qua {uhf_id}: vừa quẹt trả, chưa đặt vào ô {device.get('sensor', '')}")
            self._show_banner(f"↩️ [{device.get('name', 'N/A')}] vừa được TRẢ.\n"
                              f"Hãy đặt vào ô {device.get('sensor', '')}.", RETURN_BTN_BG, 2500)
        elif decision.reason == "sensor_unknown":
            self._show_banner(f"⚠️ Chưa có tín hiệu cảm biến ô {device.get('sensor', '')}.\n"
                              f"Chưa mượn được [{device.get('name', 'N/A')}], vui lòng báo PIC.", WARN_BG, 3000)
        elif decision.reason == "take_out_first":
            self._show_banner(f"⚠️ Hãy LẤY [{device.get('name', 'N/A')}] ra khỏi ô {device.get('sensor', '')} "
                              f"trước rồi mới quét!", NOTICE_TITLE_FG, 2500)

    # ================================================================ gửi dòng lịch sử (outbox)
    def _flush_outbox(self):
        """Gửi các dòng lịch sử đang chờ ở luồng nền; còn tồn thì hẹn gửi lại."""
        if self._outbox_timer is not None:
            try:
                self.root.after_cancel(self._outbox_timer)
            except Exception:
                pass
            self._outbox_timer = None
        if self.outbox.entries:
            threading.Thread(target=self._outbox_worker, daemon=True).start()

    def _outbox_worker(self):
        def send(row):
            try:
                outcome, msg = api_service.send_history_row(row, RETURN_VERIFIER)
            except Exception:
                traceback.print_exc()
                return RETRY
            if outcome == DROP:
                storage.audit("HISTORY_ROW_REJECTED", row=row, error=msg)
            return outcome

        result = self.outbox.flush(send)
        if result is not None:
            self._post(self._on_outbox_flushed, result)

    def _on_outbox_flushed(self, result):
        if result.dropped:
            self._show_banner(f"⚠️ Server từ chối {len(result.dropped)} dòng lịch sử.\nĐã ghi log, vui lòng báo PIC.",
                              WARN_BG, 4500)
        if result.sent or result.dropped:
            self.refresh_api_data(reset_state=False)
        if result.kept:
            self._outbox_timer = self.root.after(OUTBOX_RETRY_MS, self._flush_outbox)
        elif self.outbox.entries:   # dòng được thêm đúng lúc lượt gửi vừa xong
            self._flush_outbox()

    # ================================================================ ô NOTICE (thông báo / hướng dẫn)
    def _pending_text(self):
        return ", ".join(f"{s} ({ACTION_LABEL[a]})" for s, a in sorted(self.pending.items(),
                                                                       key=lambda kv: _sensor_sort_key(kv[0])))

    def _clear_action_panel(self):
        for widget in self.action_panel.winfo_children():
            widget.destroy()
        self.lbl_door_instruction = None

    def _notice_frame(self, bg, border, head_fg, icon_fg, title="NOTICE", symbol=None):
        """Dựng khung ô NOTICE (icon + tiêu đề). Trả về (frame nội dung, hàng tiêu đề)."""
        self._clear_action_panel()
        self.action_panel.config(bg=bg, highlightbackground=border, highlightcolor=border, highlightthickness=1)
        head = tk.Frame(self.action_panel, bg=bg)
        head.pack(fill=tk.X, padx=12, pady=(8, 4))
        cv = tk.Canvas(head, width=34, height=30, bg=bg, highlightthickness=0)
        cv.pack(side=tk.LEFT)
        if symbol:
            ui_icons.draw_symbol(cv, symbol, 17, 15, 26, icon_fg, bg)
        else:
            ui_icons.draw_megaphone(cv, 17, 15, 28, icon_fg)
        tk.Label(head, text=title, font=FONT_NOTICE_TITLE, bg=bg, fg=head_fg).pack(side=tk.LEFT, padx=(8, 0))
        body = tk.Frame(self.action_panel, bg=bg)
        body.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 8))
        return body, head

    @staticmethod
    def _bullet(parent, text, bg, fg, dot, font=None):
        row = tk.Frame(parent, bg=bg)
        row.pack(fill=tk.X, pady=1)
        cv = tk.Canvas(row, width=12, height=16, bg=bg, highlightthickness=0)
        cv.pack(side=tk.LEFT, anchor="n")
        cv.create_oval(2, 5, 10, 13, fill=dot, outline=dot)
        lbl = tk.Label(row, text=text, font=font or FONT_NOTICE_TEXT, bg=bg, fg=fg, justify="left", anchor="w",
                       wraplength=RIGHT_PANEL_WIDTH - 70)
        lbl.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 0))
        return lbl

    def _show_banner(self, message, bg_color, duration_ms=2500):
        if self.banner_timer is not None:
            try:
                self.root.after_cancel(self.banner_timer)
            except Exception:
                pass
        symbol, title, message = _split_symbol(message)
        body, _ = self._notice_frame(bg_color, bg_color, WHITE, WHITE, title=title, symbol=symbol)
        tk.Label(body, text=message, font=(FONT_FAMILY, 11, "bold"), bg=bg_color, fg=WHITE,
                 justify="left", anchor="nw", wraplength=RIGHT_PANEL_WIDTH - 40).pack(fill=tk.BOTH, expand=True)
        self.banner_timer = self.root.after(duration_ms, self._end_banner)

    def _cancel_banner(self):
        if self.banner_timer is not None:
            try:
                self.root.after_cancel(self.banner_timer)
            except Exception:
                pass
            self.banner_timer = None

    def _end_banner(self):
        self.banner_timer = None
        self.render_action_panel()

    def render_action_panel(self):
        if self.banner_timer is not None:  # banner đang hiển thị -> sẽ tự render khi hết
            return
        in_session = self.session.in_session

        if self._door_alarm and not in_session:
            self._render_door_alarm()
            return

        if self.api_error_msg and not in_session:
            bg = OVERDUE_ROW_BG
            body, _ = self._notice_frame(bg, ALERT_BORDER, OVERDUE_ROW_FG, STATUS_BAD, "LỖI HỆ THỐNG")
            self._bullet(body, self.api_error_msg, bg, OVERDUE_ROW_FG, STATUS_BAD)
            self._bullet(body, "Mở Settings → Làm mới dữ liệu để thử lại.", bg, OVERDUE_ROW_FG, STATUS_BAD,
                         font=(FONT_FAMILY, 9))
            return

        if in_session:
            self._render_door_open()
        elif self.workflow_state == self.STATE_SELECT_CABINET:
            self._render_select_cabinet()
        else:
            self._render_scan_card()

    def _render_door_alarm(self):
        """Cửa mở khi chưa có phiên hợp lệ: giữ nguyên cảnh báo ĐỎ cho tới khi nhận tín hiệu cửa đóng."""
        bg = PENDING_BG
        body, _ = self._notice_frame(bg, bg, WHITE, WHITE, title="CẢNH BÁO", symbol="alarm")
        tk.Label(body, text="Cửa tủ đang MỞ khi chưa quẹt thẻ!", font=(FONT_FAMILY, 12, "bold"),
                 bg=bg, fg=WHITE, anchor="w", justify="left",
                 wraplength=RIGHT_PANEL_WIDTH - 40).pack(fill=tk.X)
        tk.Label(body, text="Đã ghi log. Vui lòng đóng cửa tủ ngay.", font=(FONT_FAMILY, 10),
                 bg=bg, fg=WHITE, anchor="w", justify="left",
                 wraplength=RIGHT_PANEL_WIDTH - 40).pack(fill=tk.X, pady=(4, 0))

    def _render_select_cabinet(self):
        bg = NOTICE_BG
        body, _ = self._notice_frame(bg, NOTICE_BORDER, NOTICE_HEAD_FG, NOTICE_ICON)
        self._bullet(body, "Vui lòng chọn tủ thiết bị:", bg, NOTICE_TEXT_FG, NOTICE_ICON)
        cab_row = tk.Frame(body, bg=bg)
        cab_row.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        for cab in self.cabinets_list:
            cab_name = cab.get("Cabinet")
            if not cab_name:
                continue
            tk.Button(
                cab_row, text=f"{cab_name}\n({cab.get('TotalEquipment', 0)} thiết bị)",
                font=(FONT_FAMILY, 10, "bold"), bg=CABINET_BTN_BG, fg=WHITE, bd=0,
                activebackground="#4338ca", activeforeground=WHITE, relief=tk.FLAT, cursor="hand2",
                command=lambda name=cab_name: self.on_select_cabinet(name)
            ).pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=3)

    def _render_scan_card(self):
        bg = NOTICE_BG
        body, _ = self._notice_frame(bg, NOTICE_BORDER, NOTICE_HEAD_FG, NOTICE_ICON)
        if self.verifying_card:
            self._bullet(body, "Đang xác thực thẻ nhân viên...", bg, NOTICE_TEXT_FG, NOTICE_ICON)
            return
        if self._last_phien_errors:
            who, errors = self._last_phien_errors
            self._bullet(body, f"Phiên trước ({who}): {', '.join(errors)}", bg, OVERDUE_ROW_FG, STATUS_BAD)
        if self.anomalies:
            bad = ", ".join(sorted(self.anomalies, key=_sensor_sort_key))
            self._bullet(body, f"Ô [{bad}] lệch với dữ liệu — báo PIC kiểm tra.",
                         bg, OVERDUE_ROW_FG, STATUS_BAD)
        self._bullet(body, "Quẹt thẻ nhân viên để mở tủ.", bg, NOTICE_TEXT_FG, NOTICE_ICON)
        self._bullet(body, "Mượn: lấy ra rồi quẹt thiết bị. Trả: quẹt thiết bị rồi đặt vào ô.", bg,
                     NOTICE_TEXT_FG, NOTICE_ICON)
        self._bullet(body, "Đóng cửa tủ sau khi hoàn tất.", bg, NOTICE_TEXT_FG, NOTICE_ICON)

    def _render_door_open(self):
        if self.session.late_scan:
            self._render_late_scan()
            return
        if self.session.door_not_closed:
            self._render_door_not_closed()
            return
        alert = bool(self.pending)
        bg = OVERDUE_ROW_BG if alert else NOTICE_BG
        border = ALERT_BORDER if alert else NOTICE_BORDER
        text_fg = OVERDUE_ROW_FG if alert else NOTICE_TEXT_FG
        dot = STATUS_BAD if alert else NOTICE_ICON
        user = self.current_user or {}

        body, head = self._notice_frame(bg, border, OVERDUE_ROW_FG if alert else NOTICE_HEAD_FG, dot)
        tk.Button(
            head, text="✔ HOÀN TẤT", font=(FONT_FAMILY, 10, "bold"), bg=PRIMARY_BLUE, fg=WHITE, bd=0,
            activebackground=ACCENT_BLUE, activeforeground=WHITE,
            relief=tk.FLAT, padx=10, pady=5, cursor="hand2", command=self.request_finish
        ).pack(side=tk.RIGHT)

        tk.Label(
            body, text=f"{user.get('code', 'N/A')} - {user.get('name', 'N/A')} ({user.get('dept', 'N/A')})"
                       f"  •  Đang mượn: {self.user_borrowed_count}",
            font=(FONT_FAMILY, 9, "bold"), bg=bg, fg=ACCENT_BLUE, anchor="w"
        ).pack(fill=tk.X, pady=(0, 2))

        if alert:
            instruction = f"Ô [{self._pending_text()}] ĐANG CHỜ QUẸT THIẾT BỊ!"
        else:
            instruction = ("MƯỢN: lấy thiết bị ra rồi quẹt thiết bị.  TRẢ: quẹt thiết bị, đặt vào ô MÀU CAM "
                           "rồi mới quẹt thiết bị tiếp theo.")
        self.lbl_door_instruction = self._bullet(body, instruction, bg, text_fg, dot)
        self._bullet(body, "Đóng cửa tủ sau khi mượn / trả để kết thúc phiên.", bg, text_fg, dot)

    def _render_late_scan(self):
        """Cửa đã đóng mà còn Ô "Đã lấy" chưa quẹt: đếm ngược thời gian quẹt bù."""
        bg = OVERDUE_ROW_BG
        user = self.current_user or {}
        body, _ = self._notice_frame(bg, ALERT_BORDER, OVERDUE_ROW_FG, STATUS_BAD, title="QUẸT BÙ")
        tk.Label(body, text=f"{user.get('code', 'N/A')} - {user.get('name', 'N/A')} ({user.get('dept', 'N/A')})",
                 font=(FONT_FAMILY, 9, "bold"), bg=bg, fg=ACCENT_BLUE, anchor="w").pack(fill=tk.X, pady=(0, 2))
        left = self.session.late_scan_left_s
        self.lbl_door_instruction = self._bullet(
            body, f"Cửa đã đóng. Ô [{', '.join(self.session.taken_unscanned())}] đã lấy mà chưa quẹt!", bg, OVERDUE_ROW_FG, STATUS_BAD)
        self._bullet(body, f"Quẹt thiết bị trong {left // 60}:{left % 60:02d}, nếu không sẽ ghi lỗi Taken without scan.",
                     bg, OVERDUE_ROW_FG, STATUS_BAD)

    def _render_door_not_closed(self):
        """Cửa mở quá mốc trong Phiên: cảnh báo đỏ giữ tới khi Phiên kết thúc (Phiên vẫn thao tác được)."""
        bg = PENDING_BG
        user = self.current_user or {}
        body, head = self._notice_frame(bg, bg, WHITE, WHITE, title="Door not closed", symbol="alarm")
        tk.Button(
            head, text="✔ HOÀN TẤT", font=(FONT_FAMILY, 10, "bold"), bg=PRIMARY_BLUE, fg=WHITE, bd=0,
            activebackground=ACCENT_BLUE, activeforeground=WHITE,
            relief=tk.FLAT, padx=10, pady=5, cursor="hand2", command=self.request_finish
        ).pack(side=tk.RIGHT)
        tk.Label(body, text=f"Cửa tủ mở quá {_door_limit_minutes()} phút! Vui lòng đóng cửa ngay.",
                 font=(FONT_FAMILY, 12, "bold"), bg=bg, fg=WHITE, anchor="w", justify="left",
                 wraplength=RIGHT_PANEL_WIDTH - 40).pack(fill=tk.X)
        tk.Label(body, text=f"{user.get('code', 'N/A')} - {user.get('name', 'N/A')}  •  Vẫn mượn / trả được, "
                            f"lỗi đã được ghi.", font=(FONT_FAMILY, 9), bg=bg, fg=WHITE, anchor="w", justify="left",
                 wraplength=RIGHT_PANEL_WIDTH - 40).pack(fill=tk.X, pady=(4, 0))
        self.lbl_door_instruction = None

    # ================================================================ lưới thiết bị (Cabinet Layout)
    def _cell_state(self, item):
        """Một hàm duy nhất quyết định trạng thái hiển thị của ô (thứ tự ưu tiên xem CELL_STYLES)."""
        sensor = item.get("sensor", "")
        if item.get("id") in self.session.awaiting_put:
            return CELL_GUIDE
        if sensor and sensor in self.pending:
            return CELL_MISMATCH
        if sensor and sensor in self.anomalies:
            return CELL_ANOMALY
        return CELL_BORROWED if item.get("status") == "borrowed" else CELL_AVAILABLE

    def _sensor_text(self, sensor):
        """Tên cảm biến + giá trị đã lọc. ■ có thiết bị, □ trống, ? chưa có tín hiệu."""
        if not sensor:
            return "–"
        value = self.session.sensor_value(sensor)
        mark = "?" if value is None else ("■" if value == 1 else "□")
        return f"{sensor} {mark}"

    def _paint_card(self, card):
        item = card["data"]
        state = self._cell_state(item)
        # Không ghi chữ trạng thái (Available / NG ...) - chỉ dùng màu ô. Dòng phụ chỉ còn cảm biến (VD "S1 ■")
        sub = self._sensor_text(item.get("sensor", ""))
        sig = (state, sub, item.get("name"))
        if card.get("sig") != sig:   # chỉ vẽ lại khi thật sự đổi -> không giật màn hình
            card["sig"] = sig
            card["state"] = state
            card["sub"] = sub
            card["blink"] = CELL_STYLES[state]["blink"]
            self._draw_cell(card)
        self._apply_border(card)

    def _on_cell_configure(self, card, event):
        if (event.width, event.height) != (card.get("w"), card.get("h")):
            card["w"], card["h"] = event.width, event.height
            self._draw_cell(card)
            self._apply_border(card)

    def _draw_cell(self, card):
        """Ô bo góc: icon loại thiết bị + tên + chấm trạng thái góc phải.
        Tự đổi kiểu theo hình dạng ô: ô ĐỨNG (laptop tầng 4) / ô THẤP (3 tai nghe chồng dọc) / ô thường."""
        cv, w, h = card["canvas"], card.get("w"), card.get("h")
        if not w or not h or "state" not in card:
            return   # chưa có kích thước -> <Configure> sẽ vẽ
        style = CELL_STYLES[card["state"]]
        fill, border, fg, dot = style["colors"]
        cv.delete("all")
        ui_icons.rrect(cv, 2, 2, w - 2, h - 2, 9, fill=fill, outline=border, width=2, tags="frame")
        r = 4
        cv.create_oval(w - 9 - 2 * r, 7, w - 9, 7 + 2 * r, fill=dot, outline=border if dot == fill else dot)

        label = card.get("label") or card["data"].get("name", "N/A")
        sub = card.get("sub", "")
        if h > w * 1.15:
            # Ô đứng: icon trên, tên + cảm biến căn giữa bên dưới
            isz = max(14, min(w - 18, 30))
            # Tên không vừa 1 dòng -> tách 2 dòng ("Laptop" / "2")
            lines = [label]
            if self._cell_font.measure(label) > w - 8 and " " in label:
                lines = label.rsplit(" ", 1)
            iy = h / 2 - 8 - 7 * len(lines)
            ui_icons.draw_device(cv, card["kind"], w / 2, iy, isz, fg, fill)
            y = iy + isz / 2 + 11
            for line in lines:
                f = self._cell_font if self._cell_font.measure(line) <= w - 8 else self._cell_small_font
                cv.create_text(w / 2, y, text=self._fit_text(line, f, w - 8), font=f, fill=fg)
                y += 14
            if sub:
                cv.create_text(w / 2, y + 1, text=self._fit_text(sub, self._cell_sub_font, w - 8),
                               font=self._cell_sub_font, fill=fg)
            return

        compact = h < 36
        isz = max(12, min(h - (12 if compact else 18), 20))
        ix = 6 + isz / 2
        ui_icons.draw_device(cv, card["kind"], ix, h / 2, isz, fg, fill)
        tx = ix + isz / 2 + 5
        max_w = w - tx - 15
        name = self._fit_text(label, self._cell_font, max_w)
        if compact:
            # Ô thấp: 1 dòng, cảm biến đặt bên phải nếu còn chỗ
            cv.create_text(tx, h / 2, text=name, anchor="w", font=self._cell_font, fill=fg)
            if sub and self._cell_font.measure(name) + self._cell_sub_font.measure(sub) + 8 <= max_w:
                cv.create_text(w - 20, h / 2 + 1, text=sub, anchor="e", font=self._cell_sub_font, fill=fg)
        elif sub:
            cv.create_text(tx, h / 2 - 7, text=name, anchor="w", font=self._cell_font, fill=fg)
            cv.create_text(tx, h / 2 + 8, text=self._fit_text(sub, self._cell_sub_font, max_w + 12),
                           anchor="w", font=self._cell_sub_font, fill=fg)
        else:
            cv.create_text(tx, h / 2, text=name, anchor="w", font=self._cell_font, fill=fg)

    def _draw_empty_slot(self, cv, slot, event):
        """Ô có trong sơ đồ nhưng DB chưa có thiết bị: viền nét đứt, chữ xám."""
        w, h = event.width, event.height
        cv.delete("all")
        cv.create_rectangle(3, 3, w - 3, h - 3, outline=EMPTY_SLOT_FG, dash=(4, 3), fill=EMPTY_SLOT_BG)
        if h > w * 1.15:
            ui_icons.draw_device(cv, slot.kind, w / 2, h / 2 - 10, max(12, min(w - 20, 24)), EMPTY_SLOT_FG,
                                 EMPTY_SLOT_BG)
            cv.create_text(w / 2, h / 2 + 14, text=self._fit_text(slot.label, self._cell_sub_font, w - 8),
                           font=self._cell_sub_font, fill=EMPTY_SLOT_FG)
        else:
            isz = max(12, min(h - 14, 20))
            ui_icons.draw_device(cv, slot.kind, 8 + isz / 2, h / 2, isz, EMPTY_SLOT_FG, EMPTY_SLOT_BG)
            cv.create_text(16 + isz, h / 2, anchor="w", font=self._cell_sub_font, fill=EMPTY_SLOT_FG,
                           text=self._fit_text(f"{slot.label} (trống)", self._cell_sub_font, w - isz - 24))

    @staticmethod
    def _fit_text(text, font, max_px):
        text = str(text)
        if max_px <= 0 or font.measure(text) <= max_px:
            return text
        while text and font.measure(text + "…") > max_px:
            text = text[:-1]
        return text + "…"

    def _apply_border(self, card):
        if "state" not in card:
            return
        color = CELL_STYLES[card["state"]]["colors"][1]
        if card.get("blink") and not self._blink_on:
            color = BLINK_ALT_BORDER
        card["canvas"].itemconfig("frame", outline=color)

    def _blink_loop(self):
        """1 vòng after() chung cho mọi ô nhấp nháy (không tạo timer riêng từng ô)."""
        self._blink_on = not self._blink_on
        for card in self._card_list:
            if card.get("blink"):
                self._apply_border(card)
        if self._door_open_too_long():
            # Mở quá lâu: icon nhấp nháy, chữ đổi qua lại "Đang mở" (cam) / "Mở quá lâu" (đỏ)
            self.header.itemconfig("door_icon", state="normal" if self._blink_on else "hidden")
            self.header.itemconfig("door_text", text="Đang mở" if self._blink_on else "Mở quá lâu",
                                   fill="#fb923c" if self._blink_on else "#f87171")
        self.root.after(BLINK_MS, self._blink_loop)

    def _repaint_all_cards(self):
        for card in self._card_list:
            self._paint_card(card)

    @staticmethod
    def _ordered_layers(items):
        """[(tên tầng, [item...]), ...] theo tầng rồi theo số cảm biến - thứ tự cố định để so bố cục."""
        layers = {}
        for item in items:
            key = (item.get("layer_no", 999), item.get("layer", "LAYER ?"))
            layers.setdefault(key, []).append(item)
        return [(name, sorted(its, key=lambda it: (_sensor_sort_key(it.get("sensor")), it.get("name", ""))))
                for (_, name), its in sorted(layers.items())]

    @staticmethod
    def _layer_info(items):
        """(loại thiết bị chủ đạo -> icon, tên nhóm) của 1 tầng. VD ('headset', 'Headset'), ('laptop', 'Laptop & Others')."""
        kinds = [ui_icons.device_kind(it) for it in items]
        if not kinds:
            return "box", ui_icons.KIND_TITLES["box"]
        kind, n = Counter(kinds).most_common(1)[0]   # hòa -> loại xuất hiện trước
        title = ui_icons.KIND_TITLES.get(kind, "Equipment")
        if n < len(kinds) * 0.75:
            title = f"{title} & Others"
        return kind, LAYER_TITLES.get(items[0].get("layer_no"), title)

    def _clear_grid(self):
        for widget in self.left_panel.winfo_children():
            widget.destroy()
        self._card_list = []
        self._grid_sig = None
        self.cards.clear()
        self.sensor_cards.clear()

    def _index_cards(self):
        self.cards.clear()
        self.sensor_cards.clear()
        for card in self._card_list:
            item = card["data"]
            if item.get("id"):
                self.cards[item["id"]] = card
            sensor = item.get("sensor", "")
            if sensor:
                if sensor in self.sensor_cards:
                    print(f"⚠️ [DỮ LIỆU] Cảm biến {sensor} được gán cho nhiều thiết bị!")
                self.sensor_cards[sensor] = card

    def _layout_sections(self, items):
        """
        Ghép thiết bị DB vào sơ đồ tủ (cabinet_layout.py) theo mã controlNo.
        Trả về [(tên tầng, loại icon, tên nhóm, [(slot, item hoặc None)...], số hàng con, có phải tầng phụ)].
        Thiết bị không có trong sơ đồ -> tự xếp thành tầng phụ theo trường Layer của DB.
        """
        by_ctrl = {}
        for it in items:
            by_ctrl.setdefault(norm_control_no(it.get("name")), it)
        used = set()
        sections = []
        for layer in CABINET_LAYOUT:
            pairs = []
            for slot in layer["slots"]:
                item = by_ctrl.get(norm_control_no(slot.control_no))
                if item is not None:
                    used.add(id(item))
                pairs.append((slot, item))
            sections.append((f"LAYER {layer['layer']}", layer["kind"],
                             LAYER_TITLES.get(layer["layer"], layer["title"]), pairs, GRID_SUBROWS, False))

        rest = [it for it in items if id(it) not in used]
        cols = max(1, GRID_COLUMNS)
        span = GRID_SUBCOLS // cols
        for name, its in self._ordered_layers(rest):
            pairs = []
            for idx, it in enumerate(its):
                r, c = divmod(idx, cols)
                kind = ui_icons.device_kind(it)
                pairs.append((Slot(it.get("name"), it.get("name"), kind, r * 3, c * span, 3, span, ""), it))
            kind, title = self._layer_info(its)
            n_rows = (len(its) + cols - 1) // cols
            sections.append((f"{name}", kind, f"{title} (ngoài sơ đồ)", pairs, n_rows * 3, True))
        return sections

    def rebuild_device_and_lending_ui(self):
        """
        Nếu bố cục (ô / tag / cảm biến / tên) không đổi -> chỉ thay dữ liệu và tô lại màu tại chỗ.
        Trước đây mỗi lần refresh (sau MỌI giao dịch) đều hủy và vẽ lại toàn bộ lưới -> nháy trắng.
        """
        if self.api_error_msg or not self.items_data:
            self._clear_grid()
            msg = self.api_error_msg or self.api_warning_msg or "Tủ chưa có thiết bị"
            color = BORROW_FG if self.api_error_msg else NOTICE_TITLE_FG
            tk.Label(self.left_panel, text=f"⚠ {msg}", font=FONT_HEADER,
                     fg=color, bg=CARD_BG, wraplength=450).pack(expand=True)
            self._sync_devices()   # lưới trống -> logic Phiên cũng không còn thiết bị nào
        else:
            sections = self._layout_sections(self.items_data)
            placed = [(slot, it) for sec in sections for slot, it in sec[3] if it is not None]
            sig = tuple((slot, it.get("id"), it.get("sensor"), it.get("name")) for slot, it in placed)
            if sig == self._grid_sig and len(self._card_list) == len(placed):
                for card, (_, item) in zip(self._card_list, placed):
                    card["data"] = item
                self._index_cards()
            else:
                self._clear_grid()
                self._build_grid(sections)
                self._grid_sig = sig
            self._sync_devices()   # bỏ ô đỏ / ô lệch của cảm biến không còn gán thiết bị, tính lại các ô
            self._repaint_all_cards()

        self.update_borrowing_list()
        self.update_summary()

    def _build_grid(self, sections):
        """
        Mỗi tầng 1 khối: ô tên tầng (icon + LAYER n + nhóm) bên trái, sơ đồ ô bên phải.
        Sơ đồ là lưới GRID_SUBCOLS x n hàng con đều nhau; mỗi ô chiếm (rowspan x colspan) ô con
        -> vẽ được cả ô thường (2x3), ô đứng (laptop) và ô thấp (3 tai nghe chồng dọc) như bản vẽ.
        """
        unit_h = (CELL_HEIGHT + 4) / 3   # 1 hàng ô thường = 3 hàng con
        for i, (layer_name, kind, subtitle, pairs, n_subrows, _extra) in enumerate(sections):
            if i:
                tk.Frame(self.left_panel, bg=DIVIDER, height=1).pack(fill=tk.X, pady=3)
            row = tk.Frame(self.left_panel, bg=CARD_BG)
            row.pack(fill=tk.X)

            tile = tk.Frame(row, bg=LAYER_TILE_BG, width=84)
            tile.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 6), pady=2)
            tile.pack_propagate(False)
            inner = tk.Frame(tile, bg=LAYER_TILE_BG)
            inner.place(relx=0.5, rely=0.5, anchor="center")
            icon = tk.Canvas(inner, width=34, height=30, bg=LAYER_TILE_BG, highlightthickness=0)
            icon.pack()
            ui_icons.draw_device(icon, kind, 17, 15, 28, LAYER_TILE_FG, LAYER_TILE_BG)
            tk.Label(inner, text=layer_name, font=(FONT_FAMILY, 10, "bold"),
                     bg=LAYER_TILE_BG, fg=LAYER_TILE_FG).pack()
            tk.Label(inner, text=subtitle, font=(FONT_FAMILY, 8), bg=LAYER_TILE_BG, fg=TEXT_LIGHT,
                     wraplength=80, justify="center").pack()

            grid_f = tk.Frame(row, bg=CARD_BG, height=round(n_subrows * unit_h))
            grid_f.pack(side=tk.LEFT, fill=tk.X, expand=True)
            grid_f.grid_propagate(False)
            for c in range(GRID_SUBCOLS):
                grid_f.columnconfigure(c, weight=1, uniform="subcol")
            for r in range(n_subrows):
                grid_f.rowconfigure(r, weight=1, uniform="subrow")

            for slot, item in pairs:
                cv = tk.Canvas(grid_f, width=1, height=1, bg=CARD_BG, highlightthickness=0)
                cv.grid(row=slot.row, column=slot.col, rowspan=slot.rowspan, columnspan=slot.colspan,
                        padx=2, pady=2, sticky="nsew")
                if item is None:
                    cv.bind("<Configure>", lambda e, c=cv, s=slot: self._draw_empty_slot(c, s, e))
                    continue
                card = {"canvas": cv, "data": item, "kind": slot.kind or ui_icons.device_kind(item),
                        "label": slot.label}
                cv.bind("<Configure>", lambda e, cd=card: self._on_cell_configure(cd, e))
                self._card_list.append(card)
        self._index_cards()

    # ================================================================ khung chung
    @staticmethod
    def _card(parent):
        return tk.Frame(parent, bg=CARD_BG, highlightthickness=1,
                        highlightbackground=CARD_BORDER, highlightcolor=CARD_BORDER)

    @staticmethod
    def _legend_item(parent, color, border, text):
        f = tk.Frame(parent, bg=CARD_BG)
        cv = tk.Canvas(f, width=14, height=14, bg=CARD_BG, highlightthickness=0)
        cv.pack(side=tk.LEFT)
        cv.create_oval(1, 1, 13, 13, fill=color, outline=border, width=2)
        tk.Label(f, text=text, font=(FONT_FAMILY, 8), bg=CARD_BG, fg=TEXT_MAIN).pack(side=tk.LEFT, padx=(4, 0))
        return f

    def create_layout_card(self, parent):
        card = self._card(parent)
        card.pack(fill=tk.BOTH, expand=True)

        head = tk.Frame(card, bg=CARD_BG)
        head.pack(fill=tk.X, padx=12, pady=(8, 6))
        logo = tk.Canvas(head, width=30, height=30, bg=CARD_BG, highlightthickness=0)
        logo.pack(side=tk.LEFT, anchor="n", pady=(2, 0))
        ui_icons.draw_logo(logo, 15, 15, 28)
        titles = tk.Frame(head, bg=CARD_BG)
        titles.pack(side=tk.LEFT, padx=(8, 0))
        tk.Label(titles, text="Cabinet Layout", font=FONT_CARD_TITLE, bg=CARD_BG, fg=PRIMARY_BLUE).pack(anchor="w")
        self.lbl_layout_subtitle = tk.Label(titles, text="Real-time device status", font=(FONT_FAMILY, 8),
                                            bg=CARD_BG, fg=ACCENT_BLUE)
        self.lbl_layout_subtitle.pack(anchor="w")

        # Chú thích các trạng thái (lấy thẳng từ CELL_STYLES -> luôn khớp màu ô), 2 hàng x 2
        legend = tk.Frame(head, bg=CARD_BG)
        legend.pack(side=tk.RIGHT)
        for i, state in enumerate(LEGEND_ORDER):
            style = CELL_STYLES[state]
            r, c = divmod(i, 2)
            self._legend_item(legend, style["colors"][0], style["colors"][1], style["legend"]).grid(
                row=r, column=c, sticky="w", padx=(10, 0), pady=1)

        self.left_panel = tk.Frame(card, bg=CARD_BG)
        self.left_panel.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 8))

    def _card_head(self, card, badge, title, right_text=None):
        head = tk.Frame(card, bg=CARD_BG)
        head.pack(fill=tk.X, padx=10, pady=(8, 6))
        cv = tk.Canvas(head, width=28, height=28, bg=CARD_BG, highlightthickness=0)
        cv.pack(side=tk.LEFT)
        ui_icons.draw_badge(cv, badge, 14, 14, 26, PRIMARY_BLUE)
        tk.Label(head, text=title, font=FONT_CARD_TITLE, bg=CARD_BG, fg=TEXT_MAIN).pack(side=tk.LEFT, padx=(8, 0))
        if right_text:
            tk.Label(head, text=right_text, font=(FONT_FAMILY, 8), bg=CARD_BG,
                     fg=TEXT_LIGHT).pack(side=tk.RIGHT, anchor="s")
        return head

    # ================================================================ Overview (phải, trên)
    def create_overview(self, parent):
        card = self._card(parent)
        card.pack(fill=tk.X)
        self._card_head(card, "info", "Overview", "Device status summary")

        tiles = tk.Frame(card, bg=CARD_BG)
        tiles.pack(fill=tk.X, padx=8, pady=(0, 10))
        self.summary_vars = {}
        for i, (key, title, colors, icon) in enumerate((
            ("Total", "TOTAL", STAT_TOTAL, "total"),
            ("Available", "AVAILABLE", STAT_AVAILABLE, "available"),
            ("Borrowed", "BORROWED", STAT_BORROWED, "borrowed"),
            ("Overdue", "OVERDUE", STAT_OVERDUE, "overdue"),
        )):
            bg, title_fg, num_fg, icon_fg = colors
            tiles.columnconfigure(i, weight=1, uniform="stat")
            tile = tk.Frame(tiles, bg=bg, height=66)
            tile.grid(row=0, column=i, sticky="nsew", padx=3)
            tile.pack_propagate(False)
            tk.Label(tile, text=title, font=(FONT_FAMILY, 8, "bold"), bg=bg, fg=title_fg).pack(anchor="w", padx=6,
                                                                                                pady=(6, 0))
            bottom = tk.Frame(tile, bg=bg)
            bottom.pack(fill=tk.X, padx=(6, 4))
            self.summary_vars[key] = tk.StringVar(value="0")
            tk.Label(bottom, textvariable=self.summary_vars[key], font=(FONT_FAMILY, 20, "bold"),
                     bg=bg, fg=num_fg).pack(side=tk.LEFT)
            cv = tk.Canvas(bottom, width=26, height=26, bg=bg, highlightthickness=0)
            cv.pack(side=tk.RIGHT)
            ui_icons.draw_stat_icon(cv, icon, 13, 13, 22, icon_fg, bg)

    def update_summary(self):
        if not self.summary_vars:
            return
        self.summary_vars["Total"].set(str(len(self.items_data)))
        self.summary_vars["Available"].set(str(sum(1 for i in self.items_data if i.get("status") == "available")))
        self.summary_vars["Borrowed"].set(str(sum(1 for i in self.items_data if i.get("status") == "borrowed")))
        self.summary_vars["Overdue"].set(str(sum(1 for r in self._lending_rows() if r["overdue"])))

    # ================================================================ danh sách mượn (phải, giữa)
    def _lending_rows(self):
        """Bản ghi đang mượn đã chuẩn hóa; quá hạn lên đầu, rồi mới mượn trước."""
        now = datetime.now()
        rows = []
        for rec in self.lending_data:
            borrow = _parse_dt(rec.get("LENDING_requestDate"))
            due = _due_time(rec, borrow)
            control_no = str(rec.get("controlNo") or rec.get("NameOf_Equipment") or "N/A")
            rows.append({
                "control_no": control_no,
                "device": display_name(control_no),   # 'ENG-00060' -> 'Headset 2' theo sơ đồ tủ
                "employee": _employee_name(rec, self._employee_names),
                "dept": str(rec.get("LENDING_requestDept") or "N/A"),
                "borrow": borrow,
                "borrow_text": _fmt_dt(borrow) or _fmt_time(rec.get("LENDING_requestDate")) or "-",
                "due_text": _fmt_dt(due) or "-",
                "overdue": due is not None and now > due,
            })
        rows.sort(key=lambda r: (not r["overdue"], -(r["borrow"].timestamp() if r["borrow"] else 0)))
        return rows

    def create_borrowing_list(self, parent):
        """Dựng khung 1 lần; dữ liệu cập nhật qua update_borrowing_list()."""
        card = self._card(parent)
        card.pack(fill=tk.BOTH, expand=True, pady=8)
        head = self._card_head(card, "list", "Current Borrowing List")
        self.lbl_view_all = tk.Label(head, text="View All  →", font=(FONT_FAMILY, 9, "underline"),
                                     bg=CARD_BG, fg=ACCENT_BLUE, cursor="hand2")
        self.lbl_view_all.pack(side=tk.RIGHT)
        self.lbl_view_all.bind("<Button-1>", lambda e: self.show_all_borrowings())

        self.lbl_lending_warning = tk.Label(card, text="", font=(FONT_FAMILY, 8, "bold"),
                                            bg=CARD_BG, fg=NOTICE_TITLE_FG, wraplength=RIGHT_PANEL_WIDTH - 30,
                                            justify="left")
        self._table_frame = tk.Frame(card, bg=CARD_BG)
        self._table_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        self._table_row(self._table_frame, [c[0] for c in LIST_COLUMNS], bg=CARD_BG,
                        font=self._table_head_font, fg=TEXT_MAIN, height=22)
        tk.Frame(self._table_frame, bg=DIVIDER, height=1).pack(fill=tk.X)
        self._list_body = tk.Frame(self._table_frame, bg=CARD_BG)
        self._list_body.pack(fill=tk.BOTH, expand=True)

    def _table_row(self, parent, values, bg, font, fg, height=24):
        """1 dòng bảng: mỗi cột là 1 khung cố định chiều rộng -> các dòng luôn thẳng cột."""
        row = tk.Frame(parent, bg=bg)
        row.pack(fill=tk.X)
        for (name, width, anchor), value in zip(LIST_COLUMNS, values):
            cell = tk.Frame(row, bg=bg, width=width, height=height)
            cell.pack(side=tk.LEFT)
            cell.pack_propagate(False)
            f = self._table_small_font if name in TIME_COLUMNS or font is self._table_head_font else font
            if name == "Employee" and font is not self._table_head_font \
                    and f.measure(str(value)) > width - 3:
                value = _short_name(value)   # tên quá dài -> 'Nguyễn T. A'
            text = self._fit_text(value, f, width - 3)
            tk.Label(cell, text=text, font=f, bg=bg, fg=fg, anchor=anchor, padx=0).pack(fill=tk.BOTH, expand=True)
        return row

    def update_borrowing_list(self):
        warning = self.api_warning_msg if self.items_data else ""
        if warning:
            self.lbl_lending_warning.config(text=f"⚠ {warning}")
            if not self.lbl_lending_warning.winfo_ismapped():
                self.lbl_lending_warning.pack(anchor="w", padx=10, before=self._table_frame)
        else:
            self.lbl_lending_warning.pack_forget()

        for w in self._list_body.winfo_children():
            w.destroy()
        rows = self._lending_rows()
        if not rows:
            tk.Label(self._list_body, text="Không có thiết bị nào đang được mượn.", font=(FONT_FAMILY, 9),
                     bg=CARD_BG, fg=TEXT_LIGHT).pack(pady=14)
            return

        font = self._table_font
        for idx, r in enumerate(rows[:BORROW_LIST_ROWS], start=1):
            bg = OVERDUE_ROW_BG if r["overdue"] else CARD_BG
            values = (idx, r["device"], r["employee"], r["dept"], r["borrow_text"], r["due_text"])
            row = self._table_row(self._list_body, values, bg=bg, font=font,
                                  fg=OVERDUE_ROW_FG if r["overdue"] else TEXT_MAIN)
            if not r["overdue"]:
                tk.Frame(self._list_body, bg=DIVIDER, height=1).pack(fill=tk.X, after=row)
        if len(rows) > BORROW_LIST_ROWS:
            more = tk.Label(self._list_body, text=f"+ {len(rows) - BORROW_LIST_ROWS} thiết bị khác — bấm View All",
                            font=(FONT_FAMILY, 8, "italic"), bg=CARD_BG, fg=ACCENT_BLUE, cursor="hand2")
            more.pack(anchor="w", padx=6, pady=(3, 0))
            more.bind("<Button-1>", lambda e: self.show_all_borrowings())

    # ================================================================ cửa sổ nổi (View All / Settings)
    def _open_overlay(self, kind, title, width, height):
        self._close_overlay()
        frame = tk.Frame(self.root, bg=CARD_BG, highlightthickness=2,
                         highlightbackground=PRIMARY_BLUE, highlightcolor=PRIMARY_BLUE)
        frame.place(relx=0.5, rely=0.5, anchor="center", width=width, height=height)
        head = tk.Frame(frame, bg=CARD_BG)
        head.pack(fill=tk.X, padx=14, pady=(10, 6))
        tk.Label(head, text=title, font=FONT_CARD_TITLE, bg=CARD_BG, fg=PRIMARY_BLUE).pack(side=tk.LEFT)
        tk.Button(head, text="✕  ĐÓNG", font=FONT_BOLD, bg=CANCEL_BTN_BG, fg=WHITE, bd=0, relief=tk.FLAT,
                  activebackground=TEXT_LIGHT, activeforeground=WHITE, padx=10, pady=4, cursor="hand2",
                  command=self._close_overlay).pack(side=tk.RIGHT)
        body = tk.Frame(frame, bg=CARD_BG)
        body.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 12))
        frame.lift()
        self._overlay, self._overlay_kind = frame, kind
        self._overlay_timer = self.root.after(OVERLAY_TIMEOUT_MS, self._close_overlay)
        return body

    def _close_overlay(self):
        if self._overlay_timer is not None:
            try:
                self.root.after_cancel(self._overlay_timer)
            except Exception:
                pass
            self._overlay_timer = None
        if self._overlay is not None:
            self._overlay.destroy()
        self._overlay = self._overlay_kind = None
        self.btn_refresh = None
        self._settings_status = None

    def show_all_borrowings(self):
        body = self._open_overlay("borrowings", "Current Borrowing List", 900, 470)
        frame = tk.Frame(body, bg=CARD_BG)
        frame.pack(fill=tk.BOTH, expand=True)
        cols = [c[0] for c in LIST_COLUMNS]
        tree = ttk.Treeview(frame, columns=cols, show="headings")
        scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        for name, width, anchor in LIST_COLUMNS:
            tree.heading(name, text=name)
            tree.column(name, width={"#": 40, "Device": 220, "Employee": 260, "Dept": 80}.get(name, 130),
                        anchor="center" if anchor == "center" else "w")
        tree.tag_configure("overdue", background=OVERDUE_ROW_BG, foreground=OVERDUE_ROW_FG)
        for idx, r in enumerate(self._lending_rows(), start=1):
            tree.insert("", tk.END, tags=("overdue",) if r["overdue"] else (), values=(
                idx, r["device"] if r["device"] == r["control_no"] else f"{r['device']} ({r['control_no']})",
                r["employee"], r["dept"], r["borrow_text"], r["due_text"]))
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

    def show_settings(self):
        body = self._open_overlay("settings", "Settings", 470, 330)
        self._settings_status = tk.Frame(body, bg=CARD_BG)
        self._settings_status.pack(fill=tk.BOTH, expand=True)
        self._render_settings_status()

        btns = tk.Frame(body, bg=CARD_BG)
        btns.pack(fill=tk.X, side=tk.BOTTOM, pady=(8, 0))
        btn_style = dict(font=FONT_BOLD, fg=WHITE, bd=0, relief=tk.FLAT, padx=10, pady=8, cursor="hand2",
                         activeforeground=WHITE)
        self.btn_refresh = tk.Button(btns, text="↻ LÀM MỚI", bg=REFRESH_BG, activebackground=ACCENT_BLUE,
                                     command=self._on_refresh_clicked, **btn_style)
        self.btn_refresh.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._sync_refresh_btn()
        if len([c for c in self.cabinets_list if c.get("Cabinet")]) > 1 \
                and not self.session.in_session:
            tk.Button(btns, text="ĐỔI TỦ", bg=CABINET_BTN_BG, activebackground="#4338ca",
                      command=self._on_change_cabinet, **btn_style).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        if SHOW_EXIT_BUTTON or DEBUG_MODE:
            tk.Button(btns, text="✖ THOÁT", bg=EXIT_BG, activebackground=BORROW_FG,
                      command=self.exit_app, **btn_style).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

    def _on_change_cabinet(self):
        self._close_overlay()
        if not self.session.in_session:
            self.workflow_state = self.STATE_SELECT_CABINET
            self.render_action_panel()

    def _render_settings_status(self):
        frame = self._settings_status
        if frame is None or not frame.winfo_exists():
            return
        for w in frame.winfo_children():
            w.destroy()

        def ok(flag, on="Online", off="Offline"):
            return (STATUS_OK, on) if flag else (STATUS_BAD, off)

        door = {None: (TEXT_LIGHT, "Chưa rõ"), True: (STATUS_WARN, "Đang mở"), False: (STATUS_OK, "Đã đóng")}
        user = self.current_user or {}
        rows = (
            ("Đầu đọc UHF RFID", *ok(self.rfid_connected)),
            ("Đầu đọc thẻ (Wiegand)", *ok(self.wiegand_connected)),
            ("Arduino Mega", *ok(self.arduino_connected)),
            ("Cửa tủ", *door[self.door_open]),
            ("Server API", *ok(self.api_connected, "Connected", "Disconnected")),
            ("Tủ đang chọn", ACCENT_BLUE, self.selected_cabinet),
            ("Phiên hiện tại", ACCENT_BLUE, f"{user.get('code')} - {user.get('name')}" if user else "Không có"),
        )
        for label, color, value in rows:
            row = tk.Frame(frame, bg=CARD_BG)
            row.pack(fill=tk.X, pady=3)
            tk.Label(row, text=label, font=FONT_MAIN, bg=CARD_BG, fg=TEXT_LIGHT).pack(side=tk.LEFT)
            tk.Label(row, text=value, font=FONT_BOLD, bg=CARD_BG, fg=TEXT_MAIN).pack(side=tk.RIGHT)
            cv = tk.Canvas(row, width=12, height=12, bg=CARD_BG, highlightthickness=0)
            cv.pack(side=tk.RIGHT, padx=(0, 6))
            cv.create_oval(1, 1, 11, 11, fill=color, outline=color)

    def _sync_refresh_btn(self):
        if self.btn_refresh is not None and self.btn_refresh.winfo_exists():
            if self.loading:
                self.btn_refresh.config(text="↻ ĐANG TẢI...", state=tk.DISABLED)
            else:
                self.btn_refresh.config(text="↻ LÀM MỚI", state=tk.NORMAL)

    # ================================================================ header / footer
    def create_header(self):
        self.header = tk.Canvas(self.root, height=HEADER_HEIGHT, bg=HEADER_BG_TOP, highlightthickness=0)
        self.header.pack(fill=tk.X, side=tk.TOP)
        self.header.bind("<Configure>", self._draw_header)
        self.header.tag_bind("settings", "<Button-1>", lambda e: self.show_settings())

    def _draw_header(self, event=None):
        c = self.header
        w, h = c.winfo_width(), HEADER_HEIGHT
        if w < 50:
            return
        c.delete("all")
        # Nền gradient ngang navy (đậm trái -> sáng hơn phải)
        steps = 32
        for i in range(steps):
            x0, x1 = w * i / steps, w * (i + 1) / steps + 1
            col = _blend(HEADER_BG_TOP, HEADER_BG_BOTTOM, i / (steps - 1))
            c.create_rectangle(x0, 0, x1, h, fill=col, outline=col)

        mid = h / 2
        ui_icons.draw_logo(c, 34, mid, 42)
        c.create_text(66, mid - 8, text="SMART CABINET", anchor="w", font=FONT_TITLE, fill=HEADER_FG)
        c.create_text(67, mid + 14, text="INTELLIGENT EQUIPMENT MANAGEMENT", anchor="w",
                      font=(FONT_FAMILY, 7, "bold"), fill=HEADER_FG)

        # Phải -> trái: Settings | trạng thái hệ thống | ngày giờ
        sx = w - 44
        c.create_rectangle(sx - 34, 0, w, h, fill="", outline="", tags="settings")
        ui_icons.draw_gear(c, sx, mid - 8, 22, HEADER_FG, _blend(HEADER_BG_TOP, HEADER_BG_BOTTOM, 1),
                           tags="settings")
        c.create_text(sx, mid + 14, text="Settings", font=(FONT_FAMILY, 8), fill=HEADER_FG, tags="settings")
        c.create_line(sx - 40, 10, sx - 40, h - 10, fill=HEADER_DIVIDER)

        st_x = sx - 40 - 200
        ui_icons.draw_status_dot(c, st_x + 10, mid, 18, STATUS_OK, "#bbf7d0")
        c.create_text(st_x + 28, mid - 8, text="", anchor="w", font=(FONT_FAMILY, 11, "bold"),
                      fill=STATUS_OK, tags="st_title")
        c.create_text(st_x + 28, mid + 11, text="", anchor="w", font=(FONT_FAMILY, 8),
                      fill=HEADER_FG_MUTED, tags="st_sub")
        c.create_line(st_x - 14, 10, st_x - 14, h - 10, fill=HEADER_DIVIDER)

        # Ô trạng thái cửa tủ (luôn hiện)
        dr_x = st_x - 14 - 124
        self._door_icon_pos = (dr_x + 14, mid)
        c.create_text(dr_x + 34, mid - 9, text="Cửa tủ", anchor="w", font=(FONT_FAMILY, 8),
                      fill=HEADER_FG_MUTED, tags="door_cap")
        c.create_text(dr_x + 34, mid + 9, text="", anchor="w", font=(FONT_FAMILY, 11, "bold"),
                      fill=HEADER_FG, tags="door_text")
        c.create_line(dr_x - 14, 10, dr_x - 14, h - 10, fill=HEADER_DIVIDER)

        ck_x = dr_x - 14 - 168
        ui_icons.draw_calendar(c, ck_x + 12, mid, 22, HEADER_FG)
        c.create_text(ck_x + 32, mid - 10, text="", anchor="w", font=(FONT_FAMILY, 8),
                      fill=HEADER_FG_MUTED, tags="clk_date")
        c.create_text(ck_x + 32, mid + 8, text="", anchor="w", font=(FONT_FAMILY, 14, "bold"),
                      fill=HEADER_FG, tags="clk_time")
        c.create_line(ck_x - 16, 10, ck_x - 16, h - 10, fill=HEADER_DIVIDER)

        self._apply_header_status()
        self._apply_header_door()
        self._apply_clock()

    def _apply_header_status(self):
        if not self._status_view:
            return
        level, title, sub = self._status_view
        dot, ring, text = {
            "ok": (STATUS_OK, "#bbf7d0", "#4ade80"),
            "warn": (STATUS_WARN, "#fde68a", "#fbbf24"),
            "bad": (STATUS_BAD, "#fecaca", "#f87171"),
        }[level]
        c = self.header
        c.itemconfig("dot", fill=dot, outline=dot)
        c.itemconfig("dot_ring", fill=ring, outline=ring)
        c.itemconfig("st_title", text=title, fill=text)
        c.itemconfig("st_sub", text=sub)

    def _door_view(self):
        """(chữ, màu, có mở không) của ô Cửa tủ trên header."""
        if self.door_open is None:
            return "Chưa rõ", "#cbd5e1", False
        if self.door_open:
            return "Đang mở", "#fb923c", True
        return "Đã đóng", "#4ade80", False

    def _door_open_too_long(self):
        return bool(self.door_open and self._door_opened_at is not None
                    and time.monotonic() - self._door_opened_at >= DOOR_OPEN_WARN_S)

    def _apply_header_door(self):
        pos = getattr(self, "_door_icon_pos", None)
        if pos is None:
            return
        text, color, is_open = self._door_view()
        c = self.header
        c.delete("door_icon")
        ui_icons.draw_door(c, pos[0], pos[1], 26, color, is_open, tags="door_icon")
        c.itemconfig("door_text", text=text, fill=color)

    def create_footer(self):
        footer = tk.Frame(self.root, bg=BG_COLOR, height=FOOTER_HEIGHT)
        footer.pack(fill=tk.X, side=tk.BOTTOM)
        footer.pack_propagate(False)
        tk.Frame(footer, bg=DIVIDER, height=1).pack(fill=tk.X, side=tk.TOP, padx=10)
        font = (FONT_FAMILY, 7)
        tk.Label(footer, text="   |   ".join(FOOTER_LEFT), font=font, bg=BG_COLOR,
                 fg=TEXT_LIGHT).pack(side=tk.LEFT, padx=14)
        tk.Label(footer, text=f"Version {APP_VERSION}   |   {FACTORY_NAME}   |   {FOOTER_SLOGAN}", font=font,
                 bg=BG_COLOR, fg=TEXT_LIGHT).pack(side=tk.RIGHT, padx=14)

    def _on_refresh_clicked(self):
        # Không bao giờ reset phiên đang mở; ngoài phiên thì quay về màn chờ như cũ
        self.refresh_api_data(reset_state=not self.session.in_session)

    def _apply_clock(self):
        now = datetime.now()
        self.header.itemconfig("clk_date", text=now.strftime("%b %d, %Y  •  %a"))
        self.header.itemconfig("clk_time", text=now.strftime("%H:%M:%S"))

    def update_clock(self):
        self._apply_clock()
        minute = datetime.now().strftime("%Y%m%d%H%M")
        if minute != self._last_minute:   # mỗi phút tính lại quá hạn
            if self._last_minute is not None:
                self.update_borrowing_list()
                self.update_summary()
            self._last_minute = minute
        self.root.after(1000, self.update_clock)

    # ================================================================ phím (chỉ khi DEBUG)
    def setup_bindings(self):
        if not DEBUG_MODE:
            return
        print("⚠️ DEBUG_MODE đang BẬT - phím test hoạt động. Tắt trước khi triển khai!")
        test_user = {"code": "TEST001", "name": "Test User", "dept": "TEST", "card_code": "TEST001"}
        self.root.bind("<Escape>", lambda e: self.exit_app())
        self.root.bind("<space>", lambda e: self.request_finish())
        self.root.bind("<F5>", lambda e: self._on_refresh_clicked())
        self.root.bind("1", lambda e: self._open_session(dict(test_user))
                       if not self.session.in_session and self.workflow_state == self.STATE_SCAN_CARD else None)
        self.root.bind("2", lambda e: self._on_sensor("S1", 0))
        self.root.bind("4", lambda e: self._on_sensor("S1", 1))
        self.root.bind("3", lambda e: self._on_uhf(self.sensor_cards["S1"]["data"]["id"]) if "S1" in self.sensor_cards else None)

    def exit_app(self):
        print("Đang thoát chương trình...")
        self.root.quit()