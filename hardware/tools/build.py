"""回路図生成から発注ファイル出力までを一括実行する（通常の Python で実行）。

  python tools/build.py            # 全工程（自動配線を含む）
  python tools/build.py --no-route # 配線済みの基板で検査と発注ファイル出力だけ行う
  python tools/build.py --board pwr # 電源基板（既定は hat = 測定 HAT）

工程: 回路図生成 → ネットリスト照合 → 基板生成 → 自動配線(Freerouting) → ERC → DRC
→ 発注ファイル。ERC/DRC が 0 件でなければ途中で止まる。Freerouting の結果は実行ごとに
変わり得るので、再配線した場合は配線の目視確認（build/ の SVG/レンダー）もやり直すこと。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

import kcli
import project

TOOLS = Path(__file__).resolve().parent
KICAD_PY = kcli.KICAD_BIN / "python.exe"
# KiCad / Freerouting が毎回出す既知の雑音行
NOISE = ("couldn't be created", "memory leak", " INFO ")


def step(title: str, cmd: list[str]) -> None:
    """tools/ のスクリプトを 1 本実行し、雑音を除いた出力を表示する。失敗なら終了。"""
    print(f"== {title}", flush=True)
    r = kcli.run_cmd(cmd, cwd=TOOLS)
    out = "\n".join(
        line
        for line in (r.stdout + r.stderr).splitlines()
        if not any(n in line for n in NOISE)
    )
    if out.strip():
        print(out.strip())
    if r.returncode != 0:
        msg = f"{title} に失敗 (exit {r.returncode})"
        raise SystemExit(msg)


def erc(board: project.Board) -> None:
    """回路図の ERC を実行し、0 件でなければ終了する。"""
    rpt = board.build_file("-erc.rpt")
    kcli.run("sch", "erc", "--severity-all", "-o", str(rpt), str(board.sch))
    m = re.search(r"ERC messages: (\d+)", rpt.read_text(encoding="utf-8"))
    if not m or m.group(1) != "0":
        msg = f"ERC 違反あり: {rpt}"
        raise SystemExit(msg)
    print("== ERC: 0 件")


def drc(board: project.Board) -> None:
    """回路図との整合も含めた DRC を実行し、すべて 0 件でなければ終了する。"""
    rpt = board.build_file("-drc.rpt")
    args = ["--schematic-parity", "--severity-all", "-o", str(rpt), str(board.pcb)]
    kcli.run("pcb", "drc", *args)
    counts = re.findall(r"\*\* Found (\d+) ", rpt.read_text(encoding="utf-8"))
    if counts != ["0", "0", "0"]:
        msg = f"DRC 違反あり（違反/未接続/回路図差分 = {counts}）: {rpt}"
        raise SystemExit(msg)
    print("== DRC: 違反 0 / 未接続 0 / 回路図との差分 0")


def main() -> int:
    """全工程を順に実行する。"""
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--no-route", action="store_true", help="基板生成と自動配線を省略する"
    )
    ap.add_argument("--passes", type=int, default=30)
    boards = "、".join(f"{b.name} = {b.label}" for b in project.BOARDS.values())
    ap.add_argument(
        "--board",
        choices=tuple(project.BOARDS),
        default=os.environ.get(project.ENV, project.DEFAULT),
        help=f"対象の基板（{boards}）",
    )
    args = ap.parse_args()
    board = project.BOARDS[args.board]
    # 各工程のスクリプトは環境変数で対象の基板を選ぶ（project.selected()）
    os.environ[project.ENV] = board.name
    print(f"== 対象: {board.project}")

    py = sys.executable
    step("回路図生成", [py, "gen_sch.py"])
    step("ネットリスト照合", [py, "check_netlist.py"])
    if not args.no_route:
        step("基板生成", [str(KICAD_PY), "gen_pcb.py"])
        step("自動配線", [str(KICAD_PY), "route.py", "--passes", str(args.passes)])
    erc(board)
    drc(board)
    step("発注ファイル出力", [py, "fab.py"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
