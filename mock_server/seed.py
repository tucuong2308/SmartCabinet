"""
Dữ liệu mẫu cho server giả lập: thiết bị theo sơ đồ tủ (cabinet_layout.py) và vài nhân viên.

Mỗi Ô trong sơ đồ được gán Cảm biến ô S1..S30 theo thứ tự tầng; tem RFID là chuỗi giả "RFID" + số thứ tự.
"""
from cabinet_layout import CABINET_LAYOUT

CABINET = "SmartCabinet1"
TOTAL_SENSORS = 30

EMPLOYEES = (
    # Code, FullName, Dept, Code_Solenoid (mã thẻ)
    ("175885", "Nguyễn Việt Anh", "IJP TIM", "11326"),   # cũng là người kiểm tra thiết bị (returnVerifier)
    ("136392", "Trần Văn Bình", "TL IJP PE1", "22001"),
    ("100001", "Lê Thị Cúc", "TL IJP PE2", "22002"),
)


def equipment_rows():
    rows, n = [], 0
    for layer in CABINET_LAYOUT:
        for slot in layer["slots"]:
            n += 1
            rows.append({
                "controlNo": slot.control_no,
                "NameOf_Equipment": slot.full_name,
                "VietNamese_Name": slot.label,
                "Using_Status": "In Use",
                "Borrow": "Need Borrow",
                "ENG_ControlNo": slot.control_no,
                "Category1": layer["title"],
                "Factory": "TL",
                "Location": "TL-2nd-floor",
                "Cabinet": CABINET,
                "RFID_codes": f"RFID{n:04d}",
                "Layer": str(layer["layer"]),
                "Cabinet_Slot": f"L{layer['layer']}-S{n:02d}",
                # Chỉ có 30 cảm biến; 3 Ô cuối (31-33) không có cảm biến (giống tủ thật hiện tại)
                "Sensor": f"S{n}" if n <= TOTAL_SENSORS else None,
            })
    return rows


def employee_rows():
    return [dict(zip(("Code", "FullName", "Dept", "Code_Solenoid"), e)) for e in EMPLOYEES]
