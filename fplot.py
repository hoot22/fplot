#!/usr/bin/env python3
"""
fplot — 零依赖函数图像生成器（SVG 输出），为 AI 调用设计。

支持四种表达式：
  y=sin(x)               显式函数
  x=cos(t), y=sin(t)     参数方程
  r=1+cos(theta)         极坐标
  x^2+y^2=1              隐式方程（marching squares）

设计约束：
  * 只用标准库，python3 就能跑
  * stdout 只输出 JSON，人看的提示走 stderr
  * 不读 stdin、不弹窗、不依赖 TTY
  * 输出 SVG 纯文本，AI 可直接读 / 改 / 嵌入
"""
import argparse
import json
import math
import os
import re
import sys

# ---- 表达式环境 -------------------------------------------------------------

MATH_NS = {k: getattr(math, k) for k in dir(math) if not k.startswith("_")}
MATH_NS.update(abs=abs, min=min, max=max, pow=pow, round=round)
MATH_NS.update(pi=math.pi, e=math.e, tau=math.tau)

# 用户可能写的别名 -> 编译时使用的变量名
# 注意：单字母别名必须按词边界替换，裸 replace 会把 sin() 变成 tin()
ALIASES = {"θ": "theta", "φ": "theta", "u": "t", "s": "t"}


def normalize(src):
    """把人的写法收拾成 Python 合法表达式。"""
    s = src.strip()
    for a, b in ALIASES.items():
        if a.isascii() and a.isalnum():
            s = re.sub(rf"\b{re.escape(a)}\b", b, s)
        else:
            s = s.replace(a, b)
    s = s.replace("^", "**")          # 数学写法 x^2，Python 里 ^ 是异或
    s = re.sub(r"\bln\b", "log", s)   # ln -> log
    return s


def compile_fn(src, var):
    """编译单变量表达式。求值失败返回 nan 而不是抛异常。"""
    code = compile(normalize(src), "<expr>", "eval")

    def fn(v):
        try:
            y = eval(code, {"__builtins__": {}}, {**MATH_NS, var: v})
            y = float(y)
            return y if math.isfinite(y) else float("nan")
        except Exception:
            return float("nan")

    return fn


def compile_fn2(src):
    """编译二元表达式 F(x, y)，用于隐式方程。"""
    code = compile(normalize(src), "<expr>", "eval")

    def fn(x, y):
        try:
            v = eval(code, {"__builtins__": {}}, {**MATH_NS, "x": x, "y": y})
            v = float(v)
            return v if math.isfinite(v) else float("nan")
        except Exception:
            return float("nan")

    return fn


# ---- 表达式识别 -------------------------------------------------------------

def detect(spec):
    """判断表达式类型，返回 (kind, payload)。

    kind: explicit | parametric | polar | implicit
    宽容优先：认错但能画出来，好过让调用方去看文档。
    """
    raw = spec.strip()
    s = normalize(raw)
    has_eq = "=" in s

    # 参数方程：x=..., y=... 或 (..., ...) 且含 t
    if has_eq and re.match(r"^\s*x\s*=", s) and re.search(r"[,;]\s*y\s*=", s):
        parts = re.split(r"[,;]", s, maxsplit=1)
        xexpr = parts[0].split("=", 1)[1]
        yexpr = parts[1].split("=", 1)[1]
        return "parametric", (xexpr, yexpr)
    m = re.match(r"^\(\s*(.+?)\s*,\s*(.+?)\s*\)$", s)
    if m and re.search(r"\bt\b", s):
        return "parametric", (m.group(1), m.group(2))

    # 极坐标
    if re.match(r"^\s*r\s*=", s):
        return "polar", s.split("=", 1)[1]
    if re.search(r"\btheta\b", s):
        return "polar", (s.split("=", 1)[1] if has_eq else s)

    # 显式 y=f(x)
    if re.match(r"^\s*y\s*=", s):
        return "explicit", s.split("=", 1)[1]

    # 隐式：含等号的二元方程，或直接含 y 的表达式
    if has_eq:
        lhs, rhs = s.split("=", 1)
        return "implicit", f"({lhs})-({rhs})"
    if re.search(r"\by\b", s):
        return "implicit", s

    return "explicit", s


# ---- 采样 -------------------------------------------------------------------

def finite_or_none(v):
    return v if isinstance(v, float) and math.isfinite(v) else None


def _refine(fn, xa, ya, xb, yb, depth, thr, out):
    """在陡峭区间内二分加密，让曲线一直画到视野边界而不是半路停住。"""
    if depth == 0:
        return
    xm = 0.5 * (xa + xb)
    ym = fn(xm)
    if not math.isfinite(ym):
        return
    if abs(ym - ya) > thr:
        _refine(fn, xa, ya, xm, ym, depth - 1, thr, out)
    out.append((xm, ym))
    if abs(yb - ym) > thr:
        _refine(fn, xm, ym, xb, yb, depth - 1, thr, out)


def sample_explicit(expr, x0, x1, n):
    fn = compile_fn(expr, "x")
    xs = [x0 + i * (x1 - x0) / (n - 1) for i in range(n)]
    raw = [(x, fn(x)) for x in xs]

    # 以相邻点差的中位数作基准，只对明显陡峭的区间细分。
    # tan 在渐近线附近一步就从 1.4 跳到 200，不细分就会在 1.4 处断掉。
    dys = sorted(abs(raw[i + 1][1] - raw[i][1])
                 for i in range(len(raw) - 1)
                 if math.isfinite(raw[i][1]) and math.isfinite(raw[i + 1][1]))
    thr = max(30.0 * dys[len(dys) // 2], 1e-9) if dys else 1e-9

    pts = [raw[0]]
    for i in range(len(raw) - 1):
        (xa, ya), (xb, yb) = raw[i], raw[i + 1]
        if math.isfinite(ya) and math.isfinite(yb) and abs(yb - ya) > thr:
            buf = []
            _refine(fn, xa, ya, xb, yb, 6, thr, buf)
            pts.extend(buf)
        pts.append((xb, yb))

    seg, segs = [], []
    for x, y in pts:
        if not math.isfinite(y):
            if seg:
                segs.append(seg)
                seg = []
            continue
        seg.append((x, y))
    if seg:
        segs.append(seg)
    return segs


def sample_parametric(xexpr, yexpr, t0, t1, n):
    fx, fy = compile_fn(xexpr, "t"), compile_fn(yexpr, "t")
    seg, segs = [], []
    step = (t1 - t0) / (n - 1)
    for i in range(n):
        t = t0 + i * step
        x, y = finite_or_none(fx(t)), finite_or_none(fy(t))
        if x is None or y is None:
            if seg:
                segs.append(seg)
                seg = []
            continue
        seg.append((x, y))
    if seg:
        segs.append(seg)
    return segs


def sample_polar(rexpr, t0, t1, n):
    fr = compile_fn(rexpr, "theta")
    seg, segs = [], []
    step = (t1 - t0) / (n - 1)
    for i in range(n):
        th = t0 + i * step
        r = finite_or_none(fr(th))
        if r is None:
            if seg:
                segs.append(seg)
                seg = []
            continue
        seg.append((r * math.cos(th), r * math.sin(th)))
    if seg:
        segs.append(seg)
    return segs


def sample_implicit(expr, x0, x1, y0, y1, nx=180):
    """marching squares：在网格上找 F(x,y)=0 的等值线。

    不追求把线段接成闭环，密度够高时视觉上是连续的。
    """
    f = compile_fn2(expr)
    ny = max(40, int(nx * (y1 - y0) / max(1e-9, (x1 - x0))))
    ny = min(ny, 260)
    dx, dy = (x1 - x0) / nx, (y1 - y0) / ny

    g = [[f(x0 + i * dx, y0 + j * dy) for i in range(nx + 1)] for j in range(ny + 1)]

    def interp(pa, va, pb, vb):
        if not (math.isfinite(va) and math.isfinite(vb)) or va == vb:
            return None
        t = va / (va - vb)
        if t < 0 or t > 1:
            return None
        return (pa[0] + t * (pb[0] - pa[0]), pa[1] + t * (pb[1] - pa[1]))

    segs = []
    for j in range(ny):
        for i in range(nx):
            v00, v10 = g[j][i], g[j][i + 1]
            v01, v11 = g[j + 1][i], g[j + 1][i + 1]
            if not all(map(math.isfinite, (v00, v10, v01, v11))):
                continue
            p00 = (x0 + i * dx, y0 + j * dy)
            p10 = (x0 + (i + 1) * dx, y0 + j * dy)
            p01 = (x0 + i * dx, y0 + (j + 1) * dy)
            p11 = (x0 + (i + 1) * dx, y0 + (j + 1) * dy)

            pts = []
            # 四条边
            for pa, va, pb, vb in ((p00, v00, p10, v10), (p10, v10, p11, v11),
                                   (p11, v11, p01, v01), (p01, v01, p00, v00)):
                if (va < 0) != (vb < 0):
                    q = interp(pa, va, pb, vb)
                    if q:
                        pts.append(q)

            if len(pts) == 2:
                segs.append(pts)
            elif len(pts) == 4:
                # 鞍点：用中心值决定怎么配对
                c = (v00 + v10 + v01 + v11) / 4.0
                if c < 0:
                    segs.append([pts[0], pts[1]])
                    segs.append([pts[2], pts[3]])
                else:
                    segs.append([pts[0], pts[3]])
                    segs.append([pts[1], pts[2]])
    return segs


# ---- 标注检测 ---------------------------------------------------------------

def _fmt_num(v):
    if abs(v) < 1e-12:
        return "0"
    if abs(v) >= 1e4 or (abs(v) < 1e-4):
        return f"{v:.2e}"
    return f"{v:.4g}"


def find_zeros(segs, max_marks, fn=None):
    """零点：y 变号处求根。有 fn 就二分到机器精度，否则线性插值。"""
    out = []
    for seg in segs:
        for (x1, y1), (x2, y2) in zip(seg, seg[1:]):
            if y1 == 0.0:
                out.append((x1, 0.0))
                continue
            if y1 * y2 >= 0.0:
                continue
            if fn is None:
                t = y1 / (y1 - y2)
                out.append((x1 + t * (x2 - x1), 0.0))
            else:
                lo, hi, flo = x1, x2, y1
                for _ in range(60):
                    mid = 0.5 * (lo + hi)
                    if mid == lo or mid == hi:
                        break
                    fm = fn(mid)
                    if not math.isfinite(fm):
                        break
                    if flo * fm <= 0:
                        hi = mid
                    else:
                        lo, flo = mid, fm
                xr = 0.5 * (lo + hi)
                out.append((xr if abs(xr) > 1e-12 else 0.0, 0.0))
            if len(out) >= max_marks:
                return out
    return out


def _deriv(fn, x, h):
    return (fn(x + h) - fn(x - h)) / (2.0 * h)


def find_extrema(segs, max_marks, fn=None):
    """极值：中间点比两侧都高/低。有 fn 就对导数二分到机器精度。"""
    out = []
    for seg in segs:
        for i in range(1, len(seg) - 1):
            (x0, y0), (x1, y1), (x2, y2) = seg[i - 1], seg[i], seg[i + 1]
            if (y1 - y0) * (y2 - y1) >= 0:
                continue
            kind = "max" if y1 > y0 else "min"
            if fn is not None and x2 > x0:
                h = max((x2 - x0) / 1000.0, 1e-9)
                lo, hi = x0, x2
                dlo = _deriv(fn, lo, h)
                for _ in range(60):
                    mid = 0.5 * (lo + hi)
                    if mid == lo or mid == hi:
                        break
                    dm = _deriv(fn, mid, h)
                    if not math.isfinite(dm):
                        break
                    if dlo * dm <= 0:
                        hi = mid
                    else:
                        lo, dlo = mid, dm
                xv = 0.5 * (lo + hi)
                yv = fn(xv)
                if not math.isfinite(yv):
                    xv, yv = x1, y1
            else:
                denom = (x0 - x1) * (x0 - x2) * (x1 - x2)
                if abs(denom) < 1e-18:
                    xv, yv = x1, y1
                else:
                    a = (x2 * (y1 - y0) + x1 * (y0 - y2) + x0 * (y2 - y1)) / denom
                    b = (x2 * x2 * (y0 - y1) + x1 * x1 * (y2 - y0) + x0 * x0 * (y1 - y2)) / denom
                    if abs(a) < 1e-18:
                        xv, yv = x1, y1
                    else:
                        xv = -b / (2 * a)
                        yv = a * xv * xv + b * xv + (y1 - a * x1 * x1 - b * x1)
            out.append((xv, yv, kind))
            if len(out) >= max_marks:
                return out
    return out


def find_crossings(series, x0, x1, max_marks):
    """两条显式曲线的交点：差值变号后二分求根。"""
    exp = [s for s in series if s["kind"] == "explicit" and s.get("fn")]
    if len(exp) < 2:
        return []
    a, b = exp[0]["fn"], exp[1]["fn"]
    out = []
    n = 400
    step = (x1 - x0) / (n - 1)

    def d(x):
        va, vb = a(x), b(x)
        if not (math.isfinite(va) and math.isfinite(vb)):
            return float("nan")
        return va - vb

    prev_x, prev_d = x0, d(x0)
    for i in range(1, n):
        x = x0 + i * step
        cur = d(x)
        if math.isfinite(prev_d) and math.isfinite(cur) and prev_d * cur < 0:
            lo, hi, flo = prev_x, x, prev_d
            for _ in range(40):
                mid = 0.5 * (lo + hi)
                fm = d(mid)
                if not math.isfinite(fm):
                    break
                if flo * fm <= 0:
                    hi = mid
                else:
                    lo, flo = mid, fm
            xr = 0.5 * (lo + hi)
            yr = a(xr)
            if math.isfinite(yr):
                out.append((xr, yr))
                if len(out) >= max_marks:
                    return out
        prev_x, prev_d = x, cur
    return out


# ---- 范围计算 ---------------------------------------------------------------

def quantile(vals, q):
    if not vals:
        return 0.0
    s = sorted(vals)
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[i]


def auto_axis(vals, q=0.02):
    """分位数裁剪 + padding。避免 1/x 这类被渐近线撑爆视野。"""
    if not vals:
        return -1.0, 1.0
    lo, hi = quantile(vals, q), quantile(vals, 1 - q)
    if hi - lo < 1e-9:
        c = lo
        pad = max(1.0, abs(c) * 0.2)
        return c - pad, c + pad
    pad = (hi - lo) * 0.08
    return lo - pad, hi + pad


def compute_ranges(series, opts):
    xs = [p[0] for s in series for seg in s["segments"] for p in seg]
    ys = [p[1] for s in series for seg in s["segments"] for p in seg]

    if opts.domain:
        x0, x1 = opts.domain
    elif series and all(s["kind"] == "explicit" for s in series):
        x0, x1 = -10.0, 10.0
    else:
        x0, x1 = auto_axis(xs)

    if opts.yrange:
        y0, y1 = opts.yrange
    else:
        y0, y1 = auto_axis(ys)

    if x1 <= x0:
        x0, x1 = x0 - 1, x0 + 1
    if y1 <= y0:
        y0, y1 = y0 - 1, y0 + 1
    return x0, x1, y0, y1


# ---- 刻度 -------------------------------------------------------------------

def nice_ticks(lo, hi, target=8):
    if hi <= lo:
        return [lo]
    raw = (hi - lo) / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if step >= raw:
            break
    start = math.ceil(lo / step) * step
    ticks, v = [], start
    while v <= hi + step * 1e-9:
        ticks.append(round(v, 10))
        v += step
    return ticks


def fmt(v):
    if abs(v) < 1e-12:
        return "0"
    if abs(v) >= 1e4 or abs(v) < 1e-3:
        return f"{v:.1e}"
    return f"{v:g}"


def esc(t):
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---- SVG --------------------------------------------------------------------

W, H, M = 760, 440, 52
COLORS = ["#2f6fdb", "#d9534f", "#2f9e5f", "#b06ad9", "#e08b1e", "#3aa8b0",
          "#e0729b", "#8b6fe0", "#7cc243", "#c79a1e", "#24488a", "#8b5e3c"]
FONT = ('font-family="\'SF Mono\',Menlo,Consolas,\'PingFang SC\','
        '\'Noto Sans CJK SC\',\'Microsoft YaHei\',monospace"')

# 具名颜色：AI 更容易写 red / 蓝 而不是 #2f6fdb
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


def build_svg(series, x0, x1, y0, y1, opts):
    """渲染。bare 模式关掉坐标系与图例，只留图形本身（可当示意图用）。"""
    bare = getattr(opts, "bare", False)
    w, h = getattr(opts, "canvas", (W, H))
    m = 18 if bare else M
    show_legend = not (bare or getattr(opts, "no_legend", False))
    show_axes = not (bare or getattr(opts, "no_axes", False))
    show_grid = show_axes and not opts.no_grid

    legend_h = (21 * len(series) + 8) if show_legend else 0
    top = m + legend_h
    pw, ph = w - 2 * m, h - top - m
    pal = (getattr(opts, "colors", None) or COLORS)

    if opts.equal:
        sx_, sy_ = pw / (x1 - x0), ph / (y1 - y0)
        s = min(sx_, sy_)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        hw, hh = pw / (2 * s), ph / (2 * s)
        x0, x1, y0, y1 = cx - hw, cx + hw, cy - hh, cy + hh

    def sx(x):
        return m + (x - x0) / (x1 - x0) * pw

    def sy(y):
        return top + (y1 - y) / (y1 - y0) * ph

    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
         f'viewBox="0 0 {w} {h}" role="img">',
         '<defs><clipPath id="plot"><rect x="%d" y="%d" width="%d" height="%d"/>'
         '</clipPath></defs>' % (m, top, pw, ph)]
    if not getattr(opts, "transparent", False):
        o.append(f'<rect width="{w}" height="{h}" fill="#ffffff"/>')

    xt, yt = nice_ticks(x0, x1), nice_ticks(y0, y1)

    if show_grid:
        for x in xt:
            o.append(f'<line x1="{sx(x):.2f}" y1="{top}" x2="{sx(x):.2f}" y2="{top+ph}" '
                     f'stroke="#eef1f5" stroke-width="1"/>')
        for y in yt:
            o.append(f'<line x1="{m}" y1="{sy(y):.2f}" x2="{m+pw}" y2="{sy(y):.2f}" '
                     f'stroke="#eef1f5" stroke-width="1"/>')

    if show_axes:
        if y0 <= 0 <= y1:
            o.append(f'<line x1="{m}" y1="{sy(0):.2f}" x2="{m+pw}" y2="{sy(0):.2f}" '
                     f'stroke="#9aa5b1" stroke-width="1.4"/>')
        if x0 <= 0 <= x1:
            o.append(f'<line x1="{sx(0):.2f}" y1="{top}" x2="{sx(0):.2f}" y2="{top+ph}" '
                     f'stroke="#9aa5b1" stroke-width="1.4"/>')
        for x in xt:
            if x0 <= x <= x1:
                o.append(f'<text x="{sx(x):.2f}" y="{top+ph+18}" text-anchor="middle" '
                         f'fill="#69737a" font-size="11" {FONT}>{fmt(x)}</text>')
        for y in yt:
            if y0 <= y <= y1:
                o.append(f'<text x="{m-8}" y="{sy(y)+4:.2f}" text-anchor="end" '
                         f'fill="#69737a" font-size="11" {FONT}>{fmt(y)}</text>')

    # 断点判据：相邻两点在像素上跨越的距离超过画布短边的一半
    # 兼容 tan 的渐近线（两侧都是有限大数）和参数方程的奇点跳跃
    jump = min(pw, ph) * 0.5
    for idx, s in enumerate(series):
        color = pal[idx % len(pal)]
        for seg in s["segments"]:
            run = []
            for x, y in seg:
                p = (sx(x), sy(y))
                if run and math.hypot(p[0] - run[-1][0], p[1] - run[-1][1]) > jump:
                    if len(run) > 1:
                        o.append(_path(run, color))
                    run = []
                run.append(p)
            if len(run) > 1:
                o.append(_path(run, color))

    _draw_arrows(o, getattr(opts, "arrows", None) or [], sx, sy)
    _draw_marks(o, getattr(opts, "marks", None) or [], sx, sy, pw, ph, top, m)

    if show_legend:
        ly = m + 14
        for idx, s in enumerate(series):
            color = pal[idx % len(pal)]
            o.append(f'<line x1="{m+8}" y1="{ly}" x2="{m+30}" y2="{ly}" '
                     f'stroke="{color}" stroke-width="2.5"/>')
            o.append(f'<text x="{m+36}" y="{ly+4}" fill="#2c3338" font-size="12" '
                     f'{FONT}>{esc(s["label"])}</text>')
            ly += 21

    if opts.title:
        o.append(f'<text x="{w-14}" y="{h-12}" text-anchor="end" fill="#a2adb5" '
                 f'font-size="11" {FONT}>{esc(opts.title)}</text>')

    o.append("</svg>")
    return "\n".join(o), (x0, x1, y0, y1)

def _path(pts, color):
    d = "M" + " L".join(f"{p[0]:.2f},{p[1]:.2f}" for p in pts)
    return (f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2" '
            f'stroke-linejoin="round" stroke-linecap="round" clip-path="url(#plot)"/>')


def _text_width(s):
    """估算标签像素宽度。中文比等宽西文宽一倍左右。"""
    return sum(10.5 if ord(ch) > 0x2E80 else 6.4 for ch in s)


def _overlap(a, b):
    return not (a[0] + a[2] < b[0] or b[0] + b[2] < a[0] or
                a[1] + a[3] < b[1] or b[1] + b[3] < a[1])


def _draw_marks(o, marks, sx, sy, pw, ph, top, margin):
    """圆点/空心圆 + 可选标签。标签做上下避让，避免挤成一团。"""
    placed = []
    for mk in marks:
        px, py = sx(mk["x"]), sy(mk["y"])
        if not (margin - 6 <= px <= margin + pw + 6 and top - 6 <= py <= top + ph + 6):
            continue
        col = mk.get("color", "#2f6fdb")
        kind = mk.get("type")
        if kind == "text":
            pass                        # 只写文字，不画点
        elif kind == "dot":
            r = mk.get("r", 4.0)
            o.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{r:.2f}" fill="{col}"/>')
        elif kind == "ring":
            r = mk.get("r", 6.0)
            o.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{r:.2f}" fill="#ffffff" '
                     f'stroke="{col}" stroke-width="2"/>')
        else:
            o.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3.6" fill="{col}" '
                     f'stroke="#ffffff" stroke-width="1.5"/>')

        label = mk.get("label") or ""
        if not label:
            continue
        txt = esc(label)
        tw = _text_width(label) + 6
        if kind == "text":
            tx = px - tw / 2            # 纯文字以坐标为中心
            ty = py + 4
        else:
            tx = px + max(8, mk.get("r", 4) + 3)
            if tx + tw > margin + pw - 2:
                tx = px - tw - 8
            ty = py - 9
        box = (tx, ty - 11, tw, 14)
        for _ in range(8):
            if not any(_overlap(box, b) for b in placed):
                break
            box = (tx, box[1] - 15, tw, 14)
        placed.append(box)
        # 先描一圈白边再填色：标签压在曲线上也能读清，比 paint-order 兼容性好
        ty = f"{box[1] + 11:.2f}"
        o.append(f'<text x="{tx:.2f}" y="{ty}" fill="#ffffff" stroke="#ffffff" '
                 f'stroke-width="3.2" stroke-linejoin="round" font-size="11" '
                 f'font-weight="600" {FONT}>{txt}</text>')
        o.append(f'<text x="{tx:.2f}" y="{ty}" fill="{col}" font-size="11" '
                 f'font-weight="600" {FONT}>{txt}</text>')


def _draw_arrows(o, arrows, sx, sy):
    """线段 + 实心三角箭头。箭头长度按线长自适应，短线不会顶着大头。"""
    for a in arrows:
        px1, py1 = sx(a["x1"]), sy(a["y1"])
        px2, py2 = sx(a["x2"]), sy(a["y2"])
        dx, dy = px2 - px1, py2 - py1
        L = math.hypot(dx, dy)
        if L < 1e-6:
            continue
        ux, uy = dx / L, dy / L
        head = min(13.0, max(5.0, L * 0.35))
        bx, by = px2 - ux * head, py2 - uy * head
        col = a.get("color", "#1d1d1f")
        o.append(f'<line x1="{px1:.2f}" y1="{py1:.2f}" x2="{bx:.2f}" y2="{by:.2f}" '
                 f'stroke="{col}" stroke-width="2" stroke-linecap="round" '
                 f'clip-path="url(#plot)"/>')
        hw = head * 0.42
        p1 = (px2, py2)
        p2 = (bx - uy * hw, by + ux * hw)
        p3 = (bx + uy * hw, by - ux * hw)
        o.append(f'<polygon points="{p1[0]:.2f},{p1[1]:.2f} {p2[0]:.2f},{p2[1]:.2f} '
                 f'{p3[0]:.2f},{p3[1]:.2f}" fill="{col}" clip-path="url(#plot)"/>')


# ---- 标注收集 ---------------------------------------------------------------

MARK_ALIASES = {
    "zero": "zeros", "zeros": "zeros", "零点": "zeros",
    "extremum": "extrema", "extrema": "extrema", "极值": "extrema",
    "cross": "crossings", "crossing": "crossings", "crossings": "crossings",
    "intersection": "crossings", "intersections": "crossings", "交点": "crossings",
    "all": "all", "全部": "all",
}


def parse_dot_spec(spec, kind):
    """解析 'x,y[,r[,label]]'。第三段是数字就当半径，否则当标签。"""
    parts = [p.strip() for p in spec.split(",")]
    if len(parts) < 2:
        raise ValueError(f"--{kind} 需形如 x,y 或 x,y,半径,标签，收到 {spec!r}")
    try:
        x, y = float(parts[0]), float(parts[1])
    except ValueError:
        raise ValueError(f"--{kind} 的坐标须为数字，收到 {spec!r}")
    r = 4.0 if kind == "dot" else 6.0
    rest = parts[2:]
    if rest:
        try:
            r = float(rest[0])
            rest = rest[1:]
        except ValueError:
            pass
    label = ",".join(rest).strip()
    if not (0 <= r <= 300):
        raise ValueError(f"--{kind} 半径须在 0~300 之间（0 表示只写文字不画点），收到 {r}")
    if r == 0:
        kind = "text"          # 纯文字：不画点
    return {"type": kind, "x": x, "y": y, "r": r,
            "color": "#1d1d1f", "label": label}


def parse_arrow_spec(spec):
    """解析 'x1,y1,x2,y2[,color]'。"""
    parts = split_colors(spec)
    if len(parts) < 4:
        raise ValueError(f"--arrow 需形如 x1,y1,x2,y2[,颜色]，收到 {spec!r}")
    try:
        x1, y1, x2, y2 = (float(parts[i]) for i in range(4))
    except ValueError:
        raise ValueError(f"--arrow 的坐标须为数字，收到 {spec!r}")
    color = "#1d1d1f"
    if len(parts) >= 5 and parts[4]:
        color = parse_color(parts[4])
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "color": color}


def collect_marks(series, opts, x0, x1):
    pal = opts.colors or COLORS
    marks, want = [], set()

    for item in opts.mark:
        for t in item.split(","):
            t = t.strip().lower()
            if not t:
                continue
            k = MARK_ALIASES.get(t)
            if k is None:
                raise ValueError(f"未知的标注类型 {t!r}；可用 zeros / extrema / "
                                 f"crossings / all")
            want.update({"zeros", "extrema", "crossings"} if k == "all" else {k})

    for idx, s in enumerate(series):
        color = pal[idx % len(pal)]
        if s["kind"] != "explicit":
            continue
        if "zeros" in want:
            for x, y in find_zeros(s["segments"], opts.max_marks, s.get("fn")):
                marks.append({"type": "zero", "x": x, "y": y, "color": color,
                              "label": f"x={_fmt_num(x)}"})
        if "extrema" in want:
            for x, y, k in find_extrema(s["segments"], opts.max_marks, s.get("fn")):
                marks.append({"type": k, "x": x, "y": y, "color": color,
                              "label": f"({_fmt_num(x)}, {_fmt_num(y)})"})

    if "crossings" in want:
        for x, y in find_crossings(series, x0, x1, opts.max_marks):
            marks.append({"type": "crossing", "x": x, "y": y, "color": pal[0],
                          "label": f"({_fmt_num(x)}, {_fmt_num(y)})"})

    for p in opts.point:
        parts = p.split(",", 2)
        try:
            px, py = float(parts[0]), float(parts[1])
        except (ValueError, IndexError):
            raise ValueError(f"--point 需形如 x,y 或 x,y,标签，收到 {p!r}")
        label = (parts[2].strip() if len(parts) > 2 and parts[2].strip()
                 else f"({_fmt_num(px)}, {_fmt_num(py)})")
        marks.append({"type": "point", "x": px, "y": py,
                      "color": "#1d1d1f", "label": label})

    for spec in getattr(opts, "dot", []) or []:
        marks.append(parse_dot_spec(spec, "dot"))
    for spec in getattr(opts, "ring", []) or []:
        marks.append(parse_dot_spec(spec, "ring"))

    if len(marks) > opts.max_marks:
        print(f"fplot: 共 {len(marks)} 个标注，可能拥挤；可用 --max-marks 限制每类数量",
              file=sys.stderr)

    return marks


# ---- CLI --------------------------------------------------------------------

def parse_span(s, what):
    m = re.match(r"^\s*(-?[\d.eE+]+)\s*:\s*(-?[\d.eE+]+)\s*$", s)
    if not m:
        raise ValueError(f"{what} 需形如 -10:10，收到 {s!r}")
    a, b = float(m.group(1)), float(m.group(2))
    if b <= a:
        raise ValueError(f"{what} 上界须大于下界，收到 {s!r}")
    return a, b


def fix_argv(argv):
    """把 `--domain -5:5` 归一成 `--domain=-5:5`。

    argparse 会把以 - 开头的值当成选项，而 AI 几乎总是写 `--domain -5:5`。
    这是调用方最常踩的坑，工具内部消化掉。
    """
    valued = ("--domain", "--range", "--t", "--point", "--dot", "--ring", "--arrow")
    out, i = [], 0
    while i < len(argv):
        t = argv[i]
        if t in valued and i + 1 < len(argv):
            out.append(f"{t}={argv[i + 1]}")
            i += 2
            continue
        out.append(t)
        i += 1
    return out


def build_series(spec, opts):
    kind, payload = detect(spec)
    n = max(50, opts.samples)

    fn = None
    if kind == "parametric":
        t0, t1 = opts.t or (0.0, math.tau)
        segs = sample_parametric(payload[0], payload[1], t0, t1, n)
    elif kind == "polar":
        t0, t1 = opts.t or (0.0, math.tau)
        segs = sample_polar(payload, t0, t1, n)
    elif kind == "implicit":
        x0, x1 = opts.domain or (-5.0, 5.0)
        y0, y1 = opts.yrange or (-5.0, 5.0)
        nx = int(min(260, max(80, (n ** 0.5) * 6)))
        segs = sample_implicit(payload, x0, x1, y0, y1, nx)
    else:
        x0, x1 = opts.domain or (-10.0, 10.0)
        segs = sample_explicit(payload, x0, x1, n)
        fn = compile_fn(payload, "x")   # 供交点检测使用

    return {"label": spec.strip(), "kind": kind, "segments": segs, "fn": fn}


def main():
    ap = argparse.ArgumentParser(
        prog="fplot",
        description="函数图像生成器，输出 SVG。支持显式函数 / 参数方程 / 极坐标 / 隐式方程。",
        epilog="""
示例:
  fplot 'y=sin(x)/x' --domain -20:20 -o /tmp/a.svg
  fplot 'x=cos(t), y=sin(t)' --t 0:6.28 -o /tmp/circle.svg
  fplot 'r=1+cos(theta)' -o /tmp/cardioid.svg
  fplot 'x^2+y^2=1' --domain -2:2 --range -2:2 --equal -o /tmp/circle2.svg
  fplot 'y=x^3-3*x' 'y=2*x' --domain -3:3 -o /tmp/two.svg --png

表达式识别: y=... 显式 | x=...,y=... 参数 | r=... 极坐标 | 含 y 与 = 隐式
stdout 输出 JSON；错误走 stderr 且退出码非 0（0 成功 / 2 参数错 / 3 产物非法）。
        """,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("exprs", nargs="+", help="一条或多条表达式")
    ap.add_argument("-o", "--out", default="plot.svg", help="输出 SVG 路径")
    ap.add_argument("--domain", default=None, help="x 范围 x0:x1（显式默认 -10:10）")
    ap.add_argument("--range", dest="y_range", default=None, help="y 范围 y0:y1，默认自动")
    ap.add_argument("--t", default=None, help="参数/角度范围 t0:t1（默认 0:2pi）")
    ap.add_argument("--colors", dest="colors_raw", default=None,
                    help="调色板，逗号分隔，按表达式顺序循环，如 'red,#0a0,蓝'")
    ap.add_argument("--color", action="append", default=[], metavar="N=COLOR",
                    help="单独指定第 N 条线（从 0 开始）的颜色，可重复：--color 0=red")
    ap.add_argument("--mark", action="append", default=[], metavar="TYPE",
                    help="自动标注：zeros / extrema / crossings / all，可重复或逗号分隔")
    ap.add_argument("--point", action="append", default=[], metavar="X,Y[,LABEL]",
                    help="手动标注一个点（小圆点 + 标签），可重复")
    ap.add_argument("--dot", action="append", default=[], metavar="X,Y[,R[,LABEL]]",
                    help="实心点，半径 px 默认 4；R=0 只写文字不画点")
    ap.add_argument("--ring", action="append", default=[], metavar="X,Y[,R[,LABEL]]",
                    help="空心圆，半径 px 默认 6；R=0 只写文字不画点")
    ap.add_argument("--arrow", action="append", default=[], metavar="X1,Y1,X2,Y2[,COLOR]",
                    help="带箭头的线段，从 (X1,Y1) 指向 (X2,Y2)，可指定颜色")
    ap.add_argument("--max-marks", type=int, default=10, help="每类标注数量上限")
    ap.add_argument("--samples", type=int, default=1200, help="采样点数")
    ap.add_argument("--equal", action="store_true", help="等比例坐标轴（画圆不失真）")
    ap.add_argument("--bare", action="store_true",
                    help="示意图模式：关掉坐标轴/网格/刻度/图例，只留图形（隐含 --equal）")
    ap.add_argument("--no-axes", action="store_true", help="只关坐标轴与刻度")
    ap.add_argument("--no-legend", action="store_true", help="只关图例")
    ap.add_argument("--no-equal", action="store_true", help="禁止 bare 模式自动等比例")
    ap.add_argument("--transparent", action="store_true", help="透明背景（不画白底）")
    ap.add_argument("--size", default=None, metavar="WxH", help="画布尺寸，如 800x600")
    ap.add_argument("--no-grid", action="store_true", help="不画网格")
    ap.add_argument("--title", default="", help="右下角标注")
    ap.add_argument("--data", action="store_true", help="JSON 里附带采样点")
    ap.add_argument("--png", action="store_true",
                    help="同时导出同名 PNG（需 rsvg-convert，缺失时仅 stderr 警告）")
    args = ap.parse_args(fix_argv(sys.argv[1:]))

    try:
        args.domain = parse_span(args.domain, "--domain") if args.domain else None
        args.yrange = parse_span(args.y_range, "--range") if args.y_range else None
        args.t = parse_span(args.t, "--t") if args.t else None
    except ValueError as ex:
        print(json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False), flush=True)
        return 2

    args.canvas = (W, H)
    if args.size:
        mt = re.fullmatch(r"\s*(\d+)\s*[xX×]\s*(\d+)\s*", args.size)
        if not mt:
            print(json.dumps({"ok": False, "error": f"--size 需形如 800x600，收到 {args.size!r}"},
                             ensure_ascii=False), flush=True)
            return 2
        cw, ch = int(mt.group(1)), int(mt.group(2))
        if not (100 <= cw <= 4000 and 100 <= ch <= 4000):
            print(json.dumps({"ok": False, "error": "--size 宽高需在 100~4000 之间"},
                             ensure_ascii=False), flush=True)
            return 2
        args.canvas = (cw, ch)

    if args.bare and not args.no_equal:
        args.equal = True

    # 颜色：全局调色板 + 按索引覆盖
    args.colors = None
    try:
        if args.colors_raw:
            args.colors = [parse_color(c) for c in split_colors(args.colors_raw)]
            if not args.colors:
                raise ValueError("--colors 为空")
        for item in args.color:
            if "=" not in item:
                raise ValueError(f"--color 需形如 0=red，收到 {item!r}")
            idx_s, col_s = item.split("=", 1)
            try:
                idx = int(idx_s)
            except ValueError:
                raise ValueError(f"--color 的索引须为整数，收到 {idx_s!r}")
            if idx < 0:
                raise ValueError("--color 索引从 0 开始，不接受负数")
            if args.colors is None:
                args.colors = list(COLORS)
            while len(args.colors) <= idx:
                args.colors.append(COLORS[len(args.colors) % len(COLORS)])
            args.colors[idx] = parse_color(col_s)
    except ValueError as ex:
        print(json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False), flush=True)
        return 2

    series = []
    for spec in args.exprs:
        try:
            series.append(build_series(spec, args))
        except SyntaxError as ex:
            print(json.dumps({"ok": False, "error": f"{spec!r} 语法错误: {ex}"},
                             ensure_ascii=False), flush=True)
            return 2
        except Exception as ex:
            print(json.dumps({"ok": False, "error": f"{spec!r} 求值失败: {ex}"},
                             ensure_ascii=False), flush=True)
            return 2

    if not any(s["segments"] for s in series):
        print(json.dumps({"ok": False, "error": "所有表达式在给定范围内都没有实数值；检查 --domain / --range，"
                               "以及 log/sqrt 的参数是否落在定义域外"},
                         ensure_ascii=False), flush=True)
        return 3

    # 颜色可用性检查：白底上的浅色线几乎不可见，直接提醒而不是等用户发现
    pal = args.colors or COLORS
    if args.colors:
        for c in args.colors:
            if luminance(c) > 0.80:
                print(f"fplot: 颜色 {c} 偏浅，白底上可能看不清", file=sys.stderr)
    if len(series) > len(pal):
        print(f"fplot: {len(series)} 条线但只有 {len(pal)} 种颜色，将循环使用",
              file=sys.stderr)

    x0, x1, y0, y1 = compute_ranges(series, args)

    # bare 模式未指定 --size 时，按图形长宽比定画布，避免等比例后大片留白
    if args.bare and not args.size:
        ratio = (x1 - x0) / (y1 - y0) if y1 > y0 else 1.0
        base = math.sqrt(760 * 440 / max(ratio, 1e-6))
        cw, ch = int(round(base * ratio)), int(round(base))
        args.canvas = (min(1200, max(240, cw)), min(1200, max(240, ch)))

    try:
        args.marks = collect_marks(series, args, x0, x1)
    except ValueError as ex:
        print(json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False), flush=True)
        return 2
    try:
        args.arrows = [parse_arrow_spec(sp) for sp in args.arrow]
    except ValueError as ex:
        print(json.dumps({"ok": False, "error": str(ex)}, ensure_ascii=False), flush=True)
        return 2
    svg, box = build_svg(series, x0, x1, y0, y1, args)

    # 自检：不合法的 SVG 对 AI 是静默失败，宁可这里就报错
    try:
        import xml.etree.ElementTree as ET
        ET.fromstring(svg)
    except ET.ParseError as ex:
        print(json.dumps({"ok": False, "error": f"生成结果非法: {ex}"},
                         ensure_ascii=False), flush=True)
        return 3

    out = os.path.abspath(args.out)
    if os.path.dirname(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(svg)

    png_path = None
    if args.png:
        import shutil
        import subprocess
        png = os.path.splitext(out)[0] + ".png"
        if shutil.which("rsvg-convert"):
            subprocess.run(["rsvg-convert", "-w", str(args.canvas[0] * 2), out, "-o", png],
                           check=False, capture_output=True)
            if os.path.exists(png):
                png_path = png
        if not png_path:
            print("fplot: 未找到 rsvg-convert，跳过 PNG 导出", file=sys.stderr)

    res = {
        "ok": True,
        "path": out,
        "bytes": len(svg.encode("utf-8")),
        "expressions": [{"spec": s["label"], "kind": s["kind"],
                         "segments": len(s["segments"])} for s in series],
        "xrange": [round(box[0], 6), round(box[1], 6)],
        "yrange": [round(box[2], 6), round(box[3], 6)],
        "size": [args.canvas[0], args.canvas[1]],
    }
    if args.marks:
        res["marks"] = [{"type": m["type"], "x": round(m["x"], 6),
                         "y": round(m["y"], 6),
                         **({"r": m["r"]} if "r" in m else {}),
                         "label": m["label"]}
                        for m in args.marks]
    if args.arrows:
        res["arrows"] = [{"from": [round(a["x1"], 4), round(a["y1"], 4)],
                          "to": [round(a["x2"], 4), round(a["y2"], 4)]}
                         for a in args.arrows]
    if png_path:
        res["png"] = png_path
    if args.data:
        res["data"] = [
            {"spec": s["label"],
             "points": [[[round(x, 6), round(y, 6)] for x, y in seg]
                        for seg in s["segments"]]}
            for s in series
        ]
    print(json.dumps(res, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
