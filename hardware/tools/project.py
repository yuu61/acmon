"""生成・検査する基板の一覧と、入口のスクリプトが扱う基板の選択。

  hat  acmon-hat  測定 HAT（Pi の 40 ピンに挿す基板）
  pwr  acmon-pwr  電源基板（PoE → 5V と測定用トランス。HAT の上に重ねる）

各基板は 3 つのモジュールで定義し、それぞれ domain の値を 1 つ出す: 設計データ
（DESIGN: 部品・ネット）、基板の配置（LAYOUT）、期待ネット（SPEC: 設計データとは独立に
書き起こした照合用の表）。定義のモジュールは使うときに読み込むので、一覧だけを使う
スクリプト（build.py など）は読み込まない。

入口のスクリプト（gen_sch.py・check_netlist.py・gen_pcb.py・route.py・fab.py）は、
環境変数 ACMON_BOARD（既定は hat）で選んだ基板を selected() で受け取る。
gen_pcb.py・route.py は KiCad 同梱の Python 3.11 で動くので、3.11 で動く書き方に留める。
"""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from domain.circuit import Design
    from domain.layout import BoardLayout
    from domain.netcheck import NetSpec

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"  # 中間ファイル
FAB = ROOT / "fab"  # 発注ファイルと確認用の画像
ENV = "ACMON_BOARD"
DEFAULT = "hat"


@dataclass(frozen=True)
class Board:
    """基板 1 枚: 名前と、定義のモジュール名。"""

    name: str  # hat / pwr
    label: str  # 何の基板か
    design_module: str
    layout_module: str
    expected_module: str

    @property
    def project(self) -> str:
        """KiCad のプロジェクト名（acmon-hat など）。出力のファイル名の頭にも使う。"""
        return f"acmon-{self.name}"

    @property
    def directory(self) -> Path:
        """KiCad のプロジェクトのフォルダ。"""
        return ROOT / self.project

    @property
    def models(self) -> Path:
        """プロジェクトの 3D モデルのフォルダ（基板が ${KIPRJMOD} で参照する）。"""
        return self.directory / "acmon.3dshapes"

    @property
    def sch(self) -> Path:
        """回路図。"""
        return self.directory / f"{self.project}.kicad_sch"

    @property
    def pcb(self) -> Path:
        """基板。"""
        return self.directory / f"{self.project}.kicad_pcb"

    def build_file(self, suffix: str) -> Path:
        """build/ の中間ファイル（<プロジェクト名><suffix>）。"""
        return BUILD / f"{self.project}{suffix}"

    def fab_file(self, suffix: str) -> Path:
        """fab/ の出力（<プロジェクト名><suffix>）。"""
        return FAB / f"{self.project}{suffix}"

    def design(self) -> Design:
        """設計データ。"""
        return importlib.import_module(self.design_module).DESIGN

    def layout(self) -> BoardLayout:
        """基板の配置。"""
        return importlib.import_module(self.layout_module).LAYOUT

    def expected(self) -> NetSpec:
        """期待ネット表。"""
        return importlib.import_module(self.expected_module).SPEC


BOARDS = {
    b.name: b
    for b in (
        Board("hat", "測定 HAT", "design", "pcb_layout", "expected_nets"),
        Board("pwr", "電源基板", "design_pwr", "pcb_layout_pwr", "expected_nets_pwr"),
    )
}


def selected() -> Board:
    """環境変数 ACMON_BOARD で選んだ基板。知らない名前なら理由を出して終了する。"""
    name = os.environ.get(ENV, DEFAULT)
    if name not in BOARDS:
        msg = f"{ENV} は {' / '.join(BOARDS)} のどれか: {name}"
        raise SystemExit(msg)
    return BOARDS[name]
