# fplot

给 AI 调的函数图像生成器。零依赖（Python 标准库），产物是 SVG 纯文本 + stdout JSON。

```bash
pip install .                    # 安装后直接用 fplot 命令
python3 -m fplot 'y=sin(x)/x' --domain -20:20 -o /tmp/a.svg --png   # 或用模块方式
```

## 表达式

| 写法 | 类型 | 变量 |
|---|---|---|
| `y=sin(x)`、`sin(x)` | 显式 | `x` |
| `x=cos(t), y=sin(t)`、`(cos(t), sin(t))` | 参数方程 | `t`（别名 `s` `u`） |
| `r=1+cos(theta)` | 极坐标 | `theta`（别名 `θ` `φ`） |
| `x^2+y^2=1`、含 `y` 的等式 | 隐式 | `x`, `y` |

自动识别，不用开关。`^` 当乘方，`ln` 当 `log`，多条表达式可叠加。

## 参数

| 参数 | 说明 |
|---|---|
| `--domain x0:x1` | x 范围（显式默认 -10:10，隐式默认 -5:5） |
| `--range y0:y1` | y 范围，默认按分位数自动算 |
| `--t t0:t1` | 参数/角度范围，默认 `0:2π` |
| `--equal` | 等比例坐标轴 |
| `--samples N` | 采样数，默认 1200 |
| `--bare` | 示意图模式：关坐标轴/网格/图例，自动等比例 + 自动画布 |
| `--no-axes` `--no-legend` `--no-grid` | 单独关掉某项 |
| `--size WxH` `--transparent` | 画布尺寸、透明背景 |
| `--colors '红,#0af,rgb(10,20,30)'` | 调色板，按表达式顺序循环 |
| `--color N=c` | 单改第 N 条线（0 起），可重复 |
| `--mark zeros,extrema,crossings,all` | 自动标注，可重复 |
| `--max-marks N` | 每类标注上限，默认 10 |
| `--point X,Y[,标签]` | 标注点（小圆点 + 标签） |
| `--dot X,Y[,R[,标签[,颜色[,字号]]]]` | 实心点，R 单位 px 默认 4；**R=0 只写文字不画点**，字号默认 11 |
| `--ring X,Y[,R[,标签[,颜色]]]` | 空心圆，R 单位 px 默认 6；R=0 同上 |
| `--arrow X1,Y1,X2,Y2[,颜色]` | 带箭头的线段，可重复 |
| `--line X1,Y1,X2,Y2[,颜色[,线宽[,on,off]]]` | 直线段，支持线宽与虚线 |
| `--rect X,Y,W,H[,圆角[,描边[,填充]]]` | 矩形（X,Y 左下角），可圆角可填充 |
| `--png` | 同时导出同名 PNG（需 `rsvg-convert`） |
| `--data` | JSON 附带采样点 |
| `--title T` | 右下角标注 |

## 示例

```bash
fplot 'y=x^3-3*x' --domain -3:3 --mark all            # 零点 ±1.732，极值 (±1, ∓2)
fplot 'y=sin(x)' 'y=0.3*x' --domain -6:6 --mark crossings
fplot 'x=cos(t), y=sin(t)' --bare                      # 干净的正圆，画布自动成方
fplot 'y=0' --bare --domain -4:4 --range -1.5:2.5 \
  --dot '-0.9,1.6,11,楼A' --dot '0.9,1.6,11,楼B'       # 两栋楼 + 道路
fplot 'y=0' --bare --arrow '-2,0,2,0,blue'            # 带方向箭头的线段
fplot 'r=1+cos(theta)' --equal --colors '红' --png
```

## 输出

stdout 只有 JSON，退出码 `0` 成功 / `2` 参数错 / `3` 产物非法或无实数值，失败也是合法 JSON。

```json
{"ok": true, "path": "/tmp/a.svg", "png": "/tmp/a.png",
 "expressions": [{"spec": "y=sin(x)/x", "kind": "explicit", "segments": 1}],
 "xrange": [-20, 20], "yrange": [-0.307, 1.066], "size": [760, 440],
 "marks": [{"type": "zero", "x": -1.732051, "y": 0.0, "label": "x=-1.732"}]}
```

## 作为库使用

```python
import fplot

fn = fplot.compile_fn("x^3-3*x", "x")          # 编译表达式
segs = fplot.sample_explicit("x^3-3*x", -3, 3, 1200)
zeros = fplot.find_zeros(segs, 10, fn)          # 零点（二分到机器精度）
ext = fplot.find_extrema(segs, 10, fn)          # 极值
```

| 模块 | 职责 |
|---|---|
| `fplot.expr` | 表达式归一化、编译、类型识别 |
| `fplot.sampling` | 四种表达式采样 → 数据坐标折线段 |
| `fplot.view` | 坐标范围、刻度、数字格式化 |
| `fplot.colors` | 颜色解析、调色板 |
| `fplot.marks` | 零点/极值/交点检测，点与箭头解析 |
| `fplot.render` | SVG 渲染 |
| `fplot.cli` | 命令行入口 |

## 备注

- 标注坐标是二分求根，不是采样点近似；`--mark` 只对显式函数生效。
- 断点、渐近线、越界、中文标注、浅色线都能自动处理，告警走 stderr 不中断。
- 所有表达式共享同一 domain/range；不支持填充区域、多坐标系。
