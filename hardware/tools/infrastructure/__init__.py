"""インフラ層: KiCad（kicad-cli とそのファイル形式）と発注ファイルの読み書き。

domain の型を KiCad の出力から作り、domain の結果をファイルに書く。どの基板を
扱うかは知らず（project.py を import しない）、パスはすべて引数で受ける。
kicad-cli の起動は kcli.py、S 式の読み書きは sexpr.py を使う（KiCad 同梱の Python
で動くスクリプトとも共有するので、tools/ の直下に置いたまま）。
"""
