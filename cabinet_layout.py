"""
Sơ đồ tủ theo bản vẽ trong file "Equipment list for Smart cabinet PJ.xlsx" (sheet "final list").

Mỗi tầng là một lưới GRID_SUBCOLS x GRID_SUBROWS ô con (8 x 6):
    - ô thường  = 2 cột con x 3 hàng con  -> tầng có 2 hàng x 4 cột như các tầng 1-3
    - tầng 4    : 3 laptop + 1 loa xếp ĐỨNG ở nửa trái, 2 áp kế ở cột 3, 3 tai nghe chồng dọc ở cột 4

Thiết bị được ghép vào ô theo mã quản lý (controlNo / ENG-xxxxx) trong DB.
Thiết bị có trong DB nhưng không có trong sơ đồ vẫn được hiển thị (tự xếp sau các tầng).
Ô có trong sơ đồ nhưng DB chưa có thiết bị -> hiện ô trống viền nét đứt.
"""
from collections import namedtuple

GRID_SUBCOLS = 8
GRID_SUBROWS = 6

# control_no, tên hiển thị, loại icon, hàng con, cột con, số hàng con, số cột con, tên đầy đủ (theo final list)
Slot = namedtuple("Slot", "control_no label kind row col rowspan colspan full_name")


def _cell(r, c, control_no, label, kind, full_name):
    """Ô thường ở hàng r (0-1), cột c (0-3)."""
    return Slot(control_no, label, kind, r * 3, c * 2, 3, 2, full_name)


CABINET_LAYOUT = (
    {
        "layer": 1, "title": "Headset", "kind": "headset",
        "slots": (
            _cell(0, 0, "ENG-00060", "Headset 2", "headset", "USB computer headset (No 2)"),
            _cell(0, 1, "ENG-00726", "Headset 5", "headset", "USB computer headset (No 5)"),
            _cell(0, 2, "ENG-00727", "Headset 6", "headset", "USB computer headset (No 6)"),
            _cell(0, 3, "ENG-00949", "Headset 7", "headset", "USB computer headset (No 7)"),
            _cell(1, 0, "ENG-00242", "Headset 9", "headset", "USB computer headset (No 9)"),
            _cell(1, 1, "ENG-00241", "Headset 10", "headset", "USB computer headset (No 10)"),
            _cell(1, 2, "ENG-00240", "Headset 11", "headset", "USB computer headset (No 11)"),
            _cell(1, 3, "ENG-00239", "Headset 12", "headset", "USB computer headset (No 12)"),
        ),
    },
    {
        # "Multi n" trên bản vẽ = Digital multimeter thứ n trong final list (bản vẽ không ghi mã)
        "layer": 2, "title": "Multimeter", "kind": "multimeter",
        "slots": (
            _cell(0, 0, "ENG-00254", "Multi 1", "multimeter", "Digital Multi Meter (31260625VN)"),
            _cell(0, 1, "ENG-00255", "Multi 2", "multimeter", "Digital Multi Meter (31260545VN)"),
            _cell(0, 2, "ENG-00256", "Multi 3", "multimeter", "Digital Multi Meter (31260624VN)"),
            _cell(0, 3, "ENG-00257", "Multi 4", "multimeter", "Digital Multi Meter (31260626VN)"),
            _cell(1, 0, "ENG-00645", "Multi 5", "multimeter", "Digital Multi meter (31260890VN)"),
            _cell(1, 1, "ENG-00822", "Multi 6", "multimeter", "Digital multimeter (31260927VN)"),
            _cell(1, 2, "ENG-00823", "Multi 7", "multimeter", "Digital multimeter (31260928VN)"),
            _cell(1, 3, "ENG-00484", "Multi 8", "multimeter", "Digital Multi Meter (31260603VN)"),
        ),
    },
    {
        "layer": 3, "title": "Passive Probe", "kind": "probe",
        "slots": (
            _cell(0, 0, "ENG-00400", "Passive 8", "probe", "Passive probe No-08"),
            _cell(0, 1, "ENG-00399", "Passive 9", "probe", "Passive probe No-09"),
            _cell(0, 2, "ENG-00395", "Passive 11", "probe", "Passive probe No-11"),
            _cell(0, 3, "ENG-00394", "Passive 12", "probe", "Passive probe No-12"),
            _cell(1, 0, "ENG-00275", "Passive 14", "probe", "Passive probe No-14"),
            _cell(1, 1, "ENG-00273", "Passive 15", "probe", "Passive probe No-15"),
            _cell(1, 2, "ENG-00272", "Passive 16", "probe", "Passive probe No-16"),
            # Bản vẽ ghi "Socket 1", final list chỉ có Socket (No 4) - ENG-00647
            _cell(1, 3, "ENG-00647", "Socket 4", "socket", "Socket (No 4)"),
        ),
    },
    {
        "layer": 4, "title": "Laptop & Others", "kind": "laptop",
        "slots": (
            # Nửa trái: 4 ô đứng, cao hết tầng
            Slot("ENG-00408", "Laptop 2", "laptop", 0, 0, 6, 1, "Laptop 02"),
            Slot("ENG-00389", "Laptop 4", "laptop", 0, 1, 6, 1, "Laptop 4"),
            Slot("ENG-00035", "Laptop 8", "laptop", 0, 2, 6, 1, "Laptop 08"),
            Slot("ENG-00024", "Speaker 4", "speaker", 0, 3, 6, 1, "Speaker 04"),
            # Cột 3: 2 áp kế cầm tay (trên / dưới)
            Slot("ENG-00094", "Handy 2", "manometer", 0, 4, 3, 2, "Handy manometer 2"),
            Slot("ENG-00093", "Handy 3", "manometer", 3, 4, 3, 2, "Handy manometer 3"),
            # Cột 4: 3 tai nghe chồng dọc
            Slot("ENG-00236", "Headset 13", "headset", 0, 6, 2, 2, "USB computer headset (No 13)"),
            Slot("ENG-00811", "Headset 14", "headset", 2, 6, 2, 2, "USB computer headset (No 14)"),
            Slot("ENG-00812", "Headset 15", "headset", 4, 6, 2, 2, "USB computer headset (No 15)"),
        ),
    },
)


def norm_control_no(value):
    return str(value or "").strip().upper()


SLOT_BY_CONTROL_NO = {norm_control_no(s.control_no): s for layer in CABINET_LAYOUT for s in layer["slots"]}


def display_name(control_no, default=None):
    """'ENG-00060' -> 'Headset 2' (tên ngắn trên sơ đồ). Không có trong sơ đồ -> default / mã gốc."""
    slot = SLOT_BY_CONTROL_NO.get(norm_control_no(control_no))
    if slot:
        return slot.label
    return default if default is not None else str(control_no or "")
