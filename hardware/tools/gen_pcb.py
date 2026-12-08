"""回路図のネットリストと配置データから基板 (.kicad_pcb) を生成する（配線前）。

対象の基板は環境変数 ACMON_BOARD（tools/project.py）で選ぶ。

KiCad 同梱の Python で実行する:
  "C:/Program Files/KiCad/10.0/bin/python.exe" gen_pcb.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import netlist
import pcbnew
import project
from project import layout

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

PCB = project.PCB
FPLIB = Path("C:/Program Files/KiCad/10.0/share/kicad/footprints")
# KiCad 標準に無いフットプリントのプロジェクトライブラリ
# （各プロジェクトの fp-lib-table に登録）
PROJECT_FPLIBS = {"acmon": project.DIR / "acmon.pretty"}
MM = pcbnew.FromMM
# 基板に持たせる回路図のユーザフィールド（シルクには出さず F.Fab に非表示で置く）
FIELDS = ("LCSC", "MPN", "Assembly", "Description", "Datasheet")

REF_SIZE = 0.8  # リファレンス文字高さ mm（JLCPCB の推奨下限）
REF_THICK = 0.15
REF_EDGE = 0.6  # リファレンスと基板端の最小距離 mm
REF_GAP = 0.15  # 配置済みリファレンス同士の余白 mm
REF_OFFSETS = (0, 0.5, -0.5, 1, -1, 1.5, -1.5, 2, -2, 3, -3)  # 辺に沿ったずらし量
REF_DISTANCES = (0.1, 0.5, 1.0)  # コートヤードからの離し量
REF_VERTICAL_COST = 0.6  # 縦書きにする場合の減点
REF_HIDDEN_COST = 4  # 他部品の下に隠れる場合の減点
# 自部品より他部品のコートヤードに近い（どの部品の文字か紛らわしい）場合の減点
REF_AMBIGUOUS_COST = 2

Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 [mm]
Point = tuple[float, float]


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


def overlaps(a: Rect, b: Rect) -> bool:
    """2 つの矩形が重なるか。"""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def rect_dist(x: float, y: float, r: Rect) -> float:
    """点 (x, y) と矩形の距離（内側なら 0）。"""
    dx = max(r[0] - x, 0.0, x - r[2])
    dy = max(r[1] - y, 0.0, y - r[3])
    return (dx * dx + dy * dy) ** 0.5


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
    ds.SetBoardThickness(MM(getattr(layout, "THICKNESS", 1.6)))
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
    for name, (clearance, width, nets) in layout.NETCLASSES.items():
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


def _poly(points: list[tuple[float, float]]) -> list[tuple[Point, Point]]:
    """多角形の辺（始点, 終点）の一覧。"""
    return list(zip(points, points[1:] + points[:1], strict=True))


def seg_dist(p: Point, a: Point, b: Point) -> float:
    """点 p と線分 ab の距離。"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    len2 = dx * dx + dy * dy
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2 if len2 else 0.0
    t = max(0.0, min(1.0, t))
    return ((p[0] - a[0] - t * dx) ** 2 + (p[1] - a[1] - t * dy) ** 2) ** 0.5


def point_in_board(x: float, y: float, margin: float) -> bool:
    """点が基板の内側にあり、外形から margin より離れているか。"""
    if layout.OUTLINE is None:
        b = layout.BOARD
        inside_x = b["x0"] + margin < x < b["x1"] - margin
        return inside_x and b["y0"] + margin < y < b["y1"] - margin
    edges = _poly([(px, py) for px, py, _ in layout.OUTLINE])
    crossings = sum(
        1
        for a, b in edges
        if (a[1] > y) != (b[1] > y)
        and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
    )
    return crossings % 2 == 1 and all(seg_dist((x, y), a, b) > margin for a, b in edges)


def rect_in_board(r: Rect, margin: float) -> bool:
    """矩形が基板の内側にあり、外形から margin 以上離れているか。"""
    if layout.OUTLINE is None:
        b = layout.BOARD
        inside_x = b["x0"] + margin <= r[0] and r[2] <= b["x1"] - margin
        return inside_x and b["y0"] + margin <= r[1] and r[3] <= b["y1"] - margin
    xs = (r[0], (r[0] + r[2]) / 2, r[2])
    ys = (r[1], (r[1] + r[3]) / 2, r[3])
    return all(point_in_board(x, y, margin) for x in xs for y in ys)


def _outline_polygon(board: pcbnew.BOARD) -> None:
    """layout.OUTLINE の多角形を、R の指定された角を丸めて描く。"""
    pts = layout.OUTLINE
    n = len(pts)
    ends = []  # 各角の（入る点, 円弧の中点, 出る点）
    for i, (x, y, r) in enumerate(pts):
        if r == 0:
            ends.append(((x, y), None, (x, y)))
            continue
        px, py, _ = pts[i - 1]
        nx, ny, _ = pts[(i + 1) % n]
        u = ((px - x) / abs(px - x + py - y), (py - y) / abs(px - x + py - y))
        v = ((nx - x) / abs(nx - x + ny - y), (ny - y) / abs(nx - x + ny - y))
        k = r * (1 - 2**-0.5)  # 90° の角の円弧の中点は角から (u+v)·k
        ends.append(
            (
                (x + u[0] * r, y + u[1] * r),
                (x + (u[0] + v[0]) * k, y + (u[1] + v[1]) * k),
                (x + v[0] * r, y + v[1] * r),
            )
        )
    for i, (a, m, c) in enumerate(ends):
        if m is not None:
            arc = _edge(board, pcbnew.SHAPE_T_ARC)
            arc.SetArcGeometry(pt(*a), pt(*m), pt(*c))
        nxt = ends[(i + 1) % n][0]
        seg = _edge(board, pcbnew.SHAPE_T_SEGMENT)
        seg.SetStart(pt(*c))
        seg.SetEnd(pt(*nxt))


def outline(board: pcbnew.BOARD) -> None:
    """基板外形を Edge.Cuts に描く（既定は角 R の長方形）。"""
    if layout.OUTLINE is not None:
        _outline_polygon(board)
        return
    b = layout.BOARD
    x0, y0, x1, y1, r = b["x0"], b["y0"], b["x1"], b["y1"], b["r"]
    k = r * (1 - 2**-0.5)  # 角 R の中点オフセット
    corners = [  # 各辺の終点から次の辺の始点までの円弧（始点, 中点, 終点）
        ((x1 - r, y0), (x1 - k, y0 + k), (x1, y0 + r)),
        ((x1, y1 - r), (x1 - k, y1 - k), (x1 - r, y1)),
        ((x0 + r, y1), (x0 + k, y1 - k), (x0, y1 - r)),
        ((x0, y0 + r), (x0 + k, y0 + k), (x0 + r, y0)),
    ]
    start = (x0 + r, y0)
    for a, m, c in corners:
        seg = _edge(board, pcbnew.SHAPE_T_SEGMENT)
        seg.SetStart(pt(*start))
        seg.SetEnd(pt(*a))
        arc = _edge(board, pcbnew.SHAPE_T_ARC)
        arc.SetArcGeometry(pt(*a), pt(*m), pt(*c))
        start = c


def silk(board: pcbnew.BOARD) -> None:
    """pcb_layout.SILK の文字を置く（サイズは高さ、または (幅, 高さ)）。"""
    layers = {"F.SilkS": pcbnew.F_SilkS, "B.SilkS": pcbnew.B_SilkS}
    for x, y, s, size, layer, rot in layout.SILK:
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


def _ref_obstacles(board: pcbnew.BOARD) -> tuple[list[Rect], list[tuple[str, Rect]]]:
    """リファレンスを置けない領域と、置くと部品に隠れる領域。

    前者はパッド・シルク図形・基板の文字、後者は他部品のコートヤード（実装後に隠れる）。
    """
    hard: list[Rect] = []
    soft: list[tuple[str, Rect]] = []
    for fp in board.GetFootprints():
        hard.extend(box(pad.GetBoundingBox(), 0.2) for pad in fp.Pads())
        if fp.GetReference() in layout.BOTTOM:
            continue
        hard.extend(
            box(g.GetBoundingBox(), 0.15)
            for g in fp.GraphicalItems()
            if g.GetLayer() == pcbnew.F_SilkS and g.GetClass() != "PCB_FIELD"
        )
        soft.append((fp.GetReference(), box(fp.GetCourtyard(pcbnew.F_CrtYd).BBox())))
    hard.extend(
        box(d.GetBoundingBox(), 0.2)
        for d in board.GetDrawings()
        if d.GetLayer() == pcbnew.F_SilkS
    )
    return hard, soft


def _ref_candidates(
    court: Rect, tw: float, th: float
) -> Iterator[tuple[float, float, int, Rect]]:
    """コートヤードの周囲にリファレンスの候補位置（中心 x, y, 角度, 矩形）を並べる。"""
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
                yield x, y, ang, (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def _best_ref_spot(
    fp: pcbnew.FOOTPRINT,
    hard: list[Rect],
    soft: list[tuple[str, Rect]],
) -> tuple[float, float, int, Rect] | None:
    """重なり禁止領域を避け、部品に近く隠れにくい候補を選ぶ（同点なら先の候補）。"""
    tb = box(fp.Reference().GetBoundingBox())
    court = box(fp.GetCourtyard(pcbnew.F_CrtYd).BBox())
    cx, cy = (court[0] + court[2]) / 2, (court[1] + court[3]) / 2
    best = None
    for x, y, ang, r in _ref_candidates(court, tb[2] - tb[0], tb[3] - tb[1]):
        if not rect_in_board(r, REF_EDGE) or any(overlaps(r, o) for o in hard):
            continue
        cost = abs(x - cx) + abs(y - cy) + (REF_VERTICAL_COST if ang else 0)
        cost += sum(
            REF_HIDDEN_COST
            for n, o in soft
            if n != fp.GetReference() and overlaps(r, o)
        )
        own = rect_dist(x, y, court)
        if any(n != fp.GetReference() and rect_dist(x, y, o) < own for n, o in soft):
            cost += REF_AMBIGUOUS_COST
        if best is None or cost < best[0]:
            best = (cost, x, y, ang, r)
    return None if best is None else best[1:]


def _fixed_ref_spot(
    fp: pcbnew.FOOTPRINT, fixed: dict[str, tuple[float, float, int]]
) -> tuple[float, float, int, Rect] | None:
    """配置表の REF_POS で決めたリファレンスの位置（中心 x, y, 角度, 矩形）。"""
    if fp.GetReference() not in fixed:
        return None
    x, y, ang = fixed[fp.GetReference()]
    tb = box(fp.Reference().GetBoundingBox())
    w, h = tb[2] - tb[0], tb[3] - tb[1]
    if ang:
        w, h = h, w
    return x, y, ang, (x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def place_refs(board: pcbnew.BOARD) -> list[str]:
    """部品リファレンスをパッド・他のシルク・基板端に重ならない位置へ置く（貪欲法）。

    配置表の REF_POS にある部品は、その位置に置く（先に置き、ほかの部品が避ける）。
    戻り値は置き場所が見つからず非表示にした部品。
    """
    hard, soft = _ref_obstacles(board)
    fixed = getattr(layout, "REF_POS", {})
    fps = [f for f in board.GetFootprints() if f.GetReference() not in layout.BOTTOM]
    refs = sorted(fps, key=lambda f: (f.GetReference() not in fixed, f.GetReference()))
    hidden = []
    for fp in refs:
        ref = fp.Reference()
        if fp.GetReference().startswith("H"):  # 取付穴にリファレンスは要らない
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
        spot = _fixed_ref_spot(fp, fixed) or _best_ref_spot(fp, hard, soft)
        if spot is None:
            set_flag(ref.SetVisible, value=False)
            hidden.append(fp.GetReference())
            continue
        x, y, ang, r = spot
        ref.SetTextAngleDegrees(ang)
        ref.SetPosition(pt(x, y))
        hard.append((r[0] - REF_GAP, r[1] - REF_GAP, r[2] + REF_GAP, r[3] + REF_GAP))
    return hidden


def trim_edge_silk(board: pcbnew.BOARD) -> None:
    """基板外へはみ出すライブラリのシルク線（端面コネクタの外形線）を削る。"""
    for fp in board.GetFootprints():
        for g in list(fp.GraphicalItems()):
            on_silk = g.GetLayer() in {pcbnew.F_SilkS, pcbnew.B_SilkS}
            if not on_silk or g.GetClass() == "PCB_FIELD":
                continue
            if not rect_in_board(box(g.GetBoundingBox()), 0.3):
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


# ベタとパッドのつなぎ方（layout.ZONE_PAD_CONNECTION）。tht_thermal は SMD を直結し、
# 手はんだのスルーホールだけサーマルにする
PAD_CONNECTIONS = {
    "thermal": pcbnew.ZONE_CONNECTION_THERMAL,
    "tht_thermal": pcbnew.ZONE_CONNECTION_THT_THERMAL,
}


def zones(board: pcbnew.BOARD) -> None:
    """layout.ZONES のベタを置く（充填は呼び出し側）。"""
    layers = {"F.Cu": pcbnew.F_Cu, "B.Cu": pcbnew.B_Cu}
    for net, layer, outline_pts, priority in layout.ZONES:
        z = pcbnew.ZONE(board)
        z.SetLayer(layers[layer])
        z.SetNetCode(net_code(board, net))
        z.SetLocalClearance(MM(0.3))
        z.SetMinThickness(MM(0.25))
        z.SetThermalReliefGap(MM(0.4))
        z.SetThermalReliefSpokeWidth(MM(0.4))
        z.SetPadConnection(PAD_CONNECTIONS[layout.ZONE_PAD_CONNECTION])
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetAssignedPriority(priority)
        poly = z.Outline()
        poly.NewOutline()
        for x, y in outline_pts:
            poly.Append(MM(x), MM(y))
        board.Add(z)


def _footprint(c: netlist.Component) -> pcbnew.FOOTPRINT:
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
    fp.SetSheetfile(project.SCH.name)
    # ライブラリ側の既定（取付穴は BOM・座標ファイル対象外など）は残して上乗せする
    fp.SetDNP(fp.IsDNP() or c.dnp)
    fp.SetExcludedFromBOM(fp.IsExcludedFromBOM() or c.exclude_bom)
    fp.SetExcludedFromPosFiles(fp.IsExcludedFromPosFiles() or c.exclude_bom)
    return fp


def _models(fp: pcbnew.FOOTPRINT, ref: str) -> None:
    """配置表の MODELS にある部品は、3D モデルの指定を差し替える。"""
    models = getattr(layout, "MODELS", {}).get(ref)
    if models is None:
        return
    rotation = getattr(layout, "MODEL_ROTATIONS", {}).get(ref, (0, 0, 0))
    fp.Models().clear()
    for path, (x, y, z) in models:
        m = pcbnew.FP_3DMODEL()
        m.m_Filename = path
        m.m_Offset = pcbnew.VECTOR3D(x, y, z)
        m.m_Rotation = pcbnew.VECTOR3D(*rotation)
        fp.Models().push_back(m)


def _place(fp: pcbnew.FOOTPRINT, ref: str) -> None:
    x, y, rot = layout.PLACE[ref]
    fp.SetPosition(pt(x, y))
    if ref in layout.BOTTOM:
        fp.Flip(pt(x, y), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    fp.SetOrientationDegrees(rot)
    drill = getattr(layout, "DRILLS", {}).get(ref)
    if drill is not None:
        for pad in fp.Pads():
            pad.SetDrillSize(pt(drill, drill))


def build() -> pcbnew.BOARD:
    """部品配置・ネット割り当て・シルク・GND ベタまでの基板を作る。"""
    nl = netlist.export()
    missing = set(layout.PLACE) - {c.ref for c in nl.components}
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
