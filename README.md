# acmon — AC100V 電源品質モニタ exporter

Raspberry Pi で商用電源（AC100V）の **電圧品質だけ** を観測し、Prometheus 形式の
`/metrics` を1本生やす常駐 exporter。下流に負荷を繋がない「電圧プローブ」用途。
Prometheus は直接 scrape、Zabbix は HTTP agent + Prometheus preprocessing で同じ
エンドポイントを食える。

2系統のフロントエンドを独立に走らせ、各値に `source` ラベルを付けて同居させる。

| source | フロントエンド | 主担当メトリクス |
|---|---|---|
| `zmpt` | ZMPT101B → MCP3208 (12bit SAR) + 精密VREF | `voltage_rms` / `frequency` / `crest_factor` / `sag`・`swell` |
| `soundcard` | 降圧トランス二次 → USBサウンドカード (ALSA) | `thd` / `harmonic_ratio{order}` / `noise_floor` / `flicker_pst` / `transient` |

周波数は両系統で出せるが二重計上を避けるため **ZMPT を正** とし、`frequency_*` は
`source="zmpt"` のみ出力する。

Pi HAT 版では、ZMPT 系統を MCP3208 の代わりに音声 ADC（PCM1808）の R ch から取り込むこともできる
（`-zmpt-source i2s`、下記「ZMPT を I2S で取り込む」）。どちらで取り込んでも `source="zmpt"` で出す。
また MCP3208 の空きチャンネルで **Pi の 5V** を監視できる（`-supply-channel 7`）。
HAT 版は測定 HAT と電源基板の 2 枚を Pi に重ねる構成で、電源基板が Pi の LAN 端子に来た PoE（PoE+、
Pi の J14 経由）から Pi の 5V も作る。AC100V は測定のためだけに電源基板に入れる
（[hardware/README.md](hardware/README.md)）。

---

## ⚠️ 安全（最優先）

- 一次側（AC100V）と Pi の GND を **絶対に直結しない**。両系統とも絶縁トランスを介す。
- ZMPT101B は内部にトランスを内蔵。サウンドカード系統は **別個の降圧トランス**で取り、
  各系統の絶縁を独立させる（トランス2個構成が最も素直で安全マージンも高い）。
- 西日本（神戸）は **60Hz**。本exporterは検出周波数が 55Hz 未満なら自動で 50Hz 基準に切替。
- 通電状態での配線・調整は行わない。
- HAT 版の **電源基板は AC100V の充電部が基板上に露出する**。筐体・固定・初回通電の手順は
  [hardware/README.md](hardware/README.md) の「安全」を必ず読むこと。

---

## 配線

### ZMPT101B → MCP3208

基板化した構成（電源基板の ZMPT101B 単体 → 測定 HAT の再バイアス・増幅・VREF・MCP3208）は
[hardware/README.md](hardware/README.md) を参照。発注ファイル・配線・初回立ち上げ手順もそこにある。
電源基板では ZMPT101B の一次に 29.4kΩ×2 を直列にし、負担抵抗 100Ω の両端（100V RMS で 0.170V RMS）を
HAT に送る。HAT は AC 結合して 1.5V に再バイアスし ×4.4 で ADC に入れる（ADC 入力 0.748V RMS、
ピークは 1.5±1.06V で 0〜3V に収まり、上限まで約 +40% の余裕）。半固定抵抗は無く、`-zmpt-cal` で校正する。

HAT を使わずに ZMPT101B モジュールで組む場合、モジュールは **5V 給電**（搭載 LM358 は 3.3V では振幅が
足りない）。出力（2.5V 中心）を AC 結合して 1.5V に再バイアスし ×1.5 で ADC に入れ、モジュールの半固定抵抗で
「100V RMS → モジュール出力 0.50V RMS → ADC 入力 0.75V RMS（1.5V 中心）」に合わせる。

MCP3208（DIP-16 / SOIC-16 共通ピン番号）の結線:

| MCP3208 | 接続先 |
|---|---|
| VDD (16) | 3.3V |
| VREF (15) | **精密リファレンス**（REF3030 = 3.0V 推奨。Pi の 3.3V は使わない） |
| AGND (14) | GND |
| CLK (13) | SPI0 SCLK (GPIO11 / pin23) |
| Dout (12) | SPI0 MISO (GPIO9 / pin21) |
| Din (11) | SPI0 MOSI (GPIO10 / pin19) |
| CS (10) | SPI0 CE0 (GPIO8 / pin24) |
| DGND (9) | GND |
| CH0 (1) | ZMPT 出力（再バイアス・増幅済み） |
| CH1 (2) | VMID 監視（HAT のみ。バイアス健全性の診断用） |
| CH7 (8) | Pi の 5V 監視（HAT のみ。5V を 10k/10k で 1/2 に分圧） |

> **精度を律速するのは VREF の安定性**であってビット数ではない。Pi の 3.3V レールは
> スイッチングで数十mV泳ぐので、ここに REF3030 / MCP1501 / ADR4540 等を奢ること。
> これで校正後 0.1% 級が現実的。

`raspi-config` か `/boot/firmware/config.txt` の `dtparam=spi=on` で SPI を有効化し、
`/dev/spidev0.0` を確認。

### 降圧トランス二次 → USBサウンドカード

二次側を分圧 + AC結合してサウンドカードの **ライン入力**（マイク入力は不可、AGCと
過大ゲインで歪む）へ。入力がフルスケールの 50〜70% に収まるよう分圧比を調整。
`arecord -l` でデバイス名（例 `hw:1,0`）を確認。

> Pi HAT 版（[hardware/](hardware/README.md)）は USB サウンドカードの代わりに基板上の
> 音声 ADC（PCM1808、I2S）で取り込む。設定と起動フラグ（`-audio-format S32_LE` 必須）は
> [hardware/README.md](hardware/README.md) を参照。

---

## ビルド

ピュア Go（cgo 不要）。任意のマシンから単一バイナリにクロスコンパイルできる。

```sh
go mod tidy

# Pi 4 / Pi 5（64bit OS）
CGO_ENABLED=0 GOOS=linux GOARCH=arm64 go build -ldflags="-s -w" -o acmon ./cmd/acmon

# Pi（32bit OS）/ Zero 2W（32bit）
CGO_ENABLED=0 GOOS=linux GOARCH=arm GOARM=7 go build -ldflags="-s -w" -o acmon ./cmd/acmon
```

ランタイム依存: サウンドカード系統を使う場合 Pi 側に **alsa-utils**（`arecord`）が必要。

```sh
sudo apt-get install -y alsa-utils
```

---

## 校正（voltage_rms を使うなら必須）

`voltage_rms = RMSカウント × zmpt-cal`。係数 `-zmpt-cal` を実測で求める。

1. 係数 1.0 で起動: `./acmon -zmpt-cal 1.0 -enable-soundcard=false`
2. `curl -s localhost:9100/metrics | grep voltage_rms` で表示値 R（= RMSカウント）を読む。
3. 同時に較正済みマルチメータで実際の系統電圧 V を測る。
4. `zmpt-cal = V / R` を本番フラグに設定。

未校正（`-zmpt-cal` 未設定）だと `voltage_rms` は 0 になり、サグ/スウェル判定も無効化される
（誤検出防止）。起動時に WARNING を出す。

`-zmpt-source i2s` のときは係数が別で、**`-zmpt-i2s-cal`**（RMS をフルスケール比で数えた値 1 あたりの
系統電圧）を同じ手順で決める（手順 1 を `-zmpt-i2s-cal 1.0 -zmpt-source i2s -audio-channels 2` に読み替え）。
HAT の設計値（100 Vrms で ADC 入力 0.748 Vrms、R16 1k と PCM1808 の入力抵抗 60k の分圧で 0.736 Vrms、
フルスケール 2.74 Vpp）なら約 187 になる。PCM1808 のゲイン誤差（±6% 程度）や LDO の出力誤差があるので、
設計値のまま使わず実測で決める。

### ZMPT を I2S で取り込む（HAT、任意）

HAT のはんだジャンパ JP1 を 2-3 に替えると、ZMPT 系統の信号が PCM1808 の R ch に入る
（手順は [hardware/README.md](hardware/README.md)）。L ch は従来どおり AC-AC 系統で、`thd` などはそのまま出る。

```sh
./acmon -zmpt-source i2s -audio-channels 2 -audio-format S32_LE \
  -audio-device plughw:CARD=acmon -zmpt-i2s-cal 187 -supply-channel 7
```

| | `-zmpt-source spi`（既定） | `-zmpt-source i2s` |
|---|---|---|
| 電圧の基準 | REF2030（3.0 V、8 ppm/°C） | PCM1808 の電源（LDO 4.57 V）× PCM1808 のゲイン。温度による変化はデータシートに規定なし |
| サンプリング | Linux のタイマで約 8 kSPS（取りこぼしあり得る） | 12.288 MHz 発振器で 48 kSPS（発振器の公差の範囲で一定）。周波数の計算もサンプル番号から決めた時刻で行う |
| 折り返し防止 | RC（約 16 kHz）のみで、8 kSPS の折り返しは防げない | PCM1808 内蔵のデジタルフィルタ |
| CPU 負荷 | SPI を常時読む | `arecord` の取り込みに相乗り |
| 上限電圧 | 約 140 V | 約 132 V |
| `sample_rate_hertz{source="zmpt"}` | 実測のレート | 常に公称値（`-audio-rate`）。取りこぼしは arecord の再起動として `buffer_overruns_total` に出る |

**電圧の絶対精度は SPI（REF2030）の方が上**なので既定は `spi` のまま。I2S は周波数・波形の時間精度を
重視する場合の選択肢。I2S のときも 5V 監視は MCP3208 で動く。I2S のとき ZMPT 系統は `arecord` に
相乗りするので、`arecord` が止まると（再起動を繰り返している間）ZMPT 系統の値も更新されない
（`last_sample_timestamp_seconds{source="zmpt"}` で検知できる）。

---

## 起動例

```sh
./acmon \
  -listen :9100 \
  -spi-port /dev/spidev0.0 -adc-channel 0 \
  -zmpt-rate 8000 -zmpt-cal 0.0732 \
  -sag-volts 95 -swell-volts 107 \
  -audio-device hw:1,0 -audio-rate 48000 -audio-format S16_LE -fft-size 8192
```

`-audio-format` はサウンドカードが対応する形式に合わせる。UCA222 など 16bit 機は **S16_LE 必須**
（既定値 S32_LE のままだとフォーマット不一致で取り込みが再起動を繰り返す）。

主なフラグ（`-h` で全件）:

| フラグ | 既定 | 説明 |
|---|---|---|
| `-listen` | `:9100` | `/metrics` の待受 |
| `-enable-zmpt` / `-enable-soundcard` | true | 各系統の有効化（片系統テストに） |
| `-zmpt-source` | spi | ZMPT 系統の取り込み元: `spi`（MCP3208）/ `i2s`（PCM1808 の R ch、HAT の JP1 = 2-3） |
| `-zmpt-rate` | 8000 | ZMPT 目標サンプルレート[SPS]（`spi` のとき） |
| `-zmpt-cal` / `-zmpt-i2s-cal` | 0 | 校正係数（上記手順で決定。`spi` / `i2s` で別） |
| `-sag-volts` / `-swell-volts` | 95 / 107 | サグ/スウェル閾値[V] |
| `-audio-device` | default | `arecord -D` のデバイス |
| `-audio-channels` | 1 | `arecord -c`。2 なら L をスペクトル解析、R を（`-zmpt-source i2s` のとき）ZMPT 系統に使う |
| `-fft-size` | 8192 | FFTサイズ（2のべき乗） |
| `-transient-k` | 1.6 | 期待ピークの何倍を過渡とみなすか |
| `-pst-gain` | 50 | 簡易フリッカ指標のスケール（現場調整） |
| `-supply-channel` | -1 | Pi の 5V 監視に使う MCP3208 のチャンネル（HAT は 7、-1 で無効） |
| `-supply-divider` / `-adc-vref` | 2.0 / 3.0 | 5V 監視の分圧比と MCP3208 の VREF[V]（分圧比はテスタとの比較で校正） |
| `-supply-min-volts` | 4.8 | これを下回ったら `supply_undervoltage_events_total` を +1（0.05 V 上回るまで再計数しない） |

フラグの組み合わせは起動時に検査し、矛盾（例: `-zmpt-source i2s` なのに `-audio-channels 1`）
があれば起動しない。

CPU負荷は連続FFTが支配的。Pi 4/5 なら両系統同時で余裕。Zero 2W で苦しければ
`acmon_buffer_overruns_total` を見ながら `-fft-size` か `-zmpt-rate` を下げる。

---

## systemd

`/etc/systemd/system/acmon.service`:

```ini
[Unit]
Description=acmon power quality exporter
After=network.target sound.target

[Service]
ExecStart=/usr/local/bin/acmon -zmpt-cal 0.0732 -audio-device hw:1,0 -audio-format S16_LE
Restart=always
RestartSec=2
# SPI/audio アクセスのためグループを付与
SupplementaryGroups=spi audio
User=acmon

[Install]
WantedBy=multi-user.target
```

```sh
sudo useradd -r -s /usr/sbin/nologin acmon
sudo systemctl enable --now acmon
```

---

## Prometheus

```yaml
scrape_configs:
  - job_name: acmon
    scrape_interval: 15s
    static_configs:
      - targets: ['pi-acmon.lan:9100']
```

staleness 検出（サンプリング停止＝古い値を返し続ける事故の検知）:

```promql
time() - acmon_last_sample_timestamp_seconds > 60
```

---

## Zabbix（同じ /metrics を使う）

Zabbix は Prometheus preprocessing 内蔵。**master item で1回 fetch → dependent item に分配**。

### 1. master item

- タイプ: HTTP agent
- URL: `http://pi-acmon.lan:9100/metrics`
- 更新間隔: 15s
- 履歴保存: 0（生テキストは保持不要）

### 2. dependent item（各値）

master を親に、preprocessing 1ステップ **Prometheus pattern**:

| item | パターン |
|---|---|
| 電圧RMS | `acmon_voltage_rms_volts{source="zmpt"}` |
| 周波数 | `acmon_frequency_hertz` |
| THD | `acmon_thd_ratio` |
| 5次高調波 | `acmon_harmonic_ratio{order="5"}` |
| サグ累計 | `acmon_sag_events_total` |

サグ/スウェル/過渡は counter なので、トリガで `change()` / `last()-prev` を見て
「scrape 間で発生したか」を判定する。

### 3. 高調波の LLD（次数を自動展開）

- discovery rule: master 依存、preprocessing **Prometheus to JSON**、パターン `acmon_harmonic_ratio`
- LLD マクロ: `{#ORDER}` ← JSONPath `$.labels.order`
- item プロトタイプ: preprocessing **Prometheus pattern** `acmon_harmonic_ratio{order="{#ORDER}"}`

これで scrape あたり HTTP は1回、Zabbix 側は任意個に展開できる。

---

## メトリクス一覧

```
# gauge
acmon_voltage_rms_volts{source="zmpt"}
acmon_crest_factor{source="zmpt"}
acmon_frequency_hertz{source="zmpt"}
acmon_frequency_deviation_hertz{source="zmpt"}
acmon_thd_ratio{source="soundcard"}
acmon_harmonic_ratio{source="soundcard",order="3|5|7|9|11|13|15"}
acmon_noise_floor_dbfs{source="soundcard"}
acmon_flicker_pst{source="soundcard"}        # 簡易指標（IEC 61000-4-15 正式版ではない）
acmon_sample_rate_hertz{source="..."}
acmon_supply_voltage_volts                   # Pi の 5V、約 1 秒平均（-supply-channel 指定時）

# counter
acmon_sag_events_total{source="zmpt"}
acmon_swell_events_total{source="zmpt"}
acmon_transient_events_total{source="soundcard"}
acmon_buffer_overruns_total{source="..."}
acmon_supply_undervoltage_events_total       # 5V が -supply-min-volts を下回った回数

# health
acmon_last_sample_timestamp_seconds{source="..."}   # source="supply" は 5V 監視
acmon_cpu_temp_celsius
```

---

## 設計上の注記

- `min`/`max`・最悪値は持たない。トレンド集約は Zabbix/Prometheus 側（`min_over_time` 等）に委ねる。
  scrape 間の瞬間異常は **イベントカウンタ**側で保持する設計。
- `flicker_pst` は基本波振幅の相対変動から作る**近似指標**で、IEC 61000-4-15 の重み付け
  フィルタ・分類器は実装していない。傾向監視用。`-pst-gain` で現場スケール調整。
- ノイズ床は AC結合・窓・FFT 正規化に依存する相対値（フルスケール正弦波 ≒ 0 dBFS）。
- 生波形・全FFTビンは `/metrics` に載せない（TSDB 肥大化回避）。必要なら別経路で。
- 5V 監視は約 1 kSPS で読み、1 秒平均を gauge に、瞬間的な低下はイベントカウンタに残す
  （scrape 間の数 ms の落ち込みも数えられる）。HAT では LDO の入力（フェライトビーズの後）を測るので、
  Pi の 5V より数 mV 低い。
```
