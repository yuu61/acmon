"""acmon の回路図・基板・発注ファイルを生成するスクリプト群。

tools/ 直下の各ファイルを直接実行する（makefile・build.py が呼ぶ。tools/ 自体は
パッケージとして import しない）。層の分け方は Go 側の internal/ と同じ考え方。

  domain/          回路・基板の型と規則（純粋な計算。KiCad・ファイルに触らない）
  infrastructure/  KiCad とのやり取り（回路図の組み立て、kicad-cli での書き出しと
                   読み込み）と、発注ファイルの CSV
  基板の定義       domain の型で書いた基板ごとのデータ: 設計データ（design*.py の
                   DESIGN）、配置（pcb_layout*.py の LAYOUT。電源基板の銅の形は
                   pcb_copper_pwr.py）、期待ネット
                   （expected_nets*.py の SPEC）と、両基板の部品表（catalog.py）
  project.py       基板の一覧（Board）と、環境変数 ACMON_BOARD での選択
  入口             gen_sch.py・check_netlist.py・gen_pcb.py・route.py・fab.py・
                   place_search.py。対象の基板を選んで上を組み立て、結果を表示する。
                   build.py は入口を順に呼ぶ（place_search.py は手で使う）

依存の向きは 入口 → infrastructure → domain と、基板の定義 → domain。各層の
ruff.toml（banned-api）で、domain が infrastructure・KiCad・ファイル・基板の選択と
定義を import しないことと、infrastructure が基板の選択と定義を import しないことを
検査する。
まだ層に分けていないもの: gen_pcb.py・route.py の pcbnew で基板に書く処理（KiCad
同梱の Python で動く入口に置いたまま。幾何は domain.layout）、シミュレーション
（sim.py・spice.py）、組立（assembly.py）。
"""
