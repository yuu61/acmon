"""回路図のネットリストが expected_nets.EXPECTED と完全一致するか検査する。

kicad-cli でネットリストを書き出して比較し、一致しなければ差分を表示して終了コード 1。
"""

from __future__ import annotations

import sys

import netlist
from expected_nets import EXPECTED, J1_UNUSED, OTHER_UNUSED


def actual_nets() -> dict[str, set[str]]:
    """回路図のネットリストをネット名 → {"REF.PIN", ...} の辞書にする。"""
    return {
        name: {f"{ref}.{pin}" for ref, pin in nodes}
        for name, nodes in netlist.export().nets.items()
    }


def compare_named(named: dict[str, set[str]]) -> bool:
    """名前付きネットを期待値と比べ、違いを表示する。一致すれば True。"""
    ok = True
    for name in sorted(set(EXPECTED) | set(named)):
        exp = EXPECTED.get(name)
        act = named.get(name)
        if exp is None:
            print(f"[余分なネット] {name}: {sorted(act)}")
            ok = False
        elif act is None:
            print(f"[欠けたネット] {name}: {sorted(exp)}")
            ok = False
        elif exp != act:
            print(f"[不一致] {name}")
            print(f"   不足: {sorted(exp - act)}")
            print(f"   余分: {sorted(act - exp)}")
            ok = False
    return ok


def main() -> int:
    """照合して結果を表示する。"""
    nets = actual_nets()
    # 未接続ピンは KiCad が "unconnected-(J1-Pin_3-Pad3)" のような単独ネットにする
    unconnected = {k: v for k, v in nets.items() if k.startswith("unconnected-")}
    named = {k: v for k, v in nets.items() if not k.startswith("unconnected-")}
    ok = compare_named(named)

    unc_pins = {p for v in unconnected.values() for p in v}
    exp_unc = {f"J1.{p}" for p in J1_UNUSED} | OTHER_UNUSED
    if unc_pins != exp_unc:
        print("[未接続ピン不一致]")
        print(f"   不足: {sorted(exp_unc - unc_pins)}")
        print(f"   余分: {sorted(unc_pins - exp_unc)}")
        ok = False

    print(f"nets: {len(named)} named, {len(unconnected)} unconnected pins")
    print("NETLIST OK" if ok else "NETLIST MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
