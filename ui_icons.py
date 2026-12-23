"""
Icon vẽ bằng tk.Canvas (không phụ thuộc font emoji -> hiển thị giống nhau trên Raspberry Pi và Windows).

Mọi hàm vẽ nhận (canvas, cx, cy, size, color, bg) và vẽ trong ô vuông size x size có tâm (cx, cy).
"""
import math

# Loại thiết bị -> (từ khóa nhận diện, tên nhóm hiển thị ở ô tầng)
# Thứ tự quan trọng: từ khóa cụ thể đứng trước (VD "passive probe" trước "probe").
DEVICE_KINDS = (
    ("headset", ("headset", "headphone", "tai nghe"), "Headset"),
    ("multimeter", ("multimeter", "multi meter", "multi", "vạn năng", "van nang"), "Multimeter"),
    ("probe", ("passive probe", "probe", "passive", "đầu đo", "dau do"), "Passive Probe"),
    ("manometer", ("manometer", "handy", "áp kế", "ap ke", "pressure"), "Manometer"),
    ("laptop", ("laptop", "notebook", "máy tính", "may tinh", "pc-laptop"), "Laptop"),
    ("speaker", ("speaker", "loa"), "Speaker"),
    ("socket", ("socket", "ổ cắm", "o cam", "adapter", "plug"), "Socket"),
)
KIND_TITLES = {kind: title for kind, _, title in DEVICE_KINDS}
KIND_TITLES["box"] = "Equipment"


def device_kind(item):
    """
    Đoán loại thiết bị để chọn icon: theo tên / mã của thiết bị trước; tên không khớp loại nào mới xét Category.
    (Category thường là nhóm của cả tầng, VD "Laptop & Others": xét chung với tên thì Speaker bị ra icon laptop.)
    """
    raw = item.get("raw_data") or {}
    names = (item.get("name"), item.get("vn_name"), raw.get("NameOf_Equipment"), raw.get("VietNamese_Name"),
             raw.get("equipmentName"), raw.get("equipmentName_EN"), raw.get("equipmentName_VI"))
    for fields in (names, (raw.get("Category"), raw.get("Category1"))):
        text = " ".join(str(v or "") for v in fields).lower()
        for kind, keywords, _ in DEVICE_KINDS:
            if any(k in text for k in keywords):
                return kind
    return "box"


def rrect(c, x1, y1, x2, y2, r, **kw):
    """Hình chữ nhật bo góc (polygon smooth)."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    # Điểm đầu/cuối mỗi cạnh nhân đôi -> cạnh thẳng; điểm góc làm điểm điều khiển -> góc bo tròn đúng bán kính r
    pts = (x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1,
           x2, y1 + r, x2, y1 + r, x2, y2 - r, x2, y2 - r, x2, y2,
           x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2, x1, y2,
           x1, y2 - r, x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1)
    return c.create_polygon(pts, smooth=True, **kw)


def _lw(s, k=0.09):
    return max(1.5, s * k)


# ---------------------------------------------------------------- icon thiết bị
def _headset(c, cx, cy, s, col, bg):
    r = s * 0.36
    lw = _lw(s)
    c.create_arc(cx - r, cy - r - s * 0.04, cx + r, cy + r - s * 0.04, start=0, extent=180,
                 style="arc", outline=col, width=lw)
    w = s * 0.17
    for sx in (-1, 1):
        x_out = cx + sx * (r + lw * 0.4)
        x_in = x_out - sx * w
        rrect(c, min(x_out, x_in), cy - s * 0.04, max(x_out, x_in), cy + s * 0.36, s * 0.06, fill=col, outline=col)
    # mic
    c.create_line(cx + r * 0.85, cy + s * 0.3, cx + s * 0.05, cy + s * 0.42, fill=col, width=max(1, lw * 0.6))


def _mouse(c, cx, cy, s, col, bg):
    # Thân chuột hình bầu dục + khe chia 2 nút + con lăn
    w, h = s * 0.29, s * 0.44
    c.create_oval(cx - w, cy - h, cx + w, cy + h, fill=col, outline=col)
    lw = max(1, s * 0.06)
    split_y = cy - s * 0.05
    c.create_line(cx - w, split_y, cx + w, split_y, fill=bg, width=lw)
    c.create_line(cx, cy - h, cx, split_y, fill=bg, width=lw)
    wr = max(1.5, s * 0.05)
    c.create_oval(cx - wr, cy - s * 0.3, cx + wr, cy - s * 0.15, fill=bg, outline=bg)


def _network(c, cx, cy, s, col, bg):
    q = s * 0.13
    lw = max(1.2, s * 0.06)
    top_y, bot_y, mid_y = cy - s * 0.27, cy + s * 0.28, cy + s * 0.02
    xs = (cx - s * 0.33, cx, cx + s * 0.33)
    c.create_line(cx, top_y + q, cx, mid_y, fill=col, width=lw)
    c.create_line(xs[0], mid_y, xs[2], mid_y, fill=col, width=lw)
    for x in xs:
        c.create_line(x, mid_y, x, bot_y - q, fill=col, width=lw)
        c.create_rectangle(x - q, bot_y - q, x + q, bot_y + q, outline=col, width=lw, fill=bg)
    c.create_rectangle(cx - q, top_y - q, cx + q, top_y + q, outline=col, width=lw, fill=bg)


def _laptop(c, cx, cy, s, col, bg):
    lw = _lw(s)
    rrect(c, cx - s * 0.36, cy - s * 0.33, cx + s * 0.36, cy + s * 0.17, s * 0.04,
          outline=col, width=lw, fill=bg)
    c.create_line(cx - s * 0.48, cy + s * 0.3, cx + s * 0.48, cy + s * 0.3, fill=col, width=lw * 1.4,
                  capstyle="round")


def _phone(c, cx, cy, s, col, bg):
    rrect(c, cx - s * 0.2, cy - s * 0.43, cx + s * 0.2, cy + s * 0.43, s * 0.07, fill=col, outline=col)
    c.create_rectangle(cx - s * 0.12, cy - s * 0.3, cx + s * 0.12, cy + s * 0.2, fill=bg, outline=bg)
    d = s * 0.04
    c.create_oval(cx - d, cy + s * 0.29, cx + d, cy + s * 0.29 + 2 * d, fill=bg, outline=bg)


def _speaker(c, cx, cy, s, col, bg):
    x0 = cx - s * 0.1
    c.create_polygon(cx - s * 0.42, cy - s * 0.14, cx - s * 0.24, cy - s * 0.14, x0 + s * 0.05, cy - s * 0.38,
                     x0 + s * 0.05, cy + s * 0.38, cx - s * 0.24, cy + s * 0.14, cx - s * 0.42, cy + s * 0.14,
                     fill=col, outline=col)
    lw = max(1.2, s * 0.06)
    for r in (s * 0.2, s * 0.36):
        ox = x0 + s * 0.08
        c.create_arc(ox - r, cy - r, ox + r, cy + r, start=-50, extent=100, style="arc", outline=col, width=lw)


def _socket(c, cx, cy, s, col, bg):
    lw = _lw(s, 0.07)
    rrect(c, cx - s * 0.38, cy - s * 0.38, cx + s * 0.38, cy + s * 0.38, s * 0.1, outline=col, width=lw, fill=bg)
    r = s * 0.2
    c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=col, width=lw)
    d = s * 0.035
    for dx in (-0.08, 0.08):
        c.create_oval(cx + dx * s - d, cy - d * 2, cx + dx * s + d, cy + d * 2, fill=col, outline=col)


def _box(c, cx, cy, s, col, bg):
    lw = max(1.2, s * 0.06)
    p = _hex_points(cx, cy, s)
    c.create_polygon(*[v for pt in p for v in pt], outline=col, fill="", width=lw)
    c.create_line(cx, cy, cx, cy + s * 0.42, fill=col, width=lw)
    c.create_line(p[5][0], p[5][1], cx, cy, p[1][0], p[1][1], fill=col, width=lw)


def _multimeter(c, cx, cy, s, col, bg):
    """Đồng hồ vạn năng: thân đứng, màn hình trên, núm xoay giữa, 2 lỗ cắm que đo dưới."""
    rrect(c, cx - s * 0.3, cy - s * 0.44, cx + s * 0.3, cy + s * 0.44, s * 0.09, fill=col, outline=col)
    c.create_rectangle(cx - s * 0.2, cy - s * 0.34, cx + s * 0.2, cy - s * 0.12, fill=bg, outline=bg)
    r = s * 0.13
    c.create_oval(cx - r, cy + s * 0.08 - r, cx + r, cy + s * 0.08 + r, outline=bg, width=max(1, s * 0.05))
    c.create_line(cx, cy + s * 0.08, cx + r * 0.7, cy + s * 0.08 - r * 0.7, fill=bg, width=max(1, s * 0.05))
    d = s * 0.045
    for dx in (-0.13, 0.13):
        c.create_oval(cx + dx * s - d, cy + s * 0.33 - d, cx + dx * s + d, cy + s * 0.33 + d, fill=bg, outline=bg)


def _probe(c, cx, cy, s, col, bg):
    """Đầu đo passive probe: thân chéo + mũi đo + dây cáp cong + kẹp mát."""
    lw = max(2, s * 0.17)
    c.create_line(cx - s * 0.12, cy + s * 0.12, cx + s * 0.2, cy - s * 0.2, fill=col, width=lw, capstyle="round")
    c.create_line(cx + s * 0.2, cy - s * 0.2, cx + s * 0.42, cy - s * 0.42, fill=col, width=max(1, s * 0.05))
    c.create_line(cx + s * 0.12, cy - s * 0.12, cx + s * 0.27, cy - s * 0.27, fill=col, width=max(1.5, s * 0.1))
    c.create_line(cx - s * 0.12, cy + s * 0.12, cx - s * 0.3, cy + s * 0.12, cx - s * 0.36, cy + s * 0.3,
                  cx - s * 0.2, cy + s * 0.42, smooth=True, fill=col, width=max(1, s * 0.06))
    c.create_line(cx + s * 0.02, cy - s * 0.02, cx + s * 0.02, cy + s * 0.26, fill=col, width=max(1, s * 0.05))
    c.create_line(cx - s * 0.03, cy + s * 0.26, cx + s * 0.08, cy + s * 0.26, fill=col, width=max(1, s * 0.07))


def _manometer(c, cx, cy, s, col, bg):
    """Áp kế cầm tay: đầu nối khí trên, thân máy, mặt đồng hồ tròn có kim."""
    c.create_rectangle(cx - s * 0.06, cy - s * 0.46, cx + s * 0.06, cy - s * 0.3, fill=col, outline=col)
    c.create_rectangle(cx - s * 0.12, cy - s * 0.34, cx + s * 0.12, cy - s * 0.27, fill=col, outline=col)
    rrect(c, cx - s * 0.28, cy - s * 0.27, cx + s * 0.28, cy + s * 0.44, s * 0.09, fill=col, outline=col)
    r = s * 0.17
    gy = cy - s * 0.02
    c.create_oval(cx - r, gy - r, cx + r, gy + r, fill=bg, outline=bg)
    c.create_line(cx, gy, cx + r * 0.65, gy - r * 0.55, fill=col, width=max(1, s * 0.05))
    c.create_rectangle(cx - s * 0.16, cy + s * 0.24, cx + s * 0.16, cy + s * 0.33, fill=bg, outline=bg)


def _hex_points(cx, cy, s):
    a, b = s * 0.38, s * 0.21
    return [(cx, cy - s * 0.42), (cx + a, cy - b), (cx + a, cy + b),
            (cx, cy + s * 0.42), (cx - a, cy + b), (cx - a, cy - b)]


_DEVICE_DRAW = {
    "headset": _headset, "multimeter": _multimeter, "probe": _probe, "manometer": _manometer,
    "laptop": _laptop, "speaker": _speaker, "socket": _socket, "box": _box,
    # icon cũ, giữ cho thiết bị khác có thể thêm sau
    "mouse": _mouse, "network": _network, "phone": _phone,
}


def draw_device(c, kind, cx, cy, s, col, bg):
    _DEVICE_DRAW.get(kind, _box)(c, cx, cy, s, col, bg)


# ---------------------------------------------------------------- icon giao diện
def draw_logo(c, cx, cy, s):
    """Khối lập phương 3 mặt (logo SMART CABINET)."""
    top, rt, rb, bot, lb, lt = _hex_points(cx, cy, s)
    ctr = (cx, cy)
    c.create_polygon(*top, *rt, *ctr, *lt, fill="#9cc7ff", outline="#ffffff", width=1)
    c.create_polygon(*lt, *ctr, *bot, *lb, fill="#3b82f6", outline="#ffffff", width=1)
    c.create_polygon(*rt, *rb, *bot, *ctr, fill="#1e40af", outline="#ffffff", width=1)


def draw_calendar(c, cx, cy, s, col):
    lw = max(1.2, s * 0.08)
    rrect(c, cx - s * 0.42, cy - s * 0.32, cx + s * 0.42, cy + s * 0.42, s * 0.08, outline=col, width=lw, fill="")
    c.create_line(cx - s * 0.42, cy - s * 0.1, cx + s * 0.42, cy - s * 0.1, fill=col, width=lw)
    for dx in (-0.2, 0.2):
        c.create_line(cx + dx * s, cy - s * 0.46, cx + dx * s, cy - s * 0.22, fill=col, width=lw)
    d = s * 0.05
    for gx in (-0.2, 0, 0.2):
        for gy in (0.08, 0.26):
            c.create_rectangle(cx + gx * s - d, cy + gy * s - d, cx + gx * s + d, cy + gy * s + d,
                               fill=col, outline=col)


def draw_gear(c, cx, cy, s, col, bg, tags=None):
    teeth, r_out, r_in = 8, s * 0.46, s * 0.34
    pts = []
    for i in range(teeth * 2):
        ang = math.pi * i / teeth
        for da in (-0.17, 0.17):
            r = r_out if i % 2 == 0 else r_in
            pts += [cx + r * math.cos(ang + da), cy + r * math.sin(ang + da)]
    c.create_polygon(pts, fill=col, outline=col, tags=tags)
    h = s * 0.15
    c.create_oval(cx - h, cy - h, cx + h, cy + h, fill=bg, outline=bg, tags=tags)


def draw_status_dot(c, cx, cy, s, col, ring):
    r = s / 2
    c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=ring, outline=ring, tags="dot_ring")
    r2 = r * 0.62
    c.create_oval(cx - r2, cy - r2, cx + r2, cy + r2, fill=col, outline=col, tags="dot")


def draw_megaphone(c, cx, cy, s, col):
    # Loa cầm tay: thân nhỏ phía sau + phễu loe sang phải + vành miệng + tay cầm
    rrect(c, cx - s * 0.44, cy - s * 0.15, cx - s * 0.16, cy + s * 0.13, s * 0.05, fill=col, outline=col)
    c.create_polygon(cx - s * 0.2, cy - s * 0.13, cx + s * 0.3, cy - s * 0.38, cx + s * 0.3, cy + s * 0.36,
                     cx - s * 0.2, cy + s * 0.11, fill=col, outline=col)
    rrect(c, cx + s * 0.27, cy - s * 0.42, cx + s * 0.37, cy + s * 0.4, s * 0.04, fill=col, outline=col)
    c.create_polygon(cx - s * 0.36, cy + s * 0.1, cx - s * 0.22, cy + s * 0.1, cx - s * 0.15, cy + s * 0.42,
                     cx - s * 0.29, cy + s * 0.42, fill=col, outline=col)


def draw_badge(c, kind, cx, cy, s, fill, fg="#ffffff"):
    """Ô vuông bo góc nền đậm + biểu tượng trắng: 'list' (danh sách) hoặc 'info' (tổng quan)."""
    rrect(c, cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2, s * 0.18, fill=fill, outline=fill)
    lw = max(1.5, s * 0.08)
    if kind == "list":
        for dy in (-0.18, 0, 0.18):
            y = cy + dy * s
            c.create_line(cx - s * 0.24, y, cx - s * 0.17, y, fill=fg, width=lw)
            c.create_line(cx - s * 0.08, y, cx + s * 0.26, y, fill=fg, width=lw)
    else:
        r = s * 0.3
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=fg, width=lw)
        c.create_line(cx, cy - s * 0.02, cx, cy + s * 0.16, fill=fg, width=lw)
        d = s * 0.04
        c.create_oval(cx - d, cy - s * 0.15 - d, cx + d, cy - s * 0.15 + d, fill=fg, outline=fg)


def draw_stat_icon(c, kind, cx, cy, s, col, bg):
    """Icon ở 4 ô Overview: total / available / borrowed / overdue."""
    lw = max(1.5, s * 0.08)
    if kind == "total":
        _box(c, cx, cy, s, col, bg)
    elif kind == "available":
        r = s * 0.42
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline=col)
        c.create_line(cx - s * 0.2, cy, cx - s * 0.05, cy + s * 0.16, cx + s * 0.22, cy - s * 0.15,
                      fill=bg, width=lw * 1.2, capstyle="round", joinstyle="round")
    elif kind == "borrowed":
        for ox, k in ((-0.15, 1.0), (0.2, 0.85)):
            x = cx + ox * s
            hr = s * 0.13 * k
            c.create_oval(x - hr, cy - s * 0.3 - hr, x + hr, cy - s * 0.3 + hr, fill=col, outline=col)
            br = s * 0.24 * k
            c.create_arc(x - br, cy - s * 0.08, x + br, cy - s * 0.08 + 2 * br, start=0, extent=180,
                         fill=col, outline=col, style="pieslice")
    else:  # overdue
        c.create_polygon(cx, cy - s * 0.42, cx + s * 0.46, cy + s * 0.38, cx - s * 0.46, cy + s * 0.38,
                         fill=col, outline=col, joinstyle="round")
        c.create_line(cx, cy - s * 0.12, cx, cy + s * 0.14, fill=bg, width=lw * 1.1)
        d = s * 0.05
        c.create_oval(cx - d, cy + s * 0.22 - d, cx + d, cy + s * 0.22 + d, fill=bg, outline=bg)


def draw_door(c, cx, cy, s, col, is_open, tags=None):
    """Cửa tủ: đóng = cánh cửa đặc + tay nắm; mở = khung cửa + cánh hé (hình thang)."""
    lw = max(1.5, s * 0.08)
    x1, y1, x2, y2 = cx - s * 0.3, cy - s * 0.44, cx + s * 0.3, cy + s * 0.44
    if not is_open:
        c.create_rectangle(x1, y1, x2, y2, fill=col, outline=col, tags=tags)
        d = s * 0.06
        c.create_oval(x2 - s * 0.17 - d, cy - d, x2 - s * 0.17 + d, cy + d, fill="", outline="#0b2a5e",
                      width=max(1, s * 0.05), tags=tags)
        return
    c.create_rectangle(x1, y1, x2, y2, outline=col, width=lw, tags=tags)
    # cánh cửa xoay quanh bản lề trái, hé ra ngoài
    c.create_polygon(x1, y1, x1 + s * 0.42, y1 + s * 0.12, x1 + s * 0.42, y2 + s * 0.06, x1, y2,
                     fill=col, outline=col, tags=tags)


def draw_symbol(c, kind, cx, cy, s, col, bg):
    """Biểu tượng cho thông báo (thay emoji): ok / warn / alarm / error / door / lock / unlock / wait / shield."""
    lw = max(1.5, s * 0.09)
    if kind == "ok":
        draw_stat_icon(c, "available", cx, cy, s, col, bg)
    elif kind in ("warn", "alarm"):
        draw_stat_icon(c, "overdue", cx, cy, s, col, bg)
    elif kind == "error":
        r = s * 0.42
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline=col)
        k = s * 0.17
        c.create_line(cx - k, cy - k, cx + k, cy + k, fill=bg, width=lw * 1.2, capstyle="round")
        c.create_line(cx - k, cy + k, cx + k, cy - k, fill=bg, width=lw * 1.2, capstyle="round")
    elif kind == "door":
        draw_door(c, cx, cy, s, col, True)
    elif kind in ("lock", "unlock"):
        rrect(c, cx - s * 0.32, cy - s * 0.04, cx + s * 0.32, cy + s * 0.44, s * 0.07, fill=col, outline=col)
        r = s * 0.2
        sx = cx + (s * 0.2 if kind == "unlock" else 0)
        sy = cy - s * 0.04 - (s * 0.1 if kind == "unlock" else 0)
        c.create_arc(sx - r, sy - r * 1.6, sx + r, sy + r * 1.2, start=0, extent=180, style="arc",
                     outline=col, width=lw)
        c.create_line(sx - r, sy - r * 0.2, sx - r, sy + s * 0.06, fill=col, width=lw)
        c.create_line(sx + r, sy - r * 0.2, sx + r, sy + s * 0.06, fill=col, width=lw)
        d = s * 0.06
        c.create_oval(cx - d, cy + s * 0.16 - d, cx + d, cy + s * 0.16 + d, fill=bg, outline=bg)
    elif kind == "wait":
        c.create_line(cx - s * 0.3, cy - s * 0.42, cx + s * 0.3, cy - s * 0.42, fill=col, width=lw)
        c.create_line(cx - s * 0.3, cy + s * 0.42, cx + s * 0.3, cy + s * 0.42, fill=col, width=lw)
        c.create_polygon(cx - s * 0.24, cy - s * 0.38, cx + s * 0.24, cy - s * 0.38, cx, cy,
                         cx + s * 0.24, cy + s * 0.38, cx - s * 0.24, cy + s * 0.38, cx, cy,
                         fill="", outline=col, width=lw * 0.8)
        c.create_polygon(cx - s * 0.14, cy + s * 0.36, cx + s * 0.14, cy + s * 0.36, cx, cy + s * 0.16,
                         fill=col, outline=col)
    elif kind == "shield":
        c.create_polygon(cx, cy - s * 0.44, cx + s * 0.36, cy - s * 0.3, cx + s * 0.32, cy + s * 0.1,
                         cx, cy + s * 0.44, cx - s * 0.32, cy + s * 0.1, cx - s * 0.36, cy - s * 0.3,
                         fill=col, outline=col, smooth=False)
        c.create_line(cx - s * 0.14, cy, cx - s * 0.03, cy + s * 0.12, cx + s * 0.16, cy - s * 0.1,
                      fill=bg, width=lw)
    else:
        draw_megaphone(c, cx, cy, s, col)
