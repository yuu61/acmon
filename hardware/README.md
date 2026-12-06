# acmon HAT（Raspberry Pi 4 用 AC100V 電源品質モニタ基板）

ZMPT101B モジュール → MCP3208 系統と、AC-AC アダプタ → USB サウンドカード系統の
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
| `acmon-hat/` | KiCad 10 プロジェクト（回路図・基板・設計ルール） |
| `tools/` | 上記をすべて生成するスクリプト（回路の正は `tools/design.py`） |

## 検証状況（正直な線引き）

**確認済み（机上・ツール上）**

- 回路図のネットリストを、データシートのピン番号から手書きした期待値
  （`tools/expected_nets.py`）と機械照合して完全一致（31 ネット、J1 未使用 24 ピン）。
- ERC 0 件。DRC 違反 0 / 未接続 0 / 回路図との差分 0（JLCPCB 2 層標準に余裕を持たせたルール:
  線幅 0.25 mm（電源 0.5 mm）、クリアランス 0.2 mm、ビア 0.6/0.3 mm、銅-基板端 0.4 mm）。
  意図的な緩和は 1 箇所のみ: J1 ピン 9（GND）の表面サーマルのスポーク数
  （`acmon-hat/acmon-hat.kicad_dru`、裏面ベタからも接続される THT ピン）。
- J1 のピン位置は KiCad 同梱 Raspberry Pi HAT テンプレートと一致（裏面実装のピンソケット）。
  端子台の電線口とジャックの差込口が基板左辺を向くことを 3D レンダーで確認。
- 部品の LCSC 番号・在庫は 2026-12-06 時点で確認（MCP3208 C16939 は在庫が少なめ。
  欠品時の代替: C626764 / C2979740）。

**未確認（発注・実機で確かめること）**

- 基板は未製造・実機未試験。回路の動作（レベル、ノイズ、ADC 読み値）は試作で確認が必要。
- **CPL の回転角は未検証**。下の「支払い前の必須確認」を必ず行うこと。
- ZMPT101B モジュールのピン順はモジュールにより違う可能性がある（下記「配線」参照）。
- AC-AC アダプタの無負荷電圧（13 Vrms 程度まで上振れし得る）は入手後に実測。

## JLCPCB への発注手順

1. **PCB**: `fab/acmon-hat-gerber.zip` をアップロード。層数 2、厚さ 1.6 mm、FR-4、表面処理・色は任意。
   基板サイズは自動認識（65 × 56 mm）。
2. **PCB Assembly** を有効化し、実装面 **Top**。
3. BOM に `fab/acmon-hat-bom-jlc.csv`、CPL に `fab/acmon-hat-cpl-jlc.csv` を指定。
   16 品目・36 点が JLC 実装になる。MCP3208 / REF3030 / MCP6002 / PJ-320D / 1206 の 1.8k などは
   Extended 部品なので、種類ごとの追加料金がかかる。
4. 部品照合画面で全品目が LCSC 番号どおりに割り当たったことを確認。
5. 配置プレビューで **支払い前の必須確認**（次節）を行い、ずれていれば画面上で回転・移動して直す。
   不安なら発注オプションの部品配置確認（JLC のエンジニアが配置画像を送ってくる）を付ける。

### 支払い前の必須確認（配置プレビュー）

CPL の回転角は KiCad の値に、一般的な補正（SOIC +270°、SOT-23 +180°。出典
[Fabrication-Toolkit の transformations.csv](https://github.com/bennymeg/Fabrication-Toolkit/blob/main/plugins/transformations.csv)）
を足したもの。補正値は資料によって食い違う（例: kicad-jlcpcb-tools の例示では SOT-23 が -90°）ため、
**プレビューでの目視が最終判断**。基板を部品面から見て（J1 の 40 ピンが上辺）次を確認する。

| 部品 | 正しい向き |
|---|---|
| U1 MCP3208（SOIC-16、横長） | ピン 1 マークが **左下**。ピン 1〜8 が下列、9〜16 が上列（上列が J1 側） |
| U3 MCP6002（SOIC-8、縦長） | ピン 1 マークが **左上**。ピン 1〜4 が左列 |
| U2 REF3030（SOT-23） | ピン 1・2 が **左側**、単独のピン 3 が右側（ピン 1 は左上） |
| D1〜D3（SOD-123） | カソード帯が **左側** |
| D4〜D6（SOD-123） | カソード帯が **右側** |
| J4 PJ-320D-4A | 差込口が **基板左辺**（外向き）、本体がパッドに重なる。座標はパッド群の中心で渡している |

## 手はんだ部品（JLC 実装外）

| Ref | 部品 | 備考 |
|---|---|---|
| J1 | 2×20 ピンソケット 2.54 mm（高さ 8.5 mm） | **裏面**に実装し、表面からはんだ付け。Pi の 40 ピンに挿さる |
| J2 | 1×4 ピンヘッダ 2.54 mm | ZMPT101B モジュール接続用 |
| J3 | 2P 端子台 5.08 mm（Phoenix MKDS 1,5/2-5,08 互換） | AC-AC アダプタ二次 9VAC 入力。電線口を基板外側へ |
| J5 | 1×7 ピンヘッダ（**未実装**） | MCP3208 CH2〜7 の拡張用 |
| — | M2.5 スペーサ 11 mm 前後 × 4 + ねじ | ピンソケットの実高さに合わせる |

外付けの機器: ZMPT101B モジュール、4P メス-メス ジャンパケーブル、AC-AC アダプタ（**AC 出力** 9VAC。
DC プラグを切るか DC ジャック変換で 2 線にして J3 へ）、USB サウンドカード（UCA222 等）と
3.5 mm ステレオ → RCA ケーブル（J4 は T と R に同じ信号を出す）。

### 機構上の注意

- テンプレートにあった DSI（ディスプレイ）・CSI（カメラ）フレキの切り欠きは廃止した。J3 が DSI 用
  切り欠きの位置にあるため、**このHATを付けると DSI/CSI フレキは通せない**。
- 裏面に突き出す THT のリードは短く切る。Pi 側の SoC にヒートシンクを付けている場合は高さを確認。
- ID EEPROM は載せていない（HAT 自動認識は不要な用途のため）。SPI は `dtparam=spi=on` で有効化する。

## 配線と初回立ち上げ

### ZMPT101B モジュール（J2）

J2 のピン順は **1 = VCC(5V)、2 = OUT、3 = GND、4 = GND**（基板のシルクにも記載）。
一般的なモジュールのヘッダ（VCC / OUT / GND / GND）と同順なので 4P ストレートで結線できるが、
**手持ちモジュールのシルクで必ず確認**すること。モジュールは **5V 給電**
（搭載の LM358 は 3.3V では入力範囲・出力振幅が足りない）。モジュール出力（2.5V 中心）は基板上で
AC 結合し、VMID = 1.5V に再バイアスして MCP6002 で ×1.5 してから ADC CH0 に入る。

### 立ち上げ手順

1. ZMPT・AC-AC を繋がずに HAT を Pi に挿して起動。TP1 = **3.000 V**（VREF）、
   TP2 = **1.50 V**（VMID）をテスタで確認（GND は TP6/TP7）。
2. 電源を落としてから ZMPT モジュールと AC-AC アダプタを配線（通電中の配線はしない）。
3. **ZMPT のゲイン合わせ**: 系統 100 Vrms のとき、TP3（モジュール出力）が **0.50 Vrms**（AC レンジ）、
   または TP4（ADC CH0）が **0.75 Vrms** になるようモジュールの半固定抵抗を回す。
   ADC 上限まで約 +41% の余裕（スウェル 107 V でもクリップしない）。
4. 音声系: TP5 が 9VAC 公称で約 0.47 Vrms（無負荷 13 Vrms で約 0.68 Vrms、さらに系統 +15% でも約 0.79 Vrms）。
5. ソフト側の校正はリポジトリ直下 README の「校正」（`-zmpt-cal`）の手順で行う。
   CH1 は VMID の監視用（バイアス異常の診断に使える）。
6. サウンドカード系統は **`-audio-format S16_LE`** で起動する（UCA222 は 16bit 機。既定の S32_LE だと
   フォーマット不一致で取り込みが再起動を繰り返す）。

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

自動配線の結果は実行環境によって変わり得る。再配線したら DRC だけでなく配線の目視確認もやり直すこと。
現在の `fab/` は 2026-12-06 の一括実行（配線 317 本・ビア 217 個、うち GND スティッチ 190 個）の出力。

回路を変えるときは `tools/design.py`（部品・接続）と `tools/expected_nets.py`（データシートから起こした
期待ネット）を両方直し、配置は `tools/pcb_layout.py` で調整する。
