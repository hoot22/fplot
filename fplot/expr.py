"""fplot.expr — 表达式：归一化、编译与类型识别。"""
import math
import re


MATH_NS = {k: getattr(math, k) for k in dir(math) if not k.startswith("_")}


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


def compile_fn(src, *vars):
    """编译表达式，求值失败返回 nan 而不是抛异常。"""
    code = compile(normalize(src), "<expr>", "eval")

    def fn(*args):
        try:
            v = float(eval(code, {"__builtins__": {}},
                            {**MATH_NS, **dict(zip(vars, args))}))
            return v if math.isfinite(v) else float("nan")
        except Exception:
            return float("nan")

    return fn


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
