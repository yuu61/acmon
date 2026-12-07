"""発注の規則: JLCPCB に実装させる部品の BOM・座標（CPL）と、全部品表。

部品の実装区分は回路図の Assembly フィールド（design.py の Part.assembly）で決まる。
JLC 実装の部品には LCSC 番号が要り、座標ファイルにも載っていなければならない。
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from domain.netlist import natural

if TYPE_CHECKING:
    from collections.abc import Iterable

    from domain.netlist import Component


class Assembly(StrEnum):
    """部品の実装区分（回路図の Assembly フィールドの値）。"""

    JLC = "JLC"  # JLCPCB で SMT 実装
    HAND = "HAND"  # 手はんだ
    NONE = "NONE"  # 部品なし（テストポイント・取付穴）
    DNP = "DNP"  # 未実装


class FabricationError(ValueError):
    """発注ファイルを作れない設計（LCSC 番号の欠け、座標の欠けなど）。"""


# KiCad と JLC の部品 0° の定義差の補正（反時計回り、度）。出典:
# bennymeg/Fabrication-Toolkit の plugins/transformations.csv（2026-12 取得）。
# ただし Bouni/kicad-jlcpcb-tools の例では SOT-23 が -90 になっているなど資料間で
# 一致しないため、JLC 発注画面のプレビューでの確認を必須とする。
ROTATION_OFFSETS = [
    (r"^SOIC-", 270),
    (r"^SOT-23", 180),
    (r"^TSSOP-", 270),
]


@dataclass(frozen=True)
class BomLine:
    """JLC の BOM の 1 行（値・フットプリント・LCSC 番号が同じ部品をまとめたもの）。"""

    value: str
    refs: tuple[str, ...]
    footprint: str
    lcsc: str


@dataclass(frozen=True)
class Placement:
    """基板上の部品の位置（KiCad の座標ファイルの 1 行）。"""

    ref: str
    x: float  # mm
    y: float  # mm
    rotation: float  # KiCad の回転角（度）
    package: str  # フットプリント名
    top: bool  # 表面に載るか


@dataclass(frozen=True)
class CplLine:
    """JLC の座標ファイルの 1 行（回転角は JLC の 0° に合わせて補正済み）。"""

    ref: str
    x: float
    y: float
    top: bool
    rotation: float  # 0 以上 360 未満


def _jlc(components: Iterable[Component]) -> list[Component]:
    return [c for c in components if c.field("Assembly") == Assembly.JLC]


def jlc_bom(components: Iterable[Component]) -> list[BomLine]:
    """JLC 実装部品を (値, フットプリント, LCSC) ごとにまとめる。

    行は各まとまりの最初の部品（components の順）の参照番号で自然順に並べる。
    """
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for c in _jlc(components):
        if not c.field("LCSC"):
            msg = f"{c.ref}: JLC 実装なのに LCSC 番号が無い"
            raise FabricationError(msg)
        groups[c.value, c.footprint_name, c.field("LCSC")].append(c.ref)
    return [
        BomLine(value, tuple(refs), fp, lcsc)
        for (value, fp, lcsc), refs in sorted(
            groups.items(), key=lambda kv: natural(kv[1][0])
        )
    ]


def rotation_offset(package: str) -> int:
    """フットプリント名に応じた JLC 向け回転補正（度）。"""
    for pat, deg in ROTATION_OFFSETS:
        if re.match(pat, package):
            return deg
    return 0


def jlc_cpl(
    components: Iterable[Component], placements: Iterable[Placement]
) -> list[CplLine]:
    """JLC 実装部品の座標を参照番号の自然順に並べる。

    座標ファイルに無い JLC 実装部品があれば FabricationError。
    """
    jlc = {c.ref for c in _jlc(components)}
    found = [p for p in placements if p.ref in jlc]
    found.sort(key=lambda p: natural(p.ref))
    missing = jlc - {p.ref for p in found}
    if missing:
        msg = f"座標ファイルに無い JLC 実装部品: {sorted(missing)}"
        raise FabricationError(msg)
    return [
        CplLine(p.ref, p.x, p.y, p.top, (p.rotation + rotation_offset(p.package)) % 360)
        for p in found
    ]


def full_bom(components: Iterable[Component]) -> list[Component]:
    """全部品表に載せる部品（手はんだ・テストポイントを含み、取付穴は除く）。"""
    return [
        c
        for c in components
        if not (c.field("Assembly") == Assembly.NONE and c.ref.startswith("H"))
    ]
