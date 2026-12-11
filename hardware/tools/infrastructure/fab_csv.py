"""発注ファイルの CSV（JLCPCB の BOM・座標ファイルと、全部品表）を書く。"""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from domain.fabrication import BomLine, CplLine
    from domain.netlist import Component

# JLCPCB の発注画面が読む列
BOM_HEADER = ["Comment", "Designator", "Footprint", "LCSC Part #"]
CPL_HEADER = ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"]
FULL_BOM_HEADER = ["Ref", "Value", "Footprint", "Assembly", "LCSC"]
FULL_BOM_HEADER += ["MPN / 品名", "Description"]
FULL_BOM_FIELDS = ("Assembly", "LCSC", "MPN", "Description")


def _write(path: Path, header: list[str], rows: Iterable[list[str]]) -> None:
    # 改行は git と同じ LF（csv の既定の CRLF だと、中身が同じでも git status に出る）
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def write_bom(path: Path, lines: Iterable[BomLine]) -> None:
    """JLC の BOM を書く。"""
    rows = ([b.value, ",".join(b.refs), b.footprint, b.lcsc] for b in lines)
    _write(path, BOM_HEADER, rows)


def write_cpl(path: Path, lines: Iterable[CplLine]) -> None:
    """JLC の座標ファイルを書く。"""
    rows = (
        [
            c.ref,
            f"{c.x:.4f}",
            f"{c.y:.4f}",
            "Top" if c.top else "Bottom",
            f"{c.rotation:.0f}",
        ]
        for c in lines
    )
    _write(path, CPL_HEADER, rows)


def write_full_bom(path: Path, components: Iterable[Component]) -> None:
    """全部品表を書く。"""
    rows = (
        [c.ref, c.value, c.footprint_name, *(c.field(k) for k in FULL_BOM_FIELDS)]
        for c in components
    )
    _write(path, FULL_BOM_HEADER, rows)
