"""固定配線を引き、Freerouting で自動配線し、GND ベタを充填して保存する。

対象の基板は環境変数 ACMON_BOARD（tools/project.py）で選ぶ。配置データ
（domain.layout.BoardLayout）の autoroute が False の基板は、固定配線（preroutes）だけで
仕上げる。

KiCad 同梱 Python で実行:
  "C:/Program Files/KiCad/10.0/bin/python.exe" route.py [--passes N]
Freerouting の jar は環境変数 FREEROUTING_JAR か hardware/build/freerouting.jar。
"""

from __future__ import annotations

import argparse
import itertools
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import gen_pcb
import kcli
import pcbnew
import project
from domain.layout import Point, Rect, seg_dist

BOARD = gen_pcb.BOARD
LAYOUT = gen_pcb.LAYOUT
PCB = BOARD.pcb
BUILD = project.BUILD
DSN = BOARD.build_file(".dsn")
SES = BOARD.build_file(".ses")
JAR = Path(os.environ.get("FREEROUTING_JAR", BUILD / "freerouting.jar"))

# 新しく作る配線・ビア・ベタの UUID の乱数の種（gen_pcb.UUID_SEED と工程ごとに別の値。
# 同じ種だと前の工程が作った UUID と同じ列が出て重なる）
ROUTE_UUID_SEED = 2
FINISH_UUID_SEED = 3

STITCH_PITCH = 3.0  # スティッチングビアの格子間隔 mm
STITCH_MARGIN = 2.0  # 格子の始点（基板端から）mm
STITCH_EDGE = 1.5  # ビア中心と基板端の最小距離 mm
# ビア中心から他ネットの銅・部品までの最小距離 mm（ビア半径 0.3 + 余裕）
STITCH_KEEP = 0.9
STITCH_KEEP_GND = 0.25  # 同じ GND の配線との距離 mm
STITCH_COURTYARD = 0.3  # 部品コートヤードの外側に取る余白 mm
# 両面のベタがビアの周囲まで充填されているかを調べる点（中心からのずれ mm）
STITCH_PROBES = ((0, 0), (0.6, 0), (-0.6, 0), (0, 0.6), (0, -0.6))
VIA_DIAMETER = 0.6
VIA_DRILL = 0.3


def strip_board(board: pcbnew.BOARD) -> None:
    """配線・ビアとベタを取り除く（自動配線の入力にするため）。"""
    for z in list(board.Zones()):
        board.Remove(z)
    for t in gen_pcb.tracks(board):
        board.Remove(t)


@dataclass
class Run:
    """固定配線の 1 区間（同じ層の折れ線）。via は始点にビアを置くか。"""

    net: int
    layer: int
    width: int
    points: list[tuple[int, int]]
    via: bool


def _xy(board: pcbnew.BOARD, p: str | Point) -> tuple[int, int]:
    """固定配線の点（"参照.ピン" はパッドの中心）を内部単位で。"""
    if isinstance(p, str):
        ref, pin = p.split(".")
        v = board.FindFootprintByReference(ref).FindPadByNumber(pin).GetPosition()
        return v.x, v.y
    return pcbnew.FromMM(p[0]), pcbnew.FromMM(p[1])


def _net_code(board: pcbnew.BOARD, net: str) -> int:
    """ネット名の番号（BOARD の名前引きは SWIG で壊れることがあるのでパッドから）。"""
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetname() == net:
                return pad.GetNetCode()
    msg = f"ネットが無い: {net}"
    raise KeyError(msg)


def plan_preroutes(board: pcbnew.BOARD) -> list[Run]:
    """配置データの固定配線を区間の並びにする。

    strip_board の前に呼ぶ（後で部品を読むと KiCad 10 の SWIG が落ちる）。
    """
    runs = []
    for net, width, parts in LAYOUT.preroutes:
        code = _net_code(board, net)
        for i, (layer, points) in enumerate(parts):
            xy = [_xy(board, p) for p in points]
            lid = board.GetLayerID(layer)
            runs.append(Run(code, lid, pcbnew.FromMM(width), xy, via=i > 0))
    return runs


def preroute(board: pcbnew.BOARD, runs: list[Run]) -> int:
    """固定配線をロックした配線とビアで引き、線分の数を返す（自動配線は動かさない）。"""
    n = 0
    for r in runs:
        if r.via:
            v = pcbnew.PCB_VIA(board)
            v.SetPosition(pcbnew.VECTOR2I(*r.points[0]))
            v.SetWidth(pcbnew.F_Cu, pcbnew.FromMM(VIA_DIAMETER))
            v.SetDrill(pcbnew.FromMM(VIA_DRILL))
            v.SetNetCode(r.net)
            gen_pcb.set_flag(v.SetLocked, value=True)
            board.Add(v)
        for a, b in itertools.pairwise(r.points):
            t = pcbnew.PCB_TRACK(board)
            t.SetStart(pcbnew.VECTOR2I(*a))
            t.SetEnd(pcbnew.VECTOR2I(*b))
            t.SetWidth(r.width)
            t.SetLayer(r.layer)
            t.SetNetCode(r.net)
            gen_pcb.set_flag(t.SetLocked, value=True)
            board.Add(t)
            n += 1
    return n


def freeroute(passes: int) -> None:
    """DSN を Freerouting で配線して SES を書き出す。"""
    cmd = ["java", "-jar", str(JAR), "-de", str(DSN), "-do", str(SES)]
    cmd += ["-mp", str(passes), "--gui.enabled=false"]
    print(" ".join(cmd))
    r = kcli.run_cmd(cmd)
    tail = (r.stdout + r.stderr).strip().splitlines()[-15:]
    print("\n".join(tail))
    if r.returncode != 0 or not SES.exists():
        msg = "freerouting failed"
        raise RuntimeError(msg)


def route(passes: int) -> None:
    """基板を DSN に書き出して自動配線し、結果を取り込んで保存する。"""
    pcbnew.KIID.SeedGenerator(ROUTE_UUID_SEED)
    board = pcbnew.LoadBoard(str(PCB))
    runs = plan_preroutes(board)
    strip_board(board)
    print(f"fixed: {preroute(board, runs)} segments")
    if not LAYOUT.autoroute:
        gen_pcb.save(board)
        return
    BUILD.mkdir(exist_ok=True)
    if SES.exists():
        SES.unlink()
    if not pcbnew.ExportSpecctraDSN(board, str(DSN)):
        msg = "DSN export failed"
        raise RuntimeError(msg)
    freeroute(passes)
    if not pcbnew.ImportSpecctraSES(board, str(SES)):
        msg = "SES import failed"
        raise RuntimeError(msg)
    gen_pcb.save(board)


@dataclass
class StitchSite:
    """スティッチングビアを置けるかの判定に使う基板の情報。"""

    gnd_code: int
    zones: list[pcbnew.ZONE]  # GND ベタ
    blocked: list[Rect] = field(default_factory=list)  # 部品・パッド
    segs: list[tuple[Point, Point, float, int]] = field(default_factory=list)

    @classmethod
    def from_board(cls, board: pcbnew.BOARD) -> StitchSite:
        """基板から部品・パッド・配線の位置を集める。"""
        gnd_code = gen_pcb.net_code(board, "GND")
        zones = [z for z in board.Zones() if z.GetNetCode() == gnd_code]
        site = cls(gnd_code=gnd_code, zones=zones)
        for fp in board.GetFootprints():
            for layer in (pcbnew.F_CrtYd, pcbnew.B_CrtYd):
                bb = fp.GetCourtyard(layer).BBox()
                if bb.GetWidth() > 0:
                    site.blocked.append(gen_pcb.box(bb, STITCH_COURTYARD))
        # 絶縁距離を広く取るパッド（配置データの stitch_keep_pads）は、その距離まで離す
        site.blocked.extend(
            gen_pcb.box(
                p.GetBoundingBox(),
                LAYOUT.stitch_keep_pads.get(fp.GetReference(), STITCH_KEEP),
            )
            for fp in board.GetFootprints()
            for p in fp.Pads()
        )
        mm = pcbnew.ToMM
        for t in gen_pcb.tracks(board):
            # ビアは層ごとに径を持つので GetWidth(layer) で引く（引数なしはアサート）
            is_via = t.GetClass() == "PCB_VIA"
            w = t.GetWidth(pcbnew.F_Cu) if is_via else t.GetWidth()
            a = (mm(t.GetStart().x), mm(t.GetStart().y))
            b = (mm(t.GetEnd().x), mm(t.GetEnd().y))
            site.segs.append((a, b, mm(w) / 2, t.GetNetCode()))
        return site

    def allows(self, x: float, y: float) -> bool:
        """(x, y) にビアを置けるか。"""
        if not LAYOUT.outline.contains(x, y, STITCH_EDGE):
            return False
        if any(r[0] < x < r[2] and r[1] < y < r[3] for r in self.blocked):
            return False
        for a, c, half_width, net in self.segs:
            keep = STITCH_KEEP_GND if net == self.gnd_code else STITCH_KEEP
            if seg_dist((x, y), a, c) < half_width + keep:
                return False
        return all(
            any(
                z.HitTestFilledArea(layer, gen_pcb.pt(x + dx, y + dy))
                for z in self.zones
                if z.GetLayer() == layer
            )
            for layer in (pcbnew.F_Cu, pcbnew.B_Cu)
            for dx, dy in STITCH_PROBES
        )


def stitch_vias(board: pcbnew.BOARD) -> int:
    """表裏 GND ベタの両方が充填されている場所に格子状のスティッチングビアを打つ。"""
    site = StitchSite.from_board(board)
    n = 0
    for x, y in LAYOUT.outline.grid(STITCH_MARGIN, STITCH_PITCH):
        if site.allows(x, y):
            v = pcbnew.PCB_VIA(board)
            v.SetPosition(gen_pcb.pt(x, y))
            # 通常パッドスタックでは F.Cu に設定した径が全層に適用される
            v.SetWidth(pcbnew.F_Cu, pcbnew.FromMM(VIA_DIAMETER))
            v.SetDrill(pcbnew.FromMM(VIA_DRILL))
            v.SetNetCode(site.gnd_code)
            board.Add(v)
            n += 1
    return n


def finish() -> int:
    """ベタを追加・充填し、スティッチングビアを打って保存する。"""
    pcbnew.KIID.SeedGenerator(FINISH_UUID_SEED)
    board = pcbnew.LoadBoard(str(PCB))
    gen_pcb.zones(board)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    print(f"stitching vias: {stitch_vias(board)}")
    filler.Fill(board.Zones())
    gen_pcb.save(board)
    gen_pcb.patch_project()
    items = gen_pcb.tracks(board)
    n_tr = sum(1 for t in items if t.GetClass() == "PCB_TRACK")
    n_via = sum(1 for t in items if t.GetClass() == "PCB_VIA")
    print(f"routed: {n_tr} tracks, {n_via} vias -> {PCB}")
    return 0


def main() -> int:
    """自動配線し、別プロセスでベタとスティッチングビアを仕上げる。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("--passes", type=int, default=40)
    ap.add_argument(
        "--finish", action="store_true", help="GND ベタの追加と充填のみ行う"
    )
    args = ap.parse_args()
    if args.finish:
        return finish()

    route(args.passes)
    # KiCad 10 の SWIG では SES 取り込み後の BOARD や 2 回目の LoadBoard が
    # 壊れることがあるため、保存して別プロセスで GND ベタを追加・充填する
    r = kcli.run_cmd([sys.executable, __file__, "--finish"])
    print(r.stdout.strip())
    if r.returncode != 0:
        msg = f"--finish に失敗 (exit {r.returncode})\n{r.stderr}"
        raise RuntimeError(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
