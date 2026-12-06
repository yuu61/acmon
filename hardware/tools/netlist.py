"""回路図から KiCad 形式のネットリストを書き出して読み込む（各スクリプト共通）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import kcli
import project
import sexpr

if TYPE_CHECKING:
    from pathlib import Path

SCH = project.SCH
NET = project.BUILD / f"{project.PROJECT}.net"


@dataclass
class Component:
    """ネットリストの部品 1 個。"""

    ref: str
    value: str
    footprint: str  # "ライブラリ:フットプリント名"
    uuid: str  # 回路図シンボルの UUID（基板側のパスに使う）
    fields: dict[str, str]  # LCSC / MPN / Assembly などのユーザフィールド
    dnp: bool
    exclude_bom: bool

    @property
    def footprint_name(self) -> str:
        """ライブラリ名を除いたフットプリント名。"""
        return self.footprint.split(":")[1]

    def field(self, name: str) -> str:
        """ユーザフィールドの値（無ければ空文字）。"""
        return self.fields.get(name, "")


@dataclass
class Netlist:
    """部品一覧とネット（ネット名 → (部品, ピン番号) の並び）。"""

    components: list[Component]
    nets: dict[str, list[tuple[str, str]]]


def natural(ref: str) -> tuple[str, int]:
    """R2 < R10 となる並べ替えキー。"""
    head = ref.rstrip("0123456789")
    return head, int(ref[len(head) :] or 0)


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


def export(sch: Path = SCH, net: Path = NET) -> Netlist:
    """回路図 sch のネットリストを net に書き出して読み込む。"""
    net.parent.mkdir(parents=True, exist_ok=True)
    args = ["--format", "kicadsexpr", "-o", str(net), str(sch)]
    kcli.run("sch", "export", "netlist", *args)
    t = sexpr.parse(net.read_text(encoding="utf-8"))
    comps = [_component(c) for c in sexpr.findall(sexpr.find(t, "components"), "comp")]
    nets = {
        str(sexpr.find(n, "name")[1]): [
            (str(sexpr.find(x, "ref")[1]), str(sexpr.find(x, "pin")[1]))
            for x in sexpr.findall(n, "node")
        ]
        for n in sexpr.findall(sexpr.find(t, "nets"), "net")
    }
    # 部品はネットリストの順のまま（基板への追加順は自動配線の入力順になる）
    return Netlist(comps, nets)
