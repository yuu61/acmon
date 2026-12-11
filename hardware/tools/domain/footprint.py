"""フットプリントの形（パッド・穴・コートヤード）と、基板に置いたときの位置。

単位は mm、座標は KiCad と同じ（x 右・y 下）、回転は反時計回りの度。形はライブラリ
（.kicad_mod）から infrastructure.kicad_footprint が読み、ここでは配置（位置・回転・
表裏）に従って基板の座標へ写す。KiCad（pcbnew）には触らないので、配置の候補を
基板を作らずに評価できる（domain.placement）。

KiCad 同梱の Python 3.11 からも読めるよう、3.11 で動く書き方に留める。
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from domain.layout import Point, Rect

    Outline = tuple[Point, ...]


_EPS = 1e-6


@dataclass(frozen=True)
class Shape:
    """矩形 core を半径 radius だけ太らせた形。

    丸（core が点）・長円（core が線分）・角丸の矩形・矩形（radius 0）を表せる。
    2 つの形の距離は、core どうしの距離から 2 つの半径を引いたもの。
    """

    core: Rect
    radius: float = 0.0

    @property
    def bounds(self) -> Rect:
        """外接矩形。"""
        c, r = self.core, self.radius
        return (c[0] - r, c[1] - r, c[2] + r, c[3] + r)

    def gap(self, other: Shape) -> float:
        """縁どうしの距離（重なれば 0 以下）。"""
        a, b = self.core, other.core
        dx = max(a[0] - b[2], b[0] - a[2], 0.0)
        dy = max(a[1] - b[3], b[1] - a[3], 0.0)
        return math.hypot(dx, dy) - self.radius - other.radius

    def segment_gap(self, a: Point, b: Point) -> float:
        """線分 ab と縁の距離（重なれば 0 以下）。"""
        return _segment_rect(a, b, self.core) - self.radius

    def overlaps(self, other: Shape) -> bool:
        """内側どうしが重なるか（縁が接するだけなら重ならない）。"""
        if self.radius + other.radius > _EPS:
            return self.gap(other) < -_EPS
        a, b = self.core, other.core
        return (
            min(a[2], b[2]) - max(a[0], b[0]) > _EPS
            and min(a[3], b[3]) - max(a[1], b[1]) > _EPS
        )


def _clip(a: Point, b: Point, r: Rect) -> bool:
    """線分 ab が矩形 r と交わるか（Liang-Barsky の切り取り）。"""
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for p, q in (
        (-dx, a[0] - r[0]),
        (dx, r[2] - a[0]),
        (-dy, a[1] - r[1]),
        (dy, r[3] - a[1]),
    ):
        if abs(p) < _EPS:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def _point_rect(p: Point, r: Rect) -> float:
    dx = max(r[0] - p[0], 0.0, p[0] - r[2])
    dy = max(r[1] - p[1], 0.0, p[1] - r[3])
    return math.hypot(dx, dy)


def _point_segment(p: Point, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    len2 = dx * dx + dy * dy
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2 if len2 else 0.0
    t = max(0.0, min(1.0, t))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def _segment_rect(a: Point, b: Point, r: Rect) -> float:
    """線分 ab と矩形 r の距離（交われば 0）。

    交わらなければ、いちばん近い所は線分の端か矩形の角のどちらかにある。
    """
    if _clip(a, b, r):
        return 0.0
    ends = (_point_rect(a, r), _point_rect(b, r))
    corners = (_point_segment(c, a, b) for c in _corners(r))
    return min(*ends, *corners)


def arc_points(a: Point, m: Point, c: Point, steps: int) -> list[Point]:
    """始点 a・中点 m・終点 c を通る円弧を steps 等分した点（両端を含む）。"""
    ax, ay = a[0] - m[0], a[1] - m[1]
    cx, cy = c[0] - m[0], c[1] - m[1]
    d = 2 * (ax * cy - ay * cx)
    if abs(d) < _EPS * _EPS:  # 一直線
        return [a, m, c]
    a2, c2 = ax * ax + ay * ay, cx * cx + cy * cy
    ox = m[0] + (cy * a2 - ay * c2) / d
    oy = m[1] + (ax * c2 - cx * a2) / d
    r = math.hypot(a[0] - ox, a[1] - oy)
    t0, tm, t1 = (math.atan2(p[1] - oy, p[0] - ox) for p in (a, m, c))
    sweep = (t1 - t0) % (2 * math.pi)
    if (tm - t0) % (2 * math.pi) > sweep:  # 中点を通る向きは逆回り
        sweep -= 2 * math.pi
    ts = (t0 + sweep * i / steps for i in range(steps + 1))
    return [(ox + r * math.cos(t), oy + r * math.sin(t)) for t in ts]


def stadium(w: float, h: float) -> Shape:
    """幅 w・高さ h の丸か長円（中心が原点）。"""
    r = min(w, h) / 2
    dx, dy = w / 2 - r, h / 2 - r
    return Shape((-dx, -dy, dx, dy), r)


def rounded(w: float, h: float, radius: float) -> Shape:
    """幅 w・高さ h、角の半径 radius の角丸の矩形（中心が原点。radius 0 なら矩形）。"""
    dx, dy = w / 2 - radius, h / 2 - radius
    return Shape((-dx, -dy, dx, dy), radius)


@dataclass(frozen=True)
class Pad:
    """フットプリントのパッド 1 個（座標はフットプリントの中）。"""

    number: str  # ピン番号（取付穴などは空）
    at: Point  # 中心
    # 銅の形（中心から見た座標、パッド自身を回す前。自由形状は外接矩形）
    shape: Shape
    angle: float  # パッド自身の回転
    copper: frozenset[str]  # 銅のある面（F・B）。穴だけの取付穴は空
    drill: tuple[float, float] = (0.0, 0.0)  # 穴の幅・高さ（穴が無ければ 0）

    @property
    def through(self) -> bool:
        """穴が両面に通るか（スルーホールと、銅の無い取付穴）。"""
        return self.drill[0] > 0


@dataclass(frozen=True)
class Keepout:
    """フットプリントの中の禁止領域（ルールエリア）。ほかの部品にだけ効く。"""

    outline: Outline
    sides: frozenset[str]  # 効く銅の面（F・B）
    pads: bool  # ほかの部品のパッドを禁じる
    footprints: bool  # ほかの部品（コートヤード）を禁じる


@dataclass(frozen=True)
class Footprint:
    """ライブラリのフットプリント 1 個の形（座標はフットプリントの中、表面）。"""

    lib_id: str  # "ライブラリ:名前"
    pads: tuple[Pad, ...]
    # コートヤードの輪郭（閉じた多角形の頂点の並び。円は外接矩形の 4 隅）
    courtyard: tuple[Outline, ...]
    keepouts: tuple[Keepout, ...] = ()


def _rotate(p: Point, angle: float) -> Point:
    """点を原点の周りに反時計回りに回す（y が下向きの座標）。"""
    a = math.radians(angle)
    c, s = round(math.cos(a), 12), round(math.sin(a), 12)
    return (p[0] * c + p[1] * s, -p[0] * s + p[1] * c)


def _bounds(points: Iterable[Point]) -> Rect:
    pts = list(points)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def _corners(r: Rect) -> tuple[Point, Point, Point, Point]:
    return ((r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3]))


@dataclass(frozen=True)
class Placement:
    """部品の置き方: 中心の位置、回転、裏面か。"""

    x: float
    y: float
    rot: float
    bottom: bool = False

    def point(self, p: Point) -> Point:
        """フットプリントの中の点を基板の座標にする。

        裏面は上下を反転してから回す（gen_pcb は左右に反転してから回転を設定し直すが、
        KiCad は左右の反転で向きも 180° 回すので、合わせると上下の反転になる）。
        """
        q = (p[0], -p[1]) if self.bottom else p
        dx, dy = _rotate(q, self.rot)
        return (self.x + dx, self.y + dy)


def _slabs(points: Iterable[Point]) -> list[Rect]:
    """多角形を、横に切った矩形の並びに分ける。

    辺がすべて縦か横なら分けた矩形の和は多角形そのもの。斜めの辺（45° 回した部品・
    円弧）があれば、外接矩形 1 個にする（実物より広め）。
    """
    pts = list(points)
    edges = list(zip(pts, pts[1:] + pts[:1], strict=True))
    if any(abs(a[0] - b[0]) > _EPS and abs(a[1] - b[1]) > _EPS for a, b in edges):
        return [_bounds(pts)]
    ys = sorted({round(p[1], 6) for p in pts})
    rects = []
    for y0, y1 in itertools.pairwise(ys):
        ym = (y0 + y1) / 2
        xs = sorted(
            a[0]
            for a, b in edges
            if abs(a[0] - b[0]) <= _EPS and (a[1] > ym) != (b[1] > ym)
        )
        rects += [(xs[i], y0, xs[i + 1], y1) for i in range(0, len(xs) - 1, 2)]
    return rects


def _flip(sides: frozenset[str]) -> frozenset[str]:
    return frozenset({"F": "B", "B": "F"}[s] for s in sides)


@dataclass(frozen=True)
class PlacedPad:
    """基板に置いたパッド。"""

    number: str
    center: Point
    shape: Shape  # 銅の形（90° の倍数以外に回したときは core を外接矩形に広げる）
    copper: frozenset[str]  # 銅のある面（F・B）
    hole: Shape | None  # 穴の形

    @property
    def rect(self) -> Rect:
        """銅の外接矩形。"""
        return self.shape.bounds


@dataclass(frozen=True)
class PlacedKeepout:
    """基板に置いた禁止領域。"""

    rects: tuple[Rect, ...]  # 領域を矩形に分けたもの
    sides: frozenset[str]
    pads: bool
    footprints: bool


@dataclass(frozen=True)
class PlacedPart:
    """基板に置いた部品の、基板の座標での形。"""

    ref: str
    footprint: Footprint
    placement: Placement
    pads: tuple[PlacedPad, ...]
    # コートヤードを矩形に分けたもの（矩形の和がコートヤード）
    courtyard: tuple[Rect, ...]
    keepouts: tuple[PlacedKeepout, ...] = ()

    @property
    def bottom(self) -> bool:
        """裏面に実装するか。"""
        return self.placement.bottom


def _pad_shape(pad: Pad, shape: Shape, placement: Placement) -> Shape:
    local = (_rotate(c, pad.angle) for c in _corners(shape.core))
    core = _bounds(placement.point((pad.at[0] + x, pad.at[1] + y)) for x, y in local)
    return Shape(core, shape.radius)


def _placed_pad(pad: Pad, placement: Placement, drill: float | None) -> PlacedPad:
    w, h = (drill, drill) if drill is not None and pad.through else pad.drill
    return PlacedPad(
        pad.number,
        placement.point(pad.at),
        _pad_shape(pad, pad.shape, placement),
        _flip(pad.copper) if placement.bottom else pad.copper,
        _pad_shape(pad, stadium(w, h), placement) if pad.through else None,
    )


def place(
    ref: str, footprint: Footprint, placement: Placement, *, drill: float | None = None
) -> PlacedPart:
    """フットプリントを配置に従って基板の座標へ写す。

    drill は穴径の差し替え（BoardLayout.drills。丸穴のスルーホールにだけ効く）。
    """
    pads = tuple(_placed_pad(p, placement, drill) for p in footprint.pads)
    court = tuple(
        r for o in footprint.courtyard for r in _slabs(placement.point(p) for p in o)
    )
    keepouts = tuple(
        PlacedKeepout(
            tuple(_slabs(placement.point(p) for p in k.outline)),
            _flip(k.sides) if placement.bottom else k.sides,
            k.pads,
            k.footprints,
        )
        for k in footprint.keepouts
    )
    return PlacedPart(ref, footprint, placement, pads, court, keepouts)
