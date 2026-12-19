# hardware — 基板データ

測定 HAT（`acmon-hat/`）と電源基板（`acmon-pwr/`）の KiCad データ、それを生成・検査するスクリプト、発注ファイル。
設計は [docs/ハードウェア設計.md](../docs/ハードウェア設計.md)、発注・組立は [docs/製造と組立.md](../docs/製造と組立.md)。

## ファイル

| パス | 内容 |
|---|---|
| `tools/design.py` / `tools/design_pwr.py` | 回路の正（部品・接続・LCSC 番号・設計メモ） |
| `tools/catalog.py` | 両基板で使う抵抗・コンデンサ・BAV99・テストポイントの部品表（LCSC 番号） |
| `tools/expected_nets.py` / `tools/expected_nets_pwr.py` | データシートのピン番号から起こした期待ネット |
| `tools/pcb_layout.py` / `tools/pcb_layout_pwr.py` | 部品配置と固定配線（`PREROUTES`）、シルクの文字とリファレンスの位置 |
| `tools/pcb_copper_pwr.py` | 電源基板のベタの外形と固定配線（`pcb_layout_pwr.py` が読む） |
| `tools/domain/` / `tools/infrastructure/` | 回路・基板の型と規則 / KiCad とのやり取り（層の分け方は `tools/__init__.py`） |
| `tools/sim.py` | アナログ部のシミュレーション |
| `tools/assembly.py` | Pi・HAT・電源基板を重ねた 3D（箱で表した部品の寸法と出典は定数） |
| `acmon-hat/` / `acmon-pwr/` | KiCad 10 プロジェクト（回路図・基板・設計ルール `*.kicad_dru`） |
| `acmon-hat/acmon.kicad_sym` | KiCad 標準に無いシンボル（PCM1808、Vref ピンを power_out にした REF2030）。手で保守する |
| `acmon-hat/acmon.pretty/` | HAT の J3 のフットプリント（中央のピンを抜いた 1×3 ピンヘッダ。パッドと穴は端子台を載せていたときのまま）。手で保守する |
| `acmon-hat/acmon.3dshapes/` | HAT の J3 に立てるピンヘッダ（中央のピンを抜いた 1×3）の 3D モデル。`make asm` が作り直し、`pcb_layout.py` の `MODELS` が指す |
| `acmon-pwr/acmon.3dshapes/` | `make asm` で生成する T1・絶縁シム、T2、J4、J7、裏面ソケット・シムの簡易 STEP。基板単体と組立で共用する。`local/` には配布 STEP を置く（下の「配布 STEP」） |
| `acmon-pwr/acmon.kicad_sym`、`acmon-pwr/acmon.pretty/` | Block AVB・Ag5405 のシンボルとフットプリント、TI 推奨パターンの Q3A |
| `fab/acmon-*-gerber.zip` | 製造データ（ガーバーとドリル） |
| `fab/acmon-*-bom-jlc.csv` / `-cpl-jlc.csv` | JLC 実装部品の BOM と座標 |
| `fab/acmon-*-bom-full.csv` | 手はんだ部品・テストポイントを含む全部品表 |
| `fab/acmon-*-sch.pdf` | 回路図 |
| `fab/acmon-*-3d*.png`、`fab/acmon-*-layout-*.svg` | 3D 外観（斜め・真上・裏面）と配線図（表面・裏面。裏面は裏から見た向き） |
| `fab/acmon-asm-3d*.png` | 重ねた完成予想（左手前・右手前・正面）。Pi 4 の部品とスペーサは外形と高さの簡易モデル |
| `explorations/joint.tar.gz` | 今の配置を選んだ 2 枚重ねの配置探索（CUDA）の道具と記録。`explorations/` で展開し、中の `joint/README.md` から読む |

### 配布 STEP

電源基板の F1・U2 の 3D モデルには、SamacSys とメーカーが配布する STEP を使う。SamacSys のモデルは同梱の
`license.txt` で部品ライブラリとしての再配布が禁じられ、Silvertel の STEP は再配布の条件を確かめていないので、
どちらもリポジトリには入れず、`acmon-pwr/acmon.3dshapes/local/` に置く。ダウンロードしたライブラリは `vendor-local/` に
置く（どちらも `.gitignore` で除外）。基板データはこの置き場所を決め打ちで参照するので、ファイルが無い環境でも生成される
基板データは同じで、3D にその部品が写らないだけになる。

| `local/` のファイル | 部品 | 元 |
|---|---|---|
| `0031.3551-assembled.stp` | F1 | SamacSys の 0031.3551 のライブラリの STEP。端子を短く切りそろえたもの（1.6 mm の基板で突出 0.6 mm） |
| `Ag5400_simplified.step` | U2 | Silvertel が配布する Ag5400 の STEP（そのまま） |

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

### 作り直しと git の差分

中身が同じなら、作り直しても git に差分が出ないようにしてある。

- 生成したテキスト（回路図・基板・`.kicad_pro`・CSV・SVG）は LF で書く。
- ガーバー・ドリル・回路図の PDF の作成日時は 2000-01-01 に固定する。zip の中のファイルの日時も同じ。
- 基板の UUID は乱数の種を固定して作る（`gen_pcb.py`・`route.py`）。KiCad は部品の中の線などを UUID の順に
  並べて保存するので、並び順も毎回同じになる。
- 3D 外観（`fab/*-3d*.png`）は描くたびに画素が少し変わる（高品質の描画の乱数）。描いた画像に入力のハッシュを
  書き込み、入力が変わったときだけ描き直す。
  - 基板ごとの画像の入力は、基板・`.kicad_pro`・`acmon.3dshapes/`・kicad-cli の版。
  - 組立の画像の入力は、両基板とそれぞれの 3D モデル、`assembly.py`・`pcb_layout_pwr.py`・`sexpr.py`。
  - 描き直したいときは PNG を消す。
- HAT の自動配線（`make route-hat`）は、Freerouting の結果そのものが実行ごとに変わり得るので、差分が出る。

### 配置の評価と探索

`tools/place_search.py` は、KiCad で基板を作らずに配置を評価する（1 回 10 ms 前後）。
対象の基板は環境変数 `ACMON_BOARD`（`hat`・`pwr`）で選ぶ。

```powershell
python tools/place_search.py                                # 今の配置: 守る条件の違反と、ネットの長さの内訳
python tools/place_search.py --move R3=113.9,64.8,90        # 置き換えた配置を今の配置と比べる
python tools/place_search.py --free R12 C11 --rotate        # 指名した部品だけを動かして、長さが縮む置き場所を探す
$env:ACMON_BOARD = "pwr"; python tools/place_search.py --weight /VMID=3   # 重みを変える（既定はベタのあるネットが 0）
```

- 守る条件は、DRC のうち配置で決まる項目（コートヤードの重なり、穴とコートヤード、パッドと基板端、パッドどうしと
  パッドと穴のクリアランス、穴どうし、フットプリントの禁止領域）。ネットクラスの値と `.kicad_dru` の独自規則
  （Mains 6 mm・PoE 2 mm など）を使う。シルク（リファレンス・囲み・ライブラリのシルク）と、配線・ベタとの関係
  （クリアランス・ソルダーマスクのブリッジ・サーマル）は見ないので、最終の判定は `make fab` の DRC。
- 長さはネットごとのラッツネスト（パッドの中心を結ぶ最小全域木）の長さで、`PLACE` のコメントにある意図（アナログ部の
  分離など）は入らない。探索の結果は `PLACE` の行として表示するだけで、`pcb_layout*.py` は書き換えない。
- 固定配線（`PREROUTES`）の経由点、`SILK` の文字、`ref_pos` は絶対座標なので、関わる部品を動かしたら合わせて直す。

### 配線の注意

- **HAT は基板のファイル（`acmon-hat.kicad_pcb`）が配線の正本**。Freerouting の結果に手を入れてあるので、
  `make route-hat` で作り直すと今の配線は戻らない。部品を動かさない変更は、配線済みの基板のまま `make` を通す。
- HAT の自動配線の結果は実行環境で変わり得る。再配線したら DRC だけでなく、配線図を目で見て確かめ直す。
- 電源基板は `make route-pwr` で、同じ基板が `pcb_layout_pwr.py` と `pcb_copper_pwr.py` から作り直せる。
- HAT の +5V と 5V 監視（ADC_CH7）、電源基板の全配線は `PREROUTES` で固定している（理由はハードウェア設計 §6）。
- Freerouting は `acmon-hat.kicad_dru` にある J6（PoE）の 2 mm を知らない。再配線で J6 の近くに配線が通ると DRC で止まる。
  GND スティッチのビアは `pcb_layout.py` の `STITCH_KEEP_PADS` で J6 から離している。

| 表面 | 裏面（裏から見た向き） |
|---|---|
| ![HAT 表面の配線図](fab/acmon-hat-layout-top.svg) | ![HAT 裏面の配線図](fab/acmon-hat-layout-bottom.svg) |
| ![電源基板 表面の配線図](fab/acmon-pwr-layout-top.svg) | ![電源基板 裏面の配線図](fab/acmon-pwr-layout-bottom.svg) |
