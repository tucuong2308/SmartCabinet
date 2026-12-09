"""Logic Phiên, kiểm qua giao diện công khai của session_logic. Mã trường hợp (Mượn 1, Trả 1...) theo sheet `cases`."""
import json

import pytest

from session_logic import (BORROW, NG_DOOR_NOT_CLOSED, NG_RETURNED_BY_ANOTHER_PERSON, NG_RETURNED_WITHOUT_SCAN,
                           NG_TAKEN_WITHOUT_SCAN, NG_WRONG_RETURN_POSITION, RETURN,
                           SessionLogic)

USER_A = {"code": "136392", "name": "Trần Văn Bình", "dept": "PE1", "card_code": "11111"}
USER_B = {"code": "100001", "name": "Lê Thị Cúc", "dept": "PE2", "card_code": "22222"}
T0 = "2026-12-08 08:00:00"


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeWallClock:
    """Giờ ghi vào dòng lịch sử; mỗi lần gọi trả về giờ hiện tại của đồng hồ giả."""
    def __init__(self):
        self.minute = 0

    def __call__(self):
        return f"2026-12-08 08:{self.minute:02d}:00"

    def advance(self, minutes=1):
        self.minute += minutes


def devices():
    return [
        {"id": "TAG1", "sensor": "S1", "status": "available", "name": "HS-01"},
        {"id": "TAG2", "sensor": "S2", "status": "borrowed", "name": "HS-02", "borrower": "136392"},   # USER_A
        {"id": "TAG3", "sensor": "", "status": "available", "name": "NO-SENSOR"},
    ]


def make(clock=None, wall=None, admin_cards=()):
    logic = SessionLogic(clock=clock or FakeClock(), wall_clock=wall or FakeWallClock(),
                         admin_cards=admin_cards)
    logic.set_devices(devices())
    logic.sensor_changed("S1", 1)   # thiết bị sẵn sàng đang nằm trong Ô
    logic.sensor_changed("S2", 0)   # thiết bị đang mượn: Ô trống
    return logic


def opened(clock=None, user=USER_A, wall=None):
    logic = make(clock, wall)
    logic.open(user)
    logic.door_changed(True)
    return logic


def close(logic):
    """Đóng cửa; còn Ô "Đã lấy" chưa quẹt thì để hết thời gian quẹt bù (không ai quẹt)."""
    decision = logic.door_changed(False)
    if decision == "late_scan":
        logic._clock.advance(logic.late_scan_s)
        assert logic.tick() == "late_timeout"
        return logic.end("late_scan_timeout")
    assert decision == "end"
    return logic.end("door_closed")


def row(kind, tag=None, control_no=None, user=USER_A, time=T0, ng=""):
    return {"kind": kind, "tag": tag, "control_no": control_no, "user": user, "time": time, "ng_name": ng}


# ---------------------------------------------------------------- Mượn
def test_borrow_1_take_out_scan_close_writes_one_borrow_row():
    wall = FakeWallClock()
    logic = opened(wall=wall)
    wall.advance()
    logic.sensor_changed("S1", 0)

    decision = logic.device_scanned("TAG1")
    wall.advance()

    assert decision.accepted and decision.action == BORROW and decision.device["name"] == "HS-01"
    assert close(logic)["rows"] == [row("borrow", "TAG1", "HS-01", time="2026-12-08 08:01:00")]


def test_borrow_scan_while_device_still_in_Ô_is_rejected_and_writes_nothing_for_it():
    logic = opened()

    decision = logic.device_scanned("TAG1")

    assert not decision.accepted and decision.reason == "take_out_first"
    assert close(logic)["rows"] == [row("open")]


def test_borrow_5_take_out_and_put_back_writes_only_open_row():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.sensor_changed("S1", 1)

    assert logic.pending == {}
    assert close(logic)["rows"] == [row("open")]


def test_taken_out_device_is_red_Ô_until_scanned():
    logic = opened()
    logic.sensor_changed("S1", 0)
    assert logic.pending == {"S1": BORROW}

    logic.device_scanned("TAG1")

    assert logic.pending == {}


# ---------------------------------------------------------------- Trả (quẹt rồi đặt vào)
def test_return_1_scan_then_place_writes_one_return_row():
    wall = FakeWallClock()
    logic = opened(wall=wall)
    wall.advance(2)

    decision = logic.device_scanned("TAG2")
    logic.sensor_changed("S2", 1)

    assert decision.accepted and decision.action == RETURN
    assert logic.pending == {}
    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02", time="2026-12-08 08:02:00")]


def test_borrow_and_return_in_one_Phiên_are_separate_rows_in_scan_order():
    logic = opened()
    logic.device_scanned("TAG2")
    logic.sensor_changed("S2", 1)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    assert [(r["kind"], r["tag"]) for r in close(logic)["rows"]] == [("return", "TAG2"), ("borrow", "TAG1")]


def test_device_without_Cảm_biến_ô_is_rejected():
    logic = opened()
    decision = logic.device_scanned("TAG3")

    assert not decision.accepted and decision.reason == "no_sensor"
    assert close(logic)["rows"] == [row("open")]


def test_repeat_read_is_ignored_then_scan_returns_it():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    clock.advance(4)
    assert logic.device_scanned("TAG1").reason == "repeat_read"

    clock.advance(6)
    decision = logic.device_scanned("TAG1")
    assert decision.accepted and decision.action == RETURN


def test_device_held_at_the_reader_keeps_being_ignored():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    for _ in range(5):                       # đầu đọc đọc liên tục suốt 20 giây
        clock.advance(4)
        assert logic.device_scanned("TAG1").reason == "repeat_read"

    assert [r["kind"] for r in close(logic)["rows"]] == ["borrow"]


def test_unknown_tag_is_rejected():
    assert opened().device_scanned("NOPE").reason == "unknown_tag"


def test_scan_without_Phiên_is_ignored():
    assert make().device_scanned("TAG1").reason == "no_session"


# ---------------------------------------------------------------- Quẹt thẻ
def test_card_without_Phiên_must_be_verified():
    assert make().card_swiped("11111") == "verify"


def test_other_card_while_door_is_open_is_rejected():
    logic = opened()

    assert logic.card_swiped(USER_B["card_code"]) == "close_door_first"
    assert logic.user["code"] == USER_A["code"]                 # Phiên của A vẫn tiếp tục


def test_other_card_while_door_open_without_Phiên_is_rejected():
    logic = make()
    logic.door_changed(True)                                    # cửa mở khi không có Phiên

    assert logic.card_swiped(USER_B["card_code"]) == "close_door_first"
    logic.door_changed(False)
    assert logic.card_swiped(USER_B["card_code"]) == "verify"


def test_other_card_takes_over_while_door_still_closed():
    logic = make()
    logic.door_changed(False)
    logic.open(USER_A)                                          # đã mở khóa, cửa chưa mở

    assert logic.card_swiped(USER_B["card_code"]) == "verify"


def test_other_card_after_door_closed_opens_a_new_Phiên():
    logic = opened()
    close(logic)

    assert logic.card_swiped(USER_B["card_code"]) == "verify"


def test_same_card_resends_unlock_only_when_lock_released():
    logic = make()
    logic.open(USER_A)
    assert logic.card_swiped(USER_A["card_code"]) == "extend_unlock"   # chưa biết trạng thái khóa
    logic.relay_changed(True)
    logic.door_changed(True)
    assert logic.card_swiped(USER_A["card_code"]) == "extend"
    logic.relay_changed(False)                                         # firmware nhả khóa sau 2 phút
    assert logic.card_swiped(USER_A["card_code"]) == "extend_unlock"


def test_admin_card_releases_Phiên_with_red_Ô():
    logic = make(admin_cards=["999"])
    logic.open(USER_A)
    assert logic.card_swiped("999") == "verify"   # không có ô đỏ -> như thẻ khác
    logic.sensor_changed("S1", 0)
    assert logic.card_swiped("999") == "admin_release"


# ---------------------------------------------------------------- kết thúc Phiên
def test_door_close_ends_Phiên_and_frees_the_cabinet():
    logic = opened()

    ended = close(logic)

    assert ended["user"]["code"] == USER_A["code"]
    assert not logic.in_session
    assert logic.card_swiped(USER_B["card_code"]) == "verify"


def test_open_row_carries_the_time_the_cabinet_was_opened():
    wall = FakeWallClock()
    logic = make(wall=wall)
    wall.advance(3)
    logic.open(USER_B)
    logic.door_changed(True)
    wall.advance(2)

    assert close(logic)["rows"] == [row("open", user=USER_B, time="2026-12-08 08:03:00")]


def test_door_close_with_only_placed_red_Ô_ends_Phiên():
    logic = opened()
    logic.sensor_changed("S2", 1)                               # đặt vào mà không quẹt: không quẹt bù được

    assert logic.door_changed(False) == "end"


# ---------------------------------------------------------------- quẹt bù sau khi đóng cửa (Ô "Đã lấy")
def test_door_close_with_taken_Ô_waits_for_late_scan():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)                               # lấy ra, chưa quẹt

    assert logic.door_changed(False) == "late_scan"
    assert logic.late_scan and logic.late_scan_left_s == 180
    clock.advance(179)
    assert logic.tick() is None


def test_late_scan_of_the_taken_device_is_a_borrow_without_error():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.door_changed(False)
    clock.advance(60)

    decision = logic.device_scanned("TAG1")
    assert decision.accepted and decision.action == BORROW
    assert logic.tick() == "late_done"
    assert logic.end("late_scan_done")["rows"] == [row("borrow", "TAG1", "HS-01")]


def test_no_late_scan_within_3_minutes_is_taken_without_scan():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.door_changed(False)
    clock.advance(180)

    assert logic.tick() == "late_timeout"
    assert logic.end("late_scan_timeout")["rows"] == [row("borrow", "TAG1", "HS-01", ng=TWS)]


def test_only_taken_devices_can_be_scanned_after_the_door_closed():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.door_changed(False)

    assert logic.device_scanned("TAG2").reason == "door_closed"   # trả thì phải mở cửa đặt vào Ô


def test_other_card_during_late_scan_charges_the_taker_at_once():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.door_changed(False)
    clock.advance(30)

    assert logic.card_swiped(USER_B["card_code"]) == "verify"
    ended = logic.end("other_card")
    assert ended["rows"] == [row("borrow", "TAG1", "HS-01", user=USER_A, ng=TWS)]   # lỗi của người đã lấy
    logic.open(USER_B)
    logic.door_changed(True)
    assert logic.device_scanned("TAG1").action == RETURN           # người mới không bị quy gì


def test_late_scan_does_not_charge_Ô_already_empty_at_open():
    logic = make()
    logic.sensor_changed("S1", 0)                               # người trước đã lấy
    logic.open(USER_B)
    logic.door_changed(True)

    assert logic.door_changed(False) == "end"                   # không phải B lấy: không chờ, không ghi lỗi cho B


def test_door_not_closed_is_judged_when_the_door_closed_not_after_late_scan():
    clock = FakeClock()
    logic = opened(clock=clock)
    clock.advance(200)
    logic.sensor_changed("S1", 0)
    logic.door_changed(False)                                   # đóng ở phút 3:20, trước mốc 5 phút
    clock.advance(180)

    assert logic.tick() == "late_timeout"
    assert logic.end("late_scan_timeout")["rows"] == [row("borrow", "TAG1", "HS-01", ng=TWS)]


def test_reopening_during_late_scan_continues_the_Phiên():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.door_changed(False)
    clock.advance(60)

    assert logic.door_changed(True) == "opened"
    assert not logic.late_scan
    clock.advance(260)                                          # 260 s mở + 60 s đóng: chưa tới 5 phút cửa mở
    assert logic.tick() is None


def test_closed_signal_before_door_ever_opened_is_ignored():
    logic = make()
    logic.relay_changed(True)        # firmware báo RELAY/DOOR -> biết được cửa chưa mở
    logic.open(USER_A)

    assert logic.door_changed(False) == "ignored"
    assert logic.in_session


def test_lock_released_without_door_opening_ends_Phiên_without_rows():
    logic = make()
    logic.door_changed(False)        # firmware có báo trạng thái cửa
    logic.open(USER_A)

    assert logic.relay_changed(False) == "end"
    assert logic.end("door_not_opened")["rows"] == []


def test_unlock_timeout_with_old_firmware_keeps_Phiên():
    logic = make()
    logic.open(USER_A)

    assert logic.unlock_timed_out() is None


def test_unlock_timeout_after_door_opened_keeps_Phiên():
    logic = make()
    logic.relay_changed(True)
    logic.open(USER_A)
    logic.door_changed(True)

    assert logic.unlock_timed_out() is None


def test_finish_button_ends_Phiên_even_with_red_Ô():
    logic = opened()
    logic.sensor_changed("S1", 0)
    assert logic.finish_requested() == "end"


def test_Phiên_timeout_never_ends_Phiên_only_reminds():
    logic = opened()
    assert logic.session_timed_out() == "remind_close_door"
    logic.sensor_changed("S1", 0)
    assert logic.session_timed_out() == "remind_pending_first"
    assert logic.session_timed_out() == "remind_pending"
    assert logic.in_session


# ---------------------------------------------------------------- ngoài Phiên
def test_Ô_mismatch_outside_Phiên_is_anomaly_then_red_Ô_in_Phiên():
    logic = make()

    assert logic.sensor_changed("S1", 0) == {"S1"}
    assert logic.anomalies == {"S1"}

    logic.open(USER_A)
    assert logic.anomalies == set()
    assert logic.pending == {"S1": BORROW}


TWS = NG_TAKEN_WITHOUT_SCAN


def test_borrow_3_taken_without_scan_is_borrowed_by_the_Phiên_person():
    logic = opened()
    logic.sensor_changed("S1", 0)                               # lấy thiết bị ra, không quẹt

    ended = close(logic)

    assert ended["rows"] == [row("borrow", "TAG1", "HS-01", ng=TWS)]
    assert ended["errors"] == [TWS]
    assert ended["new_anomalies"] == set()                      # bảng current: đang mượn -> Ô trống là đúng
    logic.open(USER_B)
    logic.door_changed(True)
    assert logic.device_scanned("TAG1").action == RETURN


def test_borrow_4_taken_without_scan_and_door_not_closed():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    wait(logic, clock, 301)

    assert close(logic)["rows"] == [row("borrow", "TAG1", "HS-01", ng=f"{TWS}, {DNC}")]


def test_taken_without_scan_comes_after_rows_of_Quẹt_thiết_bị():
    logic = opened()
    logic.device_scanned("TAG2")                                # trả TAG2
    logic.sensor_changed("S2", 1)                               # đặt vào đúng Ô
    logic.sensor_changed("S1", 0)

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02"), row("borrow", "TAG1", "HS-01", ng=TWS)]


def test_taken_and_put_back_without_scan_writes_nothing():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.sensor_changed("S1", 1)

    assert close(logic)["rows"] == [row("open")]


def test_lock_released_without_door_opening_charges_no_Taken_without_scan():
    logic = make()
    logic.door_changed(False)
    logic.sensor_changed("S1", 0)                               # Ô đã trống từ trước
    logic.open(USER_A)

    assert logic.relay_changed(False) == "end"
    ended = logic.end("door_not_opened")
    assert ended["rows"] == []
    assert ended["new_anomalies"] == {"S1"}


def test_Ô_already_empty_before_Phiên_is_not_charged_to_its_person():
    logic = make()
    logic.sensor_changed("S1", 0)                               # Ô trống từ trước (anomaly)
    logic.open(USER_B)
    logic.door_changed(True)

    ended = close(logic)

    assert ended["rows"] == [row("open", user=USER_B)]
    assert ended["new_anomalies"] == {"S1"}


def test_Ô_empty_before_Phiên_put_back_then_taken_is_not_charged():
    """Trước / sau (Q45): Ô trống lúc mở và trống lúc kết thúc -> không ghi gì, dù giữa chừng có đổi."""
    logic = make()
    logic.sensor_changed("S1", 0)
    logic.open(USER_B)
    logic.door_changed(True)
    logic.sensor_changed("S1", 1)                               # thiết bị được đặt lại
    logic.sensor_changed("S1", 0)                               # rồi lại bị lấy, không quẹt

    assert close(logic)["rows"] == [row("open", user=USER_B)]


def test_Ô_empty_before_Phiên_survives_restart():
    logic = make()
    logic.sensor_changed("S1", 0)
    logic.open(USER_B)
    logic.door_changed(True)

    restored = run_after_restart(logic.snapshot(), sensors=(("S1", 0), ("S2", 0)))

    assert close(restored)["rows"] == [row("open", user=USER_B)]


def test_no_Taken_without_scan_when_Ô_reading_is_lost():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.forget_sensor_readings()                              # mất kết nối Mega: không biết Ô ra sao

    assert close(logic)["rows"] == [row("open")]


def test_PIC_release_does_not_charge_Taken_without_scan():
    logic = opened()
    logic.sensor_changed("S1", 0)

    assert logic.end("admin_force")["rows"] == [row("open")]


def test_borrowed_device_with_empty_Ô_is_no_anomaly_after_Phiên():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    assert close(logic)["new_anomalies"] == set()


def test_reloaded_db_data_keeps_scans_of_the_open_Phiên():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    logic.set_devices(devices())              # DB chưa biết lượt quẹt (gửi khi Phiên kết thúc)
    clock.advance(10)

    assert logic.pending == {}
    assert logic.device_scanned("TAG1").action == RETURN


# ---------------------------------------------------------------- lưu / khôi phục Phiên
def run_after_restart(saved, scans_after=(), sensors=(("S1", 0), ("S2", 1))):
    restored = SessionLogic(clock=FakeClock(), wall_clock=FakeWallClock())
    assert restored.restore(json.loads(json.dumps(saved)))
    restored.set_devices(devices())          # dữ liệu DB tải sau khi khởi động
    for sensor, value in sensors:
        restored.sensor_changed(sensor, value)
    for tag in scans_after:
        restored.device_scanned(tag)
    return restored


def test_saving_and_restoring_mid_Phiên_gives_the_same_rows():
    def scenario():
        wall = FakeWallClock()
        logic = opened(wall=wall)
        wall.advance()
        logic.sensor_changed("S1", 0)
        logic.device_scanned("TAG1")
        return logic

    uninterrupted = scenario()
    uninterrupted.sensor_changed("S2", 1)
    expected = close(uninterrupted)["rows"]

    restored = run_after_restart(scenario().snapshot())

    assert restored.user["code"] == USER_A["code"]
    assert restored.pending == {"S2": RETURN}
    drop_time = lambda rows: [dict(r, time=None) if r["ng_name"] else r for r in rows]   # giờ chốt lỗi = giờ kết thúc
    assert drop_time(close(restored)["rows"]) == drop_time(expected)


def test_restored_Phiên_does_not_borrow_the_same_device_twice():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    restored = run_after_restart(logic.snapshot(), scans_after=["TAG1"], sensors=(("S1", 0), ("S2", 0)))

    assert [r["kind"] for r in close(restored)["rows"]] == ["borrow"]   # thiết bị vẫn ở ngoài: chỉ một dòng Mượn


def test_restored_Phiên_without_scans_still_writes_open_row_with_original_time():
    wall = FakeWallClock()
    logic = make(wall=wall)
    wall.advance(5)
    logic.open(USER_A)
    logic.door_changed(True)

    restored = run_after_restart(logic.snapshot(), sensors=(("S1", 1), ("S2", 0)))   # không ai lấy gì

    assert close(restored)["rows"] == [row("open", time="2026-12-08 08:05:00")]


def test_nothing_to_save_without_Phiên():
    assert make().snapshot() is None


@pytest.mark.parametrize("bad", [None, {}, {"user": "x", "rows": []}, {"user": USER_A, "rows": [{"kind": "eat"}]}])
def test_invalid_saved_state_is_not_restored(bad):
    logic = SessionLogic(clock=FakeClock())
    assert not logic.restore(bad)
    assert not logic.in_session


# ---------------------------------------------------------------- mất kết nối Arduino
def test_losing_arduino_forgets_readings_and_anomalies_but_keeps_red_Ô():
    logic = make()
    logic.sensor_changed("S1", 0)            # anomaly ngoài Phiên
    logic.forget_sensor_readings()
    assert logic.anomalies == set()
    assert logic.sensor_value("S1") is None

    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.forget_sensor_readings()
    assert logic.pending == {"S1": BORROW}


def test_borrow_rejected_while_Ô_reading_unknown():
    logic = opened()
    logic.forget_sensor_readings()

    assert logic.device_scanned("TAG1").reason == "sensor_unknown"
    assert logic.device_scanned("TAG2").accepted   # Trả không cần biết Ô


def test_repeat_read_window_does_not_carry_into_the_next_Phiên():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")
    close(logic)
    clock.advance(2)

    logic.open(USER_B)
    decision = logic.device_scanned("TAG1")

    assert decision.accepted and decision.action == RETURN



# ---------------------------------------------------------------- mốc 5 phút: Door not closed
DNC = NG_DOOR_NOT_CLOSED


def wait(logic, clock, seconds):
    """Thời gian trôi qua; GUI gọi tick() mỗi giây."""
    alarms = []
    for _ in range(int(seconds)):
        clock.advance(1)
        alarms += [a for a in [logic.tick()] if a]
    return alarms


def test_borrow_2_door_left_open_past_5_minutes_marks_the_borrow_row():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    assert wait(logic, clock, 301) == ["door_alarm"]          # cảnh báo đỏ đúng một lần
    assert logic.door_not_closed and logic.in_session         # Phiên vẫn tiếp tục

    assert close(logic)["rows"] == [row("borrow", "TAG1", "HS-01", ng=DNC)]


def test_return_2_door_left_open_past_5_minutes_marks_the_return_row():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.device_scanned("TAG2")
    logic.sensor_changed("S2", 1)
    wait(logic, clock, 301)

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02", ng=DNC)]


def test_borrow_6_put_back_but_door_left_open_marks_the_open_row():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.sensor_changed("S1", 1)
    wait(logic, clock, 301)

    assert close(logic)["rows"] == [row("open", ng=DNC)]


def test_door_not_closed_goes_on_every_row_of_the_Phiên():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.device_scanned("TAG2")
    logic.sensor_changed("S2", 1)                               # đặt vào đúng Ô
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")
    wait(logic, clock, 301)

    assert [r["ng_name"] for r in close(logic)["rows"]] == [DNC, DNC]


def test_closing_within_5_minutes_is_ok():
    clock = FakeClock()
    logic = opened(clock=clock)
    assert wait(logic, clock, 299) == []

    assert close(logic)["rows"] == [row("open")]


def test_closing_right_at_the_deadline_without_a_tick_still_counts():
    clock = FakeClock()
    logic = opened(clock=clock)
    clock.advance(300)                                         # chưa kịp tick

    assert close(logic)["rows"] == [row("open", ng=DNC)]


def test_5_minutes_count_from_door_opening_not_from_card_swipe():
    clock = FakeClock()
    logic = make(clock=clock)
    logic.open(USER_A)
    clock.advance(100)                                         # chưa mở cửa
    logic.door_changed(True)

    assert wait(logic, clock, 250) == []
    assert close(logic)["rows"] == [row("open")]


def test_other_card_while_door_open_does_not_rescue_the_first_person():
    clock = FakeClock()
    logic = opened(clock=clock)
    wait(logic, clock, 200)

    assert logic.card_swiped(USER_B["card_code"]) == "close_door_first"
    assert wait(logic, clock, 101) == ["door_alarm"]           # cửa vẫn mở quá 5 phút: A vẫn bị lỗi cửa
    assert close(logic)["rows"] == [row("open", ng=DNC)]


def test_same_person_swiping_before_5_minutes_extends_without_error():
    clock = FakeClock()
    logic = opened(clock=clock)
    wait(logic, clock, 200)
    logic.card_swiped(USER_A["card_code"])                     # gia hạn: thêm 5 phút từ lúc quẹt lại

    assert wait(logic, clock, 299) == []
    assert close(logic)["rows"] == [row("open")]


def same_card_renews(logic, user=USER_A):
    assert logic.card_swiped(user["card_code"]) in ("renew", "renew_unlock")
    return logic.end("same_card_renew"), logic.open(user)


def test_same_person_swiping_after_5_minutes_starts_a_new_Phiên():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")
    wait(logic, clock, 301)

    ended, _ = same_card_renews(logic)

    assert ended["rows"] == [row("borrow", "TAG1", "HS-01", ng=DNC)]   # phần trước khi quẹt lại: lỗi cửa
    assert not logic.door_not_closed
    assert logic.user["code"] == USER_A["code"]


def test_new_Phiên_of_same_person_has_no_door_error_if_closed_in_time():
    clock = FakeClock()
    wall = FakeWallClock()
    logic = opened(clock=clock, wall=wall)
    wait(logic, clock, 301)
    same_card_renews(logic)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    assert wait(logic, clock, 299) == []
    rows = close(logic)["rows"]
    assert [(r["kind"], r["ng_name"]) for r in rows] == [("borrow", "")]


def test_new_Phiên_of_same_person_can_pass_its_own_5_minutes():
    clock = FakeClock()
    logic = opened(clock=clock)
    wait(logic, clock, 301)
    same_card_renews(logic)

    assert wait(logic, clock, 301) == ["door_alarm"]
    assert close(logic)["rows"][0]["ng_name"] == DNC


def test_same_person_swiping_just_past_5_minutes_before_any_tick_starts_a_new_Phiên():
    clock = FakeClock()
    logic = opened(clock=clock)
    clock.advance(301)                                          # GUI bận, chưa kịp tick

    ended, _ = same_card_renews(logic)

    assert ended["rows"] == [row("open", ng=DNC)]


def test_same_card_renew_resends_unlock_only_when_lock_released():
    clock = FakeClock()
    logic = opened(clock=clock)
    wait(logic, clock, 301)
    logic.relay_changed(True)
    assert logic.card_swiped(USER_A["card_code"]) == "renew"
    logic.relay_changed(False)
    assert logic.card_swiped(USER_A["card_code"]) == "renew_unlock"


def test_failed_takeover_does_not_rescue_the_Phiên():
    clock = FakeClock()
    logic = opened(clock=clock)
    wait(logic, clock, 200)
    logic.card_swiped(USER_B["card_code"])
    logic.takeover_failed()                                     # thẻ không hợp lệ

    assert wait(logic, clock, 101) == ["door_alarm"]
    assert close(logic)["rows"] == [row("open", ng=DNC)]


def test_extended_Phiên_can_still_pass_the_new_deadline():
    clock = FakeClock()
    logic = opened(clock=clock)
    wait(logic, clock, 200)
    logic.card_swiped(USER_A["card_code"])

    assert wait(logic, clock, 301) == ["door_alarm"]


def test_door_error_survives_restart():
    clock = FakeClock()
    logic = opened(clock=clock)
    wait(logic, clock, 301)

    restored = SessionLogic(clock=FakeClock(), wall_clock=FakeWallClock())
    assert restored.restore(json.loads(json.dumps(logic.snapshot())))

    assert restored.door_not_closed
    assert close(restored)["rows"] == [row("open", ng=DNC)]


def test_restored_open_door_gets_a_fresh_5_minutes():
    logic = opened()
    clock = FakeClock()
    restored = SessionLogic(clock=clock, wall_clock=FakeWallClock())
    restored.restore(json.loads(json.dumps(logic.snapshot())))

    assert wait(restored, clock, 299) == []
    assert wait(restored, clock, 2) == ["door_alarm"]


def test_ended_Phiên_reports_its_errors_for_the_notice():
    clock = FakeClock()
    logic = opened(clock=clock)
    wait(logic, clock, 301)

    assert close(logic)["errors"] == [DNC]
    logic.open(USER_B)
    logic.door_changed(True)
    assert close(logic)["errors"] == []


# ---------------------------------------------------------------- Returned by another person (Trả 5, 6)
RBAP = NG_RETURNED_BY_ANOTHER_PERSON


def test_return_5_by_another_person_is_accepted_in_the_name_of_who_returns():
    logic = opened(user=USER_B)                                 # TAG2 do USER_A mượn

    assert logic.device_scanned("TAG2").action == RETURN
    logic.sensor_changed("S2", 1)                               # đặt vào đúng Ô
    ended = close(logic)

    assert ended["rows"] == [row("return", "TAG2", "HS-02", user=USER_B, ng=RBAP)]
    assert ended["errors"] == [RBAP]


def test_return_6_by_another_person_with_door_not_closed():
    clock = FakeClock()
    logic = opened(clock=clock, user=USER_B)
    logic.device_scanned("TAG2")
    logic.sensor_changed("S2", 1)                               # đặt vào đúng Ô
    wait(logic, clock, 301)

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02", user=USER_B, ng=f"{RBAP}, {DNC}")]


def test_return_by_the_borrower_has_no_error():
    logic = opened()
    logic.device_scanned("TAG2")
    logic.sensor_changed("S2", 1)                               # đặt vào đúng Ô

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02")]


def test_return_with_unknown_borrower_has_no_error():
    logic = SessionLogic(clock=FakeClock(), wall_clock=FakeWallClock())
    logic.set_devices([dict(d, borrower=None) for d in devices()])
    logic.open(USER_B)
    logic.door_changed(True)
    logic.device_scanned("TAG2")

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02", user=USER_B)]


def test_borrower_comparison_ignores_case_and_spaces():
    logic = SessionLogic(clock=FakeClock(), wall_clock=FakeWallClock())
    logic.set_devices([dict(d, borrower=" 136392 ") for d in devices()])
    logic.open(USER_A)
    logic.door_changed(True)
    logic.device_scanned("TAG2")

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02")]


def test_device_borrowed_in_earlier_Phiên_returned_by_another_person():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")                                # A mượn TAG1
    close(logic)
    clock.advance(10)
    logic.open(USER_B)                                          # B mở tủ, chưa tải lại DB
    logic.door_changed(True)

    assert logic.device_scanned("TAG1").action == RETURN
    logic.sensor_changed("S1", 1)                               # đặt vào đúng Ô
    assert close(logic)["rows"] == [row("return", "TAG1", "HS-01", user=USER_B, ng=RBAP)]


def test_Taken_without_scan_makes_the_Phiên_person_the_borrower():
    logic = opened()
    logic.sensor_changed("S1", 0)
    close(logic)
    logic.open(USER_B)
    logic.door_changed(True)
    logic.device_scanned("TAG1")
    logic.sensor_changed("S1", 1)                               # đặt vào đúng Ô

    assert close(logic)["rows"] == [row("return", "TAG1", "HS-01", user=USER_B, ng=RBAP)]


def test_DB_reload_during_Phiên_keeps_the_state_at_open():
    clock = FakeClock()
    logic = opened(clock=clock, user=USER_B)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")                                # B mượn TAG1 trong Phiên
    logic.set_devices(devices())                                # DB chưa biết (dòng chưa gửi)
    clock.advance(10)

    assert logic.device_scanned("TAG1").action == RETURN
    logic.sensor_changed("S1", 1)                               # đặt vào đúng Ô
    assert close(logic)["rows"] == [row("open", user=USER_B)]  # trước / sau như nhau: không ghi gì


def test_return_by_another_person_survives_restart():
    logic = opened(user=USER_B)
    logic.device_scanned("TAG2")                                # TAG2 do USER_A mượn

    restored = run_after_restart(logic.snapshot(), sensors=(("S1", 1), ("S2", 1)))   # TAG2 đã đặt lại vào Ô

    assert close(restored)["rows"] == [row("return", "TAG2", "HS-02", user=USER_B, ng=RBAP)]


# ---------------------------------------------------------------- firmware cũ (không báo cửa mở)
def test_old_firmware_counts_5_minutes_from_Phiên_open():
    clock = FakeClock()
    logic = make(clock=clock)
    logic.open(USER_A)                                          # không có tín hiệu cửa mở

    assert wait(logic, clock, 299) == []
    assert wait(logic, clock, 2) == ["door_alarm"]
    assert close(logic)["rows"] == [row("open", ng=DNC)]


def test_old_firmware_closing_in_time_has_no_error():
    clock = FakeClock()
    logic = make(clock=clock)
    logic.open(USER_A)
    wait(logic, clock, 200)

    assert close(logic)["rows"] == [row("open")]


def test_door_open_signal_restarts_the_5_minutes_from_the_door():
    clock = FakeClock()
    logic = make(clock=clock)
    logic.open(USER_A)
    wait(logic, clock, 100)
    logic.door_changed(True)                                    # firmware mới: mốc tính từ lúc cửa mở

    assert wait(logic, clock, 299) == []
    assert wait(logic, clock, 2) == ["door_alarm"]


def test_old_firmware_restored_Phiên_gets_the_5_minutes_again():
    clock = FakeClock()
    logic = make(clock=clock)
    logic.open(USER_A)

    restored = SessionLogic(clock=clock, wall_clock=FakeWallClock())
    assert restored.restore(json.loads(json.dumps(logic.snapshot())))
    assert wait(restored, clock, 301) == ["door_alarm"]


# ---------------------------------------------------------------- Returned without scan (trả không quẹt)
RWS = NG_RETURNED_WITHOUT_SCAN


def test_borrowed_device_put_back_without_scan_is_returned_by_the_Phiên_person():
    logic = opened()
    logic.sensor_changed("S2", 1)                               # TAG2 (đang mượn) đặt lại vào Ô, không quẹt

    ended = close(logic)

    assert ended["rows"] == [row("return", "TAG2", "HS-02", ng=RWS)]
    assert ended["errors"] == [RWS]
    assert ended["new_anomalies"] == set()                      # bảng current: về sẵn sàng
    logic.open(USER_B)
    logic.door_changed(True)
    logic.sensor_changed("S2", 0)
    assert logic.device_scanned("TAG2").action == BORROW


def test_returned_without_scan_with_door_not_closed():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.sensor_changed("S2", 1)
    wait(logic, clock, 301)

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02", ng=f"{RWS}, {DNC}")]


def test_returned_without_scan_by_another_person_is_only_returned_without_scan():
    logic = opened(user=USER_B)                                 # TAG2 do USER_A mượn
    logic.sensor_changed("S2", 1)

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02", user=USER_B, ng=RWS)]


def test_Ô_already_full_before_Phiên_is_not_charged_to_its_person():
    logic = make()
    logic.sensor_changed("S2", 1)                               # Ô của TAG2 có vật từ trước (anomaly)
    logic.open(USER_B)
    logic.door_changed(True)

    ended = close(logic)

    assert ended["rows"] == [row("open", user=USER_B)]
    assert ended["new_anomalies"] == {"S2"}


def test_Ô_full_before_Phiên_taken_then_put_back_is_not_charged():
    logic = make()
    logic.sensor_changed("S2", 1)
    logic.open(USER_B)
    logic.door_changed(True)
    logic.sensor_changed("S2", 0)
    logic.sensor_changed("S2", 1)

    assert close(logic)["rows"] == [row("open", user=USER_B)]


def test_no_Returned_without_scan_when_door_never_opened():
    logic = make()
    logic.door_changed(False)
    logic.open(USER_A)
    logic.sensor_changed("S2", 1)
    logic.relay_changed(False)
    assert logic.end("door_not_opened")["rows"] == []


def test_Ô_without_reading_at_Phiên_open_is_judged_by_its_first_reading():
    logic = SessionLogic(clock=FakeClock(), wall_clock=FakeWallClock())
    logic.set_devices(devices())                                # Mega chưa gửi gì
    logic.open(USER_B)
    logic.door_changed(True)
    logic.sensor_changed("S1", 1)
    logic.sensor_changed("S2", 1)                               # Ô của TAG2 (đang mượn) có vật sẵn

    assert close(logic)["rows"] == [row("open", user=USER_B)]


def test_Ô_without_reading_at_open_then_changed_in_Phiên_is_charged():
    logic = SessionLogic(clock=FakeClock(), wall_clock=FakeWallClock())
    logic.set_devices(devices())
    logic.open(USER_B)
    logic.door_changed(True)
    logic.sensor_changed("S1", 1)
    logic.sensor_changed("S1", 0)                               # lấy ra trong Phiên

    assert close(logic)["rows"] == [row("borrow", "TAG1", "HS-01", user=USER_B, ng=TWS)]


def test_late_door_open_signal_clears_the_old_firmware_alarm():
    clock = FakeClock()
    logic = make(clock=clock)
    logic.open(USER_A)
    wait(logic, clock, 301)                                     # mốc dự phòng (từ lúc mở Phiên) đã qua
    logic.door_changed(True)                                    # tín hiệu cửa mở mới tới: tính lại từ đây

    assert not logic.door_not_closed
    assert close(logic)["rows"] == [row("open")]


def test_firmware_reporting_only_the_lock_still_counts_from_Phiên_open():
    clock = FakeClock()
    logic = make(clock=clock)
    logic.relay_changed(True)                                   # báo RELAY nhưng không báo cửa mở
    logic.open(USER_A)

    assert wait(logic, clock, 301) == ["door_alarm"]


def test_restore_reads_a_snapshot_saved_by_the_previous_version():
    logic = make()
    logic.sensor_changed("S1", 0)
    logic.open(USER_B)
    logic.door_changed(True)
    saved = logic.snapshot()
    del saved["slot_at_open"], saved["at_open"]
    saved["empty_at_open"] = ["S1"]                             # Phiên lưu bằng bản trước

    restored = run_after_restart(saved, sensors=(("S1", 0), ("S2", 0)))

    assert close(restored)["rows"] == [row("open", user=USER_B)]


# ---------------------------------------------------------------- Wrong return position (Trả 3, 4, 7, 8) và đặt nhầm Ô
WRP = NG_WRONG_RETURN_POSITION


def test_return_3_scanned_but_not_put_in_is_not_returned():
    """Q45: quẹt trả mà không đặt vào tủ (số thiết bị đặt vào ít hơn số quẹt) -> chưa trả, không ghi dòng Trả."""
    logic = opened()
    logic.device_scanned("TAG2")

    ended = close(logic)
    assert ended["rows"] == [row("open")]
    assert logic.device_scanned("TAG2").reason == "no_session"
    assert ended["new_anomalies"] == set()                      # vẫn đang mượn, Ô trống: khớp


def test_return_4_scanned_but_not_put_in_is_not_returned():
    """Q45: quẹt trả mà không đặt vào tủ (số thiết bị đặt vào ít hơn số quẹt) -> chưa trả, không ghi dòng Trả."""
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.device_scanned("TAG2")
    wait(logic, clock, 301)

    assert close(logic)["rows"] == [row("open", ng=DNC)]


def test_return_7_scanned_but_not_put_in_is_not_returned():
    """Q45: quẹt trả mà không đặt vào tủ (số thiết bị đặt vào ít hơn số quẹt) -> chưa trả, không ghi dòng Trả."""
    logic = opened(user=USER_B)
    logic.device_scanned("TAG2")

    ended = close(logic)
    assert ended["rows"] == [row("open", user=USER_B)]
    assert logic.device_scanned("TAG2").reason == "no_session"
    assert ended["new_anomalies"] == set()                      # vẫn đang mượn, Ô trống: khớp


def test_return_8_scanned_but_not_put_in_is_not_returned():
    """Q45: quẹt trả mà không đặt vào tủ (số thiết bị đặt vào ít hơn số quẹt) -> chưa trả, không ghi dòng Trả."""
    clock = FakeClock()
    logic = opened(clock=clock, user=USER_B)
    logic.device_scanned("TAG2")
    wait(logic, clock, 301)

    assert close(logic)["rows"] == [row("open", user=USER_B, ng=DNC)]


def test_return_put_in_its_own_Ô_has_no_error():
    logic = opened()
    logic.device_scanned("TAG2")
    logic.sensor_changed("S2", 1)

    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02")]


def many_borrowed(clock=None):
    """TAG2, TAG4, TAG5, TAG6 đều do USER_A mượn, Ô S2, S4, S5, S6 trống."""
    logic = SessionLogic(clock=clock or FakeClock(), wall_clock=FakeWallClock())
    extra = [{"id": f"TAG{n}", "sensor": f"S{n}", "status": "borrowed", "name": f"HS-0{n}", "borrower": "136392"}
             for n in (4, 5, 6)]
    logic.set_devices(devices() + extra)
    for sensor, value in (("S1", 1), ("S2", 0), ("S4", 0), ("S5", 0), ("S6", 0)):
        logic.sensor_changed(sensor, value)
    logic.open(USER_A)
    logic.door_changed(True)
    return logic


def test_returned_into_another_borrowed_device_Ô_is_only_wrong_return_position():
    logic = many_borrowed()
    logic.device_scanned("TAG2")
    logic.sensor_changed("S4", 1)                               # TAG2 đặt nhầm vào Ô S4 (TAG4 vẫn đang mượn)

    ended = close(logic)

    assert ended["rows"] == [row("return", "TAG2", "HS-02", ng=WRP)]   # Ô S4 không sinh Returned without scan
    assert ended["errors"] == [WRP]


def test_next_device_cannot_be_scanned_until_the_returned_one_is_put_in():
    clock = FakeClock()
    logic = many_borrowed(clock)
    logic.device_scanned("TAG2")                                # ô S2 sáng cam
    clock.advance(10)

    assert logic.device_scanned("TAG4").reason == "put_other_first"
    logic.sensor_changed("S2", 1)                               # đặt TAG2 vào đúng ô
    assert logic.device_scanned("TAG4").action == RETURN


def test_wrong_Ô_while_guided_keeps_waiting_and_is_wrong_return_position():
    clock = FakeClock()
    logic = many_borrowed(clock)
    logic.device_scanned("TAG2")
    logic.sensor_changed("S5", 1)                               # đặt nhầm vào ô S5 -> ô S5 lệch (tím)

    assert logic.awaiting_put == {"TAG2"}                        # ô S2 vẫn cam
    assert logic.pending == {"S5": RETURN}
    clock.advance(10)
    assert logic.device_scanned("TAG4").reason == "put_other_first"
    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02", ng=WRP)]   # ô S5 không sinh Returned without scan


def test_one_wrong_return_and_two_full_Ô_is_wrong_position_and_no_guess_for_the_Ô():
    logic = many_borrowed()
    logic.device_scanned("TAG2")
    logic.sensor_changed("S5", 1)
    logic.sensor_changed("S6", 1)

    ended = close(logic)

    assert [(r["tag"], r["ng_name"]) for r in ended["rows"]] == [("TAG2", WRP)]
    assert ended["new_anomalies"] == {"S2", "S5", "S6"}         # không biết ô nào có TAG2: để PIC kiểm tra


def test_returned_then_borrowed_again_in_the_same_Phiên_records_nothing():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.device_scanned("TAG2")                                # trả
    logic.sensor_changed("S2", 1)                               # đặt vào Ô
    clock.advance(10)
    logic.sensor_changed("S2", 0)                               # lấy ra
    logic.device_scanned("TAG2")                                # rồi mượn lại

    assert close(logic)["rows"] == [row("open")]                # trước / sau: vẫn đang mượn


def test_rescan_after_return_before_putting_it_in_is_not_a_borrow():
    """Đầu đọc bắt lại Tem (sau cửa sổ đọc lặp) khi đang đem thiết bị vừa trả đi đặt: không tính là Mượn."""
    clock = FakeClock()
    logic = opened(clock=clock)
    assert logic.device_scanned("TAG2").action == RETURN
    clock.advance(10)

    decision = logic.device_scanned("TAG2")
    assert not decision.accepted and decision.reason == "put_first"

    logic.sensor_changed("S2", 1)                               # đặt vào Ô
    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02")]


def test_rescan_after_return_is_still_not_a_borrow_after_restore():
    clock = FakeClock()
    logic = opened(clock=clock)
    logic.device_scanned("TAG2")
    state = logic.snapshot()

    restored = SessionLogic(clock=clock, wall_clock=FakeWallClock())
    restored.set_devices(devices())
    assert restored.restore(state)
    clock.advance(10)
    assert restored.device_scanned("TAG2").reason == "put_first"


def test_no_wrong_return_position_when_Ô_reading_is_lost():
    logic = opened()
    logic.device_scanned("TAG2")
    logic.forget_sensor_readings()                              # mất kết nối Mega
    assert close(logic)["rows"] == [row("return", "TAG2", "HS-02")]


def test_returned_into_an_available_device_Ô_cannot_be_told_and_is_not_returned():
    logic = opened()
    logic.device_scanned("TAG2")                                # TAG2 đặt vào Ô S1 (đã có TAG1) -> Ô S2 trống

    assert close(logic)["rows"] == [row("open")]


# ---------------------------------------------------------------- Trả: chờ đặt vào Ô
def test_returned_device_waits_for_its_Ô_before_it_counts_as_in_the_cabinet():
    logic = opened()
    logic.device_scanned("TAG2")
    assert logic.awaiting_put == {"TAG2"}                       # ô hiện "Đã trả - đặt vào ô", chưa xanh

    logic.sensor_changed("S2", 1)                               # đặt vào Ô
    assert logic.awaiting_put == set()


def test_return_scanned_with_device_already_in_its_Ô_does_not_wait():
    logic = opened()
    logic.sensor_changed("S2", 1)
    logic.device_scanned("TAG2")
    assert logic.awaiting_put == set()


def test_waiting_for_Ô_ends_with_the_Phiên():
    logic = opened()
    logic.device_scanned("TAG2")
    assert close(logic)["rows"] == [row("open")]
    assert logic.awaiting_put == set()


# ---------------------------------------------------------------- thiết bị đã quẹt vẫn được theo dõi Ô
def test_borrow_scanned_then_put_back_records_nothing():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")                                # mượn
    logic.sensor_changed("S1", 1)                               # đổi ý, đặt lại

    assert logic.pending == {}                                   # không phải ô lệch
    ended = close(logic)
    assert ended["rows"] == [row("open")]
    assert ended["new_anomalies"] == set()                      # vẫn sẵn sàng, Ô có vật: khớp


def test_returned_put_in_then_taken_out_again_is_not_returned():
    logic = opened()
    logic.device_scanned("TAG2")
    logic.sensor_changed("S2", 1)                               # đặt đúng ô
    logic.sensor_changed("S2", 0)                               # rồi lại lấy ra, không quẹt

    assert close(logic)["rows"] == [row("open")]                # thiết bị vẫn ở ngoài: vẫn đang mượn
