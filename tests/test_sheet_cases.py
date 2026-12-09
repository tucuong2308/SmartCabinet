"""
Bảng trường hợp của sheet `cases` (Mượn 0–6, Trả 0–8) và sheet `flow` (trả không quẹt), chạy qua module logic Phiên.
Kết quả mong đợi: docs/grilling/2026-12-case-logic.md (bảng ở Q27).
Mượn 5 / Mượn 6: người khác Quẹt thẻ trước / sau mốc 5 phút (suy từ kết quả OK / Door not closed của sheet).
Từ Q44: cửa đang mở thì người khác quẹt không được nhận; phải đóng cửa rồi quẹt lại.
"""
import pytest

from session_logic import (NG_DOOR_NOT_CLOSED as DNC, NG_RETURNED_BY_ANOTHER_PERSON as RBAP,
                           NG_RETURNED_WITHOUT_SCAN as RWS, NG_TAKEN_WITHOUT_SCAN as TWS,
                           NG_WRONG_RETURN_POSITION as WRP, SessionLogic)

A = {"code": "136392", "name": "Trần Văn Bình", "dept": "PE1", "card_code": "11111"}
B = {"code": "100001", "name": "Lê Thị Cúc", "dept": "PE2", "card_code": "22222"}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def cabinet(clock):
    """Tủ: TAG1 sẵn sàng trong Ô S1; TAG2, TAG3 do A mượn, Ô S2, S3 trống."""
    logic = SessionLogic(clock=clock, wall_clock=lambda: "2026-12-08 08:00:00")
    logic.set_devices([
        {"id": "TAG1", "sensor": "S1", "status": "available", "name": "HS-01"},
        {"id": "TAG2", "sensor": "S2", "status": "borrowed", "name": "HS-02", "borrower": A["code"]},
        {"id": "TAG3", "sensor": "S3", "status": "borrowed", "name": "HS-03", "borrower": A["code"]},
    ])
    logic.sensor_changed("S1", 1)
    logic.sensor_changed("S2", 0)
    logic.sensor_changed("S3", 0)
    logic.door_changed(False)        # firmware báo trạng thái cửa
    return logic


def run(steps):
    """Chạy các bước; trả về các dòng lịch sử (kind, tag, người, NGName) của mọi Phiên đã kết thúc."""
    clock = Clock()
    logic = cabinet(clock)
    rows = []

    def ended(result):
        rows.extend((r["kind"], r["tag"], r["user"]["code"], r["ng_name"]) for r in result["rows"])

    for step, *args in steps:
        if step == "open":                       # Quẹt thẻ hợp lệ, khóa mở
            logic.open(args[0])
            logic.relay_changed(True)
        elif step == "door_open":
            logic.door_changed(True)
        elif step == "take":                     # lấy thiết bị ra khỏi Ô
            logic.sensor_changed(args[0], 0)
        elif step == "put":                      # đặt thiết bị vào Ô
            logic.sensor_changed(args[0], 1)
        elif step == "scan":                     # Quẹt thiết bị
            assert logic.device_scanned(args[0]).accepted
            clock.t += 6                         # qua cửa sổ đọc lặp
        elif step == "scan_rejected":            # Quẹt thiết bị bị từ chối
            assert logic.device_scanned(args[0]).reason == args[1]
            clock.t += 6
        elif step == "wait":
            for _ in range(int(args[0])):
                clock.t += 1
                logic.tick()
        elif step == "lock_released":            # khóa tự nhả, cửa chưa từng mở
            assert logic.relay_changed(False) == "end"
            ended(logic.end("door_not_opened"))
        elif step == "other_card_rejected":      # người khác Quẹt thẻ khi cửa đang mở: không nhận (Q44)
            assert logic.card_swiped(args[0]["card_code"]) == "close_door_first"
        elif step == "other_card":               # người khác Quẹt thẻ, xác thực xong
            assert logic.card_swiped(args[0]["card_code"]) == "verify"
            ended(logic.end("other_card"))
            logic.open(args[0])
        elif step == "close":                    # đóng cửa; còn Ô "Đã lấy" chưa quẹt: không ai quẹt bù trong 3 phút
            decision = logic.door_changed(False)
            if decision == "late_scan":
                clock.t += logic.late_scan_s
                assert logic.tick() == "late_timeout"
                ended(logic.end("late_scan_timeout"))
            else:
                assert decision == "end"
                ended(logic.end("door_closed"))
        elif step == "close_then_scan":          # đóng cửa rồi quẹt bù thiết bị đã lấy
            assert logic.door_changed(False) == "late_scan"
            clock.t += 30
            assert logic.device_scanned(args[0]).accepted
            assert logic.tick() == "late_done"
            ended(logic.end("late_scan_done"))
    return rows


def borrow(user=A, ng=""):
    return ("borrow", "TAG1", user["code"], ng)


def ret(user=A, ng=""):
    return ("return", "TAG2", user["code"], ng)


def opened_row(user, ng=""):
    return ("open", None, user["code"], ng)


LATE = ("wait", 301)

CASES = {
    "Mượn 0": ([("open", A), ("lock_released",)], []),
    "Mượn 1": ([("open", A), ("door_open",), ("take", "S1"), ("scan", "TAG1"), ("close",)], [borrow()]),
    "Mượn 2": ([("open", A), ("door_open",), ("take", "S1"), ("scan", "TAG1"), LATE, ("close",)],
               [borrow(ng=DNC)]),
    "Mượn 3": ([("open", A), ("door_open",), ("take", "S1"), ("close",)], [borrow(ng=TWS)]),
    "Mượn 4": ([("open", A), ("door_open",), ("take", "S1"), LATE, ("close",)], [borrow(ng=f"{TWS}, {DNC}")]),
    "Mượn 3 – quẹt bù sau khi đóng cửa": (
        [("open", A), ("door_open",), ("take", "S1"), ("close_then_scan", "TAG1")], [borrow()]),
    "Mượn 5": ([("open", A), ("door_open",), ("take", "S1"), ("scan", "TAG1"), ("wait", 200),
                ("other_card_rejected", B), ("close",), ("open", B), ("door_open",), ("close",)],
               [borrow(), opened_row(B)]),
    "Mượn 6": ([("open", A), ("door_open",), ("take", "S1"), ("scan", "TAG1"), LATE,
                ("other_card_rejected", B), ("close",), ("open", B), ("door_open",), ("close",)],
               [borrow(ng=DNC), opened_row(B)]),
    "Trả 0": ([("open", A), ("lock_released",)], []),
    "Trả 1": ([("open", A), ("door_open",), ("scan", "TAG2"), ("put", "S2"), ("close",)], [ret()]),
    "Trả 2": ([("open", A), ("door_open",), ("scan", "TAG2"), ("put", "S2"), LATE, ("close",)], [ret(ng=DNC)]),
    # Trả 3/4/7/8 (Q45): quẹt trả mà không đặt vào tủ -> chưa trả (sheet gốc: Trả + Wrong return position)
    "Trả 3": ([("open", A), ("door_open",), ("scan", "TAG2"), ("close",)], [opened_row(A)]),
    "Trả 4": ([("open", A), ("door_open",), ("scan", "TAG2"), LATE, ("close",)], [opened_row(A, DNC)]),
    "Trả 5": ([("open", B), ("door_open",), ("scan", "TAG2"), ("put", "S2"), ("close",)], [ret(B, RBAP)]),
    "Trả 6": ([("open", B), ("door_open",), ("scan", "TAG2"), ("put", "S2"), LATE, ("close",)],
              [ret(B, f"{RBAP}, {DNC}")]),
    "Trả 7": ([("open", B), ("door_open",), ("scan", "TAG2"), ("close",)], [opened_row(B)]),
    "Trả 8": ([("open", B), ("door_open",), ("scan", "TAG2"), LATE, ("close",)], [opened_row(B, DNC)]),
    "Trả – đặt nhầm vào Ô của thiết bị đang mượn khác": (
        [("open", A), ("door_open",), ("scan", "TAG2"), ("put", "S3"), ("close",)], [ret(ng=WRP)]),
    "flow – trả không quẹt": ([("open", A), ("door_open",), ("put", "S2"), ("close",)], [ret(ng=RWS)]),
    "flow – lấy ra rồi đặt lại, không quẹt (nhiễu / đổi ý)": (
        [("open", A), ("door_open",), ("take", "S1"), ("put", "S1"), ("take", "S1"), ("put", "S1"), ("close",)],
        [opened_row(A)]),
    "flow – quẹt mượn rồi đặt lại": (
        [("open", A), ("door_open",), ("take", "S1"), ("scan", "TAG1"), ("put", "S1"), ("close",)], [opened_row(A)]),
    "flow – quẹt mượn khi chưa lấy": (
        [("open", A), ("door_open",), ("scan_rejected", "TAG1", "take_out_first"), ("close",)], [opened_row(A)]),
}


@pytest.mark.parametrize("name", list(CASES))
def test_sheet_case(name):
    steps, expected = CASES[name]
    assert run(steps) == expected
