"""acmon の回路図・基板・発注ファイルを生成するスクリプト群。

tools/ 直下の各ファイルを直接実行する（makefile・build.py が呼ぶ。tools/ 自体は
パッケージとして import しない）。ネットリストの照合と発注ファイルの部分は層に
分けてある（Go 側の internal/ と同じ考え方）。

  domain/          ネットリストの型と、照合・発注の規則
                   （純粋な計算。KiCad・ファイルに触らない）
  infrastructure/  kicad-cli での書き出しと読み込み、発注ファイルの CSV
  check_netlist.py / fab.py
                   入口。対象の基板（project.py）を選んで上の 2 層を組み立て、
                   結果を表示する

依存の向きは 入口 → infrastructure → domain。各層の ruff.toml（banned-api）で、
domain が infrastructure・KiCad・ファイル・基板の選択（project.py）を import しない
ことと、infrastructure が基板の選択を import しないことを検査する。
回路図・基板の生成（gen_sch.py・gen_pcb.py・route.py）、シミュレーション
（sim.py）、組立（assembly.py）と、基板ごとの定義（design*.py・pcb_layout*.py・
expected_nets*.py）はまだ層に分けていない。
"""
