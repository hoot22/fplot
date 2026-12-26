"""fplot.cli — 命令行入口：参数解析、主流程、JSON 输出。"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

from .colors import COLORS, luminance, parse_color, parse_palette, split_colors
from .expr import compile_fn, detect
from .marks import collect_marks, parse_arrow_spec
from .render import H, W, build_svg
from .sampling import (sample_explicit, sample_implicit, sample_parametric,
                       sample_polar)
from .view import compute_ranges


def fail(msg, code=2):
    """输出错误 JSON 并返回退出码。"""
    print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False), flush=True)
    return code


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
    valued = ("--domain", "--range", "--t", "--point", "--dot", "--ring", "--arrow",
              "--line", "--rect")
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


def parse_size(s):
    mt = re.fullmatch(r"\s*(\d+)\s*[xX×]\s*(\d+)\s*", s)
    if not mt:
        raise ValueError(f"--size 需形如 800x600，收到 {s!r}")
    cw, ch = int(mt.group(1)), int(mt.group(2))
    if not (100 <= cw <= 4000 and 100 <= ch <= 4000):
        raise ValueError("--size 宽高需在 100~4000 之间")
    return cw, ch


def parse_line_spec(spec):
    """x1,y1,x2,y2[,color[,width[,on,off]]]"""
    parts = split_colors(spec)
    if len(parts) < 4:
        raise ValueError(f"--line 需形如 x1,y1,x2,y2[,颜色[,线宽[,虚线on,off]]]，收到 {spec!r}")
    try:
        x1, y1, x2, y2 = (float(parts[i]) for i in range(4))
    except ValueError:
        raise ValueError(f"--line 的坐标须为数字，收到 {spec!r}")
    color, width, dash = "#1d1d1f", 2.0, None
    rest = parts[4:]
    if rest:
        color = parse_color(rest[0])
        rest = rest[1:]
    if rest:
        try:
            width = float(rest[0])
        except ValueError:
            raise ValueError(f"--line 线宽须为数字，收到 {rest[0]!r}")
        rest = rest[1:]
    if rest:
        if len(rest) != 2:
            raise ValueError("--line 的虚线节距须给两个数字 on,off")
        dash = (float(rest[0]), float(rest[1]))
    if width <= 0 or width > 100:
        raise ValueError(f"--line 线宽须在 0~100 之间，收到 {width}")
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "color": color, "width": width, "dash": dash}


def parse_rect_spec(spec):
    """x,y,w,h[,radius[,stroke[,fill]]]（x,y 为左下角）"""
    parts = split_colors(spec)
    if len(parts) < 4:
        raise ValueError(f"--rect 需形如 x,y,w,h[,圆角[,描边色[,填充色]]]，收到 {spec!r}")
    try:
        x, y, w, h = (float(parts[i]) for i in range(4))
    except ValueError:
        raise ValueError(f"--rect 的坐标/尺寸须为数字，收到 {spec!r}")
    if w <= 0 or h <= 0:
        raise ValueError("--rect 宽高须大于 0")
    radius = float(parts[4]) if len(parts) > 4 else 0.0
    stroke = parse_color(parts[5]) if len(parts) > 5 else "#1d1d1f"
    fill = parse_color(parts[6]) if len(parts) > 6 else None
    return {"x": x, "y": y, "w": w, "h": h, "r": radius,
            "stroke": stroke, "fill": fill}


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


def main(argv=None):
    """CLI 入口。python -m fplot 调用；也可 main([...]) 编程调用。"""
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
    ap.add_argument("exprs", nargs="*", help="一条或多条表达式（也可以只用 --line/--rect/--dot 画示意图）")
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
    ap.add_argument("--line", action="append", default=[], metavar="X1,Y1,X2,Y2[,C[,W[,ON,OFF]]]",
                    help="直线段：颜色 / 线宽 px / 虚线节距 on,off")
    ap.add_argument("--rect", action="append", default=[], metavar="X,Y,W,H[,R[,STROKE[,FILL]]]",
                    help="矩形（X,Y 为左下角），可选圆角半径与填充色")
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
    args = ap.parse_args(fix_argv(list(sys.argv[1:] if argv is None else argv)))

    try:
        args.domain = parse_span(args.domain, "--domain") if args.domain else None
        args.yrange = parse_span(args.y_range, "--range") if args.y_range else None
        args.t = parse_span(args.t, "--t") if args.t else None
        args.canvas = parse_size(args.size) if args.size else (W, H)
        args.colors = parse_palette(args.colors_raw, args.color)
    except ValueError as ex:
        return fail(str(ex))

    if args.bare and not args.no_equal:
        args.equal = True

    if not args.exprs and not (args.line or args.rect or args.dot or args.ring
                               or args.point or args.arrow):
        return fail("没有可画的内容：给一条表达式，或者 --line / --rect / --dot 等图元")

    series = []
    for spec in args.exprs:
        try:
            series.append(build_series(spec, args))
        except SyntaxError as ex:
            return fail(f"{spec!r} 语法错误: {ex}")
        except Exception as ex:
            return fail(f"{spec!r} 求值失败: {ex}")

    if series and not any(s["segments"] for s in series):
        return fail("所有表达式在给定范围内都没有实数值；检查 --domain / --range，"
                    "以及 log/sqrt 的参数是否落在定义域外", 3)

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
        args.arrows = [parse_arrow_spec(sp) for sp in args.arrow]
        args.lines = [parse_line_spec(sp) for sp in args.line]
        args.rects = [parse_rect_spec(sp) for sp in args.rect]
    except ValueError as ex:
        return fail(str(ex))
    svg, box = build_svg(series, x0, x1, y0, y1, args)

    # 自检：不合法的 SVG 对 AI 是静默失败，宁可这里就报错
    try:
        ET.fromstring(svg)
    except ET.ParseError as ex:
        return fail(f"生成结果非法: {ex}", 3)

    out = os.path.abspath(args.out)
    if os.path.dirname(out):
        os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(svg)

    png_path = None
    if args.png:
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
    if args.lines:
        res["lines"] = len(args.lines)
    if args.rects:
        res["rects"] = len(args.rects)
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
