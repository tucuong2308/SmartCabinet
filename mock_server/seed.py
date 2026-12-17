"""
Dữ liệu mẫu cho server giả lập: thiết bị của tủ thật và vài nhân viên.

Vị trí ghi ở cột Cabinet_Slot dạng `Lx-S0y` (tầng x, Ô số y trong tầng), như DB thật; tem RFID là chuỗi giả
"RFID" + số thứ tự. Thiết bị cuối cùng không có Cabinet_Slot: "ngoài sơ đồ", không hiện trên lưới.
"""
CABINET = "SmartCabinet1"

# Theo "Equipment list for Smart cabinet PJ.xlsx" (sheet "final list"), từng tầng theo thứ tự Ô.
# (controlNo, tên ngắn = VietNamese_Name, tên đầy đủ)
LAYERS = (
    ("Headset", (
        ("ENG-00060", "Headset 2", "USB computer headset (No 2)"),
        ("ENG-00726", "Headset 5", "USB computer headset (No 5)"),
        ("ENG-00727", "Headset 6", "USB computer headset (No 6)"),
        ("ENG-00949", "Headset 7", "USB computer headset (No 7)"),
        ("ENG-00242", "Headset 9", "USB computer headset (No 9)"),
        ("ENG-00241", "Headset 10", "USB computer headset (No 10)"),
        ("ENG-00240", "Headset 11", "USB computer headset (No 11)"),
        ("ENG-00239", "Headset 12", "USB computer headset (No 12)"),
    )),
    ("Multimeter", (
        ("ENG-00254", "Multi 1", "Digital Multi Meter (31260625VN)"),
        ("ENG-00255", "Multi 2", "Digital Multi Meter (31260545VN)"),
        ("ENG-00256", "Multi 3", "Digital Multi Meter (31260624VN)"),
        ("ENG-00257", "Multi 4", "Digital Multi Meter (31260626VN)"),
        ("ENG-00645", "Multi 5", "Digital Multi meter (31260890VN)"),
        ("ENG-00822", "Multi 6", "Digital multimeter (31260927VN)"),
        ("ENG-00823", "Multi 7", "Digital multimeter (31260928VN)"),
        ("ENG-00484", "Multi 8", "Digital Multi Meter (31260603VN)"),
    )),
    ("Passive Probe", (
        ("ENG-00400", "Passive 8", "Passive probe No-08"),
        ("ENG-00399", "Passive 9", "Passive probe No-09"),
        ("ENG-00395", "Passive 11", "Passive probe No-11"),
        ("ENG-00394", "Passive 12", "Passive probe No-12"),
        ("ENG-00275", "Passive 14", "Passive probe No-14"),
        ("ENG-00273", "Passive 15", "Passive probe No-15"),
        ("ENG-00272", "Passive 16", "Passive probe No-16"),
        ("ENG-00647", "Socket 4", "Socket (No 4)"),
    )),
    ("Laptop & Others", (
        ("ENG-00408", "Laptop 2", "Laptop 02"),
        ("ENG-00389", "Laptop 4", "Laptop 4"),
        ("ENG-00035", "Laptop 8", "Laptop 08"),
        ("ENG-00024", "Speaker 4", "Speaker 04"),
        ("ENG-00094", "Handy 2", "Handy manometer 2"),
        ("ENG-00093", "Handy 3", "Handy manometer 3"),
        ("ENG-00236", "Headset 13", "USB computer headset (No 13)"),
        ("ENG-00811", "Headset 14", "USB computer headset (No 14)"),
        ("ENG-00812", "Headset 15", "USB computer headset (No 15)"),
    )),
)
# Thiết bị chưa được gán Ô (Cabinet_Slot trống)
OUTSIDE = (("ENG-00999", "Laptop 9", "Laptop 09"),)

EMPLOYEES = (
    # Code, FullName, Dept, Code_Solenoid (mã thẻ)
    ("175885", "Nguyễn Việt Anh", "IJP TIM", "11326"),   # cũng là người kiểm tra thiết bị (returnVerifier)
    ("136392", "Trần Văn Bình", "TL IJP PE1", "22001"),
    ("100001", "Lê Thị Cúc", "TL IJP PE2", "22002"),
)


def _row(n, control_no, label, full_name, category, layer, slot):
    return {
        "controlNo": control_no,
        "NameOf_Equipment": full_name,
        "VietNamese_Name": label,
        "Using_Status": "In Use",
        "Borrow": "Need Borrow",
        "ENG_ControlNo": control_no,
        "Category1": category,
        "Factory": "TL",
        "Location": "TL-2nd-floor",
        "Cabinet": CABINET,
        "RFID_codes": f"RFID{n:04d}",
        "Layer": layer,
        "Cabinet_Slot": slot,
    }


def equipment_rows():
    rows = []
    for layer, (category, devices) in enumerate(LAYERS, start=1):
        for k, device in enumerate(devices, start=1):
            rows.append(_row(len(rows) + 1, *device, category, str(layer), f"L{layer}-S{k:02d}"))
    for device in OUTSIDE:
        rows.append(_row(len(rows) + 1, *device, "Laptop", None, None))
    return rows


def employee_rows():
    return [dict(zip(("Code", "FullName", "Dept", "Code_Solenoid"), e)) for e in EMPLOYEES]
