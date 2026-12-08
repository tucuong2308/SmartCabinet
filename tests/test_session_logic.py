"""Logic Phiên, kiểm qua giao diện công khai của session_logic. Mã trường hợp (Mượn 1, Trả 1...) theo sheet `cases`."""
import json

import pytest

from session_logic import BORROW, RETURN, SessionLogic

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
        {"id": "TAG2", "sensor": "S2", "status": "borrowed", "name": "HS-02"},
        {"id": "TAG3", "sensor": "", "status": "available", "name": "NO-SENSOR"},
    ]


def make(enforce=True, clock=None, wall=None, admin_cards=()):
    logic = SessionLogic(sensor_enforce=enforce, clock=clock or FakeClock(), wall_clock=wall or FakeWallClock(),
                         admin_cards=admin_cards)
    logic.set_devices(devices())
    logic.sensor_changed("S1", 1)   # thiết bị sẵn sàng đang nằm trong Ô
    logic.sensor_changed("S2", 0)   # thiết bị đang mượn: Ô trống
    return logic


def opened(enforce=True, clock=None, user=USER_A, wall=None):
    logic = make(enforce, clock, wall)
    logic.open(user)
    logic.door_changed(True)
    return logic


def close(logic):
    assert logic.door_changed(False) == "end"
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


@pytest.mark.parametrize("tag, action", [("TAG1", BORROW), ("TAG2", RETURN)])
def test_demo_mode_decides_by_db_status_without_touching_Ô(tag, action):
    decision = opened(enforce=False).device_scanned(tag)

    assert decision.accepted and decision.action == action


def test_device_without_sensor_decides_by_db_status():
    decision = opened(enforce=True).device_scanned("TAG3")

    assert decision.accepted and decision.action == BORROW


def test_repeat_read_is_ignored_then_scan_returns_it():
    clock = FakeClock()
    logic = opened(enforce=False, clock=clock)
    logic.device_scanned("TAG1")

    clock.advance(4)
    assert logic.device_scanned("TAG1").reason == "repeat_read"

    clock.advance(6)
    decision = logic.device_scanned("TAG1")
    assert decision.accepted and decision.action == RETURN


def test_device_held_at_the_reader_keeps_being_ignored():
    clock = FakeClock()
    logic = opened(enforce=False, clock=clock)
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


def test_other_card_during_Phiên_is_blocked():
    assert opened().card_swiped(USER_B["card_code"]) == "busy"


def test_same_card_before_door_opens_resends_unlock():
    logic = make()
    logic.open(USER_A)
    assert logic.card_swiped(USER_A["card_code"]) == "resend_unlock"
    logic.door_changed(True)
    assert logic.card_swiped(USER_A["card_code"]) == "busy"


def test_admin_card_releases_Phiên_with_red_Ô():
    logic = make(admin_cards=["999"])
    logic.open(USER_A)
    assert logic.card_swiped("999") == "busy"   # không có ô đỏ -> như thẻ khác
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


def test_door_close_with_red_Ô_still_ends_Phiên():
    logic = opened()
    logic.sensor_changed("S1", 0)

    assert logic.door_changed(False) == "end"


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


def test_unscanned_taken_device_becomes_anomaly_after_Phiên_ends():
    logic = opened()
    logic.sensor_changed("S1", 0)

    ended = close(logic)

    assert ended["new_anomalies"] == {"S1"}
    assert logic.pending == {}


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
def run_after_restart(saved, scans_after=()):
    restored = SessionLogic(sensor_enforce=True, clock=FakeClock(), wall_clock=FakeWallClock())
    assert restored.restore(json.loads(json.dumps(saved)))
    restored.set_devices(devices())          # dữ liệu DB tải sau khi khởi động
    restored.sensor_changed("S1", 0)
    restored.sensor_changed("S2", 1)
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
    assert close(restored)["rows"] == expected


def test_restored_Phiên_does_not_borrow_the_same_device_twice():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    restored = run_after_restart(logic.snapshot(), scans_after=["TAG1"])

    assert [r["kind"] for r in close(restored)["rows"]] == ["borrow", "return"]


def test_restored_Phiên_without_scans_still_writes_open_row_with_original_time():
    wall = FakeWallClock()
    logic = make(wall=wall)
    wall.advance(5)
    logic.open(USER_A)
    logic.door_changed(True)

    restored = run_after_restart(logic.snapshot())

    assert close(restored)["rows"] == [row("open", time="2026-12-08 08:05:00")]


def test_nothing_to_save_without_Phiên():
    assert make().snapshot() is None


@pytest.mark.parametrize("bad", [None, {}, {"user": "x", "rows": []}, {"user": USER_A, "rows": [{"kind": "eat"}]}])
def test_invalid_saved_state_is_not_restored(bad):
    logic = SessionLogic(sensor_enforce=True, clock=FakeClock())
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


def test_borrow_rejected_while_Ô_reading_unknown_in_enforce_mode():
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
