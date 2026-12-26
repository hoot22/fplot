"""fplot.render — SVG 渲染：坐标映射、网格/坐标轴、曲线、标注、图例。"""
import math

from .colors import COLORS
from .view import esc, fmt, nice_ticks


W, H, M = 760, 440, 52


FONT = ('font-family="\'SF Mono\',Menlo,Consolas,\'PingFang SC\','
        '\'Noto Sans CJK SC\',\'Microsoft YaHei\',monospace"')


def build_svg(series, x0, x1, y0, y1, opts):
    """渲染。bare 模式关掉坐标系与图例，只留图形本身（可当示意图用）。"""
    bare = opts.bare
    w, h = opts.canvas
    m = 18 if bare else M
    show_legend = not (bare or opts.no_legend)
    show_axes = not (bare or opts.no_axes)
    show_grid = show_axes and not opts.no_grid

    legend_h = (21 * len(series) + 8) if show_legend else 0
    top = m + legend_h
    pw, ph = w - 2 * m, h - top - m
    pal = opts.colors or COLORS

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
    if not opts.transparent:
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

    _draw_rects(o, opts.rects, sx, sy)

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

    _draw_lines(o, opts.lines, sx, sy)
    _draw_arrows(o, opts.arrows, sx, sy)
    _draw_marks(o, opts.marks, sx, sy, pw, ph, top, m)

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
        size = mk.get("size", 11)
        txt = esc(label)
        tw = (_text_width(label) + 6 if size == 11
              else _text_width(label) * size / 11.0 + 6)
        if kind == "text":
            tx = px - tw / 2            # 纯文字以坐标为中心
            ty = py + (4 if size == 11 else size * 0.36)
        else:
            tx = px + max(8, mk.get("r", 4) + 3)
            if tx + tw > margin + pw - 2:
                tx = px - tw - 8
            ty = py - (9 if size == 11 else size * 0.82)
        hh = 14 if size == 11 else size + 3
        box = (tx, ty - (11 if size == 11 else size), tw, hh)
        step = 15 if size == 11 else hh + 1
        for _ in range(8):
            if not any(_overlap(box, b) for b in placed):
                break
            box = (tx, box[1] - step, tw, hh)
        placed.append(box)
        _label(o, tx, box[1] + (11 if size == 11 else size), txt, col, size)


def _label(o, x, y, txt, col, size=11):
    """标签：先描白边再填色，压在曲线上也能读清，比 paint-order 兼容性好。"""
    sz = "11" if size == 11 else f"{size:g}"
    o.append(f'<text x="{x:.2f}" y="{y:.2f}" fill="#ffffff" stroke="#ffffff" '
             f'stroke-width="3.2" stroke-linejoin="round" font-size="{sz}" '
             f'font-weight="600" {FONT}>{txt}</text>')
    o.append(f'<text x="{x:.2f}" y="{y:.2f}" fill="{col}" font-size="{sz}" '
             f'font-weight="600" {FONT}>{txt}</text>')


def _draw_rects(o, rects, sx, sy):
    """矩形/圆角矩形。X,Y 为左下角，w/h 为数据坐标宽高，r 为圆角像素。"""
    for rc in rects:
        left, right = sx(rc["x"]), sx(rc["x"] + rc["w"])
        top, bottom = sy(rc["y"] + rc["h"]), sy(rc["y"])
        o.append(f'<rect x="{left:.2f}" y="{top:.2f}" width="{right-left:.2f}" '
                 f'height="{bottom-top:.2f}" rx="{rc.get("r", 0):.2f}" '
                 f'fill="{rc.get("fill") or "none"}" stroke="{rc["stroke"]}" '
                 f'stroke-width="{rc.get("width", 1.5)}" clip-path="url(#plot)"/>')


def _draw_lines(o, lines, sx, sy):
    """直线段，支持线宽与虚线（stroke-dasharray）。"""
    for ln in lines:
        x1, y1 = sx(ln["x1"]), sy(ln["y1"])
        x2, y2 = sx(ln["x2"]), sy(ln["y2"])
        dash = ln.get("dash")
        dash_attr = f' stroke-dasharray="{dash[0]},{dash[1]}"' if dash else ""
        cap = "butt" if dash else "round"
        o.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" '
                 f'stroke="{ln["color"]}" stroke-width="{ln.get("width", 2)}" '
                 f'stroke-linecap="{cap}"{dash_attr} clip-path="url(#plot)"/>')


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
