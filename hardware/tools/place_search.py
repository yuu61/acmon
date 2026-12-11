"""選択中の基板の配置を、KiCad を通さずに評価し、指名した部品の置き場所を探す。

  python place_search.py                  今の配置を評価する
  python place_search.py --move R3=113.9,64.8,90 [--move ...]
                                          置き換えた配置を、今の配置と比べる
  python place_search.py --free R3 C3 [--radius 2] [--step 0.1] [--rotate]
                                          指名した部品だけを動かし、守る条件を破らずに
                                          重みを掛けた長さが縮む置き場所を探す
  --weight NET=W（くり返せる）            ネットの長さの重み
                                          （既定: ベタのあるネットは 0、ほかは 1）

守る条件と長さの意味は domain.placement にある。守る条件は DRC のうち配置で決まる
項目だけなので、最終の判定は make fab の DRC で行う。結果は PLACE の行を表示するだけで、
pcb_layout*.py は書き換えない。ネットは回路図から kicad-cli で書き出す。
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

import kcli
import project
from domain.footprint import PlacedPart, Placement, place
from domain.placement import Evaluation, Problem, improve, neighborhood
from infrastructure import kicad_netlist, kicad_project
from infrastructure.kicad_footprint import FootprintLibrary

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from domain.layout import BoardLayout

TOP_NETS = 12  # 長さの内訳に出すネットの数
ROTATIONS = (0, 90, 180, 270)
SAME = 1e-3  # これより小さい長さの差は、変わらないとみなす mm


@dataclass(frozen=True)
class Workspace:
    """評価に使うもの: 基板の配置、部品のフットプリント、配置の問題。"""

    layout: BoardLayout
    library: FootprintLibrary
    footprints: Mapping[str, str]  # 部品の参照 → "ライブラリ:名前"
    problem: Problem

    def make(self, ref: str, p: Placement) -> PlacedPart:
        """部品 ref を置き方 p で置く。"""
        fp = self.library.get(self.footprints[ref])
        return place(ref, fp, p, drill=self.layout.drills.get(ref))

    def placement(self, ref: str) -> Placement:
        """配置表（PLACE）にある、部品 ref の今の置き方。"""
        x, y, rot = self.layout.place[ref]
        return Placement(x, y, rot, ref in self.layout.bottom)

    def evaluation(self) -> Evaluation:
        """配置表のとおりに置いた評価。"""
        refs = self.layout.place
        return Evaluation(self.problem, (self.make(r, self.placement(r)) for r in refs))


def load(board: project.Board, weights: Mapping[str, float]) -> Workspace:
    """回路図からネットを書き出し、フットプリントと規則を読む。"""
    layout = board.layout()
    netlist = kicad_netlist.export(board.sch, board.build_file(".net"))
    library = FootprintLibrary(
        kcli.KICAD_FOOTPRINTS, {"acmon": board.directory / "acmon.pretty"}
    )
    rules = kicad_project.rules(board.directory / f"{board.project}.kicad_pro")
    zero = {net: 0.0 for net, *_ in layout.zones}  # ベタでつなぐネット
    problem = Problem(layout.outline, rules, netlist.nets, {**zero, **weights})
    footprints = {c.ref: c.footprint for c in netlist.components}
    return Workspace(layout, library, footprints, problem)


def show_problem(ws: Workspace) -> None:
    """規則と重みの前提を表示する。"""
    rules = ws.problem.rules
    print(f"部品 {len(ws.layout.place)} 個、ネット {len(ws.problem.nets)} 本")
    classes = ", ".join(f"{k} {v:g}" for k, v in rules.classes.items())
    print(f"クリアランス（ネットクラス） {classes} mm、基板端 {rules.edge:g} mm")
    for r in rules.custom:
        print(f"  独自規則 {r.name}: {r.constraint} {r.minimum:g} mm")
    weighted = {n: w for n, w in ws.problem.weights.items() if w != 1}
    print(
        "長さの重み（ほかは 1）:", ", ".join(f"{n}={w:g}" for n, w in weighted.items())
    )


def show_violations(ev: Evaluation, refs: Iterable[str] | None = None) -> int:
    """守る条件を破っている所を表示し、その数を返す。"""
    found = ev.violations(refs)
    print(f"守る条件: {'違反なし' if not found else f'{len(found)} 件の違反'}")
    for v in found:
        print(f"  [{v.kind}] {v.detail}")
    return len(found)


def show_lengths(ev: Evaluation, nets: Iterable[str] | None = None) -> None:
    """重みを掛けた長さの合計と、長いネットの内訳を表示する。"""
    w = ev.problem.weight
    rows = sorted(
        ((w(n) * ev.length(n), n) for n in (nets or ev.problem.nets) if w(n)),
        reverse=True,
    )
    print(f"重みを掛けた長さ: 合計 {ev.cost():.1f} mm")
    for cost, net in rows[:TOP_NETS]:
        print(f"  {net:<16} {cost:7.1f} mm")


def compare(ws: Workspace, ev: Evaluation, refs: Sequence[str]) -> None:
    """配置表の配置と ev の配置を比べて表示する。"""
    base = ws.evaluation()
    moved = set(refs)
    nets = sorted(
        n for n, nodes in ws.problem.nets.items() if moved & {r for r, _ in nodes}
    )
    w = ws.problem.weight
    print(f"重みを掛けた長さ: 合計 {base.cost():.1f} → {ev.cost():.1f} mm")
    for net in nets:
        a, b = base.length(net), ev.length(net)
        if abs(a - b) > SAME:
            note = "" if w(net) else "（重み 0）"
            print(f"  {net:<16} {a:7.1f} → {b:7.1f} mm{note}")
    show_violations(ev, refs)
    print("PLACE の行:")
    for r in refs:
        p = ev.parts[r].placement
        before = ws.placement(r)
        print(
            f'    "{r}": ({p.x:g}, {p.y:g}, {p.rot:g}),'
            f"  # 元 ({before.x:g}, {before.y:g}, {before.rot:g})"
        )
    warn(ws.layout, refs)


def warn(layout: BoardLayout, refs: Iterable[str]) -> None:
    """動かした部品のうち、絶対座標で書いた指定に関わるものを知らせる。"""
    moved = set(refs)
    for net, _, runs in layout.preroutes:
        ends = {p.split(".")[0] for _, pts in runs for p in pts if isinstance(p, str)}
        if ends & moved:
            print(
                f"注意: 固定配線 {net} の端の部品 {sorted(ends & moved)} を動かした"
                "（経由点は絶対座標なので PREROUTES も直す）"
            )
    for r in sorted(moved & set(layout.ref_pos)):
        print(f"注意: {r} はリファレンスの位置を ref_pos で決めている")
    if not layout.autoroute:
        print(
            "注意: この基板は固定配線だけ（自動配線しない）。動かした部品の配線は直す"
        )


def parse_move(text: str) -> tuple[str, float, float, float]:
    """REF=x,y,rot を読む。"""
    ref, _, rest = text.partition("=")
    x, y, rot = (float(v) for v in rest.split(","))
    return ref, x, y, rot


def parse_weight(text: str) -> tuple[str, float]:
    """NET=W を読む。"""
    net, _, w = text.rpartition("=")
    return net, float(w)


def candidates(
    ws: Workspace, args: argparse.Namespace
) -> Callable[[str], Iterator[PlacedPart]]:
    """部品ごとの候補（配置表の置き方の近く）を作る関数。"""
    rotations = ROTATIONS if args.rotate else None

    def near(ref: str) -> Iterator[PlacedPart]:
        p = ws.placement(ref)
        rots = rotations or (p.rot,)
        for q in neighborhood(p, args.radius, args.step, rots):
            yield ws.make(ref, q)

    return near


def main() -> int:
    """評価し、指定があれば置き換え・探索をする。"""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--move", action="append", default=[], type=parse_move)
    ap.add_argument("--free", nargs="+", default=[], metavar="REF")
    ap.add_argument("--radius", type=float, default=2.0, help="探す範囲 mm")
    ap.add_argument("--step", type=float, default=0.1, help="探す刻み mm")
    ap.add_argument("--rotate", action="store_true", help="向きも変えて探す")
    ap.add_argument("--weight", action="append", default=[], type=parse_weight)
    args = ap.parse_args()

    board = project.selected()
    print(f"{board.project}（{board.label}）")
    ws = load(board, dict(args.weight))
    show_problem(ws)
    ev = ws.evaluation()
    unknown = {r for r, *_ in args.move} | set(args.free)
    unknown -= set(ws.layout.place)
    if unknown:
        print(f"配置表に無い部品: {sorted(unknown)}")
        return 2
    unknown_nets = {n for n, _ in args.weight} - set(ws.problem.nets)
    if unknown_nets:
        print(
            f"ネットリストに無いネット: {sorted(unknown_nets)}（名前は KiCad の表記）"
        )
        return 2

    for ref, x, y, rot in args.move:
        ev.replace(ws.make(ref, Placement(x, y, rot, ref in ws.layout.bottom)))
    if args.free:
        t = time.perf_counter()
        moves = improve(ev, args.free, candidates(ws, args))
        print(f"探索: {len(moves)} 回置き換え（{time.perf_counter() - t:.1f} 秒）")
    changed = [r for r, *_ in args.move] + list(args.free)
    if changed:
        compare(ws, ev, list(dict.fromkeys(changed)))
        return 0
    bad = show_violations(ev)
    show_lengths(ev)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
