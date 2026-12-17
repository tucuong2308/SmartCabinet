"""Xếp Thiết bị vào Ô theo cột Cabinet_Slot (Lx-S0y): spec issue #18, ticket #19."""
from cabinet_layout import place_devices


def dev(slot, name="ENG-1"):
    return {"id": name, "name": name, "slot": slot}


def cell_of(placement, item):
    """(tầng, số Ô) mà thiết bị được xếp vào, hoặc None nếu nằm ngoài sơ đồ."""
    for layer in placement.layers:
        for cell in layer.cells:
            if cell.device is item:
                return layer.number, cell.number
    assert item in placement.outside
    return None


def test_reads_layer_and_Ô_from_Cabinet_Slot():
    a = dev("L2-S03")
    assert cell_of(place_devices([a]), a) == (2, 3)


def test_Cabinet_Slot_ignores_case_and_spaces():
    a, b = dev("l2-s03", "A"), dev(" L4 - S 9 ", "B")
    p = place_devices([a, b])
    assert cell_of(p, a) == (2, 3) and cell_of(p, b) == (4, 9)


def test_layers_1_to_3_have_8_Ô_and_layer_4_has_9():
    p = place_devices([])
    assert [layer.number for layer in p.layers] == [1, 2, 3, 4]
    assert [[c.number for c in layer.cells] for layer in p.layers] == [list(range(1, 9))] * 3 + [list(range(1, 10))]


def test_empty_Ô_are_listed_without_a_device():
    a = dev("L1-S02")
    p = place_devices([a])
    assert [c.device is a for c in p.layers[0].cells] == [False, True] + [False] * 6
    assert all(c.device is None for layer in p.layers[1:] for c in layer.cells)


def test_layer_1_to_3_rows_are_Ô_1_4_on_top_and_5_8_below():
    shapes = {c.number: c.shape for c in place_devices([]).layers[1].cells}
    assert [shapes[n].row for n in range(1, 9)] == [0, 0, 0, 0, 3, 3, 3, 3]
    assert [shapes[n].col for n in range(1, 9)] == [0, 2, 4, 6] * 2


def test_layer_4_keeps_its_shape():
    shapes = {c.number: tuple(c.shape) for c in place_devices([]).layers[3].cells}
    assert shapes == {1: (0, 0, 6, 1), 2: (0, 1, 6, 1), 3: (0, 2, 6, 1), 4: (0, 3, 6, 1),   # 4 Ô đứng
                      5: (0, 4, 3, 2), 6: (3, 4, 3, 2),                                       # áp kế trên / dưới
                      7: (0, 6, 2, 2), 8: (2, 6, 2, 2), 9: (4, 6, 2, 2)}                      # tai nghe chồng dọc


def test_bad_Cabinet_Slot_goes_outside_the_layout_with_a_problem():
    bad = [dev(v, f"D{i}") for i, v in enumerate(
        ("", None, "L2S03", "L2-X03", "L0-S01", "L5-S01", "L1-S09", "L4-S10", "L2-S00"))]
    p = place_devices(bad)
    assert p.outside == bad
    assert len(p.problems) == len(bad)
    assert all(c.device is None for layer in p.layers for c in layer.cells)


def test_two_devices_in_one_Ô_first_in_DB_order_wins():
    first, second = dev("L3-S05", "FIRST"), dev("l3-s5", "SECOND")
    p = place_devices([first, second])
    assert cell_of(p, first) == (3, 5)
    assert p.outside == [second]
    assert len(p.problems) == 1 and "SECOND" in p.problems[0] and "FIRST" in p.problems[0]
