# acmon HAT（Raspberry Pi 4 用 AC100V 電源品質モニタ基板）

ZMPT101B モジュール → MCP3208 系統と、AC-AC アダプタ → 音声 ADC（PCM1808、I2S）系統の
**2 次側（SELV）だけ**を載せた 65 × 56 mm の Pi HAT。**AC100V はこの基板に一切来ない**
（ZMPT101B モジュールと AC-AC アダプタが、それぞれ絶縁 1 段を受け持つ）。

![3D](fab/acmon-hat-3d.png)

## ファイル

| パス | 内容 |
|---|---|
| `fab/acmon-hat-gerber.zip` | 基板製造データ（ガーバー + ドリル）。JLCPCB にそのままアップロード |
| `fab/acmon-hat-bom-jlc.csv` | JLC 実装部品の BOM（Comment / Designator / Footprint / LCSC Part #） |
| `fab/acmon-hat-cpl-jlc.csv` | JLC 実装部品の座標（Designator / Mid X / Mid Y / Layer / Rotation） |
| `fab/acmon-hat-bom-full.csv` | 手はんだ部品・テストポイントを含む全部品表 |
| `fab/acmon-hat-sch.pdf` | 回路図 |
| `fab/acmon-hat-3d.png` / `-3d-top.png` / `-3d-bottom.png` | 3D 外観（斜め / 真上 / 裏面） |
| `fab/acmon-hat-layout-top.svg` / `-layout-bottom.svg` | 配線図（表面 / 裏面。裏面は裏から見た向き） |
| `acmon-hat/` | KiCad 10 プロジェクト（回路図・基板・設計ルール） |
| `acmon-hat/acmon.kicad_sym` | KiCad 標準に無いシンボル（PCM1808、Vref ピンを power_out にした REF2030）。`sym-lib-table` で登録。生成物ではなく手で保守する |
| `tools/` | 上記をすべて生成するスクリプト（回路の正は `tools/design.py`） |

## 検証状況（正直な線引き）

**確認済み（机上・ツール上）**

- 回路図のネットリストを、データシートのピン番号から手書きした期待値
  （`tools/expected_nets.py`）と機械照合して完全一致（45 ネット、J1 未使用 21 ピン、
  ほかに REF2030 の VBIAS が意図的に無接続）。
- ERC 0 件。DRC 違反 0 / 未接続 0 / 回路図との差分 0（JLCPCB 2 層標準に余裕を持たせたルール:
  線幅 0.25 mm（電源 0.5 mm）、クリアランス 0.2 mm、ビア 0.6/0.3 mm、銅-基板端 0.4 mm）。
  例外は PCM1808 の VINL ピン際の 0.15 mm・長さ 0.25 mm の引き込み 1 か所（自動配線による。DRC の許容内）。
  意図的な緩和は J1・J2 の GND ピンの表面サーマルのスポーク数だけ（1 本で可。
  `acmon-hat/acmon-hat.kicad_dru`、裏面ベタからも接続される THT ピン）。
- J1 のピン位置は KiCad 同梱 Raspberry Pi HAT テンプレートと一致（裏面実装のピンソケット）。
  端子台の電線口が基板左辺を向くことを 3D レンダーで確認。
- 部品の LCSC 番号・在庫は 2026-12-06 時点で確認（MCP3208 は在庫の多いテープ品 C626764。
  欠品時の代替: C16939 = 同チューブ品 / C2979740 = BI/SL）。
- PCM1808 の取り込み設定は Raspberry Pi 公式カーネル（rpi-6.18.y）のソースで確認した:
  `ugreen-dabboard` overlay は「ADC 側がクロックを出す I2S 録音」を汎用ドライバ
  （simple-audio-card + dmic-codec）で組むもの。Pi の I2S はフォーマットのビット幅から
  フレーム長を決めるので、PCM1808 マスタ（64 BCK/フレーム固定）と合うのは S32_LE だけ。

**未確認（発注・実機で確かめること）**

- 基板は未製造・実機未試験。回路の動作（レベル、ノイズ、ADC 読み値）は試作で確認が必要。
- **CPL の回転角は未検証**。下の「支払い前の必須確認」を必ず行うこと。
- ZMPT101B モジュールのピン順はモジュールにより違う可能性がある（下記「配線」参照）。
- AC-AC アダプタの無負荷電圧（13 Vrms 程度まで上振れし得る）は入手後に実測。
- **PCM1808 の I2S 取り込みは実機未確認**（overlay は本来別製品用。下記「音声 ADC の設定」）。
- PCM1808 のフルスケールは 0.6 × VCC なので、VCC を LDO（U5 TLV758P）で 4.68 V に安定化している
  （効果は実機未確認。データシートの入力変動・リップル除去の規定は入力 5.18 V / 5.68 V 以上の条件で、
  Pi の 5V（通常 5.0〜5.1 V）はそれより低いので、除去量は規定値どおりとは限らない）。
  Pi の 5V が約 4.7 V（部品ばらつきの最悪で 4.82 V）を下回ると LDO が効かなくなり、
  **音声系の振幅が 5V に比例**する（`flicker_pst` / `transient` など振幅の変動を見る値に 5V の変動が乗る。
  THD・高調波比は影響を受けない）。Pi の低電圧警告は約 4.63 V。5V は MCP3208 CH7 で監視できるので、
  これらの値が動いたときに 5V のせいかどうかを見分けられる（`-supply-channel 7`）。
- **ZMPT 系統の I2S 取り込み（JP1 = 2-3）は実機未確認**。R ch の位置（S32_LE で 2 ch）は上記の
  カーネルソースの確認に基づく推定。電圧の基準が LDO と PCM1808 のゲインになるので、
  温度による変化は実測するまで分からない（既定の SPI 取り込みは REF2030 基準）。
- 5V 監視の分圧（10k/10k、±1%）の比の誤差は最大 ±1%。テスタとの比較で `-supply-divider` を校正する。

## JLCPCB への発注手順

1. **PCB**: `fab/acmon-hat-gerber.zip` をアップロード。層数 2、厚さ 1.6 mm、FR-4、表面処理・色は任意。
   基板サイズは自動認識（65 × 56 mm）。
2. **PCB Assembly** を有効化し、実装面 **Top**。
3. BOM に `fab/acmon-hat-bom-jlc.csv`、CPL に `fab/acmon-hat-cpl-jlc.csv` を指定。
   21 品目・60 点が JLC 実装になる。MCP3208 / REF2030 / PCM1808 / 12.288 MHz 発振器 / TLV758P /
   PTC（F1）の 6 品目は Extended 部品なので、種類ごとの追加料金がかかる（MCP6002 は Preferred、他は Basic）。
4. 部品照合画面で全品目が LCSC 番号どおりに割り当たったことを確認。
5. 配置プレビューで **支払い前の必須確認**（次節）を行い、ずれていれば画面上で回転・移動して直す。
   不安なら発注オプションの部品配置確認（JLC のエンジニアが配置画像を送ってくる）を付ける。

### 支払い前の必須確認（配置プレビュー）

CPL の回転角は KiCad の値に、一般的な補正（SOIC・TSSOP +270°、SOT-23 +180°。出典
[Fabrication-Toolkit の transformations.csv](https://github.com/bennymeg/Fabrication-Toolkit/blob/master/plugins/transformations.csv)）
を足したもの。補正値は資料によって食い違う（例: kicad-jlcpcb-tools の例示では SOT-23 が -90°）ため、
**プレビューでの目視が最終判断**。基板を部品面から見て（J1 の 40 ピンが上辺）次を確認する。
真上から見た 3D（`fab/acmon-hat-3d-top.png`、下図）がプレビューと同じ向きなので、見比べるとよい。

![真上から見た 3D](fab/acmon-hat-3d-top.png)

| 部品 | 正しい向き |
|---|---|
| U1 MCP3208（SOIC-16、横長） | ピン 1 マークが **左下**。ピン 1〜8 が下列、9〜16 が上列（上列が J1 側） |
| U3 MCP6002（SOIC-8、縦長） | ピン 1 マークが **左上**。ピン 1〜4 が左列 |
| U2 REF2030（SOT-23-5） | 3 本足（ピン 1〜3）が **左側**、2 本足（ピン 4・5）が右側（ピン 1 は左上） |
| U5 TLV758P（SOT-23-5） | U2 と同じ向き: 3 本足（ピン 1〜3）が **左側**、2 本足が右側（ピン 1 は左上） |
| U4 PCM1808（TSSOP-14、縦長） | ピン 1 マークが **右下**。ピン 1〜7 が右列（下から上）、8〜14 が左列（上から下） |
| Y1 12.288 MHz 発振器（2.5 × 2.0 mm） | ピン 1（ST）が **右上**、ピン 3（OUT）が左下で U4 側。補正の出典なし |
| D1〜D3（SOD-123） | カソード帯が **左側** |
| D4〜D6（SOD-123） | カソード帯が **右側** |

## 手はんだ部品（JLC 実装外）

| Ref | 部品 | 備考 |
|---|---|---|
| J1 | 2×20 ピンソケット 2.54 mm（高さ 8.5 mm） | **裏面**に実装し、表面からはんだ付け。Pi の 40 ピンに挿さる |
| J2 | 1×4 ピンヘッダ 2.54 mm | ZMPT101B モジュール接続用 |
| J3 | 2P 端子台 5.08 mm（Phoenix MKDS 1,5/2-5,08 互換） | AC-AC アダプタ二次 9VAC 入力。電線口を基板外側へ |
| J5 | 1×6 ピンヘッダ（**未実装**） | MCP3208 CH2〜6 の拡張用（ピン 6 = GND。CH7 は 5V 監視で使用） |
| — | M2.5 スペーサ 11 mm 前後 × 4 + ねじ | ピンソケットの実高さに合わせる |

外付けの機器: ZMPT101B モジュール、4P メス-メス ジャンパケーブル、AC-AC アダプタ（**AC 出力** 9VAC。
DC プラグを切るか DC ジャック変換で 2 線にして J3 へ）。USB サウンドカードは使わない
（音声系は基板上の PCM1808 で取り込む）。

### 機構上の注意

![裏面の 3D](fab/acmon-hat-3d-bottom.png)

- テンプレートにあった DSI（ディスプレイ）・CSI（カメラ）フレキの切り欠きは廃止した。J3 が DSI 用
  切り欠きの位置にあるため、**このHATを付けると DSI/CSI フレキは通せない**。
- 裏面に突き出す THT のリードは短く切る。Pi 側の SoC にヒートシンクを付けている場合は高さを確認。
- ID EEPROM は載せていない（HAT 自動認識は不要な用途のため）。SPI と I2S は `config.txt` で
  有効化する（下記「音声 ADC の設定」）。
- 40 ピンの GPIO18/19/20（12・35・38 番）を I2S に使うので、I2S を使う他の HAT・DAC とは併用できない。

## 配線と初回立ち上げ

### ZMPT101B モジュール（J2）

J2 のピン順は **1 = VCC(5V)、2 = OUT、3 = GND、4 = GND**（基板のシルクにも記載）。
一般的なモジュールのヘッダ（VCC / OUT / GND / GND）と同順なので 4P ストレートで結線できるが、
**手持ちモジュールのシルクで必ず確認**すること。モジュールは **5V 給電**
（搭載の LM358 は 3.3V では入力範囲・出力振幅が足りない）。モジュール出力（2.5V 中心）は基板上で
AC 結合し、VMID = 1.5V に再バイアスして MCP6002 で ×1.5 してから ADC CH0 に入る。

J2 の 5V は **F1（PTC、保持 100 mA / 遮断 300 mA）** を通して出している。基板の外へ出る 5V なので、
ケーブルの短絡で Pi の 5V を落とさないための保護（モジュールの消費は数 mA）。短絡すると F1 が
発熱して高抵抗になり、電流を約 0.1 A に絞る（短絡を取り除いて少し待つと戻る）。遮断するまでの
数 ms〜数百 ms は大きな電流が流れ得るので、**Pi の 5V が一瞬下がることまでは防げない**。

### ZMPT を I2S で取り込む（JP1、任意）

JP1 は PCM1808 の R ch（VINR）の入力元を選ぶはんだジャンパ。**既定は 1-2**（銅箔でつながっている）で、
VINR = AC-AC 系統（L ch と同じ。従来どおり）。**2-3** にすると、ZMPT 系統（MCP6002 の出力を 1k/10n で
フィルタし 1 µF で AC 結合したもの）が VINR に入り、acmon の `-zmpt-source i2s` で R ch を ZMPT 系統として
解析できる。

1. 電源を落とし、JP1 の 1-2 間の細い銅箔をカッターで切る（シルクの「AC」側。テスタで 1-2 が導通しないことを確認）。
2. 2-3 間をはんだで橋渡しする（シルクの「ZMPT」側）。
3. acmon を `-zmpt-source i2s -audio-channels 2 -audio-format S32_LE` で起動し、`-zmpt-i2s-cal` を
   リポジトリ直下 README の「校正」の手順で決める。

- **JP1 を 2-3 にしたら必ず `-audio-channels 2`**。1 ch で取り込むと `plughw` の 2 ch → 1 ch 変換で
  ZMPT 系統が L ch に混ざり得る。
- ZMPT 系統は MCP3208 CH0 にもつながったままなので、`-zmpt-source spi` に戻せばいつでも従来の取り込みに
  切り替えられる（そのときは `-audio-channels 1` でも 2 でもよい。2 なら R ch は使わない）。
- PCM1808 のフルスケール（2.8 Vpp）は MCP3208（3.0 V）より狭く、R16 と入力抵抗の分圧もあるので、
  上限は約 135 V（SPI は約 141 V）。

### 音声 ADC の設定（PCM1808 / I2S）

PCM1808 は I2S のクロックを出す側（MD1 = MD0 = H でマスタ 256 fs、12.288 MHz → fs = 48 kHz、
24 bit を 64 BCK/フレームで送る、FMT = L で I2S）。Pi はクロックを受ける側で、
PCM1808 の BCK → GPIO18（12 番）、LRCK → GPIO19（35 番）、DOUT → GPIO20（38 番）。

```ini
# /boot/firmware/config.txt
dtparam=spi=on
dtoverlay=ugreen-dabboard,card-name=acmon
```

再起動後、`arecord -l` に `acmon` が出ることを確認。acmon は次のフラグで起動する
（Go のコード変更は不要）。

```sh
-audio-device plughw:CARD=acmon -audio-format S32_LE -audio-rate 48000
```

- **`-audio-format S32_LE` 必須**。Pi の I2S はビット幅からフレーム長を決めるので、S16_LE / S24_LE
  では PCM1808 の 64 BCK/フレームと合わず、R ch の位置がずれる。
- `plughw` を使う。Pi の I2S は 2 ch 固定で、acmon は既定で 1 ch で取り込むため変換が要る。JP1 が既定（1-2）
  なら VINL と VINR に同じ信号が入るので、2 ch → 1 ch の変換が平均でも片側でも同じ値になる。
- サンプルレートは発振器で 48 kHz に決まり、Pi 側はそれを確かめない。`-audio-rate` を 48000 以外に
  するとエラーにならずに周波数軸がずれる（acmon の既定値は 48000）。
- `ugreen-dabboard` は本来 DAB 受信ボード用の overlay だが、中身は「ADC 側がクロックを出す
  I2S 録音」の汎用設定（simple-audio-card + dmic-codec、16/24/32 bit・任意のレート）。

### 立ち上げ手順

1. ZMPT・AC-AC を繋がずに HAT を Pi に挿して起動。TP1 = **3.000 V**（VREF）、
   TP2 = **1.50 V**（VMID）、C16 の両端（PCM1808 のアナログ電源）= **4.68 V**（4.54〜4.81 V）を
   テスタで確認（GND は TP6/TP7）。
2. 電源を落としてから ZMPT モジュールと AC-AC アダプタを配線（通電中の配線はしない）。
3. **ZMPT のゲイン合わせ**: 系統 100 Vrms のとき、TP3（モジュール出力）が **0.50 Vrms**（AC レンジ）、
   または TP4（ADC CH0）が **0.75 Vrms** になるようモジュールの半固定抵抗を回す。
   ADC 上限まで約 +41% の余裕（スウェル 107 V でもクリップしない）。
4. 音声系: TP5 が 9VAC 公称で約 0.43 Vrms（無負荷 13 Vrms で約 0.62 Vrms、さらに系統 +15% でも約 0.71 Vrms
   = 1.0 Vpk）。PCM1808 のフルスケールは VCC 4.68 V で 2.8 Vpp（0.99 Vrms）なので、最大でも約 72%。
5. ソフト側の校正はリポジトリ直下 README の「校正」（`-zmpt-cal`）の手順で行う。
   CH1 は VMID の監視用（バイアス異常の診断に使える）。
6. 音声系は上記「音声 ADC の設定」のフラグで起動する（`-audio-format S32_LE`）。
7. **5V 監視**: `-supply-channel 7` を付けて起動し、`acmon_supply_voltage_volts` を、J1 の 2 番ピン（5V）と
   TP6（GND）間のテスタ値と比べる。ずれていれば `-supply-divider` を `2.0 × テスタ値 ÷ 表示値` にする
   （MCP3208 の VREF = 3.000 V が前提。`-adc-vref` の既定値）。ZMPT を SPI で読んでいるときは 5V を
   8 周期に 1 回あわせて読むので、`acmon_buffer_overruns_total{source="zmpt"}` が `-supply-channel 7` なしの
   ときより増えないことも確かめる（増えるなら `-zmpt-rate` を下げる）。

## 再生成

```sh
python tools/build.py            # 回路図→照合→基板→自動配線→ERC→DRC→発注ファイル
python tools/build.py --no-route # 配線済み基板のまま検査と発注ファイル出力だけ
```

必要なもの:

- KiCad 10（`C:\Program Files\KiCad\10.0`、別の場所なら環境変数 `KICAD_BIN`）。基板生成と配線は
  KiCad 同梱の Python で動く（`build.py` が呼び分ける）。
- Java 17 以上と Freerouting v2.6.0 の jar（GitHub の freerouting/freerouting リリースから
  `freerouting-2.6.0.jar` を取得し `build/freerouting.jar` に置くか、環境変数 `FREEROUTING_JAR`。
  SHA-256 `a2929fe37767a71d119f52ac99a1615a9aa2b0538742fa514ddafd72a7785729`）。
- Windows でドキュメントフォルダのパスに日本語が入っていると kicad-cli が異常終了するため、
  `tools/kcli.py` が `KICAD_DOCUMENTS_HOME` を `build/kicad_docs` に向けて回避している。

自動配線の結果は実行環境によって変わり得る。再配線したら DRC だけでなく配線の目視確認もやり直すこと
（下の配線図 `fab/acmon-hat-layout-top.svg` / `-layout-bottom.svg` も再生成される）。

| 表面 | 裏面（裏から見た向き） |
|---|---|
| ![表面の配線図](fab/acmon-hat-layout-top.svg) | ![裏面の配線図](fab/acmon-hat-layout-bottom.svg) |

現在の `fab/` は 2026-12-06 の一括実行（配線 466 本・ビア 159 個、うち GND スティッチ 121 個）の出力。

回路を変えるときは `tools/design.py`（部品・接続）と `tools/expected_nets.py`（データシートから起こした
期待ネット）を両方直し、配置は `tools/pcb_layout.py` で調整する。
