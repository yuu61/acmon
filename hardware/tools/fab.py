"""JLCPCB 発注用ファイル一式を hardware/fab/ に出力する（通常の Python で実行）。

  python tools/fab.py

対象の基板は環境変数 ACMON_BOARD（tools/project.py）で選ぶ。<基板> は acmon-hat など。

出力:
  <基板>-gerber.zip   ガーバー + ドリル（基板製造）
  <基板>-bom-jlc.csv  JLC 実装部品の BOM
                      （Comment, Designator, Footprint, LCSC Part #）
  <基板>-cpl-jlc.csv  JLC 実装部品の座標（Designator, Mid X, Mid Y, Layer, Rotation）
  <基板>-bom-full.csv 手はんだ・外付け品を含む全部品表
  <基板>-sch.pdf      回路図
  <基板>-3d.png       3D 外観（斜め）
  <基板>-3d-top.png   3D 外観（真上。JLC の配置プレビューと見比べる用）
  <基板>-3d-bottom.png 3D 外観（裏面）
  <基板>-layout-top.svg    表面の配線図（銅箔・シルク・レジスト開口）
  <基板>-layout-bottom.svg 裏面の配線図（裏から見た向きなので左右反転）
CPL の回転角は KiCad の値に ROTATION_OFFSETS の補正を足したもの。補正は資料間で
食い違うため、JLC の発注画面のプレビューでピン 1 位置を確認すること
（確認表は hardware/README.md）。
"""

from __future__ import annotations

import csv
import io
import re
import shutil
import sys
import zipfile
from collections import defaultdict
from typing import TYPE_CHECKING

import kcli
import netlist
import project
from netlist import natural

if TYPE_CHECKING:
    from pathlib import Path

PCB = project.PCB
BUILD = project.BUILD
FAB = project.FAB
NAME = project.PROJECT
GERBER_LAYERS = (
    "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"
)
# KiCad と JLC の部品 0° の定義差の補正（反時計回り、度）。出典:
# bennymeg/Fabrication-Toolkit の plugins/transformations.csv（2026-12 取得）。
# ただし Bouni/kicad-jlcpcb-tools の例では SOT-23 が -90 になっているなど資料間で
# 一致しないため、JLC 発注画面のプレビューでの確認を必須とする。
ROTATION_OFFSETS = [
    (r"^SOIC-", 270),
    (r"^SOT-23", 180),
    (r"^TSSOP-", 270),
]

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


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def gerbers() -> Path:
    """ガーバーとドリルを書き出して zip にまとめる。"""
    gdir = BUILD / f"{NAME}-gerber"
    shutil.rmtree(gdir, ignore_errors=True)
    gdir.mkdir(parents=True)
    out = ["-o", str(gdir) + "/", str(PCB)]
    kcli.run("pcb", "export", "gerbers", *GERBER_ARGS, *out)
    kcli.run("pcb", "export", "drill", *DRILL_ARGS, *out)
    z = FAB / f"{NAME}-gerber.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(gdir.iterdir()):
            zf.write(f, f.name)
    return z


def images() -> list[Path]:
    """3D 外観（斜め・真上・裏面）と 2D 配線図（表・裏）を書き出す。"""
    out = []
    for name, args in RENDERS.items():
        path = FAB / f"{NAME}-{name}.png"
        kcli.run("pcb", "render", "-o", str(path), *args, str(PCB))
        out.append(path)
    for name, args in PLOTS.items():
        path = FAB / f"{NAME}-{name}.svg"
        kcli.run("pcb", "export", "svg", *PLOT_ARGS, *args, "-o", str(path), str(PCB))
        title = f"<title>{NAME} {name}</title>".encode()
        path.write_bytes(SVG_TITLE.sub(title, path.read_bytes(), count=1))
        out.append(path)
    return out


def bom_jlc(comps: list[netlist.Component]) -> None:
    """JLC 実装部品を (値, フットプリント, LCSC) ごとにまとめた BOM を書く。"""
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for c in comps:
        if c.field("Assembly") != "JLC":
            continue
        if not c.field("LCSC"):
            msg = f"{c.ref}: JLC 実装なのに LCSC 番号が無い"
            raise SystemExit(msg)
        groups[c.value, c.footprint_name, c.field("LCSC")].append(c.ref)
    rows = [
        [val, ",".join(refs), fp, lcsc]
        for (val, fp, lcsc), refs in sorted(
            groups.items(), key=lambda kv: natural(kv[1][0])
        )
    ]
    header = ["Comment", "Designator", "Footprint", "LCSC Part #"]
    _write_csv(FAB / f"{NAME}-bom-jlc.csv", header, rows)


def rotation_offset(package: str) -> int:
    """フットプリント名に応じた JLC 向け回転補正（度）。"""
    for pat, deg in ROTATION_OFFSETS:
        if re.match(pat, package):
            return deg
    return 0


def _cpl_row(r: dict[str, str]) -> list[str]:
    layer = "Top" if r["Side"].lower() == "top" else "Bottom"
    x, y = float(r["PosX"]), float(r["PosY"])
    rot = (float(r["Rot"]) + rotation_offset(r["Package"])) % 360
    return [r["Ref"], f"{x:.4f}", f"{y:.4f}", layer, f"{rot:.0f}"]


def cpl_jlc(comps: list[netlist.Component]) -> int:
    """JLC 実装部品の座標ファイルを書き、出力した部品数を返す。"""
    jlc = {c.ref for c in comps if c.field("Assembly") == "JLC"}
    pos = BUILD / f"{NAME}-pos.csv"
    args = ["--format", "csv", "--units", "mm", "--side", "both", "-o", str(pos)]
    kcli.run("pcb", "export", "pos", *args, str(PCB))
    rows = list(csv.DictReader(io.StringIO(pos.read_text(encoding="utf-8"))))
    rows = sorted((r for r in rows if r["Ref"] in jlc), key=lambda r: natural(r["Ref"]))
    missing = jlc - {r["Ref"] for r in rows}
    if missing:
        msg = f"座標ファイルに無い JLC 実装部品: {sorted(missing)}"
        raise SystemExit(msg)
    header = ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"]
    _write_csv(FAB / f"{NAME}-cpl-jlc.csv", header, [_cpl_row(r) for r in rows])
    return len(rows)


def bom_full(comps: list[netlist.Component]) -> None:
    """手はんだ・テストポイントを含む全部品表を書く（取付穴は除く）。"""
    rows = [
        [
            c.ref,
            c.value,
            c.footprint_name,
            *(c.field(k) for k in ("Assembly", "LCSC", "MPN", "Description")),
        ]
        for c in comps
        if not (c.field("Assembly") == "NONE" and c.ref.startswith("H"))
    ]
    header = ["Ref", "Value", "Footprint", "Assembly", "LCSC"]
    header += ["MPN / 品名", "Description"]
    _write_csv(FAB / f"{NAME}-bom-full.csv", header, rows)


def main() -> int:
    """発注ファイル一式を出力する。"""
    FAB.mkdir(exist_ok=True)
    comps = sorted(netlist.export().components, key=lambda c: natural(c.ref))
    z = gerbers()
    bom_jlc(comps)
    n = cpl_jlc(comps)
    bom_full(comps)
    sch_pdf = FAB / f"{NAME}-sch.pdf"
    kcli.run("sch", "export", "pdf", "-o", str(sch_pdf), str(netlist.SCH))
    pics = images()
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
    print(f"{z.name}: {len(names)} files: {', '.join(names)}")
    print(f"JLC 実装 {n} 点の BOM/CPL を出力 -> {FAB}")
    print(f"画像 {len(pics)} 枚: {', '.join(p.name for p in pics)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
