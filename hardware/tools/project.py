"""生成・検査する基板の選択。

環境変数 ACMON_BOARD で選ぶ（既定は hat）。

  hat  acmon-hat  測定 HAT（Pi の 40 ピンに挿す基板）
  pwr  acmon-pwr  電源基板（AC100V → 5V と測定用トランス。HAT の上に重ねる）

各基板は 3 つのモジュールで定義する: 設計データ（部品・ネット）、基板の配置、
期待ネット（設計データとは独立に書き起こした照合用の表）。
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

BOARDS = {
    "hat": ("design", "pcb_layout", "expected_nets"),
    "pwr": ("design_pwr", "pcb_layout_pwr", "expected_nets_pwr"),
}

NAME = os.environ.get("ACMON_BOARD", "hat")
if NAME not in BOARDS:
    _msg = f"ACMON_BOARD は {' / '.join(BOARDS)} のどれか: {NAME}"
    raise SystemExit(_msg)

PROJECT = f"acmon-{NAME}"
ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / PROJECT
SCH = DIR / f"{PROJECT}.kicad_sch"
PCB = DIR / f"{PROJECT}.kicad_pcb"
BUILD = ROOT / "build"
FAB = ROOT / "fab"

design = importlib.import_module(BOARDS[NAME][0])
layout = importlib.import_module(BOARDS[NAME][1])
expected = importlib.import_module(BOARDS[NAME][2])
