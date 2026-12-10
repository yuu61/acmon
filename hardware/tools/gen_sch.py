"""選択中の基板の設計データ（design*.py の DESIGN）から KiCad の回路図を生成する。

回路図の組み立ては infrastructure.kicad_sch、どのピンをワイヤで束ねるかの規則は
domain.schematic にある。接続の正しさは check_netlist.py で期待ネットリストと照合して
担保する。
"""

from __future__ import annotations

import sys

import project
from infrastructure import kicad_sch


def main() -> int:
    """回路図ファイルを書き出す。"""
    board = project.selected()
    # KiCad 標準に無いシンボルのプロジェクトライブラリ
    # （各プロジェクトの sym-lib-table に登録）
    library = kicad_sch.SymbolLibrary({"acmon": board.directory / "acmon.kicad_sym"})
    kicad_sch.write(board.sch, kicad_sch.build(board.design(), board.project, library))
    print(f"wrote {board.sch}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
