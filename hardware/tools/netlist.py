"""選択中の基板（project.py）の回路図からネットリストを書き出して読み込む。

check_netlist.py・fab.py と、KiCad 同梱の Python で動く gen_pcb.py が使う。
ネットリストの型は domain.netlist、kicad-cli での書き出しと読み込みは
infrastructure.kicad_netlist にあり、ここはそれを選択中の基板のパスに結び付けるだけ。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import project
from domain.netlist import Component, Netlist, natural
from infrastructure import kicad_netlist

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["NET", "SCH", "Component", "Netlist", "export", "natural"]

SCH = project.SCH
NET = project.BUILD / f"{project.PROJECT}.net"


def export(sch: Path = SCH, net: Path = NET) -> Netlist:
    """回路図 sch のネットリストを net に書き出して読み込む。"""
    return kicad_netlist.export(sch, net)
