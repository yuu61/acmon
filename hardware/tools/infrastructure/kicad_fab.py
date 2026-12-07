"""kicad-cli で基板から発注・確認用のファイルを書き出す。

ガーバーとドリル（zip にまとめる）、部品の座標、回路図の PDF、3D 外観、
表裏の配線図（SVG）。
"""

from __future__ import annotations

import csv
import io
import re
import shutil
import zipfile
from typing import TYPE_CHECKING

import kcli
from domain.fabrication import Placement

if TYPE_CHECKING:
    from pathlib import Path

GERBER_LAYERS = (
    "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"
)
GERBER_ARGS = ["--check-zones", "--subtract-soldermask", "--no-x2", "-l", GERBER_LAYERS]
DRILL_ARGS = [
    "--format",
    "excellon",
    "--excellon-units",
    "mm",
    "--drill-origin",
    "absolute",
    "--excellon-separate-th",
    "--generate-map",
    "--map-format",
    "gerberx2",
]
RENDER_ARGS = [
    "-w",
    "1600",
    "-h",
    "1150",
    "--background",
    "opaque",
    "--quality",
    "high",
    "--rotate",
    "-50,0,30",
    "--perspective",
]
# 真上・裏面の 3D は正射影（寸法どおり）で、基板の縦横比（65 × 56）に合わせた画像サイズ
FLAT_RENDER_ARGS = ["-w", "1600", "-h", "1380", "--background", "opaque"]
FLAT_RENDER_ARGS += ["--quality", "high"]
RENDERS = {
    "3d": RENDER_ARGS,
    "3d-top": [*FLAT_RENDER_ARGS, "--side", "top"],
    "3d-bottom": [*FLAT_RENDER_ARGS, "--side", "bottom"],
}
# 2D の配線図。配色は KiCad の個人設定に左右されないよう組み込みの既定テーマに固定する
PLOT_ARGS = ["--mode-single", "--page-size-mode", "2", "--exclude-drawing-sheet"]
PLOT_ARGS += ["--check-zones", "--theme", "_builtin_default"]
PLOTS = {
    "layout-top": ["--layers", "F.Cu,F.Silkscreen,F.Mask,Edge.Cuts"],
    "layout-bottom": ["--mirror", "--layers", "B.Cu,B.Silkscreen,B.Mask,Edge.Cuts"],
}
# kicad-cli は SVG の <title> にファイル名と作成日時を入れる。再生成のたびに差分が
# 出ないよう固定の題に置き換える
SVG_TITLE = re.compile(rb"<title>SVG Image created as [^<]*</title>")


def gerber_zip(pcb: Path, work: Path, out: Path) -> list[str]:
    """ガーバーとドリルを work に書き出して out の zip にまとめる。

    戻り値は zip の中身のファイル名。
    """
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    args = ["-o", str(work) + "/", str(pcb)]
    kcli.run("pcb", "export", "gerbers", *GERBER_ARGS, *args)
    kcli.run("pcb", "export", "drill", *DRILL_ARGS, *args)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(work.iterdir()):
            zf.write(f, f.name)
        return zf.namelist()


def placements(pcb: Path, out: Path) -> list[Placement]:
    """部品の座標ファイル（表裏とも）を out に書き出して読み込む。"""
    args = ["--format", "csv", "--units", "mm", "--side", "both", "-o", str(out)]
    kcli.run("pcb", "export", "pos", *args, str(pcb))
    rows = csv.DictReader(io.StringIO(out.read_text(encoding="utf-8")))
    return [
        Placement(
            ref=r["Ref"],
            x=float(r["PosX"]),
            y=float(r["PosY"]),
            rotation=float(r["Rot"]),
            package=r["Package"],
            top=r["Side"].lower() == "top",
        )
        for r in rows
    ]


def schematic_pdf(sch: Path, out: Path) -> None:
    """回路図を PDF に書き出す。"""
    kcli.run("sch", "export", "pdf", "-o", str(out), str(sch))


def images(pcb: Path, out_dir: Path, name: str) -> list[Path]:
    """3D 外観（斜め・真上・裏面）と 2D 配線図（表・裏）を書き出す。

    ファイル名は out_dir/<name>-<種類>.png / .svg。
    """
    out = []
    for kind, args in RENDERS.items():
        path = out_dir / f"{name}-{kind}.png"
        kcli.run("pcb", "render", "-o", str(path), *args, str(pcb))
        out.append(path)
    for kind, args in PLOTS.items():
        path = out_dir / f"{name}-{kind}.svg"
        kcli.run("pcb", "export", "svg", *PLOT_ARGS, *args, "-o", str(path), str(pcb))
        title = f"<title>{name} {kind}</title>".encode()
        path.write_bytes(SVG_TITLE.sub(title, path.read_bytes(), count=1))
        out.append(path)
    return out
