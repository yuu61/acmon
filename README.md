# acmon — AC100V 電源品質モニタ

Raspberry Pi で商用電源（AC100V）の電圧品質を観測し、Prometheus 形式の `/metrics` を出す常駐 exporter と、
そのための測定基板。下流に負荷をつながない電圧プローブとして使う。Prometheus は直接 scrape し、Zabbix は
HTTP agent と Prometheus preprocessing で同じエンドポイントを読む。

![Pi・測定 HAT・電源基板を重ねた完成予想](hardware/fab/acmon-asm-3d.png)

- **測定**: 系統電圧を 2 系統で取り込む。ZMPT101B → MCP3208 で電圧 RMS・周波数・サグ/スウェル・停電を、
  9 V の絶縁トランス → 音声 ADC PCM1808 で THD・高調波・フリッカ・過渡を出す。
- **ハードウェア**: Raspberry Pi 4 Model B（2GB）に測定 HAT と電源基板を重ねる。Pi の電源は PoE+ から作り、
  AC100V は測定のためだけに電源基板に入れる。
- **状態**: 基板は未製造で、実機では試していない。

## ⚠️ 安全

- 電源基板は AC100V の充電部が露出する。樹脂筐体に収めてナイロンのスペーサ・ねじで固定し、通電中は一次側に触れない。
- 一次側と Pi の GND は直結しない。2 系統とも絶縁トランスを 1 段ずつ挟む。
- Pi の USB-C 電源や公式 PoE HAT と併用しない。

詳細は [ハードウェア設計.md](docs/ハードウェア設計.md) の §3「安全・絶縁設計」。

## 文書

| 文書 | 内容 |
|---|---|
| [docs/ソフトウェア設計.md](docs/ソフトウェア設計.md) | exporter の構成、解析、メトリクス、フラグ |
| [docs/ハードウェア設計.md](docs/ハードウェア設計.md) | 測定 HAT・電源基板の設計、絶縁、検証の状況、未確認事項 |
| [docs/製造と組立.md](docs/製造と組立.md) | 基板の発注、手はんだ、組立、立ち上げ |
| [docs/運用.md](docs/運用.md) | ビルド、Pi の設定、校正、起動、Prometheus・Zabbix |
| [hardware/README.md](hardware/README.md) | 基板データの生成と検査 |

## 使い方

```sh
make      # lint・テストを通してから Pi 4/5（arm64）用を作る → bin/acmon-linux-arm64
```

Pi で SPI と I2S を有効にし、校正係数を実測で決めてから起動する（[運用.md](docs/運用.md)）。

```sh
./acmon -zmpt-cal <校正係数> -audio-device plughw:CARD=acmon -audio-format S32_LE -supply-channel 7 -vmid-channel 1
curl -s localhost:9100/metrics
```

## 校正

`-zmpt-cal`（`-zmpt-source i2s` のときは `-zmpt-i2s-cal`）が未設定だと `voltage_rms` は 0 になり、サグ/スウェル/停電も
判定しない。手順は [運用.md](docs/運用.md) の §3「校正」。
