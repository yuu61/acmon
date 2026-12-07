"""回路図から KiCad 形式のネットリストを書き出し、domain.netlist の型に読み込む。

KiCad 同梱の Python 3.11 で動く gen_pcb.py からも（netlist.py 経由で）使うので、
3.11 で動く書き方に留める。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import kcli
import sexpr
from domain.netlist import Component, Netlist

if TYPE_CHECKING:
    from pathlib import Path


def _component(c: list[sexpr.Node]) -> Component:
    fields = {}
    fs = sexpr.find(c, "fields")
    for f in sexpr.findall(fs, "field") if fs else []:
        value = f[2:]  # (field (name "X") "値") / 値が空なら (field (name "X"))
        fields[str(sexpr.find(f, "name")[1])] = str(value[0]) if value else ""
    # dnp / exclude_from_bom は値を持たない property として出力される
    props = {str(sexpr.find(p, "name")[1]) for p in sexpr.findall(c, "property")}
    return Component(
        ref=str(sexpr.find(c, "ref")[1]),
        value=str(sexpr.find(c, "value")[1]),
        footprint=str(sexpr.find(c, "footprint")[1]),
        uuid=str(sexpr.find(c, "tstamps")[1]),
        fields=fields,
        dnp="dnp" in props,
        exclude_bom="exclude_from_bom" in props,
    )


def parse(text: str) -> Netlist:
    """kicad-cli が書き出した S 式のネットリスト（kicadsexpr 形式）を読む。"""
    t = sexpr.parse(text)
    comps = [_component(c) for c in sexpr.findall(sexpr.find(t, "components"), "comp")]
    nets = {
        str(sexpr.find(n, "name")[1]): [
            (str(sexpr.find(x, "ref")[1]), str(sexpr.find(x, "pin")[1]))
            for x in sexpr.findall(n, "node")
        ]
        for n in sexpr.findall(sexpr.find(t, "nets"), "net")
    }
    return Netlist(comps, nets)


def export(sch: Path, net: Path) -> Netlist:
    """回路図 sch のネットリストを net に書き出して読み込む。"""
    net.parent.mkdir(parents=True, exist_ok=True)
    args = ["--format", "kicadsexpr", "-o", str(net), str(sch)]
    kcli.run("sch", "export", "netlist", *args)
    return parse(net.read_text(encoding="utf-8"))
