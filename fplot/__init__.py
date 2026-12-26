"""fplot — 给 AI 调的函数图像生成器。

模块划分：
  expr      表达式归一化、编译、类型识别
  sampling  四种表达式的采样（显式/参数/极坐标/隐式）
  view      坐标范围、刻度、数字格式化
  colors    颜色解析与调色板
  marks     零点/极值/交点检测，点与箭头的参数解析
  render    SVG 渲染
  cli       命令行入口

典型用法：
  from fplot import build_series, compute_ranges, build_svg
  或直接跑命令行：python -m fplot 'y=sin(x)' -o out.svg
"""

from .cli import main
from .colors import COLORS, parse_color, parse_palette
from .expr import compile_fn, detect, normalize
from .marks import collect_marks, find_crossings, find_extrema, find_zeros
from .render import build_svg
from .sampling import (sample_explicit, sample_implicit, sample_parametric,
                       sample_polar)
from .view import auto_axis, compute_ranges, fmt, nice_ticks

__version__ = "0.2.0"

__all__ = [
    "main", "build_svg", "compute_ranges", "auto_axis", "nice_ticks", "fmt",
    "compile_fn", "detect", "normalize",
    "sample_explicit", "sample_parametric", "sample_polar", "sample_implicit",
    "find_zeros", "find_extrema", "find_crossings", "collect_marks",
    "parse_color", "parse_palette", "COLORS", "__version__",
]
