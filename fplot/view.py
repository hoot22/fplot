"""fplot.view — 坐标范围、刻度与数字格式化。"""
import math


def auto_axis(vals, q=0.02):
    """分位数裁剪 + padding。避免 1/x 这类被渐近线撑爆视野。"""
    if not vals:
        return -1.0, 1.0
    s = sorted(vals)
    n1 = len(s) - 1
    lo = s[min(n1, max(0, int(round(q * n1))))]
    hi = s[min(n1, max(0, int(round((1 - q) * n1))))]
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


def fmt_num(v):
    if abs(v) < 1e-12:
        return "0"
    if abs(v) >= 1e4 or (abs(v) < 1e-4):
        return f"{v:.2e}"
    return f"{v:.4g}"
