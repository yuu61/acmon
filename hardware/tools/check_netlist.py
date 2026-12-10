"""選択中の基板の回路図のネットリストが期待ネット表（expected_nets*.py）と完全一致するか検査する。

kicad-cli でネットリストを書き出して比較し、一致しなければ差分を表示して終了コード 1。
照合の規則は domain.netcheck にある。
"""

from __future__ import annotations

import sys
from typing import assert_never

import project
from domain.netcheck import (
    ExtraNet,
    Finding,
    MissingNet,
    UnconnectedMismatch,
    WrongNet,
    check,
)
from infrastructure import kicad_netlist


def _pins(missing: tuple[str, ...], extra: tuple[str, ...]) -> list[str]:
    return [f"   不足: {list(missing)}", f"   余分: {list(extra)}"]


def describe(f: Finding) -> list[str]:
    """照合の差分 1 件を表示用の行にする。"""
    match f:
        case ExtraNet(name, pins):
            return [f"[余分なネット] {name}: {list(pins)}"]
        case MissingNet(name, pins):
            return [f"[欠けたネット] {name}: {list(pins)}"]
        case WrongNet(name, missing, extra):
            return [f"[不一致] {name}", *_pins(missing, extra)]
        case UnconnectedMismatch(missing, extra):
            return ["[未接続ピン不一致]", *_pins(missing, extra)]
        case _:
            assert_never(f)


def main() -> int:
    """照合して結果を表示する。"""
    board = project.selected()
    netlist = kicad_netlist.export(board.sch, board.build_file(".net"))
    result = check(board.expected(), netlist)
    for f in result.findings:
        print("\n".join(describe(f)))
    print(f"nets: {result.named} named, {result.unconnected} unconnected pins")
    print("NETLIST OK" if result.ok else "NETLIST MISMATCH")
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
