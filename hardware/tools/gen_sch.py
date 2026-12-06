"""design.py から KiCad 回路図 (.kicad_sch) を生成する。

配線方針:
  - 同一ネットのピン端が一直線に並び、両端が内向き（途中は直交方向から来るピン）
    なら、実線ワイヤで結んでネットラベルを1つ付ける（バス）。
  - それ以外のピンは外向きに短いワイヤを引き、端にローカルラベル
    （電源は電源シンボル）を置く。
接続の正しさは check_netlist.py で期待ネットリストと照合して担保する。
"""

from __future__ import annotations

import itertools
import math
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

import project
import sexpr
from project import design
from sexpr import Q

KICAD_SYM = Path("C:/Program Files/KiCad/10.0/share/kicad/symbols")
PROJECT = project.PROJECT
OUT = project.SCH
# KiCad 標準に無いシンボルのプロジェクトライブラリ
# （各プロジェクトの sym-lib-table に登録）
PROJECT_LIBS = {"acmon": project.DIR / "acmon.kicad_sym"}
NS = uuid.UUID("6b1f6a52-3a0e-4b8f-9d3c-ac0000000001")
ROOT_UUID = str(uuid.uuid5(NS, "root-sheet"))
POWER_NETS = {"GND": "power:GND", "+3V3": "power:+3V3", "+5V": "power:+5V"}
STUB = 2.54
G = design.G
EPS = 1e-3

# 向き（数学角、度）。シート座標は y 下向きなので UP は y が減る方向
RIGHT, UP, LEFT, DOWN = 0, 90, 180, 270
MIN_BUS_PINS = 2  # バスにまとめる最小のピン数
TWO_TERMINAL_PINS = 2  # 抵抗・コンデンサ・ダイオードなど 2 端子部品のピン数
# ピン 1-2 が一直線に並ぶ 3 ピン部品（直列 2 個。ピン 3 は中点）
SERIES_PAIRS = {"Diode:BAV99"}
POWER_BUS_MAX_SEG = 10.16  # 電源ピンを線で束ねる最大間隔 mm
LABEL_MIN_SEG = 5.0  # これより短い渡り線にはラベルを付けない mm

Point = tuple[float, float]
Pin = dict[str, str | float | int | bool]
Bus = tuple[str, list["End"]]  # ("h" / "v", ピン端の並び)


def uid(*parts: object) -> Q:
    """部品・配線などの UUID を内容から決定的に作る（再生成しても変わらない）。"""
    return Q(str(uuid.uuid5(NS, "/".join(str(p) for p in parts))))


# ---------------------------------------------------------------- ライブラリ
_libcache: dict[str, list[sexpr.Node]] = {}


def _lib(lib: str) -> list[sexpr.Node]:
    if lib not in _libcache:
        path = PROJECT_LIBS.get(lib, KICAD_SYM / f"{lib}.kicad_sym")
        _libcache[lib] = sexpr.parse(path.read_text(encoding="utf-8"))
    return _libcache[lib]


def _raw_symbol(lib: str, name: str) -> list[sexpr.Node]:
    for s in sexpr.findall(_lib(lib), "symbol"):
        if s[1] == name:
            return s
    msg = f"{lib}:{name}"
    raise KeyError(msg)


def flat_symbol(lib_id: str) -> list[sexpr.Node]:
    """derived(extends) を解決したシンボルを返す。

    回路図に埋め込むため、名前は lib_id にする。
    """
    lib, name = lib_id.split(":")
    sym = _raw_symbol(lib, name)
    ext = sexpr.find(sym, "extends")
    if ext is None:
        out = list(sym)
        out[1] = Q(lib_id)
        return out
    parent = _raw_symbol(lib, ext[1])
    child_props = {p[1]: p for p in sexpr.findall(sym, "property")}
    out: list[sexpr.Node] = ["symbol", Q(lib_id)]
    for c in parent[2:]:
        if isinstance(c, list) and c[0] == "property":
            out.append(child_props.pop(c[1], c))
        elif isinstance(c, list) and c[0] == "symbol":
            unit = list(c)
            unit[1] = Q(str(c[1]).replace(str(ext[1]), name, 1))
            out.append(unit)
        else:
            out.append(c)
    idx = next(i for i, c in enumerate(out) if isinstance(c, list) and c[0] == "symbol")
    for p in child_props.values():
        out.insert(idx, p)
        idx += 1
    return out


def sym_pins(flat: list[sexpr.Node], unit: int) -> list[Pin]:
    """unit（0=共通）に属するピンを返す。"""
    pins = []
    for u in sexpr.findall(flat, "symbol"):
        u_no = int(str(u[1]).rsplit("_", 2)[-2])
        if u_no not in {0, unit}:
            continue
        for p in sexpr.findall(u, "pin"):
            at = sexpr.find(p, "at")
            name = str(sexpr.find(p, "name")[1])
            pins.append(
                {
                    "number": str(sexpr.find(p, "number")[1]),
                    "name": name if name not in {"", "~"} else "~",
                    "x": float(at[1]),
                    "y": float(at[2]),
                    "angle": int(float(at[3])),
                    "hidden": sexpr.find(p, "hide") is not None,
                },
            )
    return pins


# ---------------------------------------------------------------- 幾何
def rot(x: float, y: float, deg: int) -> Point:
    """点を原点まわりに deg 度（反時計回り）回す。"""
    r = math.radians(deg)
    return (
        round(x * math.cos(r) - y * math.sin(r), 4),
        round(x * math.sin(r) + y * math.cos(r), 4),
    )


def pin_geom(
    pin: Pin, at: tuple[float, float, int], *, mirror: bool
) -> tuple[float, float, int]:
    """ピン端のシート座標と外向き方向（数学角）。mirror は rot=0 のときのみ対応。"""
    sx, sy, srot = at
    px, angle = pin["x"], pin["angle"]
    if mirror:
        if srot:
            msg = "mirror は rot=0 のみ対応"
            raise ValueError(msg)
        px, angle = -px, (180 - angle) % 360
    rx, ry = rot(px, pin["y"], srot)
    return (round(sx + rx, 4), round(sy - ry, 4), (angle + 180 + srot) % 360)


def step(x: float, y: float, d: int, length: float) -> Point:
    """(x, y) から向き d に length 進んだ点。"""
    dx, dy = {RIGHT: (1, 0), UP: (0, -1), LEFT: (-1, 0), DOWN: (0, 1)}[d]
    return (round(x + dx * length, 4), round(y + dy * length, 4))


# ---------------------------------------------------------------- 要素
def font(
    size: float = 1.27,
    *,
    hide: bool = False,
    justify: list[str] | None = None,
    bold: bool = False,
) -> list[sexpr.Node]:
    """文字の effects 節。"""
    f: list[sexpr.Node] = ["font", ["size", size, size]]
    if bold:
        f += [["thickness", round(size / 5, 3)], ["bold", "yes"]]
    e: list[sexpr.Node] = ["effects", f]
    if justify:
        e.append(["justify", *justify])
    if hide:
        e.append(["hide", "yes"])
    return e


def prop(
    name: str,
    value: str,
    at: tuple[float, float, int],
    *,
    hide: bool = False,
    justify: list[str] | None = None,
) -> list[sexpr.Node]:
    """シンボルのプロパティ（フィールド）節。at は (x, y, 角度)。"""
    return [
        "property",
        Q(name),
        Q(value),
        ["at", *at],
        font(hide=hide, justify=justify),
    ]


def wire(a: Point, b: Point) -> list[sexpr.Node]:
    """端点 a と b を結ぶワイヤ。"""
    return [
        "wire",
        ["pts", ["xy", *a], ["xy", *b]],
        ["stroke", ["width", 0], ["type", "default"]],
        ["uuid", uid("wire", a, b)],
    ]


def label(name: str, x: float, y: float, d: int) -> list[sexpr.Node]:
    """ローカルネットラベル。d は文字の向き。"""
    just = ["left", "bottom"] if d in {RIGHT, UP} else ["right", "bottom"]
    return [
        "label",
        Q(name),
        ["at", x, y, d],
        font(justify=just),
        ["uuid", uid("label", name, x, y)],
    ]


def junction(x: float, y: float) -> list[sexpr.Node]:
    """ワイヤの接続点（丸）。"""
    return [
        "junction",
        ["at", x, y],
        ["diameter", 0],
        ["color", 0, 0, 0, 0],
        ["uuid", uid("junc", x, y)],
    ]


def no_connect(x: float, y: float) -> list[sexpr.Node]:
    """無接続マーク。"""
    return ["no_connect", ["at", x, y], ["uuid", uid("nc", x, y)]]


def text(
    s: str, x: float, y: float, *, size: float = 1.27, bold: bool = False
) -> list[sexpr.Node]:
    """シート上の注記テキスト（左下基準）。"""
    return [
        "text",
        Q(s),
        ["exclude_from_sim", "no"],
        ["at", x, y, 0],
        font(size=size, justify=["left", "bottom"], bold=bold),
        ["uuid", uid("text", s[:40], x, y)],
    ]


@dataclass
class End:
    """ネットにつながるピン端 1 個。"""

    net: str
    x: float
    y: float
    d: int  # 外向き方向


@dataclass
class Placement:
    """シートに置くシンボル 1 個の配置と属性。"""

    lib_id: str
    ref: str
    x: float
    y: float
    rot: int
    unit: int = 1
    mirror: bool = False
    in_bom: bool = True
    on_board: bool = True
    dnp: bool = False


def _bus_ok_h(pts: list[End]) -> bool:
    """水平バス: 左端は右/上下向き、右端は左/上下向き、途中は上下向き。"""
    pts = sorted(pts, key=lambda e: e.x)
    if len({round(e.x, 3) for e in pts}) != len(pts):
        return False
    if pts[0].d == LEFT or pts[-1].d == RIGHT:
        return False
    return all(e.d in {UP, DOWN} for e in pts[1:-1])


def _bus_ok_v(pts: list[End]) -> bool:
    """垂直バス: 上端は下/左右向き、下端は上/左右向き、途中は左右向き。"""
    pts = sorted(pts, key=lambda e: e.y)
    if len({round(e.y, 3) for e in pts}) != len(pts):
        return False
    if pts[0].d == UP or pts[-1].d == DOWN:
        return False
    return all(e.d in {RIGHT, LEFT} for e in pts[1:-1])


def _crosses(pts: list[End], kind: str, obstacles: set[Point]) -> bool:
    """バスの線分上に、自分以外のピン端・無接続点が乗っていれば True（短絡防止）。"""
    own = {(round(e.x, 3), round(e.y, 3)) for e in pts}
    if kind == "h":
        y = round(pts[0].y, 3)
        lo, hi = min(e.x for e in pts), max(e.x for e in pts)
        return any(
            oy == y and lo - EPS <= ox <= hi + EPS and (ox, oy) not in own
            for ox, oy in obstacles
        )
    x = round(pts[0].x, 3)
    lo, hi = min(e.y for e in pts), max(e.y for e in pts)
    return any(
        ox == x and lo - EPS <= oy <= hi + EPS and (ox, oy) not in own
        for ox, oy in obstacles
    )


def _max_seg(pts: list[End], kind: str) -> float:
    vals = sorted(e.x if kind == "h" else e.y for e in pts)
    return max(b - a for a, b in itertools.pairwise(vals))


def _sorted_bus(kind: str, pts: list[End]) -> list[End]:
    return sorted(pts, key=(lambda e: e.x) if kind == "h" else (lambda e: e.y))


def find_buses(
    ends: list[End],
    obstacles: set[Point],
    max_seg: float | None = None,
) -> tuple[list[Bus], list[End]]:
    """同一ネットの一直線上のピン群をバスとして取り出す。戻り値は (バス一覧, 残り)。

    既にバスに入った点も、別方向のバスの端点として再利用できる（L 字・T 字の接続）。
    """
    rest = list(ends)
    bused: list[End] = []
    buses: list[Bus] = []
    while True:
        best: Bus | None = None
        best_new = 0
        for kind in ("h", "v"):
            groups: dict[float, list[End]] = {}
            for e in rest + bused:
                groups.setdefault(round(e.y if kind == "h" else e.x, 3), []).append(e)
            for g in groups.values():
                new = sum(1 for e in g if any(e is r for r in rest))
                if new == 0 or len(g) < MIN_BUS_PINS:
                    continue
                ok = _bus_ok_h(g) if kind == "h" else _bus_ok_v(g)
                ok = ok and not _crosses(g, kind, obstacles)
                ok = ok and (max_seg is None or _max_seg(g, kind) <= max_seg + EPS)
                if ok and new > best_new:
                    best, best_new = (kind, g), new
        if best is None:
            return buses, rest
        buses.append(best)
        bused += [e for e in best[1] if any(e is r for r in rest)]
        rest = [e for e in rest if all(e is not b for b in best[1])]


class Sheet:
    """回路図 1 枚分の要素と、配線前のピン端情報。"""

    def __init__(self) -> None:
        """空のシートを作る。"""
        self.items: list[list[sexpr.Node]] = []
        self.lib_ids: dict[str, list[sexpr.Node]] = {}
        self.pwr_count = 0
        self.ends: dict[str, list[End]] = {}
        self.obstacles: set[Point] = set()

    def flat(self, lib_id: str) -> list[sexpr.Node]:
        """シンボル定義を取得し、埋め込み対象として記録する。"""
        if lib_id not in self.lib_ids:
            self.lib_ids[lib_id] = flat_symbol(lib_id)
        return self.lib_ids[lib_id]

    def symbol(
        self, s: Placement, props: list[list[sexpr.Node]], pin_numbers: list[str]
    ) -> None:
        """シンボルのインスタンスを置く。"""
        self.flat(s.lib_id)
        node: list[sexpr.Node] = [
            "symbol",
            ["lib_id", Q(s.lib_id)],
            ["at", s.x, s.y, s.rot],
        ]
        if s.mirror:
            node.append(["mirror", "y"])
        node += [
            ["unit", s.unit],
            ["exclude_from_sim", "no"],
            ["in_bom", "yes" if s.in_bom else "no"],
            ["on_board", "yes" if s.on_board else "no"],
            ["dnp", "yes" if s.dnp else "no"],
            ["uuid", uid("sym", s.ref, s.unit)],
            *props,
        ]
        node.extend(
            ["pin", Q(n), ["uuid", uid("pin", s.ref, s.unit, n)]] for n in pin_numbers
        )
        path = ["path", Q("/" + ROOT_UUID), ["reference", Q(s.ref)], ["unit", s.unit]]
        node.append(["instances", ["project", Q(PROJECT), path]])
        self.items.append(node)

    def _pwr_sym(
        self, lib_id: str, refp: str, value: str, at: tuple[float, float, int]
    ) -> None:
        x, y, d = at
        flat = self.flat(lib_id)
        p = sym_pins(flat, 1)[0]
        self.pwr_count += 1
        ref = f"{refp}{self.pwr_count:03d}"
        tx, ty = step(x, y, d, 5.08 if value == "GND" else 3.81)
        props = [
            prop("Reference", ref, (x, y, 0), hide=True),
            prop("Value", value, (tx, ty, 0)),
            prop("Footprint", "", (x, y, 0), hide=True),
            prop("Datasheet", "", (x, y, 0), hide=True),
        ]
        self.symbol(Placement(lib_id, ref, x, y, (d - p["angle"]) % 360), props, ["1"])

    def power(self, net: str, x: float, y: float, d: int) -> None:
        """(x,y) に電源シンボルを置く。d は本体を伸ばす向き。"""
        self._pwr_sym(POWER_NETS[net], "#PWR", net, (x, y, d))

    def pwr_flag(self, x: float, y: float, d: int) -> None:
        """(x,y) に PWR_FLAG を置く（ERC 用）。"""
        self._pwr_sym("power:PWR_FLAG", "#FLG", "PWR_FLAG", (x, y, d))

    def stub(self, net: str, e: End) -> None:
        """ピン端から外向きに短いワイヤを引き、ラベルか電源シンボルを付ける。"""
        ex, ey = step(e.x, e.y, e.d, STUB)
        self.items.append(wire((e.x, e.y), (ex, ey)))
        if net not in POWER_NETS:
            self.items.append(label(net, ex, ey, e.d))
            return
        # 正電源は上向き・GND は下向きが基本。
        # 横向きスタブで隣のピンと重なるなら沿わせる。
        natural = DOWN if net == "GND" else UP
        d = e.d
        if e.d in {RIGHT, LEFT}:
            nx, ny = step(e.x, e.y, natural, 2.54)
            if (round(nx, 3), round(ny, 3)) not in self.obstacles:
                d = natural
        elif e.d == natural:
            d = natural
        self.power(net, ex, ey, d)

    def _collect_pins(self, p: design.Part, pins: list[Pin]) -> None:
        """部品のピン端をネットごとに記録し、無接続ピンに印を付ける。"""
        by_name: dict[str, Pin] = {}
        for pin in pins:
            by_name.setdefault(pin["name"], pin)
        by_num = {pin["number"]: pin for pin in pins}
        used: set[str] = set()
        for key, net in p.pins.items():
            pin = by_num.get(key) or by_name.get(key)
            if pin is None:
                msg = f"{p.ref}: pin {key!r} not in {p.lib_id} unit {p.unit}"
                raise KeyError(msg)
            used.add(pin["number"])
            x, y, d = pin_geom(pin, (p.x * G, p.y * G, p.rot), mirror=p.mirror)
            self.obstacles.add((round(x, 3), round(y, 3)))
            if net is None:
                self.items.append(no_connect(x, y))
            else:
                self.ends.setdefault(net, []).append(End(net, x, y, d))
        missing = {pin["number"] for pin in pins if not pin["hidden"]} - used
        if missing:
            msg = f"{p.ref} unit {p.unit}: 未定義ピン {sorted(missing)}"
            raise ValueError(msg)

    def part(self, p: design.Part) -> None:
        """design.Part を 1 個置く。"""
        flat = self.flat(p.lib_id)
        sx, sy = p.x * G, p.y * G
        pins = sym_pins(flat, p.unit)
        self._collect_pins(p, pins)

        # プロパティ配置。KiCad はフィールド角度にシンボル回転を加えて描くので、
        # 常に水平で読めるよう格納角度は -rot とし、2 端子部品は中央揃えにする。
        fang = 90 if p.rot in {90, 270} else 0
        inline = p.lib_id in SERIES_PAIRS or (
            len(pins) == TWO_TERMINAL_PINS
            and p.lib_id.startswith(("Device:", "Diode:"))
        )
        if inline:
            g = {
                q["number"]: pin_geom(q, (sx, sy, p.rot), mirror=p.mirror) for q in pins
            }
            rj = vj = None
            if abs(g["1"][0] - g["2"][0]) < EPS:  # 縦置き → 右側
                # 中点のピンが右に出ている場合は左側（中央揃えのまま文字幅ぶん離す。
                # 回転したシンボルでは KiCad が揃えの左右を入れ替えて描くため）
                right = "3" in g and g["3"][0] > sx
                fx = sx - 7.62 if right else sx + 4.445
                rpos, vpos = (fx, sy - 1.27), (fx, sy + 1.27)
            else:  # 横置き → 上下
                rpos, vpos = (sx, sy - 2.54), (sx, sy + 2.54)
        else:
            rpos, rj = _lib_field(flat, "Reference", (sx, sy), mirror=p.mirror)
            vpos, vj = _lib_field(flat, "Value", (sx, sy), mirror=p.mirror)
        here = (sx, sy, 0)
        props = [
            prop("Reference", p.ref, (*rpos, fang), justify=rj),
            prop("Value", p.value, (*vpos, fang), justify=vj),
            prop("Footprint", p.footprint, here, hide=True),
            prop("Datasheet", _datasheet(flat), here, hide=True),
            prop("Description", p.desc, here, hide=True),
            prop("LCSC", p.lcsc, here, hide=True),
            prop("MPN", p.mpn, here, hide=True),
            prop("Assembly", p.assembly, here, hide=True),
        ]
        placement = Placement(
            p.lib_id,
            p.ref,
            sx,
            sy,
            p.rot,
            unit=p.unit,
            mirror=p.mirror,
            in_bom=p.in_bom,
            on_board=p.on_board,
            dnp=p.assembly == "DNP",
        )
        self.symbol(placement, props, [pin["number"] for pin in pins])

    def _draw_bus(self, kind: str, pts: list[End], buses: list[Bus]) -> None:
        """バスのワイヤと接続点を描く。"""
        pts = _sorted_bus(kind, pts)
        for a, b in itertools.pairwise(pts):
            self.items.append(wire((a.x, a.y), (b.x, b.y)))
        for m in pts[1:-1]:
            self.items.append(junction(m.x, m.y))
        for m in (pts[0], pts[-1]):  # 他バスと共有する端点は T 字になる
            if sum(1 for _, q in buses for e in q if e is m) > 1:
                self.items.append(junction(m.x, m.y))

    def _label_buses(self, net: str, buses: list[Bus], *, labeled: bool) -> None:
        """信号バスにラベルを付ける（最長区間の始点寄り。水平は線の上、垂直は左）。"""
        for kind, pts in buses:
            a, b = max(
                itertools.pairwise(_sorted_bus(kind, pts)),
                key=lambda s: abs(s[1].x - s[0].x) + abs(s[1].y - s[0].y),
            )
            # 他のバスと端点を共有しない渡り線は、ラベルが無いとネットから切り離される
            joined = any(
                e is q for _, o in buses if o is not pts for q in o for e in pts
            )
            short = abs(b.x - a.x) + abs(b.y - a.y) < LABEL_MIN_SEG
            if labeled and short and joined:
                continue  # 短い渡り線（同ネットの隣接ピン）にはラベル不要
            labeled = True
            if kind == "h":
                self.items.append(label(net, round(a.x + 1.27, 4), a.y, RIGHT))
            else:
                self.items.append(label(net, a.x, round((a.y + b.y) / 2, 4), LEFT))

    def route(self) -> None:
        """記録したピン端をネットごとにバス・スタブで結線する。"""
        for net, ends in self.ends.items():
            power = net in POWER_NETS
            # 電源は近接ピン同士だけ線で束ね、束ごとに電源シンボルを 1 つ付ける
            max_seg = POWER_BUS_MAX_SEG if power else None
            buses, rest = find_buses(ends, self.obstacles, max_seg=max_seg)
            for kind, pts in buses:
                self._draw_bus(kind, pts, buses)
            if power:
                # 電源シンボルは束ごとに 1 個（束に入らなかったピンは個別に）
                done: list[End] = []
                for _, pts in buses:
                    if any(e is d for e in pts for d in done):
                        continue
                    self.stub(net, _pick_power_end(net, pts, self.obstacles))
                    done += pts
            else:
                self._label_buses(net, buses, labeled=bool(rest))
            for e in rest:
                self.stub(net, e)


def _pick_power_end(net: str, pts: list[End], obstacles: set[Point]) -> End:
    """電源シンボルを付ける点: ピンが自然な向き（+V は上, GND は下）を向く点を優先。"""
    natural = DOWN if net == "GND" else UP
    for e in pts:
        if e.d == natural:
            return e
    for e in pts:
        nx, ny = step(e.x, e.y, natural, 2.54)
        if (round(nx, 3), round(ny, 3)) not in obstacles:
            return e
    return pts[0]


def _lib_field(
    flat: list[sexpr.Node], name: str, origin: Point, *, mirror: bool
) -> tuple[Point, list[str] | None]:
    """ライブラリ定義のフィールド位置と揃えをシート座標へ写す。

    rot=0 前提。mirror は左右反転。左右反転したシンボルでは KiCad が表示時に
    フィールドの揃えも反転するので、揃えはライブラリの値のまま渡す（位置だけ写す）。
    """
    sx, sy = origin
    for c in sexpr.findall(flat, "property"):
        if c[1] == name:
            at = sexpr.find(c, "at")
            j = sexpr.find(sexpr.find(c, "effects"), "justify")
            just = [str(v) for v in j[1:]] if j else None
            lx = -float(at[1]) if mirror else float(at[1])
            return (round(sx + lx, 4), round(sy - float(at[2]), 4)), just
    return (sx, sy), None


def _datasheet(flat: list[sexpr.Node]) -> str:
    for c in sexpr.findall(flat, "property"):
        if c[1] == "Datasheet":
            return str(c[2])
    return ""


def build() -> list[sexpr.Node]:
    """design.PARTS から回路図全体の S 式を組み立てる。"""
    sh = Sheet()
    for p in design.PARTS:
        sh.part(p)
    sh.route()

    # 基板の外から供給される電源の電源シンボルと PWR_FLAG
    for net, gx, gy in design.SUPPLY_FLAGS:
        x, y = gx * G, gy * G
        if net == "GND":
            sh.pwr_flag(x, y, UP)
            sh.items.append(wire((x, y), (x, y + 2 * G)))
            sh.power(net, x, y + 2 * G, DOWN)
        else:
            sh.power(net, x, y, UP)
            sh.items.append(wire((x, y), (x, y + 2 * G)))
            sh.pwr_flag(x, y + 2 * G, DOWN)
    # フィルタ後の電源など、受動部品経由でしか給電されないローカル電源ネット
    for net, gx, gy in design.PWR_FLAG_NETS:
        x, y = gx * G, gy * G
        sh.pwr_flag(x, y, UP)
        sh.items.append(wire((x, y), (x, y + 2 * G)))
        sh.items.append(label(net, x, y + 2 * G, DOWN))

    for gx, gy, s, size in design.TEXTS:
        sh.items.append(text(s, gx * G, gy * G, size=size, bold=True))
    nx, ny = design.NOTES_POS
    sh.items.append(text(design.NOTES, nx * G, ny * G, size=1.5))

    lib_symbols = ["lib_symbols", *[sh.lib_ids[k] for k in sorted(sh.lib_ids)]]
    tb = design.TITLE_BLOCK
    comments = [["comment", i, Q(c)] for i, c in enumerate(tb["comments"], start=1)]
    return [
        "kicad_sch",
        ["version", 20250114],
        ["generator", Q("eeschema")],
        ["generator_version", Q("9.0")],
        ["uuid", Q(ROOT_UUID)],
        ["paper", Q("A3")],
        [
            "title_block",
            ["title", Q(tb["title"])],
            ["date", Q(tb["date"])],
            ["rev", Q(tb["rev"])],
            *comments,
        ],
        lib_symbols,
        *sh.items,
        ["sheet_instances", ["path", Q("/"), ["page", Q("1")]]],
        ["embedded_fonts", "no"],
    ]


def main() -> int:
    """回路図ファイルを書き出す。"""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(sexpr.dumps(build()) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
