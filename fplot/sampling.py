"""fplot.sampling — 采样：显式 / 参数 / 极坐标 / 隐式四种表达式 -> 数据坐标折线段。"""
import math


from .expr import compile_fn


def collect_segments(pts):
    """把带 None 断点的点序列拆成若干连续段。"""
    segs, seg = [], []
    for p in pts:
        if p is None:
            if seg:
                segs.append(seg)
                seg = []
        else:
            seg.append(p)
    if seg:
        segs.append(seg)
    return segs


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

    return collect_segments((x, y) if math.isfinite(y) else None for x, y in pts)


def sample_parametric(xexpr, yexpr, t0, t1, n):
    fx, fy = compile_fn(xexpr, "t"), compile_fn(yexpr, "t")
    pts = []
    for i in range(n):
        t = t0 + i * (t1 - t0) / (n - 1)
        x, y = fx(t), fy(t)
        pts.append((x, y) if math.isfinite(x) and math.isfinite(y) else None)
    return collect_segments(pts)


def sample_polar(rexpr, t0, t1, n):
    fr = compile_fn(rexpr, "theta")
    pts = []
    for i in range(n):
        th = t0 + i * (t1 - t0) / (n - 1)
        r = fr(th)
        pts.append((r * math.cos(th), r * math.sin(th)) if math.isfinite(r) else None)
    return collect_segments(pts)


def sample_implicit(expr, x0, x1, y0, y1, nx=180):
    """marching squares：在网格上找 F(x,y)=0 的等值线。

    不追求把线段接成闭环，密度够高时视觉上是连续的。
    """
    f = compile_fn(expr, "x", "y")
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


def bisect_root(f, lo, hi, flo, iters=60):
    """已知 f(lo)、f(hi) 异号，二分求根。f 返回 nan 时中止。"""
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        if mid == lo or mid == hi:
            break
        fm = f(mid)
        if not math.isfinite(fm):
            break
        if flo * fm <= 0:
            hi = mid
        else:
            lo, flo = mid, fm
    return 0.5 * (lo + hi)
