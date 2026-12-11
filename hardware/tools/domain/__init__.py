"""ドメイン層: 回路・基板の型と、それを生成・検査・発注に使う規則（純粋な計算だけ）。

  circuit      部品（Part）と基板 1 枚の回路図（Design）、実装区分（Assembly）
  schematic    回路図の配線の規則（ピン端の位置、同じネットのピンを束ねる判定）
  layout       基板の配置（BoardLayout）と、外形・リファレンスの置き場所の幾何
  footprint    フットプリントの形（パッド・穴・コートヤード）と、置いたときの位置
  placement    配置の評価（DRC のうち配置で決まる項目と、ネットの長さ）と局所探索
  netlist      回路図から取り出したネットリスト
  netcheck     期待ネット表との照合
  fabrication  JLC 実装の BOM・座標と全部品表の規則

KiCad（kicad-cli・pcbnew）、外部コマンド、ファイル、環境変数には触らない。入力は引数で
受け、結果は値で返す。どの基板を扱うか（project.py）も、個々の基板の定義（design*.py
など）も知らない。依存してよいのは標準ライブラリと domain の中だけで、ruff の
banned-api（domain/ruff.toml）で検査する。circuit・layout・netlist は KiCad 同梱の
Python 3.11 で動く gen_pcb.py・route.py からも読まれるので、3.11 で動く書き方に留める
（footprint・placement も、pcbnew との突き合わせに使えるよう 3.11 で動く書き方）。
"""
