"""kicad-cli 呼び出しラッパと、外部コマンド実行の共通関数。

Windows でドキュメントフォルダのパスに日本語が含まれると kicad-cli が
設定ディレクトリを作れず異常終了するため、KICAD_DOCUMENTS_HOME を
ASCII のパス（hardware/build/kicad_docs）に向ける。

使い方: python kcli.py sch erc ...   （引数はそのまま kicad-cli に渡す）
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[1]
KICAD_BIN = Path(os.environ.get("KICAD_BIN", r"C:\Program Files\KiCad\10.0\bin"))
KICAD_CLI = KICAD_BIN / "kicad-cli.exe"
# KiCad 標準のフットプリントのライブラリ（<ライブラリ名>.pretty のフォルダが並ぶ）
KICAD_FOOTPRINTS = KICAD_BIN.parent / "share" / "kicad" / "footprints"


def env() -> dict[str, str]:
    """KICAD_DOCUMENTS_HOME を ASCII パスに差し替えた環境変数を返す。"""
    e = dict(os.environ)
    docs = ROOT / "build" / "kicad_docs"
    docs.mkdir(parents=True, exist_ok=True)
    e["KICAD_DOCUMENTS_HOME"] = str(docs)
    return e


def run_cmd(
    cmd: Sequence[str], *, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """外部コマンドを実行し、出力を取り込んで返す（終了コードの判定は呼び出し側）。

    tools/ から外部プロセス（kicad-cli・KiCad 同梱 Python・Java）を起動する唯一の入口。
    """
    # 起動するのはスクリプト自身が組み立てた固定のコマンドだけで、外部入力は渡らない
    return subprocess.run(  # noqa: S603
        list(cmd),
        check=False,
        cwd=cwd,
        env=env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """kicad-cli を実行する。check=True なら失敗時に CalledProcessError を送出する。"""
    cmd = [str(KICAD_CLI), *args]
    r = run_cmd(cmd)
    if check and r.returncode != 0:
        raise subprocess.CalledProcessError(r.returncode, cmd, r.stdout, r.stderr)
    return r


if __name__ == "__main__":
    r = run(*sys.argv[1:], check=False)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    sys.exit(r.returncode)
