"""
Đường Serial tới Mega: phát hiện Mega / chip USB-serial bị treo (cổng vẫn mở, readline chỉ trả về rỗng)
và kết nối lại, thay vì để cảm biến đứng im mãi.

hardware.py import pigpio / evdev / serial (chỉ có trên Pi) -> thay bằng module giả trước khi import.
"""
import sys
import types

import pytest


def _stub(name, **attrs):
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    return mod


@pytest.fixture
def hardware(monkeypatch):
    serial_mod = _stub("serial", Serial=None)
    tools = _stub("serial.tools")
    list_ports = _stub("serial.tools.list_ports", comports=lambda: [])
    serial_mod.tools = tools
    tools.list_ports = list_ports
    evdev_mod = _stub("evdev", ecodes=_stub("ecodes", KEY={}, EV_KEY=1))
    for name, mod in {"pigpio": _stub("pigpio"), "evdev": evdev_mod, "serial": serial_mod,
                      "serial.tools": tools, "serial.tools.list_ports": list_ports}.items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.delitem(sys.modules, "hardware", raising=False)
    import hardware
    return hardware


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FakeSerial:
    """Mỗi readline() = 1 s (timeout=1). Trả lời STATUS khi còn 'sống'; treo -> chỉ trả về rỗng."""

    def __init__(self, clock, bridge, alive=True):
        self.clock = clock
        self.bridge = bridge
        self.alive = alive
        self.is_open = True
        self.rx = []
        self.tx = []

    def reset_input_buffer(self):
        self.rx.clear()

    def write(self, data):
        cmd = data.decode().strip()
        self.tx.append(cmd)
        if self.alive and cmd == "STATUS":
            self.rx += [b"S1=1,S2=0\n", b"DOOR=CLOSED\n", b"RELAY=OFF\n"]

    def flush(self):
        pass

    def readline(self):
        if self.rx:
            return self.rx.pop(0)
        self.clock.t += 1.0
        if self.clock.t > 120:   # chặn vòng lặp vô hạn nếu watchdog không hoạt động
            self.bridge.running = False
        return b""

    def close(self):
        self.is_open = False


def make_bridge(hardware, monkeypatch, alive=True):
    clock = Clock()
    monkeypatch.setattr(hardware, "time", types.SimpleNamespace(monotonic=clock, sleep=lambda s: None))
    monkeypatch.setattr(hardware, "SERIAL_IDLE_POLL_S", 10)
    monkeypatch.setattr(hardware, "SERIAL_SILENCE_TIMEOUT_S", 5)
    events = []
    bridge = hardware.ArduinoSerialBridge(
        on_sensor_change=lambda s, v: events.append(("sensor", s, v)),
        on_relay_change=lambda on: events.append(("relay", on)),
        on_status_change=lambda ok, detail: events.append(("status", ok)),
    )
    port = FakeSerial(clock, bridge, alive)
    monkeypatch.setattr(bridge, "_open_any_port", lambda: (port, "/dev/ttyFAKE"))
    bridge.running = True
    return bridge, port, clock, events


def test_watchdog_polls_after_idle_then_declares_dead(hardware):
    clock = Clock()
    wd = hardware.LinkWatchdog(clock, poll_s=10, timeout_s=5)
    clock.t = 9
    assert wd.check() is None
    clock.t = 10
    assert wd.check() == "poll"
    wd.polled()
    clock.t = 14
    assert wd.check() is None
    clock.t = 15
    assert wd.check() == "dead"


def test_watchdog_answer_clears_the_poll(hardware):
    clock = Clock()
    wd = hardware.LinkWatchdog(clock, poll_s=10, timeout_s=5)
    clock.t = 10
    wd.polled()
    clock.t = 12
    wd.heard()
    clock.t = 20
    assert wd.check() is None
    clock.t = 22
    assert wd.check() == "poll"


def test_mega_that_stops_answering_is_reported_offline_and_port_closed(hardware, monkeypatch):
    bridge, port, clock, events = make_bridge(hardware, monkeypatch)
    port.alive = True
    real_write = port.write

    def write(data):   # trả lời STATUS lúc kết nối, sau đó treo
        real_write(data)
        port.alive = False
    port.write = write

    bridge._connect_and_read()

    assert ("sensor", "S1", 1) in events
    assert events[0] == ("status", True)
    assert events[-1] == ("status", False)          # GUI biết mất Mega -> hiện "?" và kết nối lại
    assert not port.is_open
    assert clock.t < 30                              # phát hiện trong ~ poll_s + timeout_s
    assert port.tx.count("STATUS") == 2              # lúc kết nối + 1 lần hỏi khi im lặng


def test_live_mega_is_polled_but_never_dropped(hardware, monkeypatch):
    bridge, port, clock, events = make_bridge(hardware, monkeypatch)

    bridge._connect_and_read()                       # chạy tới khi FakeSerial dừng ở t > 120 s

    assert ("status", False) not in events
    assert port.tx.count("STATUS") >= 10
    # STATUS định kỳ gửi lại RELAY=OFF nhiều lần -> GUI chỉ nhận 1 lần
    assert events.count(("relay", False)) == 1


def test_relay_reported_only_on_change(hardware, monkeypatch):
    bridge, _, _, events = make_bridge(hardware, monkeypatch)
    for line in ["RELAY=OFF", "RELAY=OFF", "RELAY=ON", "RELAY=ON", "RELAY=OFF"]:
        bridge._handle_line(line)
    assert [e for e in events if e[0] == "relay"] == [("relay", False), ("relay", True), ("relay", False)]


def test_read_thread_survives_unexpected_errors(hardware, monkeypatch):
    bridge, _, _, _ = make_bridge(hardware, monkeypatch)
    calls = []

    def boom():
        calls.append(1)
        if len(calls) >= 3:
            bridge.running = False
        raise RuntimeError("lỗi bất ngờ")
    monkeypatch.setattr(bridge, "_connect_and_read", boom)

    bridge._read_worker()                            # không được ném lỗi ra ngoài (luồng chết)
    assert len(calls) == 3
