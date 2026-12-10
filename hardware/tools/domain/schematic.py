"""回路図の配線の規則: ピン端の位置と向き、同じネットのピンをワイヤで束ねる判定。

座標はシート上の mm（x 右・y 下）。向きは数学角（度）で、y が下向きなので UP は y が
減る向き。シンボルのピンはライブラリの座標（y 上向き）で受ける。KiCad のファイル形式
には触らない（S 式にするのは infrastructure.kicad_sch）。

配線方針:
  - 同一ネットのピン端が一直線に並び、両端が内向き（途中は直交方向から来るピン）
    なら、実線ワイヤで結んでネットラベルを 1 つ付ける（バス）。
  - それ以外のピンは外向きに短いワイヤを引き、端にローカルラベル
    （電源は電源シンボル）を置く。
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from domain.circuit import G

if TYPE_CHECKING:
    from domain.circuit import Part

EPS = 1e-3

# 向き（数学角、度）。シート座標は y 下向きなので UP は y が減る方向
RIGHT, UP, LEFT, DOWN = 0, 90, 180, 270
MIN_BUS_PINS = 2  # バスにまとめる最小のピン数
GROUND = "GND"

Point = tuple[float, float]
Bus = tuple[str, list["End"]]  # ("h" / "v", ピン端の並び)


@dataclass(frozen=True)
class SymbolPin:
    """シンボルのピン 1 本（ライブラリの座標。y は上向き）。"""

    number: str
    name: str  # 名前の無いピンは "~"
    x: float
    y: float
    angle: int  # ライブラリでのピンの向き（度）
    hidden: bool


@dataclass
class End:
    """ネットにつながるピン端 1 個。"""

    net: str
    x: float
    y: float
    d: int  # 外向き方向


def rot(x: float, y: float, deg: int) -> Point:
    """点を原点まわりに deg 度（反時計回り）回す。"""
    r = math.radians(deg)
    return (
        round(x * math.cos(r) - y * math.sin(r), 4),
        round(x * math.sin(r) + y * math.cos(r), 4),
    )


def pin_geom(
    pin: SymbolPin, at: tuple[float, float, int], *, mirror: bool
) -> tuple[float, float, int]:
    """ピン端のシート座標と外向き方向（数学角）。mirror は rot=0 のときのみ対応。"""
    sx, sy, srot = at
    px, angle = pin.x, pin.angle
    if mirror:
        if srot:
            msg = "mirror は rot=0 のみ対応"
            raise ValueError(msg)
        px, angle = -px, (180 - angle) % 360
    rx, ry = rot(px, pin.y, srot)
    return (round(sx + rx, 4), round(sy - ry, 4), (angle + 180 + srot) % 360)


def step(x: float, y: float, d: int, length: float) -> Point:
    """(x, y) から向き d に length 進んだ点。"""
    dx, dy = {RIGHT: (1, 0), UP: (0, -1), LEFT: (-1, 0), DOWN: (0, 1)}[d]
    return (round(x + dx * length, 4), round(y + dy * length, 4))


def point_key(x: float, y: float) -> Point:
    """点を比べるときの丸め（ピン端・障害物の照合に使う）。"""
    return (round(x, 3), round(y, 3))


def part_ends(p: Part, pins: list[SymbolPin]) -> tuple[list[End], list[Point]]:
    """部品のピン端を、ネットにつながるもの（End）と無接続の点に分ける（p.pins の順）。

    p.pins のキーはピン番号かピン名。p.pins に無いピンがシンボルにあれば（隠しピンを
    除く）、回路図にも期待ネット表にも現れない接続漏れになるので ValueError。
    """
    by_name: dict[str, SymbolPin] = {}
    for pin in pins:
        by_name.setdefault(pin.name, pin)
    by_num = {pin.number: pin for pin in pins}
    used: set[str] = set()
    ends: list[End] = []
    unconnected: list[Point] = []
    for name, net in p.pins.items():
        pin = by_num.get(name) or by_name.get(name)
        if pin is None:
            msg = f"{p.ref}: pin {name!r} not in {p.lib_id} unit {p.unit}"
            raise KeyError(msg)
        used.add(pin.number)
        x, y, d = pin_geom(pin, (p.x * G, p.y * G, p.rot), mirror=p.mirror)
        if net is None:
            unconnected.append((x, y))
        else:
            ends.append(End(net, x, y, d))
    missing = {pin.number for pin in pins if not pin.hidden} - used
    if missing:
        msg = f"{p.ref} unit {p.unit}: 未定義ピン {sorted(missing)}"
        raise ValueError(msg)
    return ends, unconnected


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


def sorted_bus(kind: str, pts: list[End]) -> list[End]:
    """バスのピン端を線に沿って並べる（水平は左から、垂直は上から）。"""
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


def power_direction(net: str) -> int:
    """電源シンボルを伸ばす自然な向き（GND は下、正電源は上）。"""
    return DOWN if net == GROUND else UP


def pick_power_end(net: str, pts: list[End], obstacles: set[Point]) -> End:
    """電源シンボルを付ける点: ピンが自然な向き（+V は上, GND は下）を向く点を優先。"""
    natural = power_direction(net)
    for e in pts:
        if e.d == natural:
            return e
    for e in pts:
        if point_key(*step(e.x, e.y, natural, G)) not in obstacles:
            return e
    return pts[0]
