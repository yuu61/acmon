"""ネットリスト: 回路図から取り出した部品と、ネット（どのピンがつながっているか）。

KiCad 同梱の Python 3.11 で動く gen_pcb.py からも import されるので、3.11 で動く
書き方に留める。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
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


@dataclass(frozen=True)
class Netlist:
    """部品一覧とネット（ネット名 → (部品, ピン番号) の並び）。

    部品は回路図のネットリストの順のまま（基板への追加順は自動配線の入力順になる）。
    """

    components: list[Component]
    nets: dict[str, list[tuple[str, str]]]


def natural(ref: str) -> tuple[str, int]:
    """R2 < R10 となる並べ替えキー。"""
    head = ref.rstrip("0123456789")
    return head, int(ref[len(head) :] or 0)
