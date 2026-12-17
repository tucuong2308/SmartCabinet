"""
Sơ đồ Tủ: Thiết bị được xếp vào Ô theo cột Cabinet_Slot trong DB, dạng `Lx-S0y` = tầng x, Ô số y.

Mỗi tầng là một lưới GRID_SUBCOLS x GRID_SUBROWS ô con (8 x 6):
    - tầng 1-3: 8 Ô, 2 hàng x 4 (Ô 1-4 hàng trên, 5-8 hàng dưới, từ trái sang phải)
    - tầng 4  : 9 Ô; 1-4 là 4 Ô đứng ở nửa trái, 5-6 ở cột 3 (trên / dưới), 7-9 chồng dọc ở cột 4

Hình dạng chỉ theo số Ô, không theo thiết bị: đổi chỗ thiết bị chỉ cần sửa DB.
"""
import re
from collections import namedtuple

GRID_SUBCOLS = 8
GRID_SUBROWS = 6
LAYER_COUNT = 4

# Vị trí của 1 Ô trong lưới ô con của tầng: hàng con, cột con, số hàng con, số cột con
Shape = namedtuple("Shape", "row col rowspan colspan")
# 1 Ô trên sơ đồ: số Ô, hình dạng, thiết bị (None = Ô trống)
Cell = namedtuple("Cell", "number shape device")
Layer = namedtuple("Layer", "number cells")
# layers: 4 tầng theo thứ tự; outside: thiết bị "ngoài sơ đồ" (không vẽ trên lưới); problems: lý do ra ngoài sơ đồ
Placement = namedtuple("Placement", "layers outside problems")


def _grid_shapes():
    """Tầng 1-3: Ô thường = 2 cột con x 3 hàng con."""
    return {n: Shape((n - 1) // 4 * 3, (n - 1) % 4 * 2, 3, 2) for n in range(1, 9)}


def _layer4_shapes():
    shapes = {n: Shape(0, n - 1, 6, 1) for n in range(1, 5)}       # 4 Ô đứng, cao hết tầng
    shapes[5] = Shape(0, 4, 3, 2)                                   # cột 3: trên
    shapes[6] = Shape(3, 4, 3, 2)                                   # cột 3: dưới
    shapes.update({n: Shape((n - 7) * 2, 6, 2, 2) for n in range(7, 10)})   # cột 4: 3 Ô chồng dọc
    return shapes


LAYER_SHAPES = {1: _grid_shapes(), 2: _grid_shapes(), 3: _grid_shapes(), 4: _layer4_shapes()}

_CABINET_SLOT_RE = re.compile(r"L(\d+)-S(\d+)")


def parse_cabinet_slot(value):
    """'L2-S03' / 'l2 - s3' -> (2, 3). Sai dạng hoặc ngoài phạm vi của tầng -> None."""
    m = _CABINET_SLOT_RE.fullmatch(re.sub(r"\s+", "", str(value or "")).upper())
    if not m:
        return None
    layer, number = int(m.group(1)), int(m.group(2))
    return (layer, number) if number in LAYER_SHAPES.get(layer, {}) else None


def place_devices(items):
    """
    Xếp thiết bị vào Ô theo trường "slot" (Cabinet_Slot). Thuần, không ghi log: lớp gọi tự báo `problems`.
    Trống / sai dạng / ngoài phạm vi / trùng Ô (thiết bị sau theo thứ tự DB) -> "ngoài sơ đồ".
    """
    taken, outside, problems = {}, [], []
    for item in items:
        raw = item.get("slot")
        pos = parse_cabinet_slot(raw)
        if pos is None:
            outside.append(item)
            problems.append(f"{item.get('name')}: Cabinet_Slot {raw!r} không hợp lệ")
        elif pos in taken:
            outside.append(item)
            problems.append(f"{item.get('name')}: trùng Ô {raw!r} với {taken[pos].get('name')}")
        else:
            taken[pos] = item
    layers = [Layer(n, [Cell(k, shape, taken.get((n, k))) for k, shape in sorted(LAYER_SHAPES[n].items())])
              for n in range(1, LAYER_COUNT + 1)]
    return Placement(layers, outside, problems)
