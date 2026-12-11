"""プロジェクトの設定（.kicad_pro）と独自規則（.kicad_dru）から、DRC の規則を読む。

読むのは配置で決まる規則（domain.placement.Rules）だけ。
.kicad_pro は gen_pcb.py が書き、DRC もここの値を使う。ネットクラスのネットは
gen_pcb.py が名前そのもの（ワイルドカード無し）で書く。.kicad_dru は手で書いた規則で、
読み方は infrastructure.kicad_dru にある。
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from domain.placement import DEFAULT_CLASS, Rules
from infrastructure import kicad_dru

if TYPE_CHECKING:
    from pathlib import Path

WILDCARDS = set("*?[")


def rules(pro: Path) -> Rules:
    """プロジェクトの設定と、同じ名前の .kicad_dru の規則。"""
    data = json.loads(pro.read_text(encoding="utf-8"))
    board = data["board"]["design_settings"]["rules"]
    floor = float(board["min_clearance"])
    ns = data["net_settings"]
    classes = {c["name"]: max(float(c["clearance"]), floor) for c in ns["classes"]}
    if DEFAULT_CLASS not in classes:
        msg = f"{pro.name} に {DEFAULT_CLASS} のネットクラスが無い"
        raise ValueError(msg)
    net_class = {}
    for p in ns.get("netclass_patterns", []):
        if WILDCARDS & set(p["pattern"]):
            msg = f"ネットクラスのパターンにワイルドカード: {p['pattern']}"
            raise ValueError(msg)
        net_class[p["pattern"]] = p["netclass"]
    return Rules(
        edge=float(board["min_copper_edge_clearance"]),
        hole_clearance=float(board["min_hole_clearance"]),
        hole_to_hole=float(board["min_hole_to_hole"]),
        classes=classes,
        net_class=net_class,
        custom=kicad_dru.read(pro.with_suffix(".kicad_dru")),
    )
