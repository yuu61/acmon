"""基板の配置: 外形・部品の位置・ベタ・固定配線・シルク文字と、それに使う幾何の規則。

単位は mm、座標は KiCad と同じ（x 右・y 下）、回転は反時計回りの度。配置データ
（pcb_layout*.py の LAYOUT）はこの型で書き、基板の生成（gen_pcb.py）と配線
（route.py）が読む。KiCad（pcbnew）には触らない。

KiCad 同梱の Python 3.11 で動く gen_pcb.py・route.py が使うので、3.11 で動く書き方に
留める。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence
    from collections.abc import Set as AbstractSet

Point = tuple[float, float]
Rect = tuple[float, float, float, float]  # x0, y0, x1, y1
Corner = tuple[float, float, float]  # 多角形の頂点 x, y と角の R
# 3D モデルのファイルと、(x, y, z) のずらし（z は基板の表面から）
Model = tuple[str, tuple[float, float, float]]
# ネット, 層, 外形の頂点, 優先度。5 つ目を書くと、そのベタだけの離隔 mm になる
# （書かなければ ZONE_CLEARANCE）
Zone = tuple[str, str, list[Point], int] | tuple[str, str, list[Point], int, float]
ZONE_CLEARANCE = 0.3  # ベタとほかのネットの銅の離隔 mm
NetClass = tuple[float, float, tuple[str, ...]]  # クリアランス, 線幅, ネット
# x, y, 文字, サイズ（高さ、または (幅, 高さ)）, 層, 回転
SilkText = tuple[float, float, str, float | tuple[float, float], str, float]
RoutePoint = str | Point  # "参照.ピン"（パッドの中心）か (x, y)
# ネット, 幅, 区間の並び。区間は (層, 点の並び) で、前の区間の終点と次の区間の始点は
# 同じ点（そこにビアを置く）
Preroute = tuple[str, float, list[tuple[str, list[RoutePoint]]]]

# 角 R の円弧の中点は、角から (u + v)·k（u, v は辺に沿った単位ベクトル）
_ARC_MID = 1 - 2**-0.5


def overlaps(a: Rect, b: Rect) -> bool:
    """2 つの矩形が重なるか。"""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def grow(r: Rect, margin: float) -> Rect:
    """矩形を margin だけ広げる。"""
    return (r[0] - margin, r[1] - margin, r[2] + margin, r[3] + margin)


def centered(x: float, y: float, w: float, h: float) -> Rect:
    """中心 (x, y)、幅 w、高さ h の矩形。"""
    return (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def rect_dist(x: float, y: float, r: Rect) -> float:
    """点 (x, y) と矩形の距離（内側なら 0）。"""
    dx = max(r[0] - x, 0.0, x - r[2])
    dy = max(r[1] - y, 0.0, y - r[3])
    return (dx * dx + dy * dy) ** 0.5


def seg_dist(p: Point, a: Point, b: Point) -> float:
    """点 p と線分 ab の距離。"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    len2 = dx * dx + dy * dy
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2 if len2 else 0.0
    t = max(0.0, min(1.0, t))
    return ((p[0] - a[0] - t * dx) ** 2 + (p[1] - a[1] - t * dy) ** 2) ** 0.5


def polygon_edges(points: Sequence[Point]) -> list[tuple[Point, Point]]:
    """多角形の辺（始点, 終点）の一覧。"""
    pts = list(points)
    return list(zip(pts, pts[1:] + pts[:1], strict=True))


@dataclass(frozen=True)
class Line:
    """外形の線分。"""

    start: Point
    end: Point


@dataclass(frozen=True)
class Arc:
    """外形の円弧（角 R）。"""

    start: Point
    mid: Point
    end: Point


@dataclass(frozen=True)
class Outline:
    """基板の外形。polygon が無ければ、角 R の長方形 (x0, y0)-(x1, y1)。

    polygon があるときも、x0〜y1 は外形を囲む長方形（スティッチングビアの格子の範囲）。
    """

    x0: float
    y0: float
    x1: float
    y1: float
    r: float  # 長方形の角の R
    polygon: Sequence[Corner] | None = None  # 頂点と角の R（直角の角だけに対応）

    def contains(self, x: float, y: float, margin: float) -> bool:
        """点が基板の内側にあり、外形から margin より離れているか。"""
        if self.polygon is None:
            inside_x = self.x0 + margin < x < self.x1 - margin
            return inside_x and self.y0 + margin < y < self.y1 - margin
        edges = polygon_edges([(px, py) for px, py, _ in self.polygon])
        crossings = sum(
            1
            for a, b in edges
            if (a[1] > y) != (b[1] > y)
            and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
        )
        return crossings % 2 == 1 and all(
            seg_dist((x, y), a, b) > margin for a, b in edges
        )

    def contains_rect(self, r: Rect, margin: float) -> bool:
        """矩形が基板の内側にあり、外形から margin 以上離れているか。"""
        if self.polygon is None:
            inside_x = self.x0 + margin <= r[0] and r[2] <= self.x1 - margin
            return inside_x and self.y0 + margin <= r[1] and r[3] <= self.y1 - margin
        xs = (r[0], (r[0] + r[2]) / 2, r[2])
        ys = (r[1], (r[1] + r[3]) / 2, r[3])
        return all(self.contains(x, y, margin) for x in xs for y in ys)

    def edges(self) -> list[Line | Arc]:
        """外形を描く線分と円弧を、外形をたどる順に並べる。"""
        return self._polygon_edges() if self.polygon else self._rect_edges()

    def _rect_edges(self) -> list[Line | Arc]:
        x0, y0, x1, y1, r = self.x0, self.y0, self.x1, self.y1, self.r
        k = r * _ARC_MID
        corners = [  # 各辺の終点から次の辺の始点までの円弧（始点, 中点, 終点）
            ((x1 - r, y0), (x1 - k, y0 + k), (x1, y0 + r)),
            ((x1, y1 - r), (x1 - k, y1 - k), (x1 - r, y1)),
            ((x0 + r, y1), (x0 + k, y1 - k), (x0, y1 - r)),
            ((x0, y0 + r), (x0 + k, y0 + k), (x0 + r, y0)),
        ]
        out: list[Line | Arc] = []
        start = (x0 + r, y0)
        for a, m, c in corners:
            out += [Line(start, a), Arc(a, m, c)]
            start = c
        return out

    def _polygon_edges(self) -> list[Line | Arc]:
        pts = list(self.polygon or ())
        n = len(pts)
        ends: list[
            tuple[Point, Point | None, Point]
        ] = []  # 各角の（入る点, 中点, 出る点）
        for i, (x, y, r) in enumerate(pts):
            if r == 0:
                ends.append(((x, y), None, (x, y)))
                continue
            px, py, _ = pts[i - 1]
            nx, ny, _ = pts[(i + 1) % n]
            u = ((px - x) / abs(px - x + py - y), (py - y) / abs(px - x + py - y))
            v = ((nx - x) / abs(nx - x + ny - y), (ny - y) / abs(nx - x + ny - y))
            k = r * _ARC_MID
            ends.append(
                (
                    (x + u[0] * r, y + u[1] * r),
                    (x + (u[0] + v[0]) * k, y + (u[1] + v[1]) * k),
                    (x + v[0] * r, y + v[1] * r),
                )
            )
        out: list[Line | Arc] = []
        for i, (a, m, c) in enumerate(ends):
            if m is not None:
                out.append(Arc(a, m, c))
            out.append(Line(c, ends[(i + 1) % n][0]))
        return out

    def grid(self, margin: float, pitch: float) -> Iterator[Point]:
        """外形を囲む長方形に margin から pitch おきに並べた格子点（行ごとに左から）。

        端の 1 mm には置かない。
        """
        y = self.y0 + margin
        while y < self.y1 - 1.0:
            x = self.x0 + margin
            while x < self.x1 - 1.0:
                yield x, y
                x += pitch
            y += pitch


# ---------------------------------------------------------------- リファレンス
REF_EDGE = 0.6  # リファレンスと基板端の最小距離 mm
REF_GAP = 0.15  # 配置済みリファレンス同士の余白 mm
REF_OFFSETS = (0, 0.5, -0.5, 1, -1, 1.5, -1.5, 2, -2, 3, -3)  # 辺に沿ったずらし量
REF_DISTANCES = (0.1, 0.5, 1.0)  # コートヤードからの離し量
REF_VERTICAL_COST = 0.6  # 縦書きにする場合の減点
REF_HIDDEN_COST = 4  # 他部品の下に隠れる場合の減点
# 自部品より他部品のコートヤードに近い（どの部品の文字か紛らわしい）場合の減点
REF_AMBIGUOUS_COST = 2
REF_FRAME_COST = 3  # ほかの部品の囲みの線 1 本を切って置く場合の減点

RefSpot = tuple[float, float, int, Rect]  # 中心 x, y, 角度, 文字の矩形


def ref_candidates(court: Rect, tw: float, th: float) -> Iterator[RefSpot]:
    """コートヤードの周りにリファレンスを置く候補を並べる。

    tw・th は文字の幅・高さ。
    """
    cx, cy = (court[0] + court[2]) / 2, (court[1] + court[3]) / 2
    for ang in (0, 90):
        w, h = (tw, th) if ang == 0 else (th, tw)
        for out in REF_DISTANCES:
            cands = []
            for d in REF_OFFSETS:
                cands += [
                    (cx + d, court[1] - out - h / 2),
                    (cx + d, court[3] + out + h / 2),
                    (court[0] - out - w / 2, cy + d),
                    (court[2] + out + w / 2, cy + d),
                ]
            for x, y in cands:
                yield x, y, ang, centered(x, y, w, h)


@dataclass
class RefObstacles:
    """リファレンスを置ける範囲（board）と、置けない・置くと隠れる領域。

    hard はパッド・シルク図形・基板の文字・置いたリファレンス、soft は参照記号と
    他部品のコートヤード（実装後に隠れる）、frames は部品の囲みの線（持ち主の参照と
    矩形）。
    """

    board: Outline
    hard: list[Rect] = field(default_factory=list)
    soft: list[tuple[str, Rect]] = field(default_factory=list)
    frames: list[tuple[str, Rect]] = field(default_factory=list)


def best_ref_spot(
    ref: str,
    court: Rect,
    text: tuple[float, float],
    obs: RefObstacles,
    *,
    cut_frames: bool = False,
) -> RefSpot | None:
    """重なり禁止領域を避け、部品に近く隠れにくい候補を選ぶ（同点なら先の候補）。

    court は部品のコートヤード、text は文字の幅・高さ。囲みの線は避けるが、cut_frames
    なら、ほかの部品の囲みに掛かる候補も減点して選ぶ（呼び出し側が掛かった線を切る）。
    置ける候補が無ければ None。
    """
    cx, cy = (court[0] + court[2]) / 2, (court[1] + court[3]) / 2
    best = None
    for x, y, ang, r in ref_candidates(court, *text):
        if not obs.board.contains_rect(r, REF_EDGE) or any(
            overlaps(r, o) for o in obs.hard
        ):
            continue
        crossed = [n for n, o in obs.frames if overlaps(r, o)]
        if crossed and (not cut_frames or ref in crossed):
            continue
        cost = abs(x - cx) + abs(y - cy) + (REF_VERTICAL_COST if ang else 0)
        cost += REF_FRAME_COST * len(crossed)
        cost += sum(REF_HIDDEN_COST for n, o in obs.soft if n != ref and overlaps(r, o))
        own = rect_dist(x, y, court)
        if any(n != ref and rect_dist(x, y, o) < own for n, o in obs.soft):
            cost += REF_AMBIGUOUS_COST
        if best is None or cost < best[0]:
            best = (cost, x, y, ang, r)
    return None if best is None else best[1:]


# ---------------------------------------------------------------- 部品の囲み
def bounds(rects: Iterable[Rect]) -> Rect | None:
    """矩形の並びを囲む矩形（並びが空なら None）。"""
    rs = list(rects)
    if not rs:
        return None
    return (
        min(r[0] for r in rs),
        min(r[1] for r in rs),
        max(r[2] for r in rs),
        max(r[3] for r in rs),
    )


_EPS = 1e-6  # 座標が等しいとみなす差 mm
FRAME_COVER = 0.4  # 辺の長さのこの割合以上を線が覆えば、その辺は囲まれている


def _covered(spans: Iterable[tuple[float, float]], a: float, b: float) -> float:
    """区間 [a, b] のうち spans（重なってよい）が覆う長さの割合。"""
    clipped = sorted((max(s, a), min(e, b)) for s, e in spans if s < b and a < e)
    total, end = 0.0, a
    for s, e in clipped:
        total += max(0.0, e - max(s, end))
        end = max(end, e)
    return total / (b - a) if b > a else 1.0


def silk_encloses(
    pads: Rect,
    lines: Sequence[tuple[Point, Point]],
    circles: Sequence[tuple[Point, float]],
) -> bool:
    """ライブラリのシルクがパッドを囲んでいるか（囲みを足さなくてよいか）。

    pads はパッド全体の矩形、lines はシルクの線分、circles は円（中心, 半径）。外接する
    矩形がパッドをすべて含む円（丸いパッドを囲む円）があるか、パッドの外側で上下左右の
    各辺に平行な線がその辺の長さの FRAME_COVER 以上を覆っていれば、囲んでいるとみなす
    （1 番ピンの角を空けたピンヘッダの枠は 1 辺が半分ほど）。斜めの線は数えない。
    """
    x0, y0, x1, y1 = pads
    for (cx, cy), r in circles:
        if cx - r <= x0 and cy - r <= y0 and x1 <= cx + r and y1 <= cy + r:
            return True
    eps = _EPS
    horizontal = [
        (min(a[0], b[0]), max(a[0], b[0]), a[1])
        for a, b in lines
        if abs(a[1] - b[1]) < eps
    ]
    vertical = [
        (min(a[1], b[1]), max(a[1], b[1]), a[0])
        for a, b in lines
        if abs(a[0] - b[0]) < eps
    ]
    sides = (
        _covered(((s, e) for s, e, y in horizontal if y <= y0 + eps), x0, x1),
        _covered(((s, e) for s, e, y in horizontal if y >= y1 - eps), x0, x1),
        _covered(((s, e) for s, e, x in vertical if x <= x0 + eps), y0, y1),
        _covered(((s, e) for s, e, x in vertical if x >= x1 - eps), y0, y1),
    )
    return all(c >= FRAME_COVER for c in sides)


def _free_spans(
    a: float, b: float, blocked: Sequence[tuple[float, float]]
) -> list[tuple[float, float]]:
    """区間 [a, b] から、始点の順に並べた blocked の区間を除いた残り。"""
    spans = []
    pos = a
    for s, e in blocked:
        if s > pos:
            spans.append((pos, min(s, b)))
        pos = max(pos, e)
        if pos >= b:
            break
    if pos < b:
        spans.append((pos, b))
    return [(s, e) for s, e in spans if e > s]


def cut_segment(
    a: Point, c: Point, keepouts: Sequence[Rect], min_len: float
) -> list[tuple[Point, Point]]:
    """水平か垂直の線分 a-c（a が左か上）から、keepouts にかかる部分を除いた線分。

    keepouts は線の中心が入ってはいけない領域（障害物を、空ける隙間と線幅の半分だけ
    広げたもの）。min_len より短い切れ端は捨てる。
    """
    if abs(a[1] - c[1]) < _EPS:
        y = a[1]
        blocked = sorted((k[0], k[2]) for k in keepouts if k[1] < y < k[3])
        spans = _free_spans(a[0], c[0], blocked)
        return [((s, y), (e, y)) for s, e in spans if e - s >= min_len]
    x = a[0]
    blocked = sorted((k[1], k[3]) for k in keepouts if k[0] < x < k[2])
    spans = _free_spans(a[1], c[1], blocked)
    return [((x, s), (x, e)) for s, e in spans if e - s >= min_len]


def frame_segments(
    frame: Rect, keepouts: Sequence[Rect], min_len: float
) -> list[tuple[Point, Point]]:
    """矩形 frame の 4 辺（線の中心）から keepouts にかかる部分を除いた線分。

    切り方は cut_segment と同じ。上・右・下・左の辺の順に並べ、各線分は左か上から引く。
    """
    x0, y0, x1, y1 = frame
    edges = (
        ((x0, y0), (x1, y0)),
        ((x1, y0), (x1, y1)),
        ((x0, y1), (x1, y1)),
        ((x0, y0), (x0, y1)),
    )
    return [seg for a, c in edges for seg in cut_segment(a, c, keepouts, min_len)]


# ---------------------------------------------------------------- 配置
@dataclass(frozen=True)
class BoardLayout:
    """基板 1 枚の配置。指定の無い項目は既定値（ずらし・差し替え無し）。"""

    outline: Outline
    # 部品リファレンス → 部品中心の x, y と回転角
    place: Mapping[str, tuple[float, float, float]]
    bottom: AbstractSet[str]  # 裏面に実装する部品
    zones: Sequence[Zone]  # ベタ
    zone_pad_connection: str  # ベタとパッドのつなぎ方（gen_pcb.PAD_CONNECTIONS）
    netclasses: Mapping[str, NetClass]  # ネットクラス名 → クリアランス・線幅・ネット
    autoroute: bool  # Freerouting で自動配線する（False なら固定配線だけ）
    silk: Sequence[SilkText]  # シルク文字
    preroutes: Sequence[Preroute]  # 自動配線の前にロックして引く配線
    # スティッチングビアをパッドから離す距離（部品 → ビアの中心とパッドの距離）
    stitch_keep_pads: Mapping[str, float] = field(default_factory=dict)
    thickness: float = 1.6  # 基板の厚さ
    copper: float = 0.035  # 外層の銅の厚さ（JLCPCB の 1 oz = 0.035、2 oz = 0.070）
    models: Mapping[str, Sequence[Model]] = field(default_factory=dict)  # 3D モデル
    model_rotations: Mapping[str, tuple[float, float, float]] = field(
        default_factory=dict
    )
    drills: Mapping[str, float] = field(default_factory=dict)  # パッドの穴径
    # リファレンスの位置を決めておく部品（参照 → x, y, 角度）
    ref_pos: Mapping[str, tuple[float, float, int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """部品ごとの指定と固定配線の端点が、配置表にある部品だけを指すか確かめる。"""
        named = {
            "bottom": self.bottom,
            "stitch_keep_pads": self.stitch_keep_pads,
            "models": self.models,
            "model_rotations": self.model_rotations,
            "drills": self.drills,
            "ref_pos": self.ref_pos,
            "preroutes": {
                p.split(".")[0]
                for _, _, runs in self.preroutes
                for _, points in runs
                for p in points
                if isinstance(p, str)
            },
        }
        for what, refs in named.items():
            unknown = set(refs) - set(self.place)
            if unknown:
                msg = f"{what} に配置表に無い部品: {sorted(unknown)}"
                raise ValueError(msg)
