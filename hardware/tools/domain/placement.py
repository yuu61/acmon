"""配置の評価: 部品の置き方の候補を、KiCad を通さずに採点する。

採点は 2 つに分かれる。

- 守る条件（Violation）: DRC の項目のうち配置だけで決まるもの。
  - courtyard: 同じ面のコートヤードの重なり
  - hole: 穴が他の部品のコートヤードに入る（穴は両面に通るので面を問わない）
  - edge: パッドの銅と基板端の距離
  - clearance: 別の部品のパッドの銅どうしの距離（ネットクラスと独自規則の値。重なれば
    DRC の shorting_items）
  - hole_clearance: パッドの銅と別の部品の穴の距離（同じネットの穴は見ない）
  - hole_to_hole: 別の部品の穴どうしの距離
  - keepout: フットプリントの禁止領域（U2 の絶縁の帯など）に、ほかの部品のパッドや
    コートヤードが入る
  コートヤードは輪郭どおり（円は外接矩形）、パッドと穴は丸・長円・角丸の矩形の形どおりに
  比べる（自由形状・面取り・台形のパッドと、90° の倍数以外の回転は外接矩形で、実物より
  厳しめ）。
- 目安（cost）: ネットごとの配線の長さ（パッドの中心を結ぶ最小全域木）に重みを掛けた和。
  ベタでつなぐネットなど、長さを数えないネットは重みを 0 にする。

見ないもの: シルク（リファレンスの文字・囲み・ライブラリのシルク。DRC の silk_*。
文字の幅が KiCad 頼みで、置き直しは gen_pcb がする）と、配線・ベタとの関係
（クリアランス、solder_mask_bridge、starved_thermal）。守る条件は必要条件で、
最終の判定は DRC。
Evaluation は部品を 1 個ずつ差し替えられ、差し替えた部品に関わる分だけを計算し直す。
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from domain.footprint import Placement, Shape, arc_points
from domain.layout import Arc

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from domain.footprint import PlacedPad, PlacedPart
    from domain.layout import Outline, Point, Rect

    Node = tuple[str, str]  # 部品の参照, ピン番号

_EPS = 1e-6
PAD = "Pad"
FOOTPRINT = "Footprint"
DEFAULT_CLASS = "Default"
CLEARANCE = "clearance"
HOLE_CLEARANCE = "hole_clearance"
COURTYARD_CLEARANCE = "courtyard_clearance"


@dataclass(frozen=True)
class Item:
    """DRC の独自規則の条件が見る、パッドかフットプリントの属性。"""

    kind: str  # PAD / FOOTPRINT
    ref: str  # 部品の参照（パッドは親の部品）
    pad: str = ""  # パッドの番号
    netclass: str = ""  # パッドのネットクラス（ネットの無いパッドは Default）
    plated: bool = False  # めっきした穴のパッド
    side: str = ""  # フットプリントの面（F・B）


@dataclass(frozen=True)
class CustomRule:
    """DRC の独自規則 1 個（.kicad_dru の rule）。

    condition は (A, B) を受けて条件に合うかを返す。KiCad と同じく、組の両方の順で試す。
    """

    name: str
    constraint: str  # CLEARANCE / HOLE_CLEARANCE / COURTYARD_CLEARANCE
    minimum: float  # mm（courtyard_clearance は負なら重なりを許す）
    side: str | None  # 規則の層の面（F・B）。無ければ両面
    condition: Callable[[Item, Item], bool]

    def applies(self, a: Item, b: Item, side: str | None) -> bool:
        """組 a・b の、面 side の判定にこの規則が当たるか。"""
        if self.side is not None and side is not None and side != self.side:
            return False
        return self.condition(a, b) or self.condition(b, a)


@dataclass(frozen=True)
class Rules:
    """配置で決まる DRC の規則（値は KiCad のプロジェクトの設定と独自規則）。"""

    edge: float  # パッドの銅と基板端の最小距離
    hole_clearance: float  # 銅と穴の最小距離
    hole_to_hole: float  # 穴どうしの最小距離
    classes: Mapping[str, float]  # ネットクラス → クリアランス（Default を含む）
    net_class: Mapping[str, str]  # ネット → ネットクラス（無いネットは Default）
    custom: Sequence[CustomRule] = ()  # 後の規則ほど優先

    @property
    def widest(self) -> float:
        """いちばん広い距離（これより離れた組は調べなくてよい）。"""
        mins = [r.minimum for r in self.custom]
        fixed = [self.hole_clearance, self.hole_to_hole, *self.classes.values()]
        return max([*fixed, *mins])

    def netclass(self, net: str | None) -> str:
        """ネットのネットクラス。"""
        return self.net_class.get(net or "", DEFAULT_CLASS)

    def resolve(
        self, constraint: str, pair: tuple[Item, Item], side: str | None
    ) -> float | None:
        """独自規則のうち、組に当たるいちばん後の規則の値（当たらなければ None）。"""
        for r in reversed(self.custom):
            if r.constraint == constraint and r.applies(*pair, side):
                return r.minimum
        return None


@dataclass(frozen=True)
class Violation:
    """守る条件を破っている所 1 件。"""

    kind: str  # courtyard / hole / edge / clearance
    refs: tuple[str, ...]  # 関わる部品
    detail: str


def _gap(a: Rect, b: Rect) -> float:
    """2 つの矩形の間の距離（重なれば 0）。"""
    dx = max(a[0] - b[2], b[0] - a[2], 0.0)
    dy = max(a[1] - b[3], b[1] - a[3], 0.0)
    return math.hypot(dx, dy)


def _extent(part: PlacedPart) -> Rect:
    """部品のコートヤード・パッド・穴をまとめた外接矩形。"""
    rects = [
        *part.courtyard,
        *(r for k in part.keepouts for r in k.rects),
        *(p.rect for p in part.pads),
        *(p.hole.bounds for p in part.pads if p.hole),
    ]
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def tree_length(points: Sequence[Point]) -> float:
    """点を結ぶ最小全域木の長さ（KiCad のラッツネストと同じ結び方）。"""
    if len(points) <= 1:
        return 0.0
    best = [math.inf] * len(points)
    done = [False] * len(points)
    best[0] = 0.0
    total = 0.0
    for _ in points:
        i = min((k for k in range(len(points)) if not done[k]), key=best.__getitem__)
        done[i] = True
        total += best[i]
        px, py = points[i]
        for k, (qx, qy) in enumerate(points):
            if not done[k]:
                best[k] = min(best[k], math.hypot(qx - px, qy - py))
    return total


@dataclass(frozen=True)
class Problem:
    """配置の問題: 基板の外形・規則・ネット（どの部品のどのピンがつながるか）・重み。"""

    outline: Outline
    rules: Rules
    nets: Mapping[str, Sequence[Node]]
    weights: Mapping[str, float] = field(default_factory=dict)  # 無いネットは 1

    def weight(self, net: str) -> float:
        """ネットの長さに掛ける重み。"""
        return self.weights.get(net, 1.0)


class Evaluation:
    """部品の配置 1 通りの評価。部品を差し替えると、関わる分だけを計算し直す。"""

    def __init__(self, problem: Problem, parts: Iterable[PlacedPart]) -> None:
        """部品を並べる（ネットの長さは使うときに計算して覚える）。"""
        self.problem = problem
        self._parts = {p.ref: p for p in parts}
        # 部品ごとの外接矩形と、コートヤードの形（部品を差し替えたら作り直す）
        self._extent = {r: _extent(p) for r, p in self._parts.items()}
        self._court = {r: _rects(p.courtyard) for r, p in self._parts.items()}
        self._net_of: dict[Node, str] = {
            node: net for net, nodes in problem.nets.items() for node in nodes
        }
        self._nets_of: dict[str, set[str]] = {}
        for net, nodes in problem.nets.items():
            for ref, _ in nodes:
                self._nets_of.setdefault(ref, set()).add(net)
        self._lengths: dict[str, float] = {}
        self._border = _border(problem.outline)
        self._rules: dict[tuple[str, Item, Item, str | None], float | None] = {}

    @property
    def parts(self) -> Mapping[str, PlacedPart]:
        """部品の参照 → 置いた部品。"""
        return self._parts

    def replace(self, part: PlacedPart) -> PlacedPart:
        """部品を差し替え、差し替える前の部品を返す。"""
        old = self._parts[part.ref]
        self._parts[part.ref] = part
        self._extent[part.ref] = _extent(part)
        self._court[part.ref] = _rects(part.courtyard)
        for net in self._nets_of.get(part.ref, ()):
            self._lengths.pop(net, None)
        return old

    def length(self, net: str) -> float:
        """ネットの長さ（重みを掛ける前）。"""
        if net not in self._lengths:
            points = [
                pad.center
                for ref, pin in self.problem.nets[net]
                if ref in self._parts
                for pad in self._parts[ref].pads
                if pad.number == pin
            ]
            self._lengths[net] = tree_length(points)
        return self._lengths[net]

    def cost(self, refs: Iterable[str] | None = None) -> float:
        """重みを掛けた長さの和。refs を渡せば、その部品がつながるネットだけ。"""
        nets = (
            self.problem.nets
            if refs is None
            else {n for r in refs for n in self._nets_of.get(r, ())}
        )
        w = self.problem.weight
        return sum(w(n) * self.length(n) for n in nets if w(n))

    def violations(self, refs: Iterable[str] | None = None) -> list[Violation]:
        """守る条件を破っている所。refs を渡せば、その部品が関わるものだけ。"""
        names = sorted(self._parts)
        targets = names if refs is None else sorted(set(refs))
        found = []
        seen = set()
        for a in targets:
            pa = self._parts[a]
            found += self._edge(pa)
            for b in names:
                pair = (min(a, b), max(a, b))
                if b == a or pair in seen:
                    continue
                seen.add(pair)
                found += self._pair(pa, self._parts[b])
        return found

    # 独自規則の当てはめ（組と面ごとに覚える。部品を動かしても変わらない）

    def _resolve(
        self, constraint: str, a: Item, b: Item, side: str | None
    ) -> float | None:
        key = (constraint, a, b, side)
        if key not in self._rules:
            self._rules[key] = self.problem.rules.resolve(constraint, (a, b), side)
        return self._rules[key]

    def _pad_item(self, ref: str, pad: PlacedPad) -> Item:
        net = self._net_of.get((ref, pad.number))
        cls = self.problem.rules.netclass(net)
        return Item(PAD, ref, pad.number, cls, plated=bool(pad.copper and pad.hole))

    def _edge(self, part: PlacedPart) -> Iterator[Violation]:
        edge = self.problem.rules.edge
        outline = self.problem.outline
        for pad in part.pads:
            if not pad.copper:
                continue
            box = pad.rect
            near = [
                (a, b)
                for a, b, r in self._border
                if _gap(r, box) < edge + pad.shape.radius
            ]
            gap = min((pad.shape.segment_gap(a, b) for a, b in near), default=edge)
            if gap < edge - _EPS or not outline.contains(*pad.center, 0.0):
                yield Violation(
                    "edge",
                    (part.ref,),
                    f"{part.ref}.{pad.number} と基板端（{gap:.2f} < {edge:g} mm）",
                )

    def _pair(self, a: PlacedPart, b: PlacedPart) -> Iterator[Violation]:
        # いちばん広い距離より離れた組は、どの条件も破らない
        if _gap(self._extent[a.ref], self._extent[b.ref]) >= self.problem.rules.widest:
            return
        yield from self._courtyards(a, b)
        yield from self._clearance(a, b)
        yield from self._hole_clearance(a, b)
        yield from self._hole_clearance(b, a)
        yield from self._hole_to_hole(a, b)
        yield from _keepouts(a, b)
        yield from _keepouts(b, a)

    def _hole_to_hole(self, a: PlacedPart, b: PlacedPart) -> Iterator[Violation]:
        need = self.problem.rules.hole_to_hole
        for ha in a.pads:
            for hb in b.pads:
                if ha.hole is None or hb.hole is None:
                    continue
                gap = ha.hole.gap(hb.hole)
                if gap < need - _EPS:
                    yield Violation(
                        "hole_to_hole",
                        (a.ref, b.ref),
                        f"{a.ref}.{ha.number} と {b.ref}.{hb.number} の穴"
                        f"（{gap:.2f} < {need:g} mm）",
                    )

    def _courtyards(self, a: PlacedPart, b: PlacedPart) -> Iterator[Violation]:
        refs = (a.ref, b.ref)
        fa = Item(FOOTPRINT, a.ref, side=_side(a))
        fb = Item(FOOTPRINT, b.ref, side=_side(b))
        if a.bottom == b.bottom:
            need = self._resolve(COURTYARD_CLEARANCE, fa, fb, _side(a)) or 0.0
            if _closer(self._court[a.ref], self._court[b.ref], need):
                yield Violation("courtyard", refs, f"{a.ref} と {b.ref} が重なる")
        for x, fx, y, fy in ((a, fa, b, fb), (b, fb, a, fa)):
            need = self._resolve(COURTYARD_CLEARANCE, fx, fy, _side(y)) or 0.0
            for pad in x.pads:
                if pad.hole is not None and _closer(
                    (pad.hole,), self._court[y.ref], need
                ):
                    detail = f"{x.ref}.{pad.number} の穴が {y.ref} の中"
                    yield Violation("hole", refs, detail)

    def _clearance(self, a: PlacedPart, b: PlacedPart) -> Iterator[Violation]:
        classes = self.problem.rules.classes
        widest = self.problem.rules.widest
        for pa in a.pads:
            for pb in b.pads:
                shared = pa.copper & pb.copper
                gap = pa.shape.gap(pb.shape)
                if not shared or gap >= widest:
                    continue
                na = self._net_of.get((a.ref, pa.number))
                nb = self._net_of.get((b.ref, pb.number))
                if na is not None and na == nb:
                    continue
                ia, ib = self._pad_item(a.ref, pa), self._pad_item(b.ref, pb)
                for side in sorted(shared):
                    need = self._resolve(CLEARANCE, ia, ib, side)
                    if need is None:
                        need = max(classes[ia.netclass], classes[ib.netclass])
                    if gap < need - _EPS:
                        yield Violation(
                            "clearance",
                            (a.ref, b.ref),
                            f"{a.ref}.{pa.number} と {b.ref}.{pb.number} が近い"
                            f"（{gap:.2f} < {need:g} mm）",
                        )
                        break

    def _hole_clearance(self, a: PlacedPart, b: PlacedPart) -> Iterator[Violation]:
        """部品 a の銅と部品 b の穴の距離を見る（同じネットの穴は見ない）。"""
        default = self.problem.rules.hole_clearance
        for hb in b.pads:
            if hb.hole is None:
                continue
            nb = self._net_of.get((b.ref, hb.number))
            for pa in a.pads:
                gap = pa.shape.gap(hb.hole)
                if not pa.copper or gap >= self.problem.rules.widest:
                    continue
                if nb is not None and nb == self._net_of.get((a.ref, pa.number)):
                    continue
                ia, ib = self._pad_item(a.ref, pa), self._pad_item(b.ref, hb)
                need = self._resolve(HOLE_CLEARANCE, ia, ib, None)
                need = default if need is None else need
                if gap < need - _EPS:
                    yield Violation(
                        "hole_clearance",
                        (a.ref, b.ref),
                        f"{a.ref}.{pa.number} と {b.ref}.{hb.number} の穴が近い"
                        f"（{gap:.2f} < {need:g} mm）",
                    )


ARC_STEPS = 8  # 外形の角 R を線分に割る数（線分は弧より内側なので距離は短めに出る）


def _border(outline: Outline) -> list[tuple[Point, Point, Rect]]:
    """外形の辺を線分（始点, 終点, 外接矩形）の並びにする。"""
    out = []
    for e in outline.edges():
        pts = (
            arc_points(e.start, e.mid, e.end, ARC_STEPS)
            if isinstance(e, Arc)
            else [e.start, e.end]
        )
        for a, b in itertools.pairwise(pts):
            box = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
            out.append((a, b, box))
    return out


def _keepouts(x: PlacedPart, y: PlacedPart) -> Iterator[Violation]:
    """部品 y の禁止領域に、部品 x のパッドかコートヤードが入るか。"""
    for k in y.keepouts:
        area = _rects(k.rects)
        if (
            k.footprints
            and _side(x) in k.sides
            and _closer(_rects(x.courtyard), area, 0)
        ):
            yield Violation(
                "keepout", (x.ref, y.ref), f"{x.ref} が {y.ref} の禁止領域の中"
            )
        if not k.pads:
            continue
        for pad in x.pads:
            if pad.copper & k.sides and _closer((pad.shape,), area, 0):
                yield Violation(
                    "keepout",
                    (x.ref, y.ref),
                    f"{x.ref}.{pad.number} が {y.ref} の禁止領域の中",
                )


def _side(part: PlacedPart) -> str:
    return "B" if part.bottom else "F"


def _rects(rects: Sequence[Rect]) -> list[Shape]:
    return [Shape(r) for r in rects]


def _closer(a: Sequence[Shape], b: Sequence[Shape], need: float) -> bool:
    """形の並び a と b が need より近いか。need が 0 なら重なりだけを見る。

    負の値（重なりを許す独自規則）は、重なりの深さを見ずに許す。
    """
    if need < 0:
        return False
    if need == 0:
        return any(x.overlaps(y) for x in a for y in b)
    return any(x.gap(y) < need - _EPS for x in a for y in b)


# ---------------------------------------------------------------- 探索


def neighborhood(
    p: Placement, radius: float, step: float, rotations: Sequence[float]
) -> Iterator[Placement]:
    """置き方 p の近く（radius 以内を step おき、回転は rotations から）の置き方。

    表裏は変えない。並びは回転ごとに、近い順。
    """
    n = round(radius / step)
    offsets = sorted(
        ((i, j) for i in range(-n, n + 1) for j in range(-n, n + 1)),
        key=lambda ij: math.hypot(*ij),
    )
    for rot in rotations:
        for i, j in offsets:
            if math.hypot(i, j) * step <= radius + _EPS:
                x, y = round(p.x + i * step, 4), round(p.y + j * step, 4)
                yield Placement(x, y, rot, p.bottom)


@dataclass(frozen=True)
class Move:
    """探索で部品 1 個の置き方を替えたこと。"""

    ref: str
    before: Placement
    after: Placement


def improve(
    ev: Evaluation,
    refs: Sequence[str],
    candidates: Callable[[str], Iterable[PlacedPart]],
    rounds: int = 10,
) -> list[Move]:
    """部品 refs を 1 個ずつ、候補のうちいちばん良い置き方に替える（貪欲な局所探索）。

    良さは (守る条件を破る数, 重みを掛けた長さ) の小さい順。どの部品も替わらなく
    なるか、rounds 回くり返したら止める。ev は替えた後の配置になる。
    """
    moves = []
    for _ in range(rounds):
        changed = False
        for ref in refs:
            before = ev.parts[ref]
            best = _best(ev, ref, candidates(ref))
            ev.replace(best)
            if best.placement != before.placement:
                moves.append(Move(ref, before.placement, best.placement))
                changed = True
        if not changed:
            break
    return moves


def _best(ev: Evaluation, ref: str, candidates: Iterable[PlacedPart]) -> PlacedPart:
    """部品 ref の今の置き方と候補のうち、いちばん良いもの（ev は元に戻す）。"""
    best = ev.parts[ref]
    bad, cost = len(ev.violations([ref])), ev.cost([ref])
    for cand in candidates:
        ev.replace(cand)
        c = ev.cost([ref])
        # 違反の無い置き方があれば、長さが縮むものだけを調べる（違反を数えるのは高い）
        if bad == 0 and c >= cost - _EPS:
            continue
        v = len(ev.violations([ref]))
        if (v, c) < (bad, cost - _EPS):
            best, bad, cost = cand, v, c
    ev.replace(best)
    return best
