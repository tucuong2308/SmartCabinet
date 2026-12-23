"""Chọn icon thiết bị: theo tên thiết bị trước, Category chỉ dùng khi tên không khớp loại nào."""
import ui_icons


def _item(name, category, control_no="ENG-00001"):
    return {"name": control_no, "raw_data": {"NameOf_Equipment": name, "Category": category}}


def test_speaker_on_the_laptop_layer_gets_the_speaker_icon():
    assert ui_icons.device_kind(_item("Speaker 04", "Laptop & Others")) == "speaker"


def test_socket_on_the_probe_layer_gets_the_socket_icon():
    assert ui_icons.device_kind(_item("Socket (No 4)", "Passive Probe")) == "socket"


def test_name_with_no_known_kind_falls_back_to_the_category():
    assert ui_icons.device_kind(_item("Thing 7", "Headset")) == "headset"


def test_nothing_known_gives_the_box_icon():
    assert ui_icons.device_kind(_item("Thing 7", "")) == "box"
