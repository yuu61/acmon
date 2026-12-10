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
from pathlib import Path
from typing import TYPE_CHECKING

import pcbnew
import project
from domain.circuit import is_mounting_hole
from domain.layout import (
    REF_GAP,
    Arc,
    Rect,
    RefObstacles,
    RefSpot,
    best_ref_spot,
    centered,
    grow,
)
from infrastructure import kicad_netlist

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from domain.netlist import Component

BOARD = project.selected()
LAYOUT = BOARD.layout()
PCB = BOARD.pcb
FPLIB = Path("C:/Program Files/KiCad/10.0/share/kicad/footprints")
# KiCad 標準に無いフットプリントのプロジェクトライブラリ
# （各プロジェクトの fp-lib-table に登録）
PROJECT_FPLIBS = {"acmon": BOARD.directory / "acmon.pretty"}
MM = pcbnew.FromMM
# 基板に持たせる回路図のユーザフィールド（シルクには出さず F.Fab に非表示で置く）
FIELDS = ("LCSC", "MPN", "Assembly", "Description", "Datasheet")

REF_SIZE = 0.8  # リファレンス文字高さ mm（JLCPCB の推奨下限）
REF_THICK = 0.15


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
    ds.m_TrackMinWidth = MM(0.15)
    ds.m_MinClearance = MM(0.15)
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


def _ref_obstacles(board: pcbnew.BOARD) -> RefObstacles:
    """リファレンスを置けない領域と、置くと部品に隠れる領域。

    前者はパッド・シルク図形・基板の文字、後者は他部品のコートヤード（実装後に隠れる）。
    """
    obs = RefObstacles()
    for fp in board.GetFootprints():
        obs.hard.extend(box(pad.GetBoundingBox(), 0.2) for pad in fp.Pads())
        if fp.GetReference() in LAYOUT.bottom:
            continue
        obs.hard.extend(
            box(g.GetBoundingBox(), 0.15)
            for g in fp.GraphicalItems()
            if g.GetLayer() == pcbnew.F_SilkS and g.GetClass() != "PCB_FIELD"
        )
        court = box(fp.GetCourtyard(pcbnew.F_CrtYd).BBox())
        obs.soft.append((fp.GetReference(), court))
    obs.hard.extend(
        box(d.GetBoundingBox(), 0.2)
        for d in board.GetDrawings()
        if d.GetLayer() == pcbnew.F_SilkS
    )
    return obs


def _best_ref_spot(fp: pcbnew.FOOTPRINT, obs: RefObstacles) -> RefSpot | None:
    """部品に近く隠れにくい置き場所（domain.layout.best_ref_spot）。"""
    tb = box(fp.Reference().GetBoundingBox())
    court = box(fp.GetCourtyard(pcbnew.F_CrtYd).BBox())
    text = (tb[2] - tb[0], tb[3] - tb[1])
    return best_ref_spot(fp.GetReference(), court, text, obs, LAYOUT.outline)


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


def place_refs(board: pcbnew.BOARD) -> list[str]:
    """部品リファレンスをパッド・他のシルク・基板端に重ならない位置へ置く（貪欲法）。

    配置データの ref_pos にある部品は、その位置に置く（先に置き、ほかの部品が避ける）。
    戻り値は置き場所が見つからず非表示にした部品。
    """
    obs = _ref_obstacles(board)
    fixed = LAYOUT.ref_pos
    fps = [f for f in board.GetFootprints() if f.GetReference() not in LAYOUT.bottom]
    refs = sorted(fps, key=lambda f: (f.GetReference() not in fixed, f.GetReference()))
    hidden = []
    for fp in refs:
        ref = fp.Reference()
        if is_mounting_hole(fp.GetReference()):  # 取付穴にリファレンスは要らない
            set_flag(ref.SetVisible, value=False)
            continue
        ref.SetLayer(pcbnew.F_SilkS)
        ref.SetTextSize(pcbnew.VECTOR2I(MM(REF_SIZE), MM(REF_SIZE)))
        ref.SetTextThickness(MM(REF_THICK))
        ref.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER)
        ref.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
        # ライブラリ既定が off の部品もあるので明示する
        set_flag(ref.SetKeepUpright, value=True)
        ref.SetTextAngleDegrees(0)
        ref.SetPosition(fp.GetPosition())
        spot = _fixed_ref_spot(fp, fixed) or _best_ref_spot(fp, obs)
        if spot is None:
            set_flag(ref.SetVisible, value=False)
            hidden.append(fp.GetReference())
            continue
        x, y, ang, r = spot
        ref.SetTextAngleDegrees(ang)
        ref.SetPosition(pt(x, y))
        obs.hard.append(grow(r, REF_GAP))
    return hidden


def trim_edge_silk(board: pcbnew.BOARD) -> None:
    """基板外へはみ出すライブラリのシルク線（端面コネクタの外形線）を削る。"""
    for fp in board.GetFootprints():
        for g in list(fp.GraphicalItems()):
            on_silk = g.GetLayer() in {pcbnew.F_SilkS, pcbnew.B_SilkS}
            if not on_silk or g.GetClass() == "PCB_FIELD":
                continue
            if not LAYOUT.outline.contains_rect(box(g.GetBoundingBox()), 0.3):
                fp.Remove(g)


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
    for net, layer, outline_pts, priority in LAYOUT.zones:
        z = pcbnew.ZONE(board)
        z.SetLayer(layers[layer])
        z.SetNetCode(net_code(board, net))
        z.SetLocalClearance(MM(0.3))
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
    path = PROJECT_FPLIBS.get(lib, FPLIB / f"{lib}.pretty")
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
    hidden = place_refs(board)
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
    pro.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def tracks(board: pcbnew.BOARD) -> list[pcbnew.PCB_TRACK]:
    """配線とビアの一覧（KiCad 10 の SWIG は 0 本だと TypeError を出す）。"""
    try:
        return list(board.GetTracks())
    except TypeError:
        return []


def main() -> int:
    """基板を生成して保存する。"""
    board = build()
    pcbnew.SaveBoard(str(PCB), board)
    patch_project()
    print(f"wrote {PCB}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
