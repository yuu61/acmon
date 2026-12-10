"""インフラ層: KiCad（kicad-cli とそのファイル形式）と発注ファイルの読み書き。

  kicad_sch      設計データから回路図（.kicad_sch）を組み立てて書く
  kicad_netlist  回路図からネットリストを書き出して読む
  kicad_fab      基板からガーバー・座標・回路図の PDF・画像を書き出す
  fab_csv        発注ファイルの CSV を書く

domain の型を KiCad の出力から作り、domain の値を KiCad のファイルと発注ファイルに書く。
どの基板を扱うかも個々の基板の定義も知らず（project.py・design*.py などを import
しない）、パスと設計データはすべて引数で受ける。kicad-cli の起動は kcli.py、S 式の
読み書きは sexpr.py を使う（KiCad 同梱の Python で動くスクリプトとも共有するので、
tools/ の直下に置いたまま）。
"""
