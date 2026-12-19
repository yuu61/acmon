"""回路図のネットリストと配置データから基板 (.kicad_pcb) を生成する（配線前）。

対象の基板は環境変数 ACMON_BOARD（tools/project.py）で選ぶ。配置データは
pcb_layout*.py の LAYOUT（domain.layout.BoardLayout）で、外形の内外やリファレンスの
置き場所を決める幾何は domain.layout にある。ここは pcbnew で基板に書くだけ。

KiCad 同梱の Python で実行する:
  "C:/Program Files/KiCad/10.0/bin/python.exe" gen_pcb.py
"""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING

import kcli
import pcbnew
import project
from domain.circuit import is_mounting_hole
from domain.layout import (
    REF_GAP,
    ZONE_CLEARANCE,
    Arc,
    Rect,
    RefObstacles,
    RefSpot,
    best_ref_spot,
    bounds,
    centered,
    cut_segment,
    frame_segments,
    grow,
    overlaps,
    silk_encloses,
)
from infrastructure import kicad_netlist

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from domain.netlist import Component

BOARD = project.selected()
LAYOUT = BOARD.layout()
PCB = BOARD.pcb
# KiCad 標準に無いフットプリントのプロジェクトライブラリ
# （各プロジェクトの fp-lib-table に登録）
PROJECT_FPLIBS = {"acmon": BOARD.directory / "acmon.pretty"}
MM = pcbnew.FromMM
# 基板に持たせる回路図のユーザフィールド（シルクには出さず F.Fab に非表示で置く）
FIELDS = ("LCSC", "MPN", "Assembly", "Description", "Datasheet")

REF_SIZE = 0.8  # リファレンス文字高さ mm（JLCPCB の推奨下限）
REF_THICK = 0.15

# 部品の囲み（ライブラリのシルクがパッドを囲んでいない部品に引く線）
FRAME_WIDTH = 0.15  # 線幅 mm（リファレンスの線幅と同じ）
# パッドとの隙間 mm。線の外側の縁が、パッドから 0.25 mm 外のコートヤードに収まる
FRAME_PAD_GAP = 0.1
FRAME_SILK_GAP = 0.1  # ほかの部品のシルク・基板の文字・リファレンスとの隙間 mm
FRAME_MIN_LEN = 0.3  # これより短い切れ端は引かない mm
FRAME_EDGE = 0.3  # 基板端との距離 mm（trim_edge_silk と同じ）
SILK_AXIS = 1e-4  # 線分を水平・垂直とみなす、両端のずれ mm

# 部品の参照 → (部品, 引いた囲みの線)
Frames = dict[str, tuple[pcbnew.FOOTPRINT, list[pcbnew.PCB_SHAPE]]]

# 新しく作る要素の UUID の乱数の種。KiCad は部品の中の線などを UUID の順に並べて保存する
# ので、固定しないと同じ基板でも UUID と並び順の差分が出る（route.py は別の種を使う）
UUID_SEED = 1

# 外層の銅の厚さ → 最小の線幅・クリアランス mm。JLCPCB の 2 層の製造能力
# （1 oz は 0.10 mm、2 oz は 0.16 mm）に余裕を持たせる
MIN_FEATURE = {0.035: 0.15, 0.070: 0.2}
# 積層の無い基板で KiCad が使う外層の銅の厚さ mm（1 oz）。これと違う基板だけ積層を書く
KICAD_COPPER = 0.035
SOLDER_MASK = 0.01  # ソルダーレジストの厚さ mm（KiCad の既定）
STACKUP = """(stackup
(layer "F.SilkS" (type "Top Silk Screen"))
(layer "F.Paste" (type "Top Solder Paste"))
(layer "F.Mask" (type "Top Solder Mask") (thickness {mask:g}))
(layer "F.Cu" (type "copper") (thickness {copper:g}))
(layer "dielectric 1" (type "core") (thickness {core:g})
 (material "FR4") (epsilon_r 4.5) (loss_tangent 0.02))
(layer "B.Cu" (type "copper") (thickness {copper:g}))
(layer "B.Mask" (type "Bottom Solder Mask") (thickness {mask:g}))
(layer "B.Paste" (type "Bottom Solder Paste"))
(layer "B.SilkS" (type "Bottom Silk Screen"))
(copper_finish "None")
(dielectric_constraints no)
)
"""


def pt(x: float, y: float) -> pcbnew.VECTOR2I:
    """Mm 座標を KiCad の内部単位の点にする。"""
    return pcbnew.VECTOR2I(MM(x), MM(y))


def box(b: pcbnew.BOX2I, margin: float = 0.0) -> Rect:
    """KiCad の BOX2I を mm の矩形にし、margin だけ広げる。"""
    return (
        pcbnew.ToMM(b.GetX()) - margin,
        pcbnew.ToMM(b.GetY()) - margin,
        pcbnew.ToMM(b.GetRight()) + margin,
        pcbnew.ToMM(b.GetBottom()) + margin,
    )


def set_flag(setter: Callable[[bool], object], *, value: bool) -> None:
    """KiCad（pcbnew）の真偽値セッタを呼ぶ。

    SWIG 生成の API はキーワード引数を受け付けないため、呼び出し側で値の意味が
    読めるようにこの関数を挟む（例: set_flag(text.SetVisible, value=False)）。
    """
    setter(value)


def setup_rules(board: pcbnew.BOARD) -> None:
    """JLCPCB 2 層標準の製造能力に余裕を持たせた設計ルール。"""
    ds = board.GetDesignSettings()
    ds.SetCopperLayerCount(2)
    ds.SetBoardThickness(MM(LAYOUT.thickness))
    ds.m_TrackMinWidth = MM(MIN_FEATURE[LAYOUT.copper])
    ds.m_MinClearance = MM(MIN_FEATURE[LAYOUT.copper])
    ds.m_ViasMinSize = MM(0.5)
    ds.m_ViasMinAnnularWidth = MM(0.13)
    ds.m_MinThroughDrill = MM(0.3)
    ds.m_HoleClearance = MM(0.25)
    ds.m_HoleToHoleMin = MM(0.5)
    ds.m_CopperEdgeClearance = MM(0.4)
    ds.m_SilkClearance = MM(0.0)
    ds.m_MinSilkTextHeight = MM(0.8)
    ds.m_MinSilkTextThickness = MM(0.15)
    ds.m_SolderMaskMinWidth = MM(0.0)

    ns = ds.m_NetSettings
    dflt = ns.GetDefaultNetclass()
    dflt.SetClearance(MM(0.2))
    dflt.SetTrackWidth(MM(0.25))
    dflt.SetViaDiameter(MM(0.6))
    dflt.SetViaDrill(MM(0.3))
    for name, (clearance, width, nets) in LAYOUT.netclasses.items():
        nc = pcbnew.NETCLASS(name)
        nc.SetClearance(MM(clearance))
        nc.SetTrackWidth(MM(width))
        nc.SetViaDiameter(MM(0.6))
        nc.SetViaDrill(MM(0.3))
        ns.SetNetclass(name, nc)
        for n in nets:
            ns.SetNetclassPatternAssignment(n, name)


def _edge(board: pcbnew.BOARD, shape: int) -> pcbnew.PCB_SHAPE:
    s = pcbnew.PCB_SHAPE(board, shape)
    s.SetLayer(pcbnew.Edge_Cuts)
    s.SetWidth(MM(0.1))
    board.Add(s)
    return s


def outline(board: pcbnew.BOARD) -> None:
    """基板外形を Edge.Cuts に描く（線分と、角 R の円弧）。"""
    for e in LAYOUT.outline.edges():
        if isinstance(e, Arc):
            arc = _edge(board, pcbnew.SHAPE_T_ARC)
            arc.SetArcGeometry(pt(*e.start), pt(*e.mid), pt(*e.end))
        else:
            seg = _edge(board, pcbnew.SHAPE_T_SEGMENT)
            seg.SetStart(pt(*e.start))
            seg.SetEnd(pt(*e.end))


def silk(board: pcbnew.BOARD) -> None:
    """配置データのシルク文字を置く（サイズは高さ、または (幅, 高さ)）。"""
    layers = {"F.SilkS": pcbnew.F_SilkS, "B.SilkS": pcbnew.B_SilkS}
    for x, y, s, size, layer, rot in LAYOUT.silk:
        w, h = size if isinstance(size, tuple) else (size, size)
        t = pcbnew.PCB_TEXT(board)
        t.SetText(s)
        t.SetPosition(pt(x, y))
        t.SetLayer(layers[layer])
        t.SetTextSize(pcbnew.VECTOR2I(MM(w), MM(h)))
        t.SetTextThickness(MM(max(0.15, h * 0.15)))
        t.SetTextAngleDegrees(rot)
        # 裏面の文字は、裏から見て読めるよう左右反転して置く
        t.SetMirrored(layer.startswith("B."))
        board.Add(t)


def _frame_rects(frames: Frames) -> list[tuple[str, Rect]]:
    """表面の囲みの線の矩形（リファレンスとの余白を含む）と持ち主。"""
    return [
        (ref, box(s.GetBoundingBox(), FRAME_SILK_GAP))
        for ref, (_, shapes) in frames.items()
        for s in shapes
        if s.GetLayer() == pcbnew.F_SilkS
    ]


def _ref_obstacles(board: pcbnew.BOARD, frames: Frames) -> RefObstacles:
    """リファレンスを置けない領域と、置くと部品に隠れる領域。

    前者はパッド・シルク図形・基板の文字、後者は他部品のコートヤード（実装後に隠れる）。
    部品の囲みの線は別に持つ（置き場所が無いときは切って置くため）。
    """
    obs = RefObstacles(board=LAYOUT.outline, frames=_frame_rects(frames))
    drawn = {s.m_Uuid.AsString() for _, shapes in frames.values() for s in shapes}
    for fp in board.GetFootprints():
        obs.hard.extend(box(pad.GetBoundingBox(), 0.2) for pad in fp.Pads())
        if fp.GetReference() in LAYOUT.bottom:
            continue
        obs.hard.extend(
            box(g.GetBoundingBox(), 0.15)
            for g in fp.GraphicalItems()
            if g.GetLayer() == pcbnew.F_SilkS
            and g.GetClass() != "PCB_FIELD"
            and g.m_Uuid.AsString() not in drawn
        )
        court = box(fp.GetCourtyard(pcbnew.F_CrtYd).BBox())
        obs.soft.append((fp.GetReference(), court))
    obs.hard.extend(
        box(d.GetBoundingBox(), 0.2)
        for d in board.GetDrawings()
        if d.GetLayer() == pcbnew.F_SilkS
    )
    return obs


def _best_ref_spot(
    fp: pcbnew.FOOTPRINT, obs: RefObstacles, *, cut_frames: bool = False
) -> RefSpot | None:
    """部品に近く隠れにくい置き場所（domain.layout.best_ref_spot）。"""
    tb = box(fp.Reference().GetBoundingBox())
    court = box(fp.GetCourtyard(pcbnew.F_CrtYd).BBox())
    text = (tb[2] - tb[0], tb[3] - tb[1])
    return best_ref_spot(fp.GetReference(), court, text, obs, cut_frames=cut_frames)


def _fixed_ref_spot(
    fp: pcbnew.FOOTPRINT, fixed: Mapping[str, tuple[float, float, int]]
) -> RefSpot | None:
    """配置データの ref_pos で決めたリファレンスの位置（中心 x, y, 角度, 矩形）。"""
    if fp.GetReference() not in fixed:
        return None
    x, y, ang = fixed[fp.GetReference()]
    tb = box(fp.Reference().GetBoundingBox())
    w, h = tb[2] - tb[0], tb[3] - tb[1]
    if ang:
        w, h = h, w
    return x, y, ang, centered(x, y, w, h)


def _style_ref(fp: pcbnew.FOOTPRINT) -> None:
    """表面の部品のリファレンスの書式をそろえ、部品の中心に角度 0 で置く。"""
    ref = fp.Reference()
    ref.SetLayer(pcbnew.F_SilkS)
    ref.SetTextSize(pcbnew.VECTOR2I(MM(REF_SIZE), MM(REF_SIZE)))
    ref.SetTextThickness(MM(REF_THICK))
    ref.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER)
    ref.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
    # ライブラリ既定が off の部品もあるので明示する
    set_flag(ref.SetKeepUpright, value=True)
    ref.SetTextAngleDegrees(0)
    ref.SetPosition(fp.GetPosition())


def _cut_frames(frames: Frames, r: Rect) -> None:
    """リファレンスの矩形 r に掛かる囲みの線を切り欠く。"""
    keep = [grow(r, FRAME_SILK_GAP + FRAME_WIDTH / 2)]
    for fp, shapes in frames.values():
        kept = []
        for s in shapes:
            if not overlaps(box(s.GetBoundingBox()), keep[0]):
                kept.append(s)
                continue
            a, c = _mm_point(s.GetStart()), _mm_point(s.GetEnd())
            fp.Remove(s)
            kept += [
                _frame_line(fp, s.GetLayer(), p, q)
                for p, q in cut_segment(a, c, keep, FRAME_MIN_LEN)
            ]
        shapes[:] = kept


def place_refs(board: pcbnew.BOARD, frames: Frames) -> tuple[list[str], list[str]]:
    """部品リファレンスをパッド・他のシルク・基板端に重ならない位置へ置く（貪欲法）。

    配置データの ref_pos にある部品は、その位置に置く（先に置き、ほかの部品が避ける）。
    部品の囲みも避けるが、置き場所が無ければ、ほかの部品の囲みを切って置く。
    戻り値は、囲みを切って置いた部品と、置き場所が見つからず非表示にした部品。
    """
    obs = _ref_obstacles(board, frames)
    fixed = LAYOUT.ref_pos
    fps = [f for f in board.GetFootprints() if f.GetReference() not in LAYOUT.bottom]
    refs = sorted(fps, key=lambda f: (f.GetReference() not in fixed, f.GetReference()))
    cut: list[str] = []
    hidden: list[str] = []
    for fp in refs:
        ref = fp.Reference()
        if is_mounting_hole(fp.GetReference()):  # 取付穴にリファレンスは要らない
            set_flag(ref.SetVisible, value=False)
            continue
        _style_ref(fp)
        spot = _fixed_ref_spot(fp, fixed) or _best_ref_spot(fp, obs)
        if spot is None:
            spot = _best_ref_spot(fp, obs, cut_frames=True)
            if spot is not None:
                _cut_frames(frames, spot[3])
                obs.frames = _frame_rects(frames)
                cut.append(fp.GetReference())
        if spot is None:
            set_flag(ref.SetVisible, value=False)
            hidden.append(fp.GetReference())
            continue
        x, y, ang, r = spot
        ref.SetTextAngleDegrees(ang)
        ref.SetPosition(pt(x, y))
        obs.hard.append(grow(r, REF_GAP))
    return cut, hidden


def trim_edge_silk(board: pcbnew.BOARD) -> None:
    """基板外へはみ出すライブラリのシルク線（端面コネクタの外形線）を削る。"""
    for fp in board.GetFootprints():
        for g in list(fp.GraphicalItems()):
            on_silk = g.GetLayer() in {pcbnew.F_SilkS, pcbnew.B_SilkS}
            if not on_silk or g.GetClass() == "PCB_FIELD":
                continue
            if not LAYOUT.outline.contains_rect(box(g.GetBoundingBox()), 0.3):
                fp.Remove(g)


def trim_pad_silk(board: pcbnew.BOARD) -> None:
    """ほかの部品のパッドに掛かるライブラリのシルク線を、その所だけ切り欠く。

    スルーホールのパッドは反対の面にも出るので、反対の面に載る部品の外形の線に掛かる
    ことがある。切るのは水平か垂直の線分だけで、印の多角形や斜めの線は触らない。
    """
    for layer, mask in (
        (pcbnew.F_SilkS, pcbnew.F_Mask),
        (pcbnew.B_SilkS, pcbnew.B_Mask),
    ):
        pads = [
            (fp.GetReference(), box(p.GetBoundingBox(), FRAME_PAD_GAP))
            for fp in board.GetFootprints()
            for p in fp.Pads()
            if p.IsOnLayer(mask)
        ]
        for fp in board.GetFootprints():
            for g in list(fp.GraphicalItems()):
                is_line = g.GetLayer() == layer and g.GetClass() == "PCB_SHAPE"
                if not is_line or g.GetShape() != pcbnew.SHAPE_T_SEGMENT:
                    continue
                a, c = sorted((_mm_point(g.GetStart()), _mm_point(g.GetEnd())))
                width = pcbnew.ToMM(g.GetWidth())
                keep = [
                    grow(r, width / 2)
                    for ref, r in pads
                    if ref != fp.GetReference() and overlaps(box(g.GetBoundingBox()), r)
                ]
                if not keep or min(abs(a[0] - c[0]), abs(a[1] - c[1])) > SILK_AXIS:
                    continue
                fp.Remove(g)
                for p, q in cut_segment(a, c, keep, FRAME_MIN_LEN):
                    _silk_line(fp, layer, width, p, q)


def _layers(fp: pcbnew.FOOTPRINT) -> tuple[int, int]:
    """部品の実装面のシルクと Fab の層。"""
    if fp.IsFlipped():
        return pcbnew.B_SilkS, pcbnew.B_Fab
    return pcbnew.F_SilkS, pcbnew.F_Fab


def _drawn(fp: pcbnew.FOOTPRINT, layer: int) -> list[Rect]:
    """部品の、その層の図形（文字を除く）の矩形。"""
    return [
        box(g.GetBoundingBox())
        for g in fp.GraphicalItems()
        if g.GetLayer() == layer and g.GetClass() == "PCB_SHAPE"
    ]


def _mm_point(v: pcbnew.VECTOR2I) -> tuple[float, float]:
    """KiCad の内部単位の点を mm の座標にする。"""
    return pcbnew.ToMM(v.x), pcbnew.ToMM(v.y)


def _needs_frame(fp: pcbnew.FOOTPRINT) -> bool:
    """ライブラリのシルクがパッドを囲んでいない表面実装の部品か。

    スルーホールの部品（コネクタ・トランス・ヒューズホルダーなど）は、ライブラリの
    外形の線が部品の形を表すので、そのまま残す。
    """
    smd = all(p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD for p in fp.Pads())
    pads = bounds(box(p.GetBoundingBox()) for p in fp.Pads())
    if not smd or is_mounting_hole(fp.GetReference()) or pads is None:
        return False
    lines = []
    circles = []
    for g in fp.GraphicalItems():
        if g.GetLayer() != _layers(fp)[0] or g.GetClass() != "PCB_SHAPE":
            continue
        shape = g.GetShape()
        if shape == pcbnew.SHAPE_T_SEGMENT:
            lines.append((_mm_point(g.GetStart()), _mm_point(g.GetEnd())))
        elif shape == pcbnew.SHAPE_T_RECTANGLE:
            (ax, ay), (bx, by) = _mm_point(g.GetStart()), _mm_point(g.GetEnd())
            corners = [(ax, ay), (bx, ay), (bx, by), (ax, by)]
            lines += list(zip(corners, corners[1:] + corners[:1], strict=True))
        elif shape == pcbnew.SHAPE_T_CIRCLE:
            circles.append((_mm_point(g.GetCenter()), pcbnew.ToMM(g.GetRadius())))
    return not silk_encloses(pads, lines, circles)


def _frame_keepouts(board: pcbnew.BOARD, layer: int) -> list[tuple[str, Rect]]:
    """囲みの線の中心が入ってはいけない領域と、その持ち主（部品の参照、全体なら ""）。

    マスクの開いたパッド、ほかの部品のシルク、基板の文字・図形、裏面の部品と位置を
    決めたリファレンス（ほかの表面のリファレンスは後から囲みを避けて置く）。
    """
    mask = pcbnew.F_Mask if layer == pcbnew.F_SilkS else pcbnew.B_Mask
    pad_m = FRAME_PAD_GAP + FRAME_WIDTH / 2
    silk_m = FRAME_SILK_GAP + FRAME_WIDTH / 2
    out: list[tuple[str, Rect]] = []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        out += [
            (ref, box(p.GetBoundingBox(), pad_m))
            for p in fp.Pads()
            if p.IsOnLayer(mask)
        ]
        out += [(ref, grow(r, silk_m)) for r in _drawn(fp, layer)]
        text = fp.Reference()
        if ref in LAYOUT.bottom and text.IsVisible() and text.GetLayer() == layer:
            out.append(("", box(text.GetBoundingBox(), silk_m)))
        if layer == pcbnew.F_SilkS and ref in LAYOUT.ref_pos:
            _style_ref(fp)
            spot = _fixed_ref_spot(fp, LAYOUT.ref_pos)
            if spot is not None:
                out.append(("", grow(spot[3], silk_m)))
    out += [
        ("", box(d.GetBoundingBox(), silk_m))
        for d in board.GetDrawings()
        if d.GetLayer() == layer
    ]
    return out


def _frame_line(
    fp: pcbnew.FOOTPRINT, layer: int, a: tuple[float, float], c: tuple[float, float]
) -> pcbnew.PCB_SHAPE:
    """部品に囲みの線を 1 本足す。"""
    return _silk_line(fp, layer, FRAME_WIDTH, a, c)


def _silk_line(
    fp: pcbnew.FOOTPRINT,
    layer: int,
    width: float,
    a: tuple[float, float],
    c: tuple[float, float],
) -> pcbnew.PCB_SHAPE:
    """部品に幅 width のシルクの線を 1 本足す。"""
    seg = pcbnew.PCB_SHAPE(fp)
    seg.SetShape(pcbnew.SHAPE_T_SEGMENT)
    seg.SetLayer(layer)
    seg.SetWidth(MM(width))
    seg.SetStart(pt(*a))
    seg.SetEnd(pt(*c))
    fp.Add(seg)
    return seg


def frame_parts(board: pcbnew.BOARD) -> Frames:
    """ライブラリのシルクがパッドを囲んでいない表面実装の部品に、パッドと本体を囲む線を引く。

    ライブラリの線（端子の間の短い線など）は消し、1 番ピンの印（塗りつぶしの多角形）は
    残す。囲みはパッド・ほかの部品のシルク・基板の文字と基板端を避けて切り欠く
    （大きい部品から引き、後の部品は先に引いた囲みも避ける）。戻り値は部品ごとの線。
    """
    targets = [fp for fp in board.GetFootprints() if _needs_frame(fp)]
    for fp in targets:
        silk = _layers(fp)[0]
        for g in list(fp.GraphicalItems()):
            is_line = (
                g.GetClass() == "PCB_SHAPE" and g.GetShape() != pcbnew.SHAPE_T_POLY
            )
            if g.GetLayer() == silk and is_line:
                fp.Remove(g)
    keepouts = {
        layer: _frame_keepouts(board, layer)
        for layer in (pcbnew.F_SilkS, pcbnew.B_SilkS)
    }
    half = FRAME_WIDTH / 2
    plans = []
    for fp in targets:
        part = bounds(
            [box(p.GetBoundingBox()) for p in fp.Pads()] + _drawn(fp, _layers(fp)[1])
        )
        if part is not None:
            plans.append((fp, grow(part, FRAME_PAD_GAP + half)))
    # 大きい部品から引く（小さい部品の囲みが、隣の IC の囲みを削らないように）
    plans.sort(
        key=lambda f: (-(f[1][2] - f[1][0]) * (f[1][3] - f[1][1]), f[0].GetReference())
    )
    frames: Frames = {}
    for fp, frame in plans:
        ref = fp.GetReference()
        silk = _layers(fp)[0]
        keep = [r for owner, r in keepouts[silk] if owner != ref]
        shapes = []
        for a, c in frame_segments(frame, keep, FRAME_MIN_LEN):
            r = grow((*a, *c), half)  # 線分は左か上から引く
            if not LAYOUT.outline.contains_rect(r, FRAME_EDGE):
                continue
            shapes.append(_frame_line(fp, silk, a, c))
            keepouts[silk].append((ref, grow(r, FRAME_SILK_GAP + half)))
        frames[ref] = (fp, shapes)
    return frames


def net_code(board: pcbnew.BOARD, name: str) -> int:
    """ネット名からネット番号を引く。

    KiCad 10 の SWIG では LoadBoard した基板の FindNet/GetNetInfo が
    使えないため、パッドから引く。
    """
    return next(
        p.GetNetCode()
        for fp in board.GetFootprints()
        for p in fp.Pads()
        if p.GetNetname() == name
    )


# ベタとパッドのつなぎ方（配置データの zone_pad_connection）。
# tht_thermal は SMD を直結し、手はんだのスルーホールだけサーマルにする
PAD_CONNECTIONS = {
    "thermal": pcbnew.ZONE_CONNECTION_THERMAL,
    "tht_thermal": pcbnew.ZONE_CONNECTION_THT_THERMAL,
}


def zones(board: pcbnew.BOARD) -> None:
    """配置データのベタを置く（充填は呼び出し側）。"""
    layers = {"F.Cu": pcbnew.F_Cu, "B.Cu": pcbnew.B_Cu}
    for net, layer, outline_pts, priority, *clearance in LAYOUT.zones:
        z = pcbnew.ZONE(board)
        z.SetLayer(layers[layer])
        z.SetNetCode(net_code(board, net))
        z.SetLocalClearance(MM(clearance[0] if clearance else ZONE_CLEARANCE))
        z.SetMinThickness(MM(0.25))
        z.SetThermalReliefGap(MM(0.4))
        z.SetThermalReliefSpokeWidth(MM(0.4))
        z.SetPadConnection(PAD_CONNECTIONS[LAYOUT.zone_pad_connection])
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetAssignedPriority(priority)
        poly = z.Outline()
        poly.NewOutline()
        for x, y in outline_pts:
            poly.Append(MM(x), MM(y))
        board.Add(z)


def _footprint(c: Component) -> pcbnew.FOOTPRINT:
    """ライブラリからフットプリントを読み、回路図の属性を写す。"""
    lib, name = c.footprint.split(":")
    path = PROJECT_FPLIBS.get(lib, kcli.KICAD_FOOTPRINTS / f"{lib}.pretty")
    fp = pcbnew.FootprintLoad(str(path), name)
    if fp is None:
        msg = f"footprint not found: {c.footprint}"
        raise RuntimeError(msg)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetReference(c.ref)
    fp.SetValue(c.value)
    for k in FIELDS:
        if k in c.fields:
            fp.SetField(k, c.fields[k])
            f = fp.GetField(k)
            set_flag(f.SetVisible, value=False)
            f.SetLayer(pcbnew.F_Fab)
    fp.SetPath(pcbnew.KIID_PATH("/" + c.uuid))
    fp.SetSheetname("/")
    fp.SetSheetfile(BOARD.sch.name)
    # ライブラリ側の既定（取付穴は BOM・座標ファイル対象外など）は残して上乗せする
    fp.SetDNP(fp.IsDNP() or c.dnp)
    fp.SetExcludedFromBOM(fp.IsExcludedFromBOM() or c.exclude_bom)
    fp.SetExcludedFromPosFiles(fp.IsExcludedFromPosFiles() or c.exclude_bom)
    return fp


def _models(fp: pcbnew.FOOTPRINT, ref: str) -> None:
    """配置表の MODELS にある部品は、3D モデルの指定を差し替える。"""
    models = LAYOUT.models.get(ref)
    if models is None:
        return
    rotation = LAYOUT.model_rotations.get(ref, (0, 0, 0))
    fp.Models().clear()
    for path, (x, y, z) in models:
        m = pcbnew.FP_3DMODEL()
        m.m_Filename = path
        m.m_Offset = pcbnew.VECTOR3D(x, y, z)
        m.m_Rotation = pcbnew.VECTOR3D(*rotation)
        fp.Models().push_back(m)


def _place(fp: pcbnew.FOOTPRINT, ref: str) -> None:
    x, y, rot = LAYOUT.place[ref]
    fp.SetPosition(pt(x, y))
    if ref in LAYOUT.bottom:
        fp.Flip(pt(x, y), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    fp.SetOrientationDegrees(rot)
    drill = LAYOUT.drills.get(ref)
    if drill is not None:
        for pad in fp.Pads():
            pad.SetDrillSize(pt(drill, drill))


def build() -> pcbnew.BOARD:
    """部品配置・ネット割り当て・シルク・GND ベタまでの基板を作る。"""
    nl = kicad_netlist.export(BOARD.sch, BOARD.build_file(".net"))
    missing = set(LAYOUT.place) - {c.ref for c in nl.components}
    if missing:
        msg = f"配置表にあるが回路図に無い部品: {sorted(missing)}"
        raise RuntimeError(msg)
    if PCB.exists():
        PCB.unlink()
    board = pcbnew.NewBoard(str(PCB))
    setup_rules(board)
    outline(board)

    netinfo: dict[str, pcbnew.NETINFO_ITEM] = {}
    for name in nl.nets:
        netinfo[name] = pcbnew.NETINFO_ITEM(board, name)
        board.Add(netinfo[name])
    pad_net = {(r, p): name for name, nodes in nl.nets.items() for r, p in nodes}

    for c in nl.components:
        fp = _footprint(c)
        board.Add(fp)
        _place(fp, c.ref)
        _models(fp, c.ref)
        for pad in fp.Pads():
            net = pad_net.get((c.ref, pad.GetNumber()))
            if net is not None:
                pad.SetNet(netinfo[net])

    silk(board)
    trim_edge_silk(board)
    trim_pad_silk(board)
    frames = frame_parts(board)
    print("囲みを引いた部品:", ", ".join(sorted(frames)))
    cut, hidden = place_refs(board, frames)
    if cut:
        print("囲みを切ってリファレンスを置いた部品:", ", ".join(cut))
    if hidden:
        print("リファレンスを置けず非表示:", ", ".join(hidden))
    zones(board)
    return board


# J3 は基板外へはみ出すシルク線を削っている（trim_edge_silk）ため、ライブラリとの
# 差分チェックは意図的な差分しか報告しない。DRC を 0 件で運用するため無視に設定する。
RULE_SEVERITIES = {"lib_footprint_mismatch": "ignore"}


def patch_project() -> None:
    """プロジェクトファイルの DRC 重大度設定を上書きする。"""
    pro = PCB.with_suffix(".kicad_pro")
    d = json.loads(pro.read_text(encoding="utf-8"))
    ds = d.setdefault("board", {}).setdefault("design_settings", {})
    ds.setdefault("rule_severities", {}).update(RULE_SEVERITIES)
    text = json.dumps(d, indent=2, ensure_ascii=False) + "\n"
    pro.write_text(text, encoding="utf-8", newline="\n")


def save(board: pcbnew.BOARD) -> None:
    """基板を保存し、改行を git と同じ LF にそろえる。

    pcbnew は Windows では CRLF で書き、CRLF のままだと中身が同じでも git status に
    変更として出る。

    外層の銅の厚さが KiCad の既定と違う基板には、積層を書き足す（ガーバーの
    ジョブファイルに出る）。pcbnew の Python からは積層を編集できない
    （BOARD_STACKUP が SWIG に無い）が、一度ファイルに書けば、その後 pcbnew で
    読み書きしても残る。
    """
    pcbnew.SaveBoard(str(PCB), board)
    text = PCB.read_bytes().replace(b"\r\n", b"\n").decode("utf-8")
    if LAYOUT.copper != KICAD_COPPER and "(stackup" not in text:
        core = LAYOUT.thickness - 2 * (LAYOUT.copper + SOLDER_MASK)
        block = STACKUP.format(
            mask=SOLDER_MASK, copper=LAYOUT.copper, core=round(core, 4)
        )
        text = text.replace("(setup\n", "(setup\n" + block, 1)
    PCB.write_text(text, encoding="utf-8", newline="\n")


def tracks(board: pcbnew.BOARD) -> list[pcbnew.PCB_TRACK]:
    """配線とビアの一覧（KiCad 10 の SWIG は 0 本だと TypeError を出す）。"""
    try:
        return list(board.GetTracks())
    except TypeError:
        return []


def main() -> int:
    """基板を生成して保存する。"""
    pcbnew.KIID.SeedGenerator(UUID_SEED)
    board = build()
    save(board)
    patch_project()
    print(f"wrote {PCB}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
