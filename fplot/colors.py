"""fplot.colors — 颜色解析与调色板。"""
import re


COLORS = ["#2f6fdb", "#d9534f", "#2f9e5f", "#b06ad9", "#e08b1e", "#3aa8b0",
          "#e0729b", "#8b6fe0", "#7cc243", "#c79a1e", "#24488a", "#8b5e3c"]


NAMED = {
    "black": "#1d1d1f", "red": "#d9534f", "orange": "#e08b1e",
    "yellow": "#e3b505", "green": "#2f9e5f", "teal": "#3aa8b0",
    "cyan": "#22a5b8", "blue": "#2f6fdb", "navy": "#24488a",
    "indigo": "#4b4fc4", "violet": "#8b6fe0", "purple": "#b06ad9",
    "magenta": "#c73fa0", "pink": "#e0729b", "brown": "#8b5e3c",
    "gray": "#8a939b", "grey": "#8a939b", "silver": "#a8b0b8",
    "lime": "#7cc243", "gold": "#c79a1e",
}


CN_COLORS = {
    "黑": "black", "红": "red", "橙": "orange", "黄": "yellow", "绿": "green",
    "青": "teal", "蓝": "blue", "靛": "indigo", "紫": "purple", "紫红": "magenta",
    "粉": "pink", "棕": "brown", "灰": "gray", "银": "silver", "金": "gold",
}


def split_colors(s):
    """按逗号拆颜色列表，但不拆括号内的逗号（rgb(10,20,30)）。"""
    out, buf, depth = [], [], 0
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            out.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    out.append("".join(buf))
    return [p.strip() for p in out if p.strip()]


def parse_color(s):
    """解析颜色：CSS 名 / 中文名 / #rgb / #rrggbb / rgb(r,g,b)。失败抛 ValueError。"""
    t = s.strip()
    low = t.lower()

    if low in NAMED:
        return NAMED[low]
    if t in CN_COLORS:
        return NAMED[CN_COLORS[t]]

    m = re.fullmatch(r"#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", low)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return "#" + h.lower()

    m = re.fullmatch(r"rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)", low)
    if m:
        r, g, b = (min(255, int(v)) for v in m.groups())
        return f"#{r:02x}{g:02x}{b:02x}"

    raise ValueError(
        f"无法识别的颜色 {s!r}；可用 CSS 名（red/blue/...）、中文名（红/蓝/...）、"
        f"#rgb、#rrggbb 或 rgb(r,g,b)")


def luminance(hexcolor):
    """相对亮度，用来判断浅色线在白底上会不会看不见。"""
    h = hexcolor.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def parse_palette(raw, overrides):
    """全局调色板 + 按索引覆盖。"""
    pal = None
    if raw:
        pal = [parse_color(c) for c in split_colors(raw)]
        if not pal:
            raise ValueError("--colors 为空")
    for item in overrides:
        if "=" not in item:
            raise ValueError(f"--color 需形如 0=red，收到 {item!r}")
        idx_s, col_s = item.split("=", 1)
        try:
            idx = int(idx_s)
        except ValueError:
            raise ValueError(f"--color 的索引须为整数，收到 {idx_s!r}")
        if idx < 0:
            raise ValueError("--color 索引从 0 开始，不接受负数")
        if pal is None:
            pal = list(COLORS)
        while len(pal) <= idx:
            pal.append(COLORS[len(pal) % len(COLORS)])
        pal[idx] = parse_color(col_s)
    return pal
