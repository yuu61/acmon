"""Pi 4 の上に HAT と電源基板を重ねた完成予想の 3D を出力する（通常の Python で実行）。

  python tools/assembly.py

2 枚の基板は同じ座標系で設計してある（HAT の外形 x 100..165, y 44..100 の上に電源基板
x 100..185, y 44..100。取付穴 H1〜H4 と 40 ピンは同じ位置）。
電源基板を build/asm/ に写し、次の 3D モデルを高さ（z）だけずらして載せる。

- HAT: kicad-cli で書き出した STEP（部品の 3D モデル込み）
- 電源基板: KiCad 基板に付いたモデルを使う。T1・絶縁シム、T2、J4、J7 と裏面ソケットの
  簡易 STEP はここで生成し、acmon-pwr/acmon.3dshapes/ に置く。F1・U2 は配布 STEP を
  acmon-pwr/acmon.3dshapes/local/ に置いたときだけ写る（README.md の「配布 STEP」）。
- Pi 4、スペーサ、ねじ頭、HAT の J1・J6 の延長ピン: 外形と高さだけの箱（簡易モデル）

HAT の J3（2 つの穴に立てる 1x3 ピンヘッダ。中央のピンを抜く）の 3D モデルも、
樹脂とピンの箱としてここで作り、
acmon-hat/acmon.3dshapes/ に置く。HAT の基板データの J3 はこのモデルを指す
（tools/pcb_layout.py の MODELS）ので、HAT 単体の 3D（fab.py）と、この組立の両方に写る

箱は、外形を Edge.Cuts に描いて厚さを箱の高さにしたダミーの基板を STEP（--board-only）に
して作り、色は STEP の COLOUR_RGB を書き換える。箱は外形と高さだけを表し、部品の形・色は
表さない（色は見分けるための仮の色）。

出力:
  fab/acmon-asm-3d.png        完成予想（左手前の斜め上から）
  fab/acmon-asm-3d-right.png  完成予想（右手前から）
  fab/acmon-asm-3d-front.png  正面（各段の高さ）
                              （画像は RENDER_INPUTS が前と同じなら描き直さない）
  build/asm/acmon-asm.kicad_pcb  組立データ。KiCad で開いて 3D ビューア（Alt+3）で回せる
  build/asm/acmon-asm.step       組立の STEP（原点は H1 の中心、z = 0 は電源基板の裏面）
  acmon-hat/acmon.3dshapes/PinHeader_1x03_P2.54mm_Pin2Removed_{body,pin}.step
                                 HAT の J3 のピンヘッダのモデル（樹脂・ピン 1 本）
"""

from __future__ import annotations

import math
import re
import shutil
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import kcli
import project
import sexpr
from infrastructure import kicad_fab
from pcb_layout_pwr import (
    BODY_MODELS,
    HAT_GAP,
    MODEL_DIR,
    SOCKET_HEIGHT,
    SOCKET_MODELS,
    SOCKET_SHIM,
    T1_SHIM,
)

if TYPE_CHECKING:
    from collections.abc import Callable

HAT, PWR = project.BOARDS["hat"], project.BOARDS["pwr"]
BUILD = project.BUILD / "asm"
FAB = project.FAB
HAT_PCB = HAT.pcb
PWR_PCB = PWR.pcb
PWR_MODEL_DIR = PWR.directory / MODEL_DIR
NAME = "acmon-asm"

# 載せるモデルの XY の原点（H1 の中心。2 枚とも同じ位置）
ANCHOR = (103.5, 47.5)
ORIGIN_ARG = f"{ANCHOR[0]}x{ANCHOR[1]}mm"

# 重ね方: Pi ― スペーサ 11mm ― HAT ― スペーサ HAT_GAP ― 電源基板
# （docs/ハードウェア設計.md §2）
GAP_PI = 11.0
# Pi 4 の基板の厚さ（仮。機構図に記載が無い）
T_PI = 1.4
# kicad-cli の STEP の基板本体は、指定の厚さから銅箔 2 層分（0.035mm × 2）を
# 引いた厚さになる
CU = 0.07

# 簡易モデルの高さ（実装面から、mm）。出典は販売店・メーカーの製品ページ
STANDIN_HEIGHT = {
    "T1": 23.8,  # Block AVB 1,5/2/9（Block の製品ページ、Rapid Online）
    "T2": 18.6,  # ZMPT101B（実装高さの最大。販売店の値で、メーカーの図は未確認）
    "J4": 16.5,  # JST VH のハウジングを挿した高さ（JST eVH、電線は含まない）
    "J7": 8.9,  # Keystone 1212（カタログ M55。受け側の端子は含まない）
}

# Pi 4 の機構図（Raspberry Pi RP-008343-DS-1）の寸法（左下の角が原点、y は上向き、mm）。
# 部品は外形の箱で表す
PI_W, PI_H, PI_R = 85.0, 56.0, 3.0
PI_HOLES = [(3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)]
# (名前, [(x0, x1, y0, y1)], 高さ, 色)。中心と高さ（図の Z）は図の数値:
# 右辺の USB 9 / 27（Z 16.0）、LAN 45.75（Z 13.5）。下辺の USB-C 11.2（Z 3.2）、
# HDMI 26 / 39.5（Z 3.0）、CSI 46.5・音声 54.0（Z 5.5・6.0）。左辺の DSI 4（Z 5.5）、
# SoC (29.25, 32.5)（Z 2.4）。
# 幅・奥行き・基板の端からのはみ出しは、同じ図の外形を読んだ目安
PI_PARTS: list[tuple[str, list[tuple[float, float, float, float]], float, str]] = [
    ("pi-usb", [(70.3, 88.1, 2.3, 15.7), (70.3, 88.1, 20.3, 33.7)], 16.0, "metal"),
    ("pi-lan", [(66.7, 88.1, 37.9, 53.6)], 13.5, "metal"),
    ("pi-usbc", [(6.9, 15.5, -1.2, 6.3)], 3.2, "metal"),
    ("pi-hdmi", [(22.8, 29.2, -1.3, 6.5), (36.3, 42.7, -1.3, 6.5)], 3.0, "metal"),
    ("pi-audio", [(50.6, 57.5, -2.7, 12.5)], 6.0, "black"),
    ("pi-ffc", [(45.1, 47.9, 0.4, 22.8), (1.3, 5.5, 17.0, 39.3)], 5.5, "black"),
    ("pi-soc", [(21.9, 36.8, 25.0, 39.9)], 2.4, "metal"),
]
# Pi の 40 ピン（J8）と PoE（J14）のヘッダの樹脂の高さ（HAT のソケットがこの上に載る）
PI_HEADER_H = 2.5
# HAT の J3 に立てるピンヘッダのモデル。寸法は秋月 PH-1x40SG の図（樹脂 2.50mm、嵌合側の
# ピン 6.10mm、基板側のピン 3.00mm）。原点はフットプリントの原点（1 番のパッド）で、
# ピンは 2 つの穴（HDR_PADS）に立つ。ピンは 1 本のモデルを 2 か所に置く（1 つの
# STEP に立体が 2 つあると、色の指定の並びが書き出すたびに変わる）。HAT の J3 のモデルの
# 指定（ファイルとずらし）が HDR_MODELS と違えば止める
HDR_BODY_H, HDR_PIN_H, HDR_TAIL = 2.5, 6.1, 3.0
HDR_PADS = [(0.0, 0.0), (5.08, 0.0)]
HAT_MODEL_DIR = HAT.directory / "acmon.3dshapes"
HDR_NAME = "PinHeader_1x03_P2.54mm_Pin2Removed"
HDR_MODELS = {
    "J3": [
        (f"{HDR_NAME}_body", (0.0, 0.0, 0.0)),
        *((f"{HDR_NAME}_pin", (x, y, -HDR_TAIL)) for x, y in HDR_PADS),
    ],
}
# モデルのファイルに書く作成日時（作り直しても同じ内容になるように固定する）
STEP_STAMP = "2000-01-01T00:00:00"

# スペーサ（M2.5 ナイロン。丸で近似）・ねじ頭・延長ピン
SPACER_D, SPACER_HOLE_D = 5.0, 2.7
SCREW_D, SCREW_H = 4.5, 1.7
PIN_W = 0.64

COLORS = {
    "standin": (0.24, 0.24, 0.26),
    "metal": (0.60, 0.61, 0.64),
    "black": (0.10, 0.10, 0.10),
    "pi": (0.05, 0.42, 0.20),
    "nylon": (0.93, 0.92, 0.86),
    "gold": (0.85, 0.68, 0.25),
}

# STEP には未実装（DNP。HAT の J5、電源基板の R4）の部品を入れない
NO_DNP = ["--no-dnp"]
# HAT の STEP にはシルクとパッドも入れる。レジストは入れない（入れると基板の本体が
# 素地の色になり、上面がレジストの色にならない）
HAT_STEP_ARGS = [*NO_DNP, "--include-silkscreen", "--include-pads"]
# その代わり、基板の本体の色（kicad-cli の既定。小数 3 桁で照合）を電源基板の 3D の
# 見た目に近い濃い緑にする。ちょうど 1 色見つからなければ止める
HAT_RECOLOR = {(0.313, 0.485, 0.41): (0.07, 0.27, 0.13)}

# 回転の中心を電源基板の中心から 14mm 下げ（積み重ねの中ほど）、少し引いて全体を入れる
RENDER_COMMON = ["--background", "opaque", "--quality", "high"]
OBLIQUE = ["-w", "1600", "-h", "1200", "--perspective", "--zoom", "0.68"]
OBLIQUE += ["--pivot", "0,0,-1.4"]
RENDERS = {
    "3d": [*OBLIQUE, "--rotate", "-58,0,35"],
    "3d-right": [*OBLIQUE, "--rotate", "-58,0,-35"],
    "3d-front": ["-w", "1600", "-h", "700", "--side", "front"],
}
# 組立の画像を決める元のファイル。これが前に描いたときと同じなら描き直さない。組立の
# .kicad_pcb（リポジトリの絶対パスを含む）と STEP（中の並びが毎回変わる）は毎回作り直す
# 中間ファイルなので、それを作る基板・3D モデル・このスクリプトと寸法の定義で比べる
RENDER_INPUTS = [
    HAT_PCB,
    HAT_PCB.with_suffix(".kicad_pro"),
    HAT.models,
    PWR_PCB,
    PWR_PCB.with_suffix(".kicad_pro"),
    PWR.models,
    *(Path(__file__).with_name(f) for f in ("assembly.py", "pcb_layout_pwr.py")),
    Path(sexpr.__file__),
]

Point = tuple[float, float]
# 座標が一致したとみなす距離（mm）
EPS = 1e-3
Color = tuple[float, float, float]
_COLOUR = re.compile(r"COLOUR_RGB\('([^']*)',([^)]*)\)")
_STAMP = re.compile(r"(FILE_NAME\('[^']*',\s*)'[^']*'")
# 物体ごとの色の指定（表示の文脈 #M と、色を付ける物体 #K の組）
_STYLE = re.compile(
    r"(MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION\('',\(#\d+\)\s*,)"
    r"(#\d+)(\);\s*#\d+ = STYLED_ITEM\('color',\(#\d+\),)(#\d+)(\);)"
)


@dataclass
class Box:
    """高さ height の箱（外形は基板の座標の多角形と円。同心円の内側は穴）。"""

    name: str
    height: float
    color: str
    polys: list[list[Point]] = field(default_factory=list)
    circles: list[tuple[float, float, float]] = field(default_factory=list)


def _fp_ref(fp: list[sexpr.Node]) -> str:
    for p in sexpr.findall(fp, "property"):
        if p[1] == "Reference":
            return str(p[2])
    return ""


def footprints(pcb: list[sexpr.Node]) -> dict[str, list[sexpr.Node]]:
    """リファレンス → フットプリントの S 式。"""
    return {_fp_ref(fp): fp for fp in sexpr.findall(pcb, "footprint")}


def _at(node: list[sexpr.Node]) -> tuple[float, float, float]:
    at = sexpr.find(node, "at")
    if at is None:
        msg = f"(at) が無い: {node[:2]}"
        raise ValueError(msg)
    x, y, *rot = (float(str(v)) for v in at[1:])
    return x, y, rot[0] if rot else 0.0


def to_board(fp: list[sexpr.Node], x: float, y: float) -> Point:
    """フットプリント内の座標を基板の座標にする。

    KiCad の rot は画面で反時計回り、y は下向き。
    """
    fx, fy, rot = _at(fp)
    a = math.radians(rot)
    return (
        fx + x * math.cos(a) + y * math.sin(a),
        fy - x * math.sin(a) + y * math.cos(a),
    )


def _xy(node: list[sexpr.Node], key: str) -> Point:
    v = sexpr.find(node, key)
    if v is None:
        msg = f"({key}) が無い"
        raise ValueError(msg)
    return float(str(v[1])), float(str(v[2]))


def _near(p: Point, q: Point) -> bool:
    return math.dist(p, q) < EPS


def _area(pts: list[Point]) -> float:
    return abs(
        sum(
            a[0] * b[1] - b[0] * a[1]
            for a, b in zip(pts, pts[1:] + pts[:1], strict=True)
        )
        / 2
    )


def _loop(segs: list[tuple[Point, Point]]) -> list[Point]:
    """線分をつないで閉じた多角形にする（最初の線分から辿れる 1 周）。"""
    rest = list(segs)
    start, cur = rest.pop(0)
    pts = [start]
    while not _near(cur, start):
        for i, (p, q) in enumerate(rest):
            if _near(p, cur) or _near(q, cur):
                pts.append(cur)
                cur = q if _near(p, cur) else p
                rest.pop(i)
                break
        else:
            msg = "Fab の外形が閉じていない"
            raise ValueError(msg)
    return pts


def fab_outline(fp: list[sexpr.Node], fab_layer: str) -> list[Point]:
    """指定した Fab 層のポリゴンか矩形、線がつくる最大の閉じた外形（部品座標）。"""
    for g in sexpr.findall(fp, "fp_poly"):
        if sexpr.find(g, "layer") == ["layer", fab_layer]:
            pts = sexpr.find(g, "pts")
            if pts is not None:
                return [(float(str(xy[1])), float(str(xy[2]))) for xy in pts[1:]]
    for g in sexpr.findall(fp, "fp_rect"):
        if sexpr.find(g, "layer") == ["layer", fab_layer]:
            return _rect(*_xy(g, "start"), *_xy(g, "end"))
    segs = []
    for g in sexpr.findall(fp, "fp_line"):
        layer = sexpr.find(g, "layer")
        if layer is not None and layer[1] == fab_layer:
            segs.append((_xy(g, "start"), _xy(g, "end")))
    loops = []
    while segs:
        loop = _loop(segs)
        loops.append(loop)
        segs = [s for s in segs if not any(_near(s[0], p) for p in loop)]
    return max(loops, key=_area)


def pad_xy(fp: list[sexpr.Node]) -> list[Point]:
    """フットプリントのパッドの中心（基板の座標）。"""
    out = []
    for pad in sexpr.findall(fp, "pad"):
        x, y, _ = _at(pad)
        out.append(to_board(fp, x, y))
    return out


def _rect(x0: float, y0: float, x1: float, y1: float) -> list[Point]:
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _round_rect(x0: float, y0: float, x1: float, y1: float, r: float) -> list[Point]:
    """角を半径 r の円弧（1/4 周を 8 分割）で丸めた長方形。"""
    corners = [(x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0)]
    corners += [(x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)]
    pts = []
    for cx, cy, a0 in corners:
        for k in range(9):
            a = math.radians(a0 + 90 * k / 8)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _pi(x: float, y: float) -> Point:
    """Pi 4 の機構図の座標（左下が原点、y は上向き）を基板の座標にする。"""
    return 100.0 + x, 100.0 - y


def _pi_rect(x0: float, x1: float, y0: float, y1: float) -> list[Point]:
    (ax, ay), (bx, by) = _pi(x0, y0), _pi(x1, y1)
    return _rect(min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))


def _block(pts: list[Point], pad: float) -> list[Point]:
    """点の集まりを pad だけ広げた外接長方形。"""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return _rect(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def _edge(item: str, body: str) -> str:
    stroke = "(stroke (width 0.05) (type solid)) (fill no)"
    return f'\t({item} {body} {stroke} (layer "Edge.Cuts"))\n'


def box_step(box: Box, out: Path | None = None, origin: str = ORIGIN_ARG) -> Path:
    """箱の STEP を作る（ダミーの基板を --board-only で書き出し、色を書き換える）。

    out を省くと build/asm/parts/ に書く。z は 0（箱の底面）から box.height まで。
    """
    lines = [
        "(kicad_pcb\n",
        '\t(version 20260206)\n\t(generator "acmon_assembly")\n',
        '\t(generator_version "10.0")\n',
        f"\t(general (thickness {box.height + CU:.4f}))\n",
        '\t(paper "A4")\n',
        '\t(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))\n',
        "\t(setup (pad_to_mask_clearance 0))\n",
    ]
    for poly in box.polys:
        pts = " ".join(f"(xy {x:.4f} {y:.4f})" for x, y in poly)
        lines.append(_edge("gr_poly", f"(pts {pts})"))
    for cx, cy, r in box.circles:
        lines.append(_edge("gr_circle", f"(center {cx} {cy}) (end {cx + r} {cy})"))
    lines.append(")\n")
    pcb = BUILD / "parts" / f"{box.name}.kicad_pcb"
    pcb.parent.mkdir(parents=True, exist_ok=True)
    pcb.write_text("".join(lines), encoding="utf-8")
    step = out or pcb.with_suffix(".step")
    args = ["--board-only", "--user-origin", origin, "-f", "-o", str(step)]
    kcli.run("pcb", "export", "step", *args, str(pcb))
    color = COLORS[box.color]
    recolor(step, lambda _: color)
    return step


def _sort_styles(text: str) -> str:
    """1 色の STEP の、色の指定と物体の組を番号の順に並べ直す。

    物体が複数あると、kicad-cli は色の指定と物体の組を書き出すたびに違う順に書く。
    色が 1 つなら組を入れ替えても形と色は同じなので、並べ直して中身を毎回同じにする。
    """
    if len({m.group(2) for m in _COLOUR.finditer(text)}) != 1:
        msg = "色が 1 つでない STEP の色の指定は並べ直せない"
        raise SystemExit(msg)
    pairs = sorted(
        ((m.group(2), m.group(4)) for m in _STYLE.finditer(text)),
        key=lambda p: (int(p[0][1:]), int(p[1][1:])),
    )
    it = iter(pairs)

    def sub(m: re.Match[str]) -> str:
        context, item = next(it)
        return f"{m.group(1)}{context}{m.group(3)}{item}{m.group(5)}"

    return _STYLE.sub(sub, text)


def component_steps(boxes: list[Box], model_dir: Path) -> list[Path]:
    """部品の原点を基準に STEP を書き出し、タイムスタンプと色の指定の順を固定する。"""
    model_dir.mkdir(exist_ok=True)
    out = []
    for box in boxes:
        step = box_step(box, model_dir / f"{box.name}.step", "0x0mm")
        text = step.read_text(encoding="utf-8")
        text, n = _STAMP.subn(rf"\1'{STEP_STAMP}'", text, count=1)
        if n != 1:
            msg = f"{step.name} に FILE_NAME の作成日時が無い"
            raise SystemExit(msg)
        text = _sort_styles(text)
        step.write_text(text, encoding="utf-8", newline="\n")
        out.append(step)
    return out


def header_models() -> list[Path]:
    """HAT の J3 に立てるピンヘッダのモデル（樹脂とピン 1 本）を書く。"""
    body = Box(f"{HDR_NAME}_body", HDR_BODY_H, "black", [_block(HDR_PADS, 1.27)])
    pin = [_block([(0.0, 0.0)], PIN_W / 2)]
    height = HDR_TAIL + HDR_BODY_H + HDR_PIN_H
    return component_steps(
        [body, Box(f"{HDR_NAME}_pin", height, "gold", polys=pin)], HAT_MODEL_DIR
    )


def power_models() -> list[Path]:
    """電源基板のフットプリントとパッドから簡易 3D モデルを作る。"""
    pwr = footprints(_read(PWR_PCB))
    parts = []
    for ref, name in BODY_MODELS.items():
        fp = pwr[ref]
        back = sexpr.find(fp, "layer") == ["layer", "B.Cu"]
        fab_layer = "B.Fab" if back else "F.Fab"
        # 裏面フットプリントの Y を表面の部品座標に戻す。
        # KiCad が STEP を載せるときに裏面向きへ反転させる。
        outline = [(x, -y if back else y) for x, y in fab_outline(fp, fab_layer)]
        parts.append(Box(name, STANDIN_HEIGHT[ref], "standin", [outline]))

    # T1 は 2 列のピンに通したシムで支持する。列の間は F1 の端子の逃げになる。
    t1_pads = [_at(p)[:2] for p in sexpr.findall(pwr["T1"], "pad")]
    rails = [
        _block([(x, y) for x, y in t1_pads if x == row], 2.0)
        for row in sorted({x for x, _ in t1_pads})
    ]
    holes = [(x, y, 0.6) for x, y in t1_pads]
    parts.append(Box(f"{BODY_MODELS['T1']}_shim", T1_SHIM, "nylon", rails, holes))
    for ref, name in SOCKET_MODELS.items():
        pads = [_at(p)[:2] for p in sexpr.findall(pwr[ref], "pad")]
        xs, ys = zip(*pads, strict=True)
        # ESQ の長手はパッド列から 1.525mm、短手は 1.205mm 張り出す。
        housing = _rect(
            min(xs) - 1.205, -max(ys) - 1.525, max(xs) + 1.205, -min(ys) + 1.525
        )
        parts.append(Box(name, SOCKET_HEIGHT, "black", [housing]))
        parts.append(Box(f"{name}_shim", SOCKET_SHIM, "nylon", [housing]))
    return component_steps(parts, PWR_MODEL_DIR)


def check_hat_models(hat: dict[str, list[sexpr.Node]]) -> None:
    """HAT の基板データのモデルの指定が HDR_MODELS と同じか確かめる。"""
    for ref, models in HDR_MODELS.items():
        want = [(f"${{KIPRJMOD}}/{HAT_MODEL_DIR.name}/{n}.step", o) for n, o in models]
        got = []
        for m in sexpr.findall(hat[ref], "model"):
            offset = sexpr.find(m, "offset")
            xyz = sexpr.find(offset, "xyz") if offset is not None else None
            x, y, z = (float(str(v)) for v in xyz[1:4]) if xyz else (0.0, 0.0, 0.0)
            got.append((str(m[1]), (x, y, z)))
        if got != want:
            msg = f"HAT の {ref} の 3D モデルの指定が違う: {got}（期待 {want}）"
            raise SystemExit(msg)
        local = [_at(p)[:2] for p in sexpr.findall(hat[ref], "pad")]
        if len(local) != len(HDR_PADS) or not all(map(_near, local, HDR_PADS)):
            msg = f"HAT の {ref} のパッドの位置が HDR_PADS と違う: {local}"
            raise SystemExit(msg)


def recolor(step: Path, new: Callable[[Color], Color | None]) -> int:
    """STEP の COLOUR_RGB を new(元の色) に書き換え、変えた数を返す。

    new が None を返した色は元のまま。
    """
    n = 0

    def sub(m: re.Match[str]) -> str:
        nonlocal n
        old = tuple(float(v) for v in m.group(2).split(","))
        c = new((old[0], old[1], old[2]))
        if c is None:
            return m.group(0)
        n += 1
        return f"COLOUR_RGB('{m.group(1)}',{c[0]},{c[1]},{c[2]})"

    text = _COLOUR.sub(sub, step.read_text(encoding="utf-8"))
    step.write_text(text, encoding="utf-8")
    return n


def thickness(pcb: list[sexpr.Node]) -> float:
    """基板の厚さ（general の thickness）。"""
    general = sexpr.find(pcb, "general")
    t = sexpr.find(general, "thickness") if general is not None else None
    if t is None:
        msg = "基板の厚さ（general の thickness）が無い"
        raise ValueError(msg)
    return float(str(t[1]))


def carrier(ref: str, step: Path, z: float) -> list[sexpr.Node]:
    """STEP を z だけずらして載せる、パッドの無いフットプリント（ANCHOR に置く）。"""
    uid = uuid.uuid5(uuid.NAMESPACE_URL, f"acmon-asm/{ref}")
    font = "(effects (font (size 1 1) (thickness 0.15)))"
    prop = '(at 0 0 0) (layer "F.Fab") (hide yes)'
    text = f"""(footprint "acmon_asm:{ref}"
        (layer "F.Cu")
        (uuid "{uid}")
        (at {ANCHOR[0]} {ANCHOR[1]})
        (property "Reference" "{ref}" {prop} (uuid "{uuid.uuid5(uid, "ref")}") {font})
        (property "Value" "{ref}" {prop} (uuid "{uuid.uuid5(uid, "val")}") {font})
        (attr board_only exclude_from_pos_files exclude_from_bom)
        (model "{step.as_posix()}"
            (offset (xyz 0 0 {z:.4f}))
            (scale (xyz 1 1 1))
            (rotate (xyz 0 0 0))
        )
    )"""
    return sexpr.parse(text)


def boxes(
    pwr: dict[str, list[sexpr.Node]],
    hat: dict[str, list[sexpr.Node]],
    t_pwr: float,
    t_hat: float,
) -> list[tuple[Box, float]]:
    """載せる箱と、その底面の高さ（z = 0 は電源基板の表面）の一覧。"""
    z_hat_top = -t_pwr - HAT_GAP
    z_pi_top = z_hat_top - t_hat - GAP_PI
    z_pi_bot = z_pi_top - T_PI
    holes = [_at(pwr[f"H{i}"])[:2] for i in range(1, 5)]
    hdr = [pad_xy(hat["J1"]), pad_xy(hat["J6"])]
    pins = [_block([p], PIN_W / 2) for pads in hdr for p in pads]
    out = [(Box("pins", 8.9, "gold", polys=pins), z_hat_top)]
    spacers = [("spacer-pwr", HAT_GAP, z_hat_top), ("spacer11", GAP_PI, z_pi_top)]
    for name, gap, z in spacers:
        rings = [(x, y, d / 2) for x, y in holes for d in (SPACER_D, SPACER_HOLE_D)]
        out.append((Box(name, gap, "nylon", circles=rings), z))
    heads = [(x, y, SCREW_D / 2) for x, y in holes]
    screw = Box("screw", SCREW_H, "nylon", circles=heads)
    out += [(screw, 0.0), (screw, z_pi_bot - SCREW_H)]
    board = _round_rect(*_pi(0, PI_H), *_pi(PI_W, 0), PI_R)
    pi_holes = [(*_pi(x, y), SPACER_HOLE_D / 2) for x, y in PI_HOLES]
    out.append((Box("pi-board", T_PI, "pi", [board], pi_holes), z_pi_bot))
    for name, rects, h, color in PI_PARTS:
        out.append((Box(name, h, color, [_pi_rect(*r) for r in rects]), z_pi_top))
    headers = [_block(pads, 1.27) for pads in hdr]
    out.append((Box("pi-header", PI_HEADER_H, "black", headers), z_pi_top))
    return out


def _read(path: Path) -> list[sexpr.Node]:
    return sexpr.parse(path.read_text(encoding="utf-8"))


def _hat_color(c: Color) -> Color | None:
    r, g, b = (round(v, 3) for v in c)
    return HAT_RECOLOR.get((r, g, b))


def assemble() -> Path:
    """組立の .kicad_pcb を build/asm/ に書き、そのパスを返す。"""
    (BUILD / "parts").mkdir(parents=True, exist_ok=True)
    pwr_doc, hat_doc = _read(PWR_PCB), _read(HAT_PCB)
    pwr, hat = footprints(pwr_doc), footprints(hat_doc)
    t_pwr, t_hat = thickness(pwr_doc), thickness(hat_doc)
    # 2 枚を XY をずらさずに重ねる前提の確認（取付穴が同じ位置、H1 が ANCHOR）
    for ref in ("H1", "H2", "H3", "H4"):
        if not _near(_at(pwr[ref])[:2], _at(hat[ref])[:2]):
            msg = f"{ref} の位置が 2 枚で違う（座標系がずれている）"
            raise SystemExit(msg)
    if not _near(_at(pwr["H1"])[:2], ANCHOR):
        msg = f"H1 が ANCHOR {ANCHOR} に無い"
        raise SystemExit(msg)
    check_hat_models(hat)
    hat_step = BUILD / "parts" / "acmon-hat.step"
    args = [*HAT_STEP_ARGS, "--user-origin", ORIGIN_ARG, "-f", "-o", str(hat_step)]
    kcli.run("pcb", "export", "step", *args, str(HAT_PCB))
    if recolor(hat_step, _hat_color) != len(HAT_RECOLOR):
        msg = f"HAT の STEP に既定の基板の色がちょうど 1 つ無い: {list(HAT_RECOLOR)}"
        raise SystemExit(msg)
    added = [carrier("ASM_HAT", hat_step, -t_pwr - HAT_GAP - t_hat)]
    steps: dict[str, Path] = {}
    for i, (box, z) in enumerate(boxes(pwr, hat, t_pwr, t_hat), 1):
        if box.name not in steps:
            steps[box.name] = box_step(box)
        added.append(carrier(f"ASM{i}", steps[box.name], z))
    # 電源基板の ${KIPRJMOD} で参照するモデルを組立プロジェクトにも置く。
    shutil.copytree(PWR_MODEL_DIR, BUILD / MODEL_DIR, dirs_exist_ok=True)
    out = BUILD / f"{NAME}.kicad_pcb"
    out.write_text(sexpr.dumps([*pwr_doc, *added]) + "\n", encoding="utf-8")
    shutil.copyfile(PWR_PCB.with_suffix(".kicad_pro"), out.with_suffix(".kicad_pro"))
    return out


def main() -> int:
    """組立データを作り、STEP と画像を書き出す。"""
    models = [*header_models(), *power_models()]
    pcb = assemble()
    step = pcb.with_suffix(".step")
    args = [*NO_DNP, "--user-origin", ORIGIN_ARG, "-f", "-o", str(step), str(pcb)]
    kcli.run("pcb", "export", "step", *args)
    FAB.mkdir(exist_ok=True)
    pics = []
    redrawn = []
    for name, view in RENDERS.items():
        path = FAB / f"{NAME}-{name}.png"
        if kicad_fab.render(pcb, path, [*RENDER_COMMON, *view], RENDER_INPUTS):
            redrawn.append(path)
        pics.append(path)
    size = step.stat().st_size / 1e6
    print(f"組立データ: {pcb}")
    print(f"STEP: {step}（{size:.1f} MB）")
    print(f"画像 {len(pics)} 枚: {', '.join(p.name for p in pics)}")
    print(f"描き直し: {', '.join(p.name for p in redrawn) or 'なし（入力が同じ）'}")
    print(f"基板用 STEP モデル {len(models)} 点を生成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
