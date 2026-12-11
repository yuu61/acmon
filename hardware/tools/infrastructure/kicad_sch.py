"""設計データ（domain.circuit.Design）から KiCad の回路図（.kicad_sch）を組み立てる。

シンボルは KiCad 標準のライブラリと、プロジェクトのライブラリ（acmon.kicad_sym）から
読んで回路図に埋め込む。部品・配線の UUID は内容から決定的に作るので、同じ設計データ
からは同じファイルになる。どのピンをワイヤで束ねるかの規則は domain.schematic にある。
"""

from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import sexpr
from domain.circuit import G
from domain.schematic import (
    DOWN,
    EPS,
    LEFT,
    RIGHT,
    UP,
    Bus,
    End,
    Point,
    SymbolPin,
    find_buses,
    part_ends,
    pick_power_end,
    pin_geom,
    point_key,
    power_direction,
    sorted_bus,
    step,
)
from sexpr import Q

if TYPE_CHECKING:
    from collections.abc import Mapping

    from domain.circuit import Design, Part

KICAD_SYM = Path("C:/Program Files/KiCad/10.0/share/kicad/symbols")
NS = uuid.UUID("6b1f6a52-3a0e-4b8f-9d3c-ac0000000001")
ROOT_UUID = str(uuid.uuid5(NS, "root-sheet"))
POWER_NETS = {"GND": "power:GND", "+3V3": "power:+3V3", "+5V": "power:+5V"}
STUB = 2.54
TWO_TERMINAL_PINS = 2  # 抵抗・コンデンサ・ダイオードなど 2 端子部品のピン数
# ピン 1-2 が一直線に並ぶ 3 ピン部品（直列 2 個。ピン 3 は中点）
SERIES_PAIRS = {"Diode:BAV99"}
POWER_BUS_MAX_SEG = 10.16  # 電源ピンを線で束ねる最大間隔 mm
LABEL_MIN_SEG = 5.0  # これより短い渡り線にはラベルを付けない mm


def uid(*parts: object) -> Q:
    """部品・配線などの UUID を内容から決定的に作る（再生成しても変わらない）。"""
    return Q(str(uuid.uuid5(NS, "/".join(str(p) for p in parts))))


# ---------------------------------------------------------------- ライブラリ
class SymbolLibrary:
    """シンボルライブラリ（KiCad 標準と、プロジェクトのもの）。読んだ物は覚える。"""

    def __init__(self, project_libs: Mapping[str, Path]) -> None:
        """project_libs はライブラリ名 → KiCad 標準に無いシンボルのファイル。"""
        self._paths = dict(project_libs)
        self._cache: dict[str, list[sexpr.Node]] = {}

    def _lib(self, lib: str) -> list[sexpr.Node]:
        if lib not in self._cache:
            path = self._paths.get(lib, KICAD_SYM / f"{lib}.kicad_sym")
            self._cache[lib] = sexpr.parse(path.read_text(encoding="utf-8"))
        return self._cache[lib]

    def _raw_symbol(self, lib: str, name: str) -> list[sexpr.Node]:
        for s in sexpr.findall(self._lib(lib), "symbol"):
            if s[1] == name:
                return s
        msg = f"{lib}:{name}"
        raise KeyError(msg)

    def flat_symbol(self, lib_id: str) -> list[sexpr.Node]:
        """derived(extends) を解決したシンボルを返す。

        回路図に埋め込むため、名前は lib_id にする。
        """
        lib, name = lib_id.split(":")
        sym = self._raw_symbol(lib, name)
        ext = sexpr.find(sym, "extends")
        if ext is None:
            out = list(sym)
            out[1] = Q(lib_id)
            return out
        parent = self._raw_symbol(lib, ext[1])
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
        idx = next(
            i for i, c in enumerate(out) if isinstance(c, list) and c[0] == "symbol"
        )
        for p in child_props.values():
            out.insert(idx, p)
            idx += 1
        return out


def sym_pins(flat: list[sexpr.Node], unit: int) -> list[SymbolPin]:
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
                SymbolPin(
                    number=str(sexpr.find(p, "number")[1]),
                    name=name if name not in {"", "~"} else "~",
                    x=float(at[1]),
                    y=float(at[2]),
                    angle=int(float(at[3])),
                    hidden=sexpr.find(p, "hide") is not None,
                ),
            )
    return pins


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
class Instance:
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


class Sheet:
    """回路図 1 枚分の要素と、配線前のピン端情報。"""

    def __init__(self, project: str, library: SymbolLibrary) -> None:
        """プロジェクト project の空のシートを作る。"""
        self.project = project
        self.library = library
        self.items: list[list[sexpr.Node]] = []
        self.lib_ids: dict[str, list[sexpr.Node]] = {}
        self.pwr_count = 0
        self.ends: dict[str, list[End]] = {}
        self.obstacles: set[Point] = set()

    def flat(self, lib_id: str) -> list[sexpr.Node]:
        """シンボル定義を取得し、埋め込み対象として記録する。"""
        if lib_id not in self.lib_ids:
            self.lib_ids[lib_id] = self.library.flat_symbol(lib_id)
        return self.lib_ids[lib_id]

    def symbol(
        self, s: Instance, props: list[list[sexpr.Node]], pin_numbers: list[str]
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
        node.append(["instances", ["project", Q(self.project), path]])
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
        self.symbol(Instance(lib_id, ref, x, y, (d - p.angle) % 360), props, ["1"])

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
        natural = power_direction(net)
        d = e.d
        if e.d in {RIGHT, LEFT}:
            if point_key(*step(e.x, e.y, natural, G)) not in self.obstacles:
                d = natural
        elif e.d == natural:
            d = natural
        self.power(net, ex, ey, d)

    def _collect_pins(self, p: Part, pins: list[SymbolPin]) -> None:
        """部品のピン端をネットごとに記録し、無接続ピンに印を付ける。"""
        ends, unconnected = part_ends(p, pins)
        for e in ends:
            self.obstacles.add(point_key(e.x, e.y))
            self.ends.setdefault(e.net, []).append(e)
        for x, y in unconnected:
            self.obstacles.add(point_key(x, y))
            self.items.append(no_connect(x, y))

    def part(self, p: Part) -> None:
        """部品を 1 個置く。"""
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
            g = {q.number: pin_geom(q, (sx, sy, p.rot), mirror=p.mirror) for q in pins}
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
        placement = Instance(
            p.lib_id,
            p.ref,
            sx,
            sy,
            p.rot,
            unit=p.unit,
            mirror=p.mirror,
            in_bom=p.in_bom,
            on_board=p.on_board,
            dnp=p.dnp,
        )
        self.symbol(placement, props, [pin.number for pin in pins])

    def _draw_bus(self, kind: str, pts: list[End], buses: list[Bus]) -> None:
        """バスのワイヤと接続点を描く。"""
        pts = sorted_bus(kind, pts)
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
                itertools.pairwise(sorted_bus(kind, pts)),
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
                    self.stub(net, pick_power_end(net, pts, self.obstacles))
                    done += pts
            else:
                self._label_buses(net, buses, labeled=bool(rest))
            for e in rest:
                self.stub(net, e)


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


def build(design: Design, project: str, library: SymbolLibrary) -> list[sexpr.Node]:
    """設計データから、KiCad のプロジェクト project の回路図全体の S 式を組み立てる。"""
    sh = Sheet(project, library)
    for p in design.parts:
        sh.part(p)
    sh.route()

    # 基板の外から供給される電源の電源シンボルと PWR_FLAG
    for net, gx, gy in design.supply_flags:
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
    for net, gx, gy in design.pwr_flags:
        x, y = gx * G, gy * G
        sh.pwr_flag(x, y, UP)
        sh.items.append(wire((x, y), (x, y + 2 * G)))
        sh.items.append(label(net, x, y + 2 * G, DOWN))

    for gx, gy, s, size in design.texts:
        sh.items.append(text(s, gx * G, gy * G, size=size, bold=True))
    nx, ny = design.notes_pos
    sh.items.append(text(design.notes, nx * G, ny * G, size=1.5))

    lib_symbols = ["lib_symbols", *[sh.lib_ids[k] for k in sorted(sh.lib_ids)]]
    tb = design.title_block
    comments = [["comment", i, Q(c)] for i, c in enumerate(tb.comments, start=1)]
    return [
        "kicad_sch",
        ["version", 20250114],
        ["generator", Q("eeschema")],
        ["generator_version", Q("9.0")],
        ["uuid", Q(ROOT_UUID)],
        ["paper", Q("A3")],
        [
            "title_block",
            ["title", Q(tb.title)],
            ["date", Q(tb.date)],
            ["rev", Q(tb.rev)],
            *comments,
        ],
        lib_symbols,
        *sh.items,
        ["sheet_instances", ["path", Q("/"), ["page", Q("1")]]],
        ["embedded_fonts", "no"],
    ]


def write(path: Path, tree: list[sexpr.Node]) -> None:
    """回路図の S 式をファイルに書く。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    # 改行は git と同じ LF（Windows の既定の CRLF だと、中身が同じでも git status に
    # 出る）
    path.write_text(sexpr.dumps(tree) + "\n", encoding="utf-8", newline="\n")
