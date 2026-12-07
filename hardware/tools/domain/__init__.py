"""ドメイン層: ネットリストと、それを検査・発注に使う規則（純粋な計算だけ）。

KiCad（kicad-cli・pcbnew）、外部コマンド、ファイル、環境変数には触らない。入力は引数で受け、
結果は値で返す。どの基板を扱うか（project.py）も知らない。依存してよいのは標準ライブラリと
domain の中だけで、ruff の banned-api（domain/ruff.toml）で検査する。
"""
