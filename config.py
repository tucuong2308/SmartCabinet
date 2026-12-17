import os

# --- CẤU HÌNH API & TỦ ---
# Đặt biến môi trường SMARTCABINET_API_BASE để trỏ sang server khác,
# VD server giả lập: SMARTCABINET_API_BASE=http://127.0.0.1:8099/api.smartcabinet
API_BASE = os.environ.get("SMARTCABINET_API_BASE", "http://10.0.108.10:99/api.smartcabinet").rstrip("/")
API_GET_URL = f"{API_BASE}/apiGet"
API_POST_URL = f"{API_BASE}/apiPost"
API_PUT_URL = f"{API_BASE}/apiPut"
API_TIMEOUT = 5               # giây
DEFAULT_CABINET_ID = "SmartCabinet1"

# --- CHẾ ĐỘ VẬN HÀNH ---
DEBUG_MODE = False            # True: bật phím test (1,2,3,4, Space, F5, Esc). LUÔN để False khi chạy thật!
SHOW_EXIT_BUTTON = True       # Nút EXIT trên header (kiosk thật nên để False)
# Cảm biến ô (S1..S30): luôn dùng. Thiết bị có "Sensor": null trong DB (không có Cảm biến ô) không quẹt được.
# Mã thẻ PIC (chuỗi): quẹt khi Phiên còn ô đỏ -> kết thúc Phiên, ô đỏ để lại kiểm tra (không ghi lỗi). VD: ["123456"]
ADMIN_CARD_CODES = []

# --- CẤU HÌNH THỜI GIAN PHIÊN (ms) ---
SESSION_TIMEOUT_MS = 30000    # Tự đóng phiên sau 30 giây không thao tác
PENDING_REMIND_MS = 10000     # Chu kỳ nhắc khi còn ô đỏ / cửa chưa đóng
# Sau khi gửi OPEN mà cửa không được mở trong khoảng này -> tự kết thúc phiên để quét thẻ lại được
# (Arduino tự khóa lại sau 30 s, UNLOCK_TIMEOUT_MS trong firmware; giá trị này là lưới an toàn phía Pi)
DOOR_UNLOCK_TIMEOUT_MS = 30000   # bằng thời gian giữ nhả của rim lock (RIM_LOCK_UNLOCK_TIMEOUT_S)
UI_POLL_MS = 50               # Chu kỳ GUI lấy sự kiện từ các luồng phần cứng

# --- LƯU TRẠNG THÁI & NHẬT KÝ ---
PENDING_STATE_FILE = "pending_state.json"   # Phiên đang mở (người, các lượt quẹt) để không mất khi app khởi động lại
AUDIT_LOG_FILE = "audit_log.jsonl"          # Nhật ký sự kiện (mở phiên, bất thường, giao dịch lỗi...)
EMPLOYEE_NAMES_FILE = "employee_names.json"  # Mã NV -> tên của người đã quẹt thẻ ở Tủ (hiện tên khi server không trả tên)
OUTBOX_FILE = "outbox.json"                 # Dòng lịch sử của các Phiên đã kết thúc, chưa gửi được lên server
OUTBOX_RETRY_MS = 60000                     # Gửi lại dòng lịch sử còn tồn sau mỗi khoảng này

# --- LỊCH SỬ MƯỢN / TRẢ ---
RETURN_VERIFIER = "175885"   # returnVerifier trên dòng Trả: mã người kiểm tra thiết bị (cố định)

# --- CẤU HÌNH PHẦN CỨNG (GPIO & SERIAL ARDUINO) ---
WIEGAND_GPIO_0 = 23
WIEGAND_GPIO_1 = 24
WIEGAND_CHECK_PARITY = True   # Kiểm tra parity khung Wiegand 26-bit

# Cảm biến cửa (reed) nối THẲNG vào GPIO Pi (số BCM). Danh sách rỗng [] = lấy cửa từ Arduino (DOOR=OPEN/CLOSED).
# Khi có chân ở đây, dòng DOOR=... từ Arduino bị BỎ QUA: chân 3/4 của Mega không còn nối reed nên
# Mega luôn báo DOOR=OPEN, nếu không bỏ qua thì nó ghi đè trạng thái thật từ Pi.
DOOR_GPIO_PINS = [17, 27]     # SỬA theo chân bạn đã đấu (reed nối giữa GPIO và GND, KHÔNG nối 5V)
DOOR_CLOSED_LEVEL = 0         # 0: reed thường mở (NO) – nam châm áp vào thì chân xuống LOW = đóng. Reed NC thì đặt 1
DOOR_DEBOUNCE_MS = 150
# Đèn báo cửa: cửa mở -> sáng; mở quá DOOR_LAMP_BLINK_AFTER_S giây -> nhấp nháy. None = không dùng đèn.
DOOR_LAMP_GPIO = 22
DOOR_LAMP_BLINK_AFTER_S = 120  # 2 phút
DOOR_LAMP_BLINK_PERIOD_S = 0.5 # một chu kỳ sáng + tắt
DOOR_LAMP_ACTIVE_LEVEL = 1     # 1: mức HIGH làm đèn sáng; module relay kích mức thấp thì đặt 0
# Khóa rim lock qua relay trên GPIO Pi, chạy SONG SONG với khóa của Mega (Pi vẫn gửi OPEN/CLOSED cho Mega).
# Không cần Arduino: mất Arduino thì tủ vẫn mở bằng rim lock.
# Quẹt thẻ hợp lệ -> nhả khóa, giữ tới khi cửa đóng (cả 2 reed DOOR_GPIO_PINS đều đóng).
# None = không dùng rim lock.
RIM_LOCK_GPIO = 18
RIM_LOCK_ACTIVE_LEVEL = 1      # 1: relay kích mức HIGH; module relay kích mức thấp thì đặt 0
RIM_LOCK_UNLOCK_TIMEOUT_S = 30 # nhả khóa mà không ai mở cửa trong N giây -> khóa lại
# Tủ còn lắp khóa do Mega điều khiển không. False (đã tháo, chỉ còn rim lock): Pi bỏ qua RELAY=ON/OFF của Mega,
# nên Mega tự ngắt relay sau UNLOCK_TIMEOUT_MS không còn kết thúc Phiên; Phiên và rim lock theo thời gian của Pi.
MEGA_LOCK_INSTALLED = False

# Nếu biết chính xác tên thiết bị UHF (xem bằng `python3 -m evdev.evtest`), điền vào đây để không bắt nhầm bàn phím thật
UHF_DEVICE_NAME = ""
# Từ khóa dò tìm, theo THỨ TỰ ƯU TIÊN ("keyboard"/"usb" để cuối vì dễ trùng bàn phím thật)
UHF_KEYWORDS = ["sycreader", "rfid", "reader", "barcode", "hid", "keyboard", "usb"]
UHF_RECONNECT_S = 3

SERIAL_PORT = "/dev/ttyACM0"  # Cổng USB Arduino Mega 2560 trên Raspberry Pi 4
SERIAL_BAUDRATE = 115200
SERIAL_RECONNECT_S = 3
ARDUINO_OPEN_CMD = "OPEN"
ARDUINO_CLOSE_CMD = "CLOSED"  # Pi gửi khi reed trên GPIO báo cửa đóng -> Mega khóa lại
TOTAL_SENSORS = 30            # S1 -> S30

# --- CẤU HÌNH MÀU SẮC (theo bản thiết kế "interface") ---
BG_COLOR = "#eef2f7"          # Nền ứng dụng
WHITE = "#ffffff"
CARD_BG = "#ffffff"           # Nền các thẻ (Cabinet Layout, Overview, ...)
CARD_BORDER = "#dbe3ee"
DIVIDER = "#e5eaf1"
TEXT_MAIN = "#0f1f3d"
TEXT_LIGHT = "#5b6b82"
PRIMARY_BLUE = "#0b3a82"      # Tiêu đề thẻ
ACCENT_BLUE = "#1d5fd1"       # Link "View All", icon tiêu đề
HEADER_BG_TOP = "#0b2a5e"     # Header: dải màu xanh navy (gradient trên -> dưới)
HEADER_BG_BOTTOM = "#123b7a"
HEADER_FG = "#ffffff"
HEADER_FG_MUTED = "#b9c8e3"
HEADER_DIVIDER = "#3a5c93"
LAYER_TILE_BG = "#eef3f9"     # Ô tên tầng bên trái
LAYER_TILE_FG = "#0b3a82"

STATUS_OK = "#22c55e"         # Chấm xanh: System Online / On time / Available
STATUS_WARN = "#f59e0b"
STATUS_BAD = "#ef4444"

# Ô thống kê Overview: (nền, chữ tiêu đề, số, icon)
STAT_TOTAL = ("#eef2f7", "#334155", "#0f1f3d", "#94a3b8")
STAT_AVAILABLE = ("#e7f6ec", "#15803d", "#15803d", "#22c55e")
STAT_BORROWED = ("#fde8ea", "#c81e1e", "#c81e1e", "#ef4444")
STAT_OVERDUE = ("#fff0e1", "#e2620c", "#e2620c", "#f97316")

# Danh sách mượn: dòng quá hạn
OVERDUE_ROW_BG = "#fdecec"
OVERDUE_ROW_FG = "#c81e1e"

# Ô NOTICE
NOTICE_BG = "#e6effa"
NOTICE_BORDER = "#c9dbf2"
NOTICE_TITLE_FG = "#b45309"   # (cam) dùng cho banner cảnh báo
NOTICE_HEAD_FG = "#0b2a6b"    # chữ "NOTICE"
NOTICE_TEXT_FG = "#12305e"
NOTICE_ICON = "#1d4ed8"

# Màu banner thông báo (nền đậm, chữ trắng) trong ô NOTICE
BORROW_BTN_BG = "#2563eb"   # Xanh dương: phiên đang mở
RETURN_BTN_BG = "#059669"   # Xanh ngọc: thành công
CABINET_BTN_BG = "#4f46e5"  # Chàm tím cho nút chọn tủ
CANCEL_BTN_BG = "#64748b"   # Xám trung tính
REFRESH_BG = "#0284c7"
PENDING_BG = "#ef4444"      # Đỏ: còn ô chờ quét UHF
EXIT_BG = "#ef4444"
WARN_BG = "#d97706"         # Cam: cảnh báo (giao dịch ghi thiếu lịch sử...)
BORROW_FG = "#991b1b"

# --- MÀU Ô THIẾT BỊ: (nền, viền, chữ/icon, chấm trạng thái) - GIỮ NGUYÊN màu trạng thái cũ ---
CELL_AVAILABLE_COLORS = ("#dcfce7", "#4ade80", "#166534", "#22c55e")    # Xanh lá: sẵn sàng trong tủ
CELL_BORROWED_COLORS = ("#94a3b8", "#475569", "#ffffff", "#475569")     # Xám: đang được mượn
CELL_GUIDE_COLORS = ("#f97316", "#9a3412", "#ffffff", "#ffffff")       # Cam: vừa quẹt TRẢ, đặt thiết bị vào ô này
CELL_MISMATCH_COLORS = ("#9333ea", "#581c87", "#ffffff", "#ffffff")    # Tím: ô không khớp dữ liệu
CELL_PROCESSING_COLORS = ("#7c3aed", "#4c1d95", "#ffffff", "#ffffff")   # Tím: đang gửi giao dịch
BLINK_ALT_BORDER = "#ffffff"  # Viền nhấp nháy của ô đang chờ quét
CELL_HEIGHT = 44              # Chiều cao mỗi ô (px). 4 tầng x 2 hàng phải vừa màn 600px

# --- CHỐNG NHIỄU ---
SENSOR_DEBOUNCE_MS = 400      # Cảm biến phải giữ nguyên giá trị bao lâu mới được tính (lọc nảy tiếp điểm)
UHF_REPEAT_IGNORE_S = 5       # Bỏ qua cùng 1 tem trong N giây sau giao dịch (đầu đọc UHF đọc lặp)
BLINK_MS = 500                # Chu kỳ nhấp nháy viền ô chờ quét

# --- CẤU HÌNH FONT CHỮ ---
# "Segoe UI" không có trên Raspberry Pi OS -> dùng DejaVu Sans (có sẵn). Trên Windows có thể đổi lại "Segoe UI".
FONT_FAMILY = "DejaVu Sans"
FONT_MAIN = (FONT_FAMILY, 10)
FONT_BOLD = (FONT_FAMILY, 10, "bold")
FONT_TITLE = (FONT_FAMILY, 18, "bold")
FONT_HEADER = (FONT_FAMILY, 12, "bold")
FONT_CARD_TITLE = (FONT_FAMILY, 13, "bold")
FONT_SMALL = (FONT_FAMILY, 8)
FONT_BTN_LARGE = (FONT_FAMILY, 13, "bold")
FONT_NOTICE_TITLE = (FONT_FAMILY, 16, "bold")
FONT_NOTICE_TEXT = (FONT_FAMILY, 10, "bold")

# --- BỐ CỤC ---
GRID_COLUMNS = 4              # Số ô mỗi hàng -> mỗi tầng 8 ô = 2 hàng x 4 (4 trên, 4 dưới)
RIGHT_PANEL_WIDTH = 380       # Cột phải (Overview / Borrowing List / Notice)
BORROW_LIST_ROWS = 6          # Số dòng hiện trên màn chính; xem hết bằng "View All"
# Tên nhóm của từng tầng (bỏ trống -> tự đoán theo loại thiết bị). VD: {1: "Headset", 4: "Laptop & Others"}
LAYER_TITLES = {}

# --- HẠN TRẢ (cột Due Time / ô OVERDUE) ---
# Nếu bản ghi mượn có trường hạn trả (DueDate, ...) thì dùng trường đó.
# Nếu không: hạn trả = giờ này trong ngày mượn (mượn sau giờ này -> hạn là ngày hôm sau). None = không tính quá hạn.
LOAN_DUE_TIME = "17:00"

# --- CHÂN TRANG ---
APP_VERSION = "1.0.0"
FACTORY_NAME = "Factory A"
FOOTER_LEFT = ("SMART MANUFACTURING", "SMART PEOPLE", "SUSTAINABLE TOMORROW")
FOOTER_SLOGAN = "Building a Smarter Factory Together"
NOTICE_HEIGHT = 158           # Chiều cao ô NOTICE (cột phải, dưới cùng)
ALERT_BORDER = "#f5b9b9"      # Viền ô NOTICE khi cảnh báo đỏ
EMPTY_SLOT_BG = "#f8fafc"     # Ô có trong sơ đồ nhưng DB chưa có thiết bị
EMPTY_SLOT_FG = "#94a3b8"
DOOR_OPEN_WARN_S = 60         # Cửa mở quá N giây -> ô "Cửa tủ" trên header nhấp nháy
# Mốc tính lỗi "Door not closed": cửa mở trong Phiên quá N giây -> cảnh báo đỏ, Phiên bị NG (vẫn tiếp tục).
# Cùng người quẹt thẻ lại -> gia hạn thêm N giây kể từ lúc quẹt.
DOOR_NG_LIMIT_S = 300
LATE_SCAN_S = 180            # Đóng cửa mà còn Ô "Đã lấy" chưa quẹt: cho quẹt bù trong N giây (0 = tắt)
