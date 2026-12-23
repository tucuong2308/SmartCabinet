"""Chọn icon thiết bị: chỉ theo tên thiết bị; không đoán theo Category (nhóm của tầng)."""
import ui_icons


def _item(name, category, control_no="ENG-00001"):
    return {"name": control_no, "raw_data": {"NameOf_Equipment": name, "Category": category}}


def test_speaker_on_the_laptop_layer_gets_the_speaker_icon():
    assert ui_icons.device_kind(_item("Speaker 04", "Laptop & Others")) == "speaker"


def test_socket_on_the_probe_layer_gets_the_socket_icon():
    assert ui_icons.device_kind(_item("Socket (No 4)", "Passive Probe")) == "socket"


def test_name_with_no_known_kind_gets_no_icon_even_if_the_category_has_one():
    assert ui_icons.device_kind(_item("Thing 7", "Headset")) is None
