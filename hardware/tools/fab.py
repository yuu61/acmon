"""JLCPCB 発注用ファイル一式を hardware/fab/ に出力する（通常の Python で実行）。

  python tools/fab.py

出力:
  acmon-hat-gerber.zip   ガーバー + ドリル（基板製造）
  acmon-hat-bom-jlc.csv  JLC 実装部品の BOM
                         （Comment, Designator, Footprint, LCSC Part #）
  acmon-hat-cpl-jlc.csv  JLC 実装部品の座標（Designator, Mid X, Mid Y, Layer, Rotation）
  acmon-hat-bom-full.csv 手はんだ・外付け品を含む全部品表
  acmon-hat-sch.pdf      回路図
  acmon-hat-3d.png       3D 外観
CPL の回転角は KiCad の値に ROTATION_OFFSETS の補正を足したもの。補正は資料間で
食い違うため、JLC の発注画面のプレビューでピン 1 位置を確認すること
（確認表は hardware/README.md）。
"""

from __future__ import annotations

import csv
import io
import math
import re
import shutil
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

import kcli
import netlist
import sexpr
from netlist import natural

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "acmon-hat" / "acmon-hat.kicad_pcb"
BUILD = ROOT / "build"
FAB = ROOT / "fab"
NAME = "acmon-hat"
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
]
# 座標をフットプリント原点ではなくパッド群の中心で渡す部品（原点が本体中心から外れる）
CENTER_FROM_PADS = {"J4"}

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


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def gerbers() -> Path:
    """ガーバーとドリルを書き出して zip にまとめる。"""
    gdir = BUILD / "gerber"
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


def _footprint_of(tree: list[sexpr.Node], ref: str) -> list[sexpr.Node]:
    for fp in sexpr.findall(tree, "footprint"):
        for p in sexpr.findall(fp, "property"):
            if p[1:3] == ["Reference", ref]:
                return fp
    msg = f"{ref} が基板に無い"
    raise SystemExit(msg)


def pad_center(ref: str) -> tuple[float, float]:
    """基板ファイルから部品のパッド外接矩形の中心（基板座標、y 下向き）を求める。"""
    fp = _footprint_of(sexpr.parse(PCB.read_text(encoding="utf-8")), ref)
    fx, fy, *rot = (float(v) for v in sexpr.find(fp, "at")[1:])
    a = math.radians(rot[0] if rot else 0.0)
    xs, ys = [], []
    for pad in sexpr.findall(fp, "pad"):
        px, py = (float(v) for v in sexpr.find(pad, "at")[1:3])
        # KiCad は y 下向き・角度は反時計回り（画面上）
        xs.append(fx + px * math.cos(a) + py * math.sin(a))
        ys.append(fy - px * math.sin(a) + py * math.cos(a))
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def _cpl_row(r: dict[str, str]) -> list[str]:
    layer = "Top" if r["Side"].lower() == "top" else "Bottom"
    x, y = float(r["PosX"]), float(r["PosY"])
    if r["Ref"] in CENTER_FROM_PADS:
        cx, cy = pad_center(r["Ref"])
        x, y = cx, -cy  # 座標ファイルは y 上向き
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
    render = FAB / f"{NAME}-3d.png"
    kcli.run("pcb", "render", "-o", str(render), *RENDER_ARGS, str(PCB))
    with zipfile.ZipFile(z) as zf:
        names = zf.namelist()
    print(f"{z.name}: {len(names)} files: {', '.join(names)}")
    print(f"JLC 実装 {n} 点の BOM/CPL を出力 -> {FAB}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
