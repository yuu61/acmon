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
3D 外観は、基板・プロジェクトの設定・3D モデル・kicad-cli の版が前に描いたときと
同じなら描き直さない（描くたびに画素が少し変わるため。入力のハッシュを PNG に書き込んで
比べる）。
CPL の回転角は KiCad の値に domain.fabrication.ROTATION_OFFSETS の補正を足したもの。
補正は資料間で食い違うため、JLC の発注画面のプレビューでピン 1 位置を確認すること
（確認表は docs/製造と組立.md）。

発注の規則（どの部品を JLC に実装させるか、BOM のまとめ方、回転の補正）は
domain.fabrication、kicad-cli と CSV の書き出しは infrastructure にある。
"""

from __future__ import annotations

import sys

import project
from domain import fabrication
from domain.netlist import natural
from infrastructure import fab_csv, kicad_fab, kicad_netlist


def export(board: project.Board) -> None:
    """発注ファイル一式を書き出し、出力したものを表示する。"""
    project.FAB.mkdir(exist_ok=True)
    netlist = kicad_netlist.export(board.sch, board.build_file(".net"))
    comps = sorted(netlist.components, key=lambda c: natural(c.ref))
    zip_path = board.fab_file("-gerber.zip")
    gerbers = kicad_fab.gerber_zip(board.pcb, board.build_file("-gerber"), zip_path)
    fab_csv.write_bom(board.fab_file("-bom-jlc.csv"), fabrication.jlc_bom(comps))
    places = kicad_fab.placements(board.pcb, board.build_file("-pos.csv"))
    cpl = fabrication.jlc_cpl(comps, places)
    fab_csv.write_cpl(board.fab_file("-cpl-jlc.csv"), cpl)
    full = fabrication.full_bom(comps)
    fab_csv.write_full_bom(board.fab_file("-bom-full.csv"), full)
    kicad_fab.schematic_pdf(board.sch, board.fab_file("-sch.pdf"))
    # 3D 外観を決める、基板のほかのファイル（入力が変わらなければ描き直さない）
    inputs = [board.pcb.with_suffix(".kicad_pro"), board.models]
    pics, redrawn = kicad_fab.images(board.pcb, project.FAB, board.project, inputs)
    print(f"{zip_path.name}: {len(gerbers)} files: {', '.join(gerbers)}")
    print(f"JLC 実装 {len(cpl)} 点の BOM/CPL を出力 -> {project.FAB}")
    print(f"画像 {len(pics)} 枚: {', '.join(p.name for p in pics)}")
    names = ", ".join(p.name for p in redrawn) or "なし（入力が同じ）"
    print(f"3D 外観の描き直し: {names}")


def main() -> int:
    """発注ファイル一式を出力する。設計に発注できない点があれば理由を出して終了する。"""
    try:
        export(project.selected())
    except fabrication.FabricationError as e:
        raise SystemExit(str(e)) from e
    return 0


if __name__ == "__main__":
    sys.exit(main())
