# hardware — 基板データ

測定 HAT（`acmon-hat/`）と電源基板（`acmon-pwr/`）の KiCad データ、それを生成・検査するスクリプト、発注ファイル。
設計は [docs/ハードウェア設計.md](../docs/ハードウェア設計.md)、発注・組立は [docs/製造と組立.md](../docs/製造と組立.md)。

## ファイル

| パス | 内容 |
|---|---|
| `tools/design.py` / `tools/design_pwr.py` | 回路の正（部品・接続・LCSC 番号・設計メモ） |
| `tools/expected_nets.py` / `tools/expected_nets_pwr.py` | データシートのピン番号から起こした期待ネット |
| `tools/pcb_layout.py` / `tools/pcb_layout_pwr.py` | 部品配置と固定配線（`PREROUTES`） |
| `tools/sim.py` | アナログ部のシミュレーション |
| `tools/assembly.py` | Pi・HAT・電源基板を重ねた 3D（箱で表した部品の寸法と出典は定数） |
| `acmon-hat/` / `acmon-pwr/` | KiCad 10 プロジェクト（回路図・基板・設計ルール `*.kicad_dru`） |
| `acmon-hat/acmon.kicad_sym` | KiCad 標準に無いシンボル（PCM1808、Vref ピンを power_out にした REF2030）。手で保守する |
| `acmon-hat/acmon.3dshapes/` | HAT の J3 に立てるピンヘッダ（中央のピンを抜いた 1×3）の 3D モデル。`make asm` が作り直し、`pcb_layout.py` の `MODELS` が指す |
| `acmon-pwr/acmon.kicad_sym`、`acmon-pwr/acmon.pretty/` | Block AVB・Ag5405 のシンボルとフットプリント、TI の推奨パターンにした Q3A。手で保守する |
| `fab/acmon-*-gerber.zip` | 製造データ（ガーバーとドリル） |
| `fab/acmon-*-bom-jlc.csv` / `-cpl-jlc.csv` | JLC 実装部品の BOM と座標 |
| `fab/acmon-*-bom-full.csv` | 手はんだ部品・テストポイントを含む全部品表 |
| `fab/acmon-*-sch.pdf` | 回路図 |
| `fab/acmon-*-3d*.png`、`fab/acmon-*-layout-*.svg` | 3D 外観（斜め・真上・裏面）と配線図（表面・裏面。裏面は裏から見た向き） |
| `fab/acmon-asm-3d*.png` | 重ねた完成予想（左手前・右手前・正面）。Pi 4、3D モデルの無い部品、スペーサは外形と高さだけの箱 |

## 生成と検査

```sh
make            # 回路図を再生成し、期待ネットと照合、配線済みの基板で ERC・DRC、発注ファイル出力（= make fab）
make sim        # シミュレーション（不合格があれば失敗）
make asm        # 重ねた 3D と組立の STEP（build/asm/）
make route      # 基板を再生成して配線からやり直す
make fab-pwr    # 1 枚だけ（BOARDS=pwr でも同じ）
```

make は PowerShell から実行する（MSYS2 の make）。中身は `tools/build.py`（`--board hat|pwr`、`--no-route`）。

必要なもの:

- KiCad 10（`C:\Program Files\KiCad\10.0`。別の場所なら環境変数 `KICAD_BIN`）。基板の生成と配線は KiCad 同梱の Python で動く。
- HAT の自動配線だけ、Java 17 以上と Freerouting v2.6.0（`build/freerouting.jar` か環境変数 `FREEROUTING_JAR`。
  SHA-256 `a2929fe37767a71d119f52ac99a1615a9aa2b0538742fa514ddafd72a7785729`）。
- ドキュメントフォルダのパスに日本語が入っていると kicad-cli が異常終了するので、`tools/kcli.py` が
  `KICAD_DOCUMENTS_HOME` を `build/kicad_docs` に向けている。

回路を変えるときは、`design*.py` と `expected_nets*.py` の両方を直し、配置は `pcb_layout*.py` で調整する。
部品の値や品名を変えたら、配線済みの基板のまま（`--no-route`）では回路図との差分で DRC が止まるので、`make route` で作り直す。

### 配線の注意

- HAT の自動配線の結果は実行環境で変わり得る。再配線したら DRC だけでなく、配線図を目で見て確かめ直す。
- HAT の +5V と 5V 監視（ADC_CH7）、電源基板の全配線は `PREROUTES` で固定している（理由はハードウェア設計 §6）。
- Freerouting は `acmon-hat.kicad_dru` にある J6（PoE）の 2 mm を知らない。再配線で J6 の近くに配線が通ると DRC で止まる。
  GND スティッチのビアは `pcb_layout.py` の `STITCH_KEEP_PADS` で J6 から離している。

| 表面 | 裏面（裏から見た向き） |
|---|---|
| ![HAT 表面の配線図](fab/acmon-hat-layout-top.svg) | ![HAT 裏面の配線図](fab/acmon-hat-layout-bottom.svg) |
| ![電源基板 表面の配線図](fab/acmon-pwr-layout-top.svg) | ![電源基板 裏面の配線図](fab/acmon-pwr-layout-bottom.svg) |
