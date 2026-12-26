"""fplot.marks — 标注：零点 / 极值 / 交点检测，点与箭头的参数解析与收集。"""
import math
import sys

from .colors import COLORS, parse_color, split_colors
from .sampling import bisect_root
from .view import fmt_num


MARK_ALIASES = {
    "zero": "zeros", "zeros": "zeros", "零点": "zeros",
    "extremum": "extrema", "extrema": "extrema", "极值": "extrema",
    "cross": "crossings", "crossing": "crossings", "crossings": "crossings",
    "intersection": "crossings", "intersections": "crossings", "交点": "crossings",
    "all": "all", "全部": "all",
}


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
                xr = bisect_root(fn, x1, x2, y1)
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
                xv = bisect_root(lambda z: _deriv(fn, z, h), x0, x2, _deriv(fn, x0, h))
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
            xr = bisect_root(d, prev_x, x, prev_d, 40)
            yr = a(xr)
            if math.isfinite(yr):
                out.append((xr, yr))
                if len(out) >= max_marks:
                    return out
        prev_x, prev_d = x, cur
    return out


def parse_dot_spec(spec, kind):
    """解析 'x,y[,r[,label]]'。第三段是数字就当半径，否则当标签。"""
    parts = spec.split(",")     # 不 strip：保留标签内的空格（如 "A(a, hA)"）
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
    size = 11.0
    if rest:                    # 末位是 4~200 的数字就当字号
        try:
            v = float(rest[-1])
        except ValueError:
            v = None
        if v is not None and 4 <= v <= 200:
            size = v
            rest = rest[:-1]
    color = "#1d1d1f"
    if len(rest) >= 2:          # 末位能解析成颜色就当颜色，否则算标签的一部分
        try:
            color = parse_color(rest[-1])
            rest = rest[:-1]
        except ValueError:
            pass
    label = ",".join(rest).strip()
    if not (0 <= r <= 300):
        raise ValueError(f"--{kind} 半径须在 0~300 之间（0 表示只写文字不画点），收到 {r}")
    if r == 0:
        kind = "text"          # 纯文字：不画点
    return {"type": kind, "x": x, "y": y, "r": r,
            "color": color, "label": label, "size": size}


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
                              "label": f"x={fmt_num(x)}"})
        if "extrema" in want:
            for x, y, k in find_extrema(s["segments"], opts.max_marks, s.get("fn")):
                marks.append({"type": k, "x": x, "y": y, "color": color,
                              "label": f"({fmt_num(x)}, {fmt_num(y)})"})

    if "crossings" in want:
        for x, y in find_crossings(series, x0, x1, opts.max_marks):
            marks.append({"type": "crossing", "x": x, "y": y, "color": pal[0],
                          "label": f"({fmt_num(x)}, {fmt_num(y)})"})

    for p in opts.point:
        parts = p.split(",", 2)
        try:
            px, py = float(parts[0]), float(parts[1])
        except (ValueError, IndexError):
            raise ValueError(f"--point 需形如 x,y 或 x,y,标签，收到 {p!r}")
        label = (parts[2].strip() if len(parts) > 2 and parts[2].strip()
                 else f"({fmt_num(px)}, {fmt_num(py)})")
        marks.append({"type": "point", "x": px, "y": py,
                      "color": "#1d1d1f", "label": label})

    for spec in opts.dot:
        marks.append(parse_dot_spec(spec, "dot"))
    for spec in opts.ring:
        marks.append(parse_dot_spec(spec, "ring"))

    if len(marks) > opts.max_marks:
        print(f"fplot: 共 {len(marks)} 个标注，可能拥挤；可用 --max-marks 限制每类数量",
              file=sys.stderr)

    return marks
