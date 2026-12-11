"""KiCad のフットプリント（.kicad_mod）を読み、domain.footprint の型にする。

KiCad（pcbnew）を使わずに S 式を直接読むので、通常の Python からも、KiCad 同梱の
Python 3.11 からも使える（3.11 で動く書き方に留める）。読むのは配置の評価に要る
パッド・穴・コートヤードの形だけで、シルクや文字は読まない。
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import sexpr
from domain.footprint import (
    Footprint,
    Keepout,
    Pad,
    Shape,
    arc_points,
    rounded,
    stadium,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from domain.layout import Point, Rect

COURTYARD = "F.CrtYd"
NPTH = "np_thru_hole"  # 銅の無い穴
COPPER = {"*.Cu": {"F", "B"}, "F&B.Cu": {"F", "B"}, "F.Cu": {"F"}, "B.Cu": {"B"}}
NOT_ALLOWED = "not_allowed"
ARC_STEPS = 32  # 円弧の外接矩形を求めるときの分割数


def _xy(node: list[sexpr.Node], key: str) -> Point:
    n = sexpr.find(node, key)
    if n is None:
        msg = f"{key} が無い: {node[:2]}"
        raise ValueError(msg)
    return (float(str(n[1])), float(str(n[2])))


def _shape_points(item: list[sexpr.Node]) -> list[Point]:
    """図形（線・矩形・多角形・円・円弧）の輪郭の点。"""
    kind = str(item[0])
    if kind.endswith(("_line", "_rect")):
        return [_xy(item, "start"), _xy(item, "end")]
    if kind.endswith("_poly"):
        pts = sexpr.find(item, "pts") or []
        return [
            (float(str(p[1])), float(str(p[2]))) for p in pts[1:] if isinstance(p, list)
        ]
    if kind.endswith("_circle"):
        (x, y), (ex, ey) = _xy(item, "center"), _xy(item, "end")
        r = math.hypot(ex - x, ey - y)
        return [(x - r, y - r), (x + r, y + r)]
    if kind.endswith("_arc"):
        return arc_points(
            _xy(item, "start"), _xy(item, "mid"), _xy(item, "end"), ARC_STEPS
        )
    return []


def _bounds(points: list[Point]) -> Rect | None:
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _chain(segments: list[tuple[Point, Point]]) -> list[tuple[Point, ...]]:
    """線分を端点でつないで閉じた輪郭にする（順序・向きはばらばらでよい）。"""

    def key(p: Point) -> tuple[float, float]:
        return (round(p[0], 4), round(p[1], 4))

    rest = list(segments)
    loops = []
    while rest:
        a, b = rest.pop()
        loop = [a]
        end = b
        while key(end) != key(loop[0]):
            nxt = next((s for s in rest if key(end) in (key(s[0]), key(s[1]))), None)
            if nxt is None:
                msg = f"コートヤードの線が閉じていない: {key(end)} から先が無い"
                raise ValueError(msg)
            rest.remove(nxt)
            loop.append(end)
            end = nxt[1] if key(nxt[0]) == key(end) else nxt[0]
        loops.append(tuple(loop))
    return loops


def _outlines(t: list[sexpr.Node], layer: str) -> tuple[tuple[Point, ...], ...]:
    """層の図形を閉じた輪郭にする（線はつなぐ。矩形・円は 4 隅）。"""
    loops: list[tuple[Point, ...]] = []
    segments = []
    for item in t:
        if not isinstance(item, list) or not str(item[0]).startswith("fp_"):
            continue
        lay = sexpr.find(item, "layer")
        if lay is None or str(lay[1]) != layer:
            continue
        kind = str(item[0])
        pts = _shape_points(item)
        if kind == "fp_line":
            segments.append((pts[0], pts[1]))
        elif kind in {"fp_rect", "fp_circle"}:
            (x0, y0), (x1, y1) = pts
            loops.append(((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
        else:
            loops.append(tuple(pts))
    return tuple(loops + _chain(segments))


def _drill(node: list[sexpr.Node]) -> tuple[float, float]:
    """穴の幅・高さ。(drill 径) か (drill oval 幅 高さ)。(offset ...) は読まない。"""
    d = sexpr.find(node, "drill")
    if d is None:
        return (0.0, 0.0)
    sizes = [float(str(v)) for v in d[1:] if not isinstance(v, list) and v != "oval"]
    return (sizes[0], sizes[-1])


def _copper(node: list[sexpr.Node], kind: str) -> frozenset[str]:
    """銅のある面。銅の無い取付穴（np_thru_hole）は空。"""
    if kind == NPTH:
        return frozenset()
    layers = sexpr.find(node, "layers") or []
    return frozenset(side for lay in layers[1:] for side in COPPER.get(str(lay), ()))


def _pad_shape(node: list[sexpr.Node], shape: str) -> Shape:
    """パッドの銅の形。面取りした矩形・台形・自由形状は外接矩形（実物より広め）。"""
    w, h = _xy(node, "size")
    if shape in {"circle", "oval"}:
        return stadium(w, h)
    ratio = sexpr.find(node, "roundrect_rratio")
    if shape == "roundrect" and ratio and sexpr.find(node, "chamfer") is None:
        return rounded(w, h, float(str(ratio[1])) * min(w, h))
    pts = [(-w / 2, -h / 2), (w / 2, h / 2)]
    if shape == "custom":  # 中心のパッドと図形を合わせた範囲
        prims = sexpr.find(node, "primitives") or []
        pts += [
            q
            for prim in prims[1:]
            if isinstance(prim, list)
            for q in _shape_points(prim)
        ]
    box = _bounds(pts)
    if box is None:  # pts は空にならない
        raise AssertionError
    return Shape(box)


def _pad(node: list[sexpr.Node]) -> Pad:
    number, kind, shape = str(node[1]), str(node[2]), str(node[3])
    at = sexpr.find(node, "at")
    if at is None:
        msg = f"パッド {number} に at が無い"
        raise ValueError(msg)
    rest = at[3:]  # (at x y [角度])
    angle = float(str(rest[0])) if rest else 0.0
    return Pad(
        number,
        (float(str(at[1])), float(str(at[2]))),
        _pad_shape(node, shape),
        angle,
        _copper(node, kind),
        _drill(node),
    )


def _keepout(zone: list[sexpr.Node]) -> Keepout | None:
    """フットプリントの中の zone のうち、禁止領域（keepout）のもの。"""
    rules = sexpr.find(zone, "keepout")
    if rules is None:
        return None
    layers = sexpr.find(zone, "layers") or sexpr.find(zone, "layer") or []
    sides = frozenset(s for lay in layers[1:] for s in COPPER.get(str(lay), ()))
    flags = {str(r[0]): str(r[1]) for r in rules[1:] if isinstance(r, list)}
    pts = sexpr.find(sexpr.find(zone, "polygon") or [], "pts") or []
    outline = []
    for p in pts[1:]:
        if not isinstance(p, list) or p[0] != "xy":
            msg = f"禁止領域の輪郭に直線以外の辺: {p}"
            raise ValueError(msg)
        outline.append((float(str(p[1])), float(str(p[2]))))
    return Keepout(
        tuple(outline),
        sides,
        pads=flags.get("pads") == NOT_ALLOWED,
        footprints=flags.get("footprints") == NOT_ALLOWED,
    )


def parse(text: str, lib_id: str) -> Footprint:
    """.kicad_mod の S 式を読む。"""
    t = sexpr.parse(text)  # トップレベルの (footprint ...) そのもの
    if not t or t[0] != "footprint":
        msg = f"フットプリントではない: {lib_id}"
        raise ValueError(msg)
    pads = tuple(_pad(n) for n in t if isinstance(n, list) and str(n[0]) == "pad")
    zones = (_keepout(z) for z in sexpr.findall(t, "zone"))
    keepouts = tuple(k for k in zones if k is not None)
    return Footprint(lib_id, pads, _outlines(t, COURTYARD), keepouts)


class FootprintLibrary:
    """ライブラリの .pretty のフォルダからフットプリントを読む（読んだ分は覚える）。

    standard は KiCad 標準のライブラリのフォルダ、project はプロジェクトのライブラリ
    （ライブラリ名 → フォルダ。標準より優先）。
    """

    def __init__(self, standard: Path, project: Mapping[str, Path]) -> None:
        """ライブラリの場所を覚える。"""
        self._standard = standard
        self._project = dict(project)
        self._cache: dict[str, Footprint] = {}

    def get(self, lib_id: str) -> Footprint:
        """ライブラリ ID（ライブラリ:名前）のフットプリント。"""
        if lib_id not in self._cache:
            lib, name = lib_id.split(":")
            folder = self._project.get(lib, self._standard / f"{lib}.pretty")
            text = (folder / f"{name}.kicad_mod").read_text(encoding="utf-8")
            self._cache[lib_id] = parse(text, lib_id)
        return self._cache[lib_id]
