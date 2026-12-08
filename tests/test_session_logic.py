"""Hành vi HIỆN TẠI của logic Phiên, kiểm qua giao diện công khai của session_logic."""
import pytest

from session_logic import BORROW, RETURN, SessionLogic

USER_A = {"code": "136392", "name": "Trần Văn Bình", "dept": "PE1", "card_code": "11111"}
USER_B = {"code": "100001", "name": "Lê Thị Cúc", "dept": "PE2", "card_code": "22222"}


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def devices():
    return [
        {"id": "TAG1", "sensor": "S1", "status": "available", "name": "HS-01"},
        {"id": "TAG2", "sensor": "S2", "status": "borrowed", "name": "HS-02"},
        {"id": "TAG3", "sensor": "", "status": "available", "name": "NO-SENSOR"},
    ]


def make(enforce=True, clock=None):
    logic = SessionLogic(sensor_enforce=enforce, clock=clock or FakeClock())
    logic.set_devices(devices())
    logic.sensor_changed("S1", 1)   # thiết bị sẵn sàng đang nằm trong ô
    logic.sensor_changed("S2", 0)   # thiết bị đang mượn: ô trống
    return logic


def opened(enforce=True, clock=None, user=USER_A):
    logic = make(enforce, clock)
    logic.open(user)
    logic.door_changed(True)
    return logic


# ---------------------------------------------------------------- Mượn
def test_borrow_take_out_then_scan_is_accepted():
    logic = opened()
    logic.sensor_changed("S1", 0)

    decision = logic.device_scanned("TAG1")

    assert decision.accepted
    assert decision.action == BORROW
    assert decision.device["name"] == "HS-01"


def test_borrow_scan_while_device_still_in_slot_is_rejected():
    logic = opened()

    decision = logic.device_scanned("TAG1")

    assert not decision.accepted
    assert decision.reason == "take_out_first"


# ---------------------------------------------------------------- Trả (hành vi hiện tại: đặt vào rồi mới quẹt)
def test_return_place_then_scan_is_accepted():
    logic = opened()
    logic.sensor_changed("S2", 1)

    decision = logic.device_scanned("TAG2")

    assert decision.accepted
    assert decision.action == RETURN


def test_return_scan_before_placing_is_rejected():
    logic = opened()

    decision = logic.device_scanned("TAG2")

    assert not decision.accepted
    assert decision.reason == "place_first"


def test_take_out_and_put_back_cancels_pending_borrow():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.sensor_changed("S1", 1)

    assert logic.device_scanned("TAG1").reason == "take_out_first"
    assert logic.pending == {}


@pytest.mark.parametrize("tag, action", [("TAG1", BORROW), ("TAG2", RETURN)])
def test_demo_mode_decides_by_db_status_without_touching_slot(tag, action):
    logic = opened(enforce=False)

    decision = logic.device_scanned(tag)

    assert decision.accepted and decision.action == action


def test_device_without_sensor_decides_by_db_status():
    logic = opened(enforce=True)

    decision = logic.device_scanned("TAG3")

    assert decision.accepted and decision.action == BORROW


# ---------------------------------------------------------------- giao dịch
def test_after_successful_borrow_repeat_read_is_ignored_then_scan_returns_it():
    clock = FakeClock()
    logic = opened(enforce=False, clock=clock)
    logic.device_scanned("TAG1")
    logic.transaction_done("TAG1", BORROW, ok=True)

    clock.advance(4)
    assert logic.device_scanned("TAG1").reason == "repeat_read"

    clock.advance(2)
    decision = logic.device_scanned("TAG1")
    assert decision.accepted and decision.action == RETURN


def test_successful_borrow_clears_red_slot():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    logic.transaction_done("TAG1", BORROW, ok=True)

    assert logic.pending == {}


def test_failed_transaction_keeps_red_slot_and_allows_retry():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")

    logic.transaction_done("TAG1", BORROW, ok=False)

    assert logic.pending == {"S1": BORROW}
    assert logic.device_scanned("TAG1").accepted


def test_scan_while_transaction_in_flight():
    logic = opened(enforce=False)
    logic.device_scanned("TAG1")

    assert logic.device_scanned("TAG1").reason == "same_tag_processing"
    assert logic.device_scanned("TAG2").reason == "busy"


def test_unknown_tag_is_rejected():
    logic = opened()
    assert logic.device_scanned("NOPE").reason == "unknown_tag"


def test_scan_without_session_is_ignored():
    logic = make()
    assert logic.device_scanned("TAG1").reason == "no_session"


# ---------------------------------------------------------------- Quẹt thẻ
def test_card_without_session_must_be_verified():
    assert make().card_swiped("11111") == "verify"


def test_other_card_during_session_is_blocked():
    logic = opened()
    assert logic.card_swiped(USER_B["card_code"]) == "busy"


def test_same_card_before_door_opens_resends_unlock():
    logic = make()
    logic.open(USER_A)
    assert logic.card_swiped(USER_A["card_code"]) == "resend_unlock"
    logic.door_changed(True)
    assert logic.card_swiped(USER_A["card_code"]) == "busy"


def test_admin_card_releases_session_stuck_on_red_slot():
    logic = SessionLogic(sensor_enforce=True, clock=FakeClock(), admin_cards=["999"])
    logic.set_devices(devices())
    logic.sensor_changed("S1", 1)
    logic.open(USER_A)
    assert logic.card_swiped("999") == "busy"   # không có ô đỏ -> như thẻ khác
    logic.sensor_changed("S1", 0)
    assert logic.card_swiped("999") == "admin_release"


# ---------------------------------------------------------------- kết thúc Phiên
def test_door_close_ends_session():
    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")
    logic.transaction_done("TAG1", BORROW, ok=True)

    assert logic.door_changed(False) == "end"
    ended = logic.end("door_closed")

    assert ended["user"]["code"] == USER_A["code"]
    assert not logic.in_session
    assert logic.card_swiped(USER_B["card_code"]) == "verify"


def test_door_close_with_red_slot_does_not_end_session_in_enforce_mode():
    logic = opened()
    logic.sensor_changed("S1", 0)

    assert logic.door_changed(False) == "blocked_pending"
    assert logic.in_session


def test_door_close_with_red_slot_ends_session_in_demo_mode():
    logic = opened(enforce=False)
    logic.sensor_changed("S1", 0)

    assert logic.door_changed(False) == "end"


def test_closed_signal_before_door_ever_opened_is_ignored():
    logic = make()
    logic.relay_changed(True)        # firmware báo RELAY/DOOR -> biết được cửa chưa mở
    logic.open(USER_A)

    assert logic.door_changed(False) == "ignored"
    assert logic.in_session


def test_lock_released_without_door_opening_ends_session():
    logic = make()
    logic.door_changed(False)        # firmware có báo trạng thái cửa
    logic.open(USER_A)

    assert logic.relay_changed(False) == "end"


def test_unlock_timeout_with_old_firmware_keeps_session():
    logic = make()
    logic.open(USER_A)

    assert logic.unlock_timed_out() is None


def test_unlock_timeout_after_door_opened_keeps_session():
    logic = make()
    logic.relay_changed(True)
    logic.open(USER_A)
    logic.door_changed(True)

    assert logic.unlock_timed_out() is None


def test_finish_button_blocked_by_red_slot_then_allowed():
    logic = opened()
    logic.sensor_changed("S1", 0)
    assert logic.finish_requested() == "blocked_pending"
    logic.sensor_changed("S1", 1)
    assert logic.finish_requested() == "end"


def test_session_timeout_never_ends_session_only_reminds():
    logic = opened()
    assert logic.session_timed_out() == "remind_close_door"
    logic.sensor_changed("S1", 0)
    assert logic.session_timed_out() == "remind_pending_first"
    assert logic.session_timed_out() == "remind_pending"
    assert logic.in_session


# ---------------------------------------------------------------- ngoài Phiên
def test_slot_mismatch_outside_session_is_anomaly_then_red_slot_in_session():
    logic = make()

    assert logic.sensor_changed("S1", 0) == {"S1"}
    assert logic.anomalies == {"S1"}

    logic.open(USER_A)
    assert logic.anomalies == set()
    assert logic.pending == {"S1": BORROW}


def test_unresolved_red_slot_becomes_anomaly_after_session_ends():
    logic = opened(enforce=False)
    logic.sensor_changed("S1", 0)

    ended = logic.end("door_closed")

    assert ended["new_anomalies"] == {"S1"}
    assert logic.pending == {}


# ---------------------------------------------------------------- lưu / khôi phục Phiên
def test_session_with_red_slot_survives_restart():
    logic = opened()
    logic.sensor_changed("S1", 0)
    saved = logic.snapshot()

    restored = SessionLogic(sensor_enforce=True, clock=FakeClock())
    assert restored.restore(saved)
    restored.set_devices(devices())          # dữ liệu DB tải sau khi khởi động
    restored.sensor_changed("S1", 0)

    assert restored.user["code"] == USER_A["code"]
    assert restored.door_changed(False) == "blocked_pending"
    decision = restored.device_scanned("TAG1")
    assert decision.accepted and decision.action == BORROW


def test_snapshot_is_json_serializable():
    import json
    logic = opened()
    logic.sensor_changed("S1", 0)
    assert json.loads(json.dumps(logic.snapshot())) == logic.snapshot()


def test_nothing_to_save_without_red_slot():
    assert opened().snapshot() is None
    assert make().snapshot() is None


def test_demo_mode_neither_saves_nor_restores():
    enforced = opened()
    enforced.sensor_changed("S1", 0)
    saved = enforced.snapshot()

    demo = opened(enforce=False)
    demo.sensor_changed("S1", 0)
    assert demo.snapshot() is None
    assert not SessionLogic(sensor_enforce=False, clock=FakeClock()).restore(saved)


@pytest.mark.parametrize("bad", [None, {}, {"user": "x", "pending": {}}, {"user": USER_A, "pending": {"S1": "EAT"}}])
def test_invalid_saved_state_is_not_restored(bad):
    logic = SessionLogic(sensor_enforce=True, clock=FakeClock())
    assert not logic.restore(bad)
    assert not logic.in_session


# ---------------------------------------------------------------- mất kết nối Arduino
def test_losing_arduino_forgets_readings_and_anomalies_but_keeps_red_slots():
    logic = make()
    logic.sensor_changed("S1", 0)            # anomaly ngoài Phiên
    logic.forget_sensor_readings()
    assert logic.anomalies == set()
    assert logic.sensor_value("S1") is None

    logic = opened()
    logic.sensor_changed("S1", 0)
    logic.forget_sensor_readings()
    assert logic.pending == {"S1": BORROW}


def test_borrow_finishing_after_door_closed_still_counts():
    logic = opened(enforce=False)
    logic.sensor_changed("S1", 0)
    logic.device_scanned("TAG1")
    logic.end("door_closed")                 # cửa đóng khi giao dịch còn đang gửi

    logic.transaction_done("TAG1", BORROW, ok=True)

    assert logic.anomalies == set()          # Ô trống khớp với "đang mượn"
