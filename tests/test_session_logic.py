"""
Logic Phiên (bản chỉ RFID): các trường hợp biên của mốc 5 phút, khởi động lại và so Người mượn,
chạy thẳng trên module logic (cùng seam với test đầu cuối, không cần server).
"""
import json

import pytest

from session_logic import NG_DOOR_NOT_CLOSED as DNC, NG_RETURNED_BY_ANOTHER_PERSON as RBAP, SessionLogic

A = {"code": "136392", "name": "Trần Văn Bình", "dept": "PE1", "card_code": "11111"}
B = {"code": "100001", "name": "Lê Thị Cúc", "dept": "PE2", "card_code": "22222"}


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make(clock=None, borrower=A["code"]):
    logic = SessionLogic(clock=clock or Clock(), wall_clock=lambda: "2026-12-17 08:00:00")
    logic.set_devices([{"id": "TAG1", "sensor": "S1", "status": "available", "name": "HS-01"},
                       {"id": "TAG2", "sensor": "S2", "status": "borrowed", "name": "HS-02", "borrower": borrower}])
    return logic


def opened(clock=None, user=A, **kw):
    logic = make(clock, **kw)
    logic.open(user)
    logic.door_changed(True)
    return logic


def wait(logic, clock, seconds):
    events = []
    for _ in range(seconds):
        clock.t += 1
        e = logic.tick()
        if e:
            events.append(e)
    return events


def close(logic):
    assert logic.door_changed(False) == "countdown"
    return [(r["kind"], r["tag"], r["user"]["code"], r["ng_name"]) for r in logic.end("countdown_over")["rows"]]


def test_closing_right_at_the_deadline_without_a_tick_still_counts():
    clock = Clock()
    logic = opened(clock)
    clock.t += 300
    assert close(logic) == [("open", None, A["code"], DNC)]


def test_5_minutes_count_from_door_opening_not_from_card_swipe():
    clock = Clock()
    logic = make(clock)
    logic.open(A)
    clock.t += 100                                   # chưa mở cửa
    logic.door_changed(True)
    assert wait(logic, clock, 250) == []
    assert close(logic) == [("open", None, A["code"], "")]


def test_door_error_survives_restart():
    clock = Clock()
    logic = opened(clock)
    wait(logic, clock, 301)
    restored = make()
    assert restored.restore(json.loads(json.dumps(logic.snapshot())))
    restored.door_changed(True)
    assert restored.door_not_closed
    assert close(restored) == [("open", None, A["code"], DNC)]


def test_restored_open_door_gets_a_fresh_5_minutes():
    clock = Clock()
    restored = make(clock)
    assert restored.restore(json.loads(json.dumps(opened().snapshot())))
    assert wait(restored, clock, 299) == []
    assert wait(restored, clock, 2) == ["door_alarm"]


def test_borrower_comparison_ignores_case_and_spaces():
    logic = opened(borrower=" 136392 ")
    assert logic.device_scanned("TAG2").accepted
    assert close(logic) == [("return", "TAG2", A["code"], "")]


def test_return_by_someone_else_is_returned_by_another_person():
    logic = opened(user=B)
    logic.device_scanned("TAG2")
    assert close(logic) == [("return", "TAG2", B["code"], RBAP)]


def test_return_with_unknown_borrower_has_no_error():
    logic = opened(user=B, borrower=None)
    logic.device_scanned("TAG2")
    assert close(logic) == [("return", "TAG2", B["code"], "")]


def test_scans_of_a_Phiên_whose_door_never_opened_are_undone():
    logic = make()
    logic.open(A)
    assert logic.device_scanned("TAG1").accepted
    assert logic.relay_changed(False) == "end"
    assert logic.end("door_not_opened")["rows"] == []
    assert logic.device("TAG1")["status"] == "available"


@pytest.mark.parametrize("bad", [None, "x", {}, {"user": A}, {"user": A, "rows": [{"kind": "weird"}]}])
def test_invalid_saved_state_is_not_restored(bad):
    logic = make()
    assert not logic.restore(bad)
    assert not logic.in_session


def test_door_opening_after_a_restart_during_the_countdown_gets_a_fresh_5_minutes():
    clock = Clock()
    logic = opened(clock)
    assert logic.door_changed(False) == "countdown"
    restored = make(clock)
    assert restored.restore(json.loads(json.dumps(logic.snapshot())))
    assert restored.countdown_remaining == 60
    assert restored.door_changed(True) == "opened" and restored.countdown_remaining is None
    assert wait(restored, clock, 299) == []
    assert wait(restored, clock, 2) == ["door_alarm"]
