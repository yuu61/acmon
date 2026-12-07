"""期待ネット表との照合（回路図の接続の検査規則）。

期待ネット表（expected_nets*.py）は、設計データ（design*.py）とは独立に各部品のデータシートの
ピン番号から書き起こした表。回路図のネットリストがこの表と完全に一致すれば合格とする。
ピンは "部品.ピン番号"（"U1.3" など）で表す。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from collections.abc import Set as AbstractSet

    from domain.netlist import Netlist

# KiCad は未接続のピンを 1 本ずつ "unconnected-(J1-Pin_3-Pad3)" のような
# 単独のネットにする
UNCONNECTED_PREFIX = "unconnected-"


@dataclass(frozen=True)
class NetSpec:
    """期待ネット表: 名前付きネットごとのピンと、無接続であるべきピン。"""

    nets: Mapping[str, AbstractSet[str]]
    unconnected: AbstractSet[str]


@dataclass(frozen=True)
class ExtraNet:
    """期待表に無いネットが回路図にある。"""

    name: str
    pins: tuple[str, ...]


@dataclass(frozen=True)
class MissingNet:
    """期待表のネットが回路図に無い（pins は期待表のピン）。"""

    name: str
    pins: tuple[str, ...]


@dataclass(frozen=True)
class WrongNet:
    """同じ名前のネットで、つながっているピンが期待表と違う。"""

    name: str
    missing: tuple[str, ...]  # 期待表にあって回路図に無いピン
    extra: tuple[str, ...]  # 回路図にあって期待表に無いピン


@dataclass(frozen=True)
class UnconnectedMismatch:
    """無接続のピンが期待表と違う。"""

    missing: tuple[str, ...]  # 無接続であるべきなのに、どこかにつながっているピン
    extra: tuple[str, ...]  # 期待表では使うのに、無接続のピン


Finding = ExtraNet | MissingNet | WrongNet | UnconnectedMismatch


@dataclass(frozen=True)
class NetCheck:
    """照合の結果。findings は名前付きネット（名前順）、無接続ピンの順に並ぶ。"""

    findings: tuple[Finding, ...]
    named: int  # 回路図の名前付きネットの数
    unconnected: int  # 回路図の未接続ピン（単独のネット）の数

    @property
    def ok(self) -> bool:
        """期待表と完全に一致したか。"""
        return not self.findings


def _sorted(pins: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(pins))


def pin_sets(netlist: Netlist) -> dict[str, set[str]]:
    """ネットリストをネット名 → {"REF.PIN", ...} の辞書にする。"""
    return {
        name: {f"{ref}.{pin}" for ref, pin in nodes}
        for name, nodes in netlist.nets.items()
    }


def _named_findings(
    expected: Mapping[str, AbstractSet[str]], actual: Mapping[str, AbstractSet[str]]
) -> list[Finding]:
    out: list[Finding] = []
    for name in sorted(set(expected) | set(actual)):
        exp = expected.get(name)
        act = actual.get(name)
        if exp is None:
            out.append(ExtraNet(name, _sorted(act or ())))
        elif act is None:
            out.append(MissingNet(name, _sorted(exp)))
        elif exp != act:
            out.append(WrongNet(name, _sorted(exp - act), _sorted(act - exp)))
    return out


def check(spec: NetSpec, netlist: Netlist) -> NetCheck:
    """ネットリストを期待ネット表と照合する。"""
    nets = pin_sets(netlist)
    unconnected = {k: v for k, v in nets.items() if k.startswith(UNCONNECTED_PREFIX)}
    named = {k: v for k, v in nets.items() if not k.startswith(UNCONNECTED_PREFIX)}
    findings = _named_findings(spec.nets, named)

    unc_pins = {p for v in unconnected.values() for p in v}
    if unc_pins != spec.unconnected:
        missing = _sorted(spec.unconnected - unc_pins)
        extra = _sorted(unc_pins - spec.unconnected)
        findings.append(UnconnectedMismatch(missing, extra))
    return NetCheck(tuple(findings), len(named), len(unconnected))
