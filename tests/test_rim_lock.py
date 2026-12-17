"""
Khóa rim lock trên GPIO Pi (relay): quẹt thẻ hợp lệ -> nhả khóa, giữ tới khi cửa đóng (cả 2 reed đều đóng);
nhả mà không ai mở cửa trong unlock_timeout_s -> khóa lại. Chạy với pi giả (máy test không có pigpio).
"""
import sys
import time
import types
from unittest import mock

import pytest

for _name in ("pigpio", "evdev", "serial", "serial.tools", "serial.tools.list_ports"):
    sys.modules.setdefault(_name, mock.MagicMock(name=_name))

from hardware import RimLock  # noqa: E402

GPIO = 18


class FakePi:
    def __init__(self):
        self.levels = {}

    def set_mode(self, gpio, mode):
        pass

    def write(self, gpio, level):
        self.levels[gpio] = level


def wait_until(cond, timeout=1.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


@pytest.fixture
def pi():
    return FakePi()


def make(pi, **kw):
    lock = RimLock(pi, GPIO, **kw)
    return lock


def test_starts_locked(pi):
    lock = make(pi)
    assert pi.levels[GPIO] == 0 and not lock.unlocked
    lock.cleanup()


def test_unlock_holds_until_the_door_closes(pi):
    lock = make(pi, unlock_timeout_s=0.2)
    lock.unlock()
    assert pi.levels[GPIO] == 1
    lock.set_door_open(True)
    time.sleep(0.4)                                  # quá giờ chờ mở cửa: cửa đã mở nên vẫn giữ nhả
    assert pi.levels[GPIO] == 1
    lock.set_door_open(False)                        # cả 2 reed đóng -> khóa ngay
    assert pi.levels[GPIO] == 0
    lock.cleanup()


def test_unlocked_but_door_never_opened_relocks_after_the_timeout(pi):
    lock = make(pi, unlock_timeout_s=0.2)
    lock.unlock()
    assert pi.levels[GPIO] == 1
    assert wait_until(lambda: pi.levels[GPIO] == 0)
    lock.cleanup()


def test_door_closed_signal_without_an_unlock_keeps_it_locked(pi):
    lock = make(pi)
    lock.set_door_open(True)
    lock.set_door_open(False)
    assert pi.levels[GPIO] == 0
    lock.cleanup()


def test_door_already_open_when_unlocked_holds_until_it_closes(pi):
    lock = make(pi, unlock_timeout_s=0.2)
    lock.set_door_open(True)
    lock.unlock()
    time.sleep(0.4)
    assert pi.levels[GPIO] == 1
    lock.set_door_open(False)
    assert pi.levels[GPIO] == 0
    lock.cleanup()


def test_active_low_relay_module(pi):
    lock = make(pi, active_level=0)
    assert pi.levels[GPIO] == 1
    lock.unlock()
    assert pi.levels[GPIO] == 0
    lock.cleanup()
    assert pi.levels[GPIO] == 1                      # thoát app: khóa lại


def test_cleanup_locks(pi):
    lock = make(pi)
    lock.unlock()
    lock.cleanup()
    assert pi.levels[GPIO] == 0


def test_lock_relocks_at_once(pi):
    lock = make(pi)
    lock.unlock()
    lock.lock()
    assert pi.levels[GPIO] == 0 and not lock.unlocked
    lock.cleanup()


# ------------------------------------------------------------------ lệnh khóa từ app: Mega + rim lock
from hardware import LockSender  # noqa: E402


def test_open_releases_the_rim_lock_even_without_the_arduino(pi):
    lock = make(pi)
    send = LockSender(lambda cmd: False, lock)       # Arduino không kết nối
    assert send("OPEN") is True                      # app vẫn mở được Phiên
    assert pi.levels[GPIO] == 1
    lock.cleanup()


def test_open_goes_to_both_locks_when_the_arduino_is_there(pi):
    lock = make(pi)
    sent = []
    send = LockSender(lambda cmd: sent.append(cmd) or True, lock)
    assert send("OPEN") is True
    assert sent == ["OPEN"] and pi.levels[GPIO] == 1
    lock.cleanup()


def test_closed_relocks_the_rim_lock_and_tells_the_arduino(pi):
    lock = make(pi)
    sent = []
    send = LockSender(lambda cmd: sent.append(cmd) or True, lock)
    send("OPEN")
    send("CLOSED")
    assert sent == ["OPEN", "CLOSED"] and pi.levels[GPIO] == 0
    lock.cleanup()


def test_without_a_rim_lock_open_depends_on_the_arduino():
    assert LockSender(lambda cmd: False, None)("OPEN") is False
    assert LockSender(lambda cmd: True, None)("OPEN") is True
