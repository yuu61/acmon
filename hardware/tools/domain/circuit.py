"""回路の設計データ: 部品（回路図シンボル 1 個）と、基板 1 枚の回路図。

設計データ（design.py・design_pwr.py）はこの型で書き、回路図の生成（gen_sch.py）と
シミュレーション（sim.py）が読む。

座標は回路図シート上の位置で、単位は G（2.54mm）のグリッド。rot は反時計回りの度数、
mirror=True は左右反転（rot=0 のときのみ使う）。pins はピン名またはピン番号から
ネット名への対応で、None は無接続（no_connect）。

KiCad 同梱の Python 3.11 で動く gen_pcb.py・route.py からも（project.py 経由で）
読まれるので、3.11 で動く書き方に留める。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

G = 2.54  # 回路図グリッド[mm]

Pos = tuple[float, float, int]  # 回路図上の x, y（グリッド単位）と回転角（度）
Nets = tuple[str, str]  # 2 端子部品の各ピンのネット
SheetText = tuple[float, float, str, float]  # x, y（グリッド単位）、文字、文字の高さ mm
PowerFlag = tuple[str, float, float]  # ネット, x, y（グリッド単位）

# 取付穴の参照記号の頭文字（部品表・シルクのリファレンスから外す）
MOUNTING_HOLE_PREFIX = "H"


class Assembly(StrEnum):
    """部品の実装区分（回路図の Assembly フィールドの値）。"""

    JLC = "JLC"  # JLCPCB で SMT 実装
    HAND = "HAND"  # 手はんだ
    NONE = "NONE"  # 部品なし（テストポイント・取付穴）
    DNP = "DNP"  # 未実装


def is_mounting_hole(ref: str) -> bool:
    """参照記号が取付穴のものか。"""
    return ref.startswith(MOUNTING_HOLE_PREFIX)


@dataclass(frozen=True)
class Part:
    """回路図シンボル 1 個（複数ユニットの部品はユニットごとに 1 個）。"""

    ref: str
    lib_id: str
    value: str
    footprint: str
    x: float  # グリッド単位
    y: float
    rot: int = 0
    pins: dict[str, str | None] = field(default_factory=dict)
    unit: int = 1
    lcsc: str = ""
    mpn: str = ""
    desc: str = ""
    assembly: Assembly = Assembly.JLC
    in_bom: bool = True
    on_board: bool = True
    mirror: bool = False

    @property
    def dnp(self) -> bool:
        """未実装（回路図・基板の DNP）か。"""
        return self.assembly == Assembly.DNP


@dataclass(frozen=True)
class TitleBlock:
    """回路図の表題欄。"""

    title: str
    date: str
    rev: str
    comments: tuple[str, ...] = ()


def _identity(p: Part) -> tuple[object, ...]:
    """部品として揃っているべき属性（ユニットごとに違ってよいのは位置・ピン・説明）。"""
    return (p.lib_id, p.value, p.footprint, p.lcsc, p.mpn, p.assembly, p.in_bom)


@dataclass(frozen=True)
class Design:
    """基板 1 枚の回路図: 部品と、シートに書く注記・電源フラグ・表題欄。

    parts は回路図に置く順で、回路図の部品の順と、ネットリストの部品の順（基板に
    部品を足す順）になる。
    """

    parts: tuple[Part, ...]
    title_block: TitleBlock
    texts: tuple[SheetText, ...]  # 見出し
    notes: str  # 設計メモ
    notes_pos: tuple[float, float]  # 設計メモの左下（グリッド単位）
    # 基板の外から給電される電源（電源シンボルと PWR_FLAG を置く）
    supply_flags: tuple[PowerFlag, ...]
    # 受動部品の先にしか給電元が無い電源ネット（PWR_FLAG とラベルを置く）
    pwr_flags: tuple[PowerFlag, ...]

    def __post_init__(self) -> None:
        """ユニットの重複が無く、同じ部品のユニットで属性が揃うことを確かめる。

        部品の属性（_identity）がユニットごとに違うと、ネットリスト・部品表に
        どちらの値が出るかが決まらない。
        """
        seen: set[tuple[str, int]] = set()
        first: dict[str, Part] = {}
        for p in self.parts:
            if (p.ref, p.unit) in seen:
                msg = f"{p.ref} unit {p.unit} が 2 回ある"
                raise ValueError(msg)
            seen.add((p.ref, p.unit))
            q = first.setdefault(p.ref, p)
            if _identity(p) != _identity(q):
                msg = f"{p.ref}: ユニット {q.unit} と {p.unit} で部品の属性が違う"
                raise ValueError(msg)

    def part(self, ref: str, unit: int = 1) -> Part:
        """参照記号とユニット番号で部品を引く。無ければ KeyError。"""
        for p in self.parts:
            if p.ref == ref and p.unit == unit:
                return p
        msg = f"{ref} unit {unit}"
        raise KeyError(msg)
