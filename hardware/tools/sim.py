"""回路シミュレーション（KiCad 同梱の ngspice）でアナログ部の設計値を確かめる。

受動部品（R / C / BAV99）は design.py の部品表から作るので、値を変えれば結果も
変わる。IC と基板の外のもの（Pi を含む）は次の簡易モデルに置き換えるので、確かめ
られるのはこのモデルの範囲だけ。理想値の項目のほかに、振れ幅（Pi から来る電源の
範囲と部品の許容差）で取りうる範囲を別の項目として出す（tolerance_checks・pi_checks・
halt_checks）。範囲の項目は、端の値をデータシートの定格と既存のしきい値（スウェルの
107 V、-supply-min-volts の 4.8 V）とだけ比べて合否を付け、それ以外は参考にする。

理想値（括弧内は振れ幅と出典。「仮定」はデータシートに値が無いもの）:
- +3V3（Pi 4 の PMIC）: 3.3 V（±2%。MxL7704 の出力精度。基板 Rev 1.5 以降の DA9090 は
  仕様が公表されていないので仮定。リップルは振幅が公表されていないので 10 mV を
  仮定し、REF2030・MCP6002・MCP3208 の電源除去で読みに出る大きさを見る（下の雑音と
  電源のリップル）。REF2030 の電源除去の図は VIN 5 V・2.5 V 出力の条件なので、入力の
  余裕が 0.3 V 前後のこの基板では目安）。
  3.3V だけ切れて 5V が残る状態（EEPROM の POWER_OFF_ON_HALT=1。既定は 0）も別に見る
- +5V（電源基板から）: 5.05 V（振れ幅は PoE の計算で出す HAT の J1 の範囲）
- REF2030: 3.000 V の理想電源（±0.05%、8 ppm/°C を 25〜85 °C に当てはめる）
- LDO（U5）: 分圧で決まる 4.574 V の理想電源（VFB ±1%、R14・R15 の許容差）
- MCP6002: 利得帯域幅 1 MHz（typ）・DC 利得 112 dB の 1 次遅れ。出力は電源から 25 mV で
  飽和（DS20001733L の VDD 5.5 V での規定）。オフセットはモデルに入れない（±4.5 mV に
  CMRR の分を足して範囲で見る）
- PCM1808 の VINL / VINR: 60 kΩ（typ。ばらつきは公表されていない）で内部の 0.5 VCC へ。
  入力保護のダイオード（VCC と AGND へ）は特性が公表されていないので一般的な値
  （ESD_PARAMS）。ゲイン誤差（±6%）は範囲で見る
- MCP3208: 入力モデル（DS21298E 図 4-1: CPIN 7 pF、RSS 1 kΩ、CSAMPLE 20 pF、
  取り込み 1.5 クロック）と入力保護（VDD と VSS へ。特性は公表されていないので
  ESD_PARAMS）
- BAV99（1N4148 相当 2 個直列）: 1 個ずつ 1N4148W のモデル（VF の表・図と突き合わせる
  項目つき）。中点のピン 3 は基板では使わないので内部の節点にする
- ZMPT101B（電源基板 design_pwr.py）: 一次電流 = 系統電圧 / 直列抵抗（R1 + R2）が
  巻数比 1:1 で二次へ流れ、負担抵抗（R3）に電圧を作る。その等価回路（正弦波源 +
  直列の負担抵抗）と、負担抵抗に並列の C11（理想のコンデンサ）。一次巻線の抵抗、
  比誤差・位相誤差、励磁電流は入れない（-zmpt-cal で校正する分）
- 9VAC（電源基板の測定用トランス Block AVB の二次）: 理想の正弦波源
- PoE: 公称 48 V の DC 入力を整流して定電力負荷へ供給し、5V 側は調整済み TP3 の
  電圧範囲を与えて配線・接点・Q1 の降下を調べる。Pi は理想の電流源（0.6 → 3.0 → 0 A）
- 抵抗: 部品表の値（許容差は部品表の説明の ±1%・±0.1% を範囲で見る）

雑音と電源のリップル（noise_checks・ripple_checks・alias_checks。雑音のモデルを
データシートの表と突き合わせる 2 項目のほかは参考）:
- 抵抗とダイオードの熱雑音・ショット雑音は ngspice の雑音解析（直流の動作点で線形化）
- MCP6002 の入力換算雑音（白色 24 nV/√Hz、1/f の角 350 Hz。図 2-12 に合わせ、表の
  1 kHz と 0.1〜10 Hz の値と突き合わせる）と REF2030 の雑音（図 6-35）は、そこに振幅 1
  の源を入れた交流解析の利得に密度を掛けて積分する。PCM1808 自身の雑音は SNR から
- 電源のリップルは振幅を仮定し、データシートの電源除去の図（MCP6002・MCP3208・
  TLV758P・REF2030）の読み取りで減らす。図の条件はこの基板と違うので目安

接地（PE）の影響（earth_checks。モデルを手計算と突き合わせる 1 項目のほかは参考）:
- 2 次側の GND（節点 0）を J7 で PE に落とすと、T1・T2 の巻線間の容量に対地の電圧が
  かかり、その電流が測定系の二次を通る。容量はデータシートに無いので、EARTH_C を目盛りに
  した感度と、基準に届く容量・対地電圧で出す。容量は影響が最大になる端に集中させ、
  L・N の入れ替わりも含めた最大を取る（巻線に分布する実際の値はこれより小さい）。
  比べる相手は容量が 0 の理想で、出るのは PE に起因する分の上限（PE をつながない
  ときの GND の対地電圧は、PSE・LAN 側の接地で変わるので計算しない）

入っていないもの: IC の内部、LDO・REF2030 の安定性、PTC の遮断、配線間の結合
（デジタル信号・クロックからの飛び込み）、GND の電流の経路（Pi の 3 A の戻り、PE の
ループの電流）、
トランス（Block AVB・ZMPT101B）の漏れ磁束、ZMPT101B の周波数特性、Pi の 5V 側の容量と
Ag5405 の負荷過渡応答（データが無い。実測する）、PCM1808 の電源除去（規定が無い）、
LDO の雑音、I2S・SPI のデジタル側。

使い方: python sim.py   （結果の表を出し、不合格があれば終了コード 1）
"""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass, replace
from itertools import pairwise, permutations, product
from typing import TYPE_CHECKING

import design
import design_pwr
import spice

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from domain.circuit import Part

HAT_DESIGN = design.DESIGN
PWR_DESIGN = design_pwr.DESIGN

# ---------------------------------------------------------------------------
# 電源と IC のモデル
# ---------------------------------------------------------------------------
V3V3 = 3.3
V5 = 5.05  # 40 ピンの 5V（シミュレーションの代表値。電源基板の Ag5405 は 4.75〜5.25 V）
VREF = 3.0  # REF2030
LDO_VFB = 0.55  # TLV758P の FB 電圧
OPAMP_GBW = 1e6
OPAMP_AOL = 10 ** (112 / 20)
OPAMP_SWING = 0.025  # 出力が届く電源からの距離
OPAMP_VCM_MARGIN = 0.3  # 同相入力範囲は電源の 0.3 V 外まで
PCM_RIN = 60e3
PCM_FS_PP = 0.6  # フルスケール = 0.6 × VCC（Vpp）
ADC_CPIN = 7e-12
ADC_RSS = 1e3
ADC_CSAMPLE = 20e-12
ADC_SAMPLE_CLOCKS = 1.5
ADC_LSB = VREF / 4096
# クランプの BAV99 の 1 個ぶん。Diodes Inc の BAV99（DS12007）は VF の表（最大値）が
# 1N4148W（DS30086）と同じで、順方向の図も同じ形なので 1N4148W のモデルを使う。
# IS / N / RS は LTspice 同梱の 1N4148 の値。実装する Nexperia 品（BAV99,215）の
# データシートは取得できなかったので、次と突き合わせる（diode_checks）。
# - Diodes Inc DS30086（1N4148W）: VF の表（最大値、1〜150 mA）と図 2（代表特性、
#   1 mA 以上）
# - onsemi 1N914/1N4148（旧 Fairchild）: 図 3（25 °C、1〜100 µA）と図 6（温度、10 µA）
# クランプが働くのは 1 段 0.2〜0.33 V の µA 域。25 °C は両方に合うが、温度係数は 1 本の
# モデルで両方に合わせられない（図 6 は 10 µA で -1.4 mV/°C、図 2 は 1 mA で 150 °C まで
# 平均 -1.8 mV/°C）。EG の既定は同じ品番の図 2 に合わせた 1.0 とし、図 6 に合わせた 0.71
# （温度でひずみが増えにくい側）と SPICE 既定の 1.11（増えやすい側）を感度として並べる。
# CJO は DS30086 図 4 の 0 V の値
DIODE_IS = 2.52e-9
DIODE_EG = 1.0
DIODE_EG_RANGE = (0.71, 1.11)
DIODE_RS = 0.568
DIODE_PARAMS = "N=1.752 CJO=0.8p M=0.1 BV=100 IBV=100u"
# VF が表の最大（1〜150 mA）に近い個体。サージのときにクランプの電圧が高くなる、
# 保護の悲観側（IS を下げ RS を上げて合わせた。diode_checks で表と突き合わせる）
DIODE_HV_IS = 1.27e-10
DIODE_HV_RS = 2.06
DS_VF_MAX = ((1e-3, 0.715), (10e-3, 0.855), (50e-3, 1.0), (150e-3, 1.25))
DS_VF_1MA = ((25.0, 0.59), (75.0, 0.52), (150.0, 0.37))  # DS30086 図 2 の目分量
DS_VF_UA = ((1e-6, 0.273), (10e-6, 0.387), (100e-6, 0.502))  # onsemi 図 3（25 °C）
DS_VF_10UA_65C = 0.325  # onsemi 図 6
DS_VF_READ_TOL = 0.03

# acmon の既定値（internal/config.go）
SPI_HZ = 1_000_000
ZMPT_RATE = 8000
SUPPLY_HZ = 1000
ZMPT_WINDOW = 0.2
SUPPLY_MIN = 4.8
SUPPLY_DIVIDER = 2.0

# 設計の目標（design.py のメモ・docs/ハードウェア設計.md の値）
LINE_V = 100.0
ZMPT_GAIN = 4.4  # 1 + 68k/20k
# ZMPT101B（Zeming のデータシート）: 定格の入出力電流 2 mA、直線性 0.2% 以内は
# 定格の 20〜120%（いずれも負担抵抗 100 Ω のとき）
ZMPT_RATED = 2e-3
ZMPT_LINEAR = (0.2, 1.2)
PI_UNDERVOLT = 4.63  # Pi の低電圧警告（閾値の中心。公式文書では ±5%）
# (Vrms, 設計メモの AUDIO_OUT（C14 の後ろ）のレベル)。9 V は巻線の定格。
# 上限の 13 V × 1.15 は前の版（AC-AC アダプタ、無負荷 13 V 程度）のもので、
# Block AVB の推定（100 V で最大約 11.4 V、系統 +15% で 13.1 V）はその内側
ACAC_INPUTS = ((9.0, 0.43), (13.0, None), (13.0 * 1.15, 0.71))
LEVEL_NET = "AUDIO_OUT"
TEMPS = (25.0, 40.0, 60.0, 85.0)  # 40 °C 以上はケースに入れた Pi の上を想定
SPI_MAX_V = 140.0
I2S_MAX_V = 132.0
I2S_CAL = 187.0
HARMONICS = 15  # acmon の THD は 2〜15 次

# 合否の基準（走らせる前に決めた値）
HARM_LIMIT = 0.05e-2  # 各次の追加分。IEC 61000-4-7 Class I の 0.05 % Unom を目安
FLOOR_LIMIT = HARM_LIMIT / 10
LEVEL_TOL = 0.02
FLAT_TOL = 0.01
GAIN_TOL = 0.01
LIMIT_TOL = 0.02
KICK_LIMIT = 0.05e-2
DIP_MUST = 2e-3  # docs/ソフトウェア設計.md §4.3 の「数 ms の落ち込みも残る」
# サージ: J3（9VAC 入力）に入る想定のパルス（立ち上がり 1 µs・立ち下がり 10 µs・
# 幅 50 µs）。±300 V で判定し、±1000 V は参考（ダイオードの電流が VF 表の範囲
# 150 mA を超え、モデルの外挿になる）。電源あり（Pi 動作中）と無し（Pi 停止中）の両方
SURGE_V = 300.0
SURGE_REF_V = 1000.0
SURGE_PULSE = "0.2m 1u 10u 50u 1"  # 遅れ、立ち上がり、立ち下がり、幅、周期
SURGE_STEP = 0.2e-6
SURGE_STOP = 1e-3
PCM_IIN_MAX = 10e-3  # PCM1808 の絶対最大定格（電源以外のピンの入力電流 ±10 mA）
C14_RATING = 25.0  # C14（CL21A475KAQNNNE）の定格電圧
DIODE_IFSM = 1.0  # BAV99 の非繰り返しサージ電流（DS12007: 1 µs で 2 A、1 s で 1 A）
# PCM1808 の入力保護ダイオード（特性は公表されていない。流れる電流はほぼ R13 と
# クランプの電圧で決まり、このモデルにはよらない）
ESD_PARAMS = "IS=1e-14 N=1 RS=5"

# PoE+ の 5V（電源基板）。TP3 を 5.12 V に調整し、その ±30 mV（うち ±20 mV は Ag5405 の
# 典型リップル 40 mVp-p の振幅）を与えて、負荷変動時の下流の降下を見る
TP3_TARGET = 5.12
TP3_SPAN = 0.03
PI_LOAD_MAX = 3.0  # Pi 4 の推奨電源容量
HAT_LOAD = 0.1
# 電源基板の銅箔（外層 2 oz）と ESQ 接点込みの 85 °C の計算値 9.3 mΩ を 10 mΩ に
# 切り上げる（docs/ハードウェア設計.md §4.2）。
# HAT と Pi の接続は 1 接点 20 mΩ、5V 2 本、GND 8 本の並列で 12.5 mΩ
R_PWR = 0.010
R_HAT_PI = 0.0125
R_Q1_HOT = 0.0094 * 1.5  # Q1 の VGS 4.5 V・25 °C の最大値 × 高温の感度係数

# ---------------------------------------------------------------------------
# 振れ幅（理想値に対して、Pi から来る電源の範囲と部品の許容差で取りうる幅）
# ---------------------------------------------------------------------------
# Pi 4 の 3.3V: PMIC の出力精度。MxL7704（基板 Rev 1.4 まで）は負荷 10 mA〜全負荷で
# ±2%（MxL7704 データシート Rev 1B の VOUT Accuracy）。Rev 1.5 以降の DA9090 は仕様が
# 公表されていないので同じ ±2% を仮定する
V3V3_TOL = 0.02
# 3.3V のリップルの振幅（尖頭値）は公表されていない。伝わり方を見るための仮定の値
V3V3_RIPPLE = 10e-3
# REF2030 の VREF の電源除去（SBOS600F 図 6-20 の VREF の曲線の読み取り。条件は
# VIN 5 V・2.5 V 出力・CL 0 µF で、基板（VIN 3.3 V・3.0 V 出力・CL 1.1 µF）の条件の
# 曲線は無い）: (周波数 [Hz], PSRR [dB])
REF_PSRR = ((100.0, 67.0), (1e3, 51.0), (10e3, 47.0), (100e3, 31.0))
REF_ACCURACY = 0.05e-2  # 初期精度 ±0.05%（SBOS600F 6.5）
REF_TEMPCO = 8e-6  # 温度係数 8 ppm/°C 以下（同）。TEMPS の 25〜85 °C に当てはめる
REF_DROPOUT = 0.02  # 入力の下限は VREF + 20 mV（同 6.3）
# MCP6002 のオフセット: VCM = VSS で ±4.5 mV（DS20001733L）に、VCM 1.5 V での CMRR
# 60 dB（最小）の分を足す。ZMPT 系統は直流利得 1 なので CH0 の直流にそのまま出る
OPAMP_VOS = 4.5e-3 + VREF / 2 * 10 ** (-60 / 20)
OPAMP_IN_ABS = 1.0  # 入力の絶対最大定格は電源の 1.0 V 外まで（DS20001733L）
LDO_VFB_TOL = 0.01  # TLV758P の出力精度 ±1%（SBVS351D、-40〜85 °C）
# TLV758P のドロップアウトの上限 130 mV @ 500 mA（SBVS351D、VOUT 3.3〜5.5 V）を
# 抵抗とみなす
LDO_DROP_OHMS = 0.130 / 0.5
PCM_ICC_MAX = 11e-3  # PCM1808 のアナログ電源電流の最大（SLES177B 6.5）
PCM_VDD_MAX = 3.6  # PCM1808 の VDD の推奨範囲 2.7〜3.6 V の上限（同 6.3）
PCM_GAIN_ERR = 0.06  # PCM1808 のゲイン誤差 ±6%（最大、同 6.5）
FB1_DCR = 0.5  # FB1（GZ1608D601TF）の直流抵抗。データシートを確かめていない仮定の値
ADC_IN_ABS = 0.6  # MCP3208 の入力の絶対最大定格は VDD + 0.6 V まで（DS21298E）
# -swell-volts の既定（internal/cli/flags.go）。上限電圧は振れ幅の下限でもこれより
# 上に要る
SWELL_V = 107.0
TOLERANCE = re.compile(r"(\d+(?:\.\d+)?)%")

# ---------------------------------------------------------------------------
# 雑音と電源のリップル（参考。雑音のモデルだけデータシートの表と突き合わせる）
# ---------------------------------------------------------------------------
# MCP6002 の入力換算雑音: 白色 24 nV/√Hz と 1/f（角 350 Hz）。DS20001733L 図 2-12 の
# 読み取り（1 Hz 440、10 Hz 142、100 Hz 51、1 kHz 28、10 kHz 以上 24 nV/√Hz）に合わせた
OPAMP_EN_WHITE = 24e-9
OPAMP_EN_CORNER = 350.0
OPAMP_EN_1K = 28e-9  # 表の 1 kHz の値
OPAMP_EN_LF_PP = 6.1e-6  # 表の 0.1〜10 Hz の値（p-p）
PP_PER_RMS = 6.6  # 雑音の p-p を実効値の 6.6 倍とみなす（よく使われる換算）
NOISE_FIT_TOL = 0.1
# REF2030 の出力雑音の密度（SBOS600F 図 6-35 の CL = 0 µF の曲線の読み取り。基板の
# 1.1 µF では 1 kHz より上でこれより小さい。10 kHz より上は図に無いので入れない）:
# (周波数 [Hz], VREF に対する比 [1/√Hz])
REF_NOISE = (
    (1.0, 0.6e-6),
    (10.0, 0.34e-6),
    (100.0, 0.26e-6),
    (1e3, 0.16e-6),
    (2e3, 0.088e-6),
    (5e3, 0.033e-6),
    (1e4, 0.021e-6),
)
PCM_SNR_DB = 99.0  # PCM1808 の SNR（typ、A 特性。min は 95 dB。SLES177B 6.5）
PCM_SNR_BW = 20e3  # SNR を測る帯域（20 Hz〜20 kHz）
PCM_PASS = 0.454  # PCM1808 のデジタルフィルタの通過域（fs に対する比）
PCM_OSR = 64  # PCM1808 の変調器は 64 fs で動く
AUDIO_FS = 48000
MHZ = 1e6
HANN_ENBW = 1.5  # Hann 窓の等価雑音帯域幅（bin の数）
# acmon の高調波は中心と左右 1 bin のパワーの和（dsp.ClusterAmplitude）。bin の中心に
# ある正弦波は Hann 窓で左右に半分ずつ漏れるので、3 bin の和はパワーで 1 + 2 × 0.25 倍
CLUSTER_BINS = 3
HANN_CLUSTER_GAIN = 1.5
# acmon のノイズ床（internal/domain/spectrum）: 基本波・高調波と 10 Hz 以下を除いた
# bin の振幅（片側、2|X|/Σw。フルスケールの正弦波が 1）の中央値
FLOOR_LOW_CUT = 10.0
NOISE_LO = 1.0  # 雑音を積分する下限 [Hz]
NOISE_HI = 1e6  # MCP3208 は R5/C3 の上もすべて折り返すので、ここまで積分する
NOISE_PTS = 20  # 1 桁あたりの点数
# MCP6002 の電源除去（入力換算。図 2-10 の読み取り。図は 100 kHz まで）: (Hz, dB)
OPAMP_PSRR = ((100.0, 83.0), (1e3, 67.0), (1e4, 47.0), (1e5, 26.0))
# MCP3208 の電源除去（DS21298E 図 2-29 の読み取り。条件は VDD = VREF = 5 V で、
# VREF を REF2030 で分けたこの基板とは違う）: (Hz, dB)
ADC_PSR = ((1e3, 70.0), (1e4, 70.0), (1e5, 52.0), (1e6, 42.0), (1e7, 46.0))
RIPPLE_3V3_FREQS = (1e3, 1e4, 1e5)  # OP アンプの電源除去の図の範囲
# Pi 4 の 3.3V を作る MxL7704 のスイッチング周波数の範囲（データシート。Pi の設定は
# 公表されていない）
PMIC_FSW = (1.0e6, 2.1e6)
AG5405_RIPPLE_PP = 40e-3  # 最大負荷のリップルと雑音（typ、p-p。周波数は記載が無い）
RIPPLE_5V_FREQS = (1e5, 1e6)  # Ag5405 のスイッチング周波数の仮定
# TLV758P の電源除去（SBVS351D 図 5-27 の VIN 3.7 V、入出力差 0.4 V の曲線の読み取り。
# 条件は VOUT 3.3 V・250 mA で、この基板の 4.57 V・約 11 mA の曲線は無い）: (Hz, dB)
LDO_PSRR = ((1e3, 46.0), (1e4, 39.0), (1e5, 33.0), (5e5, 29.0), (1e6, 34.0))
ALIAS_FREQS = (5e3, 1e4, 2e4, 5e4, 1.5e5)  # 系統に乗る 2〜150 kHz の成分の例
# Bench.inject の値（交流解析で振幅 1 を入れる場所）
INJECT_OPAMP = "opamp"  # ZMPT 系統の OP アンプ（U3A）の + 入力に直列
INJECT_VREF = "vref"  # REF2030 の出力
INJECT_5V = "5v"  # 40 ピンの 5V

# ---------------------------------------------------------------------------
# 接地（PE）の影響（参考）
# ---------------------------------------------------------------------------
# 一次・二次間の容量。Zeming・Block のデータシートに値が無いので、感度を示す目盛りとして
# 使う（見積もりではない）
EARTH_C = 100e-12
EARTH_C_RANGE = (1e-12, 1e-7)  # 基準に届く容量を探す範囲
EARTH_CM_HARMONIC = 180.0  # N の対地電圧に多い 3 次（60 Hz のとき）
EARTH_CM_FREQS = (1e4, 1e5)  # L・N が PE に対してそろって動く雑音の周波数の例
# Block AVB 1,5/2/9 の 1 巻線分: 115 V → 9 V（無負荷は 1.39 倍）、短絡電圧 31.6%、
# 二次の定格 0.75 VA。二次から見た直列の抵抗は、短絡電圧がすべて抵抗分として出す
T1_PRIMARY = 115.0
T1_SECONDARY = 9.0
T1_NO_LOAD = 1.39
T1_OHMS = 0.316 * T1_SECONDARY**2 / 0.75

SOURCE = "VSTIM"
VALUE = re.compile(r"(\d+(?:\.\d+)?)([pnumkM]?)")
SCALE = {"": 1.0, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6}
IGNORED = ("Connector", "Mechanical:", "Oscillator:")
OPAMP_POWER_UNIT = 3


@dataclass(frozen=True)
class Result:
    """1 項目の結果。ok が None のものは参考値（合否なし）。"""

    item: str
    value: str
    limit: str
    ok: bool | None


@dataclass(frozen=True)
class Bench:
    """回路の条件。"""

    jp1: str = "12"  # 12 = AC-AC 系統（既定）/ 23 = ZMPT 系統
    diodes: bool = True
    diode_is: float = DIODE_IS
    diode_eg: float = DIODE_EG
    diode_rs: float = DIODE_RS
    powered: bool = True  # False = Pi が止まっている（電源はすべて 0 V）
    # False = 3.3V だけ切れて 5V が残る（Pi 4 の EEPROM で POWER_OFF_ON_HALT=1・
    # WAKE_ON_GPIO=0 にして halt したとき）
    rail_3v3: bool = True
    # 交流解析で振幅 1 を入れる場所（INJECT_*。空なら外から入れる信号 stimulus だけ）
    inject: str = ""
    temp: float = 25.0
    ramp: bool = False  # 電源を 0 V から 1 ms で立ち上げる
    v5: str = f"{V5}"
    # 台形法だと温度・入力によって過渡解析が終わらなくなる（9 Vrms・40 °C など）ので
    # Gear 法にする。abstol は 1e-13 や reltol 1e-7 にしても結果は変わらない
    options: str = "reltol=1e-6 abstol=1e-12 vntol=1e-9 method=gear"


@dataclass(frozen=True)
class Tol:
    """値と許容差（±0.01 なら 0.01）。"""

    value: float
    tol: float

    def at(self, sign: int) -> float:
        """許容差の sign 側（-1・0・+1）の値。"""
        return self.value * (1 + sign * self.tol)


@dataclass(frozen=True)
class Spread:
    """理想値と、振れ幅の組み合わせで取りうる範囲。"""

    nominal: float
    lo: float
    hi: float

    def text(self, fmt: str, unit: str = "") -> str:
        """「理想値（下限〜上限）」の文字列。"""
        n, lo, hi = (format(x, fmt) for x in (self.nominal, self.lo, self.hi))
        return f"{n}{unit}（{lo}〜{hi}{unit}）"


def spread(f: Callable[[Sequence[int]], float], n: int) -> Spread:
    """振れ幅 n 個を -1・0・+1 に振った全組み合わせでの f の範囲。

    f は振れの向き（0 が理想値）の列を受け取る。
    """
    values = [f(s) for s in product((-1, 0, 1), repeat=n)]
    return Spread(f((0,) * n), min(values), max(values))


# ---------------------------------------------------------------------------
# 部品表（design.py の DESIGN）→ SPICE の行
# ---------------------------------------------------------------------------
def node(net: str) -> str:
    """ネット名を SPICE の節点名にする（GND は 0、+ は P に）。"""
    return "0" if net == "GND" else net.replace("+", "P").lower()


def num(text: str) -> float:
    """部品の値（10k、4.7u など。M はメガ）を数値にする。"""
    m = VALUE.fullmatch(text)
    if m is None:
        msg = f"値を読めない: {text}"
        raise ValueError(msg)
    return float(m[1]) * SCALE[m[2]]


def part(ref: str, unit: int = 1) -> Part:
    """参照番号（とユニット）で部品を探す。"""
    return HAT_DESIGN.part(ref, unit)


def zmpt_amp() -> Part:
    """ZMPT 系統の非反転増幅の OP アンプ（U3A）。"""
    return part("U3")


def pwr_part(ref: str, lib_id: str = "Device:R") -> Part:
    """電源基板（design_pwr.py）の抵抗（lib_id を渡せばほかの部品）。"""
    for p in PWR_DESIGN.parts:
        if p.ref == ref and p.lib_id == lib_id:
            return p
    msg = f"電源基板に {lib_id} が無い: {ref}"
    raise KeyError(msg)


def pwr_ohms(ref: str) -> float:
    """電源基板（design_pwr.py）の抵抗の値。"""
    return num(pwr_part(ref).value)


def burden_cap() -> str:
    """ZMPT101B の負担抵抗 R3 と並列のコンデンサ（電源基板の C11）。"""
    farads = num(pwr_part("C11", "Device:C").value)
    return f"CBURDEN {node(zmpt_out())} 0 {farads:.6g}"


def tolerance(p: Part) -> Tol:
    """抵抗の値と、部品表の説明にある許容差。"""
    m = TOLERANCE.search(p.desc)
    if m is None:
        msg = f"{p.ref} の説明に許容差が無い: {p.desc}"
        raise ValueError(msg)
    return Tol(num(p.value), float(m[1]) / 100)


def zmpt_series() -> float:
    """ZMPT101B の一次側の直列抵抗（L 側と N 側の 1 本ずつ）。"""
    return pwr_ohms("R1") + pwr_ohms("R2")


def zmpt_vrms(line_v: float = LINE_V) -> float:
    """系統 line_v [Vrms] のときの負担抵抗の両端の電圧（HAT の J2 に来る）。"""
    return line_v / zmpt_series() * pwr_ohms("R3")


def per_volt() -> float:
    """系統 1 V（実効値）あたりの J2 の電圧の尖頭値。"""
    return zmpt_vrms(1.0) * math.sqrt(2)


def find(lib_id: str) -> Part:
    """lib_id で部品を 1 個探す。"""
    found = [p for p in HAT_DESIGN.parts if p.lib_id == lib_id]
    if len(found) != 1:
        msg = f"{lib_id} が {len(found)} 個ある"
        raise KeyError(msg)
    return found[0]


def two_pin(p: Part) -> tuple[str, str]:
    """2 端子部品の節点。"""
    return node(p.pins["1"]), node(p.pins["2"])


def resistor_part(a: str, b: str) -> Part:
    """ネット a・b の間の抵抗。"""
    for p in HAT_DESIGN.parts:
        if p.lib_id == "Device:R" and {p.pins["1"], p.pins["2"]} == {a, b}:
            return p
    msg = f"{a} と {b} の間に抵抗が無い"
    raise KeyError(msg)


def resistor_between(a: str, b: str) -> float:
    """ネット a・b の間の抵抗値。"""
    return num(resistor_part(a, b).value)


def ldo_out() -> float:
    """LDO（U5）の出力電圧（FB の分圧抵抗から）。"""
    u5 = find("Regulator_Linear:TLV75801PDBV")
    out, fb = u5.pins["OUT"], u5.pins["FB"]
    return LDO_VFB * (1 + resistor_between(out, fb) / resistor_between(fb, "GND"))


def rail(volts: float, bench: Bench) -> float:
    """電源の電圧（Pi が止まっている条件では 0 V）。"""
    return volts if bench.powered else 0.0


def rail_3v3(volts: float, bench: Bench) -> float:
    """3.3V とそこから作る電源の電圧（3.3V が無い条件では 0 V）。"""
    return volts if bench.powered and bench.rail_3v3 else 0.0


def supply(name: str, net: str, volts: float | str, bench: Bench) -> str:
    """電源 1 個（ramp のときは 0 V から 1 ms で立ち上げる）。"""
    if bench.ramp and not isinstance(volts, str):
        return f"V{name} {node(net)} 0 PWL(0 0 1m {volts})"
    return f"V{name} {node(net)} 0 {volts}"


def passive(p: Part, _bench: Bench) -> list[str]:
    """抵抗・コンデンサ。"""
    a, b = two_pin(p)
    return [f"{p.ref} {a} {b} {num(p.value):.6g}"]


def dual_diode(p: Part, bench: Bench) -> list[str]:
    """クランプの BAV99（2 個直列、diodes=False なら外す）。中点は内部の節点。"""
    if not bench.diodes:
        return []
    anode, cathode = two_pin(p)
    mid = f"{p.ref.lower()}_mid"
    return [f"{p.ref}A {anode} {mid} dclamp", f"{p.ref}B {mid} {cathode} dclamp"]


def opamp(p: Part, bench: Bench) -> list[str]:
    """MCP6002 の 1 ユニット（電源ユニットは opamp の端子に回す）。"""
    if p.unit == OPAMP_POWER_UNIT:
        return []
    pwr = part(p.ref, OPAMP_POWER_UNIT).pins
    plus, minus, out = (node(p.pins[k]) for k in ("+", "-", "~"))
    lines = []
    amp = zmpt_amp()
    if bench.inject == INJECT_OPAMP and (p.ref, p.unit) == (amp.ref, amp.unit):
        # 入力換算の雑音・電源除去を入れる 0 V の源（交流解析の振幅 1）
        lines.append(f"V{p.ref}{p.unit}N {plus}_n {plus} DC 0 AC 1")
        plus = f"{plus}_n"
    vdd, vss = node(pwr["V+"]), node(pwr["V-"])
    return [*lines, f"X{p.ref}{p.unit} {plus} {minus} {out} {vdd} {vss} mcp6002"]


def reference(p: Part, bench: Bench) -> list[str]:
    """REF2030 は理想電源。"""
    line = supply(p.ref, p.pins["Vref"], rail_3v3(VREF, bench), bench)
    return [line + (" AC 1" if bench.inject == INJECT_VREF else "")]


def ldo(p: Part, bench: Bench) -> list[str]:
    """LDO（U5）は理想電源。"""
    return [supply(p.ref, p.pins["OUT"], rail(ldo_out(), bench), bench)]


def audio_adc(p: Part, bench: Bench) -> list[str]:
    """PCM1808 の入力は 60 kΩ で内部の 0.5 VCC（VREF 端子）へ、と入力保護。

    入力保護のダイオードには電流計（0 V の電源 V<ref><pin>H / L）を直列に入れる。
    """
    ref, vcc = node(p.pins["VREF"]), node(p.pins["VCC"])
    lines = [supply(f"{p.ref}VREF", p.pins["VREF"], rail(ldo_out() / 2, bench), bench)]
    for pin in ("VINL", "VINR"):
        n = node(p.pins[pin])
        lines += [
            f"R{p.ref}{pin} {n} {ref} {PCM_RIN:.6g}",
            f"V{p.ref}{pin}H {n} {n}_esdh 0",
            f"D{p.ref}{pin}H {n}_esdh {vcc} desd",
            f"V{p.ref}{pin}L {n}_esdl {n} 0",
            f"D{p.ref}{pin}L 0 {n}_esdl desd",
        ]
    return lines


def adc(p: Part, _bench: Bench) -> list[str]:
    """MCP3208 の入力は CPIN と入力保護（取り込みは kick_ratio で別に扱う）。

    入力保護のダイオードには電流計（0 V の電源 V<ref><ch>H / L）を直列に入れる。
    """
    vdd = node(p.pins["Vdd"])
    lines = []
    for ch in (k for k in p.pins if k.startswith("CH")):
        n = node(p.pins[ch])
        lines += [
            f"C{p.ref}{ch} {n} 0 {ADC_CPIN:.6g}",
            f"V{p.ref}{ch}H {n} {n}_esdh 0",
            f"D{p.ref}{ch}H {n}_esdh {vdd} desd",
            f"V{p.ref}{ch}L {n}_esdl {n} 0",
            f"D{p.ref}{ch}L 0 {n}_esdl desd",
        ]
    return lines


def wire(p: Part, _bench: Bench) -> list[str]:
    """フェライトビーズと PTC は直流の経路としてだけ入れる。"""
    # ここで流れる電流では電圧降下は無視できる（部品の特性は対象外）
    a, b = two_pin(p)
    return [f"R{p.ref} {a} {b} 1m"]


def jumper(p: Part, bench: Bench) -> list[str]:
    """はんだジャンパはつないだ側を 1 mΩ に。"""
    a, b = (p.pins[k] for k in bench.jp1)
    return [f"R{p.ref} {node(a)} {node(b)} 1m"]


ELEMENTS: dict[str, Callable[[Part, Bench], list[str]]] = {
    "Device:R": passive,
    "Device:C": passive,
    "Diode:BAV99": dual_diode,
    "Amplifier_Operational:MCP6002-xSN": opamp,
    "acmon:REF2030": reference,
    "Regulator_Linear:TLV75801PDBV": ldo,
    "acmon:PCM1808": audio_adc,
    "Analog_ADC:MCP3208": adc,
    "Device:FerriteBead_Small": wire,
    "Device:Polyfuse_Small": wire,
    "Jumper:SolderJumper_3_Bridged12": jumper,
}


def models(bench: Bench) -> list[str]:
    """オプション・OP アンプ・ダイオードのモデル。"""
    cint = 1 / (2 * math.pi * OPAMP_GBW)
    return [
        f".options temp={bench.temp} rshunt=1e12 interp {bench.options}",
        ".subckt mcp6002 inp inn out vdd vss",
        "G1 0 n1 inp inn 1",
        f"R1 n1 0 {OPAMP_AOL:.6g}",
        f"C1 n1 0 {cint:.6g}",
        f"B1 out 0 V=max(min(V(n1), V(vdd)-{OPAMP_SWING}), V(vss)+{OPAMP_SWING})",
        ".ends",
        (
            f".model dclamp D(IS={bench.diode_is:.6g} EG={bench.diode_eg} "
            f"RS={bench.diode_rs} {DIODE_PARAMS})"
        ),
        f".model desd D({ESD_PARAMS})",
    ]


def board(bench: Bench, stimulus: Sequence[str]) -> list[str]:
    """基板全体の回路（電源と、外から入れる信号 stimulus を足したもの）。"""
    lines = ["acmon-hat", *models(bench)]
    for p in HAT_DESIGN.parts:
        if p.dnp or p.lib_id.startswith(IGNORED):
            continue
        if p.lib_id not in ELEMENTS:
            msg = f"{p.ref} {p.lib_id} のモデルが無い"
            raise KeyError(msg)
        lines += ELEMENTS[p.lib_id](p, bench)
    v5 = bench.v5 if bench.powered else "0"
    lines += [
        supply("P3V3", "+3V3", rail_3v3(V3V3, bench), bench),
        supply("P5V", "+5V", float(v5) if bench.ramp else v5, bench)
        + (" AC 1" if bench.inject == INJECT_5V else ""),
        *stimulus,
        ".end",
    ]
    return lines


def zmpt_out() -> str:
    """電源基板の ZMPT101B の負担抵抗の電圧が来るネット（J2 の 2 番ピン）。"""
    return part("J2").pins["2"]


def acac_in() -> str:
    """9VAC（電源基板の測定用トランスの二次）が来るネット（J3 の 1 番ピン）。"""
    return part("J3").pins["1"]


# ---------------------------------------------------------------------------
# 波形の処理
# ---------------------------------------------------------------------------
def amplitudes(v: Sequence[float], dt: float, f0: float) -> list[float]:
    """整数周期ぶんの波形 v から 1〜HARMONICS 次の振幅を求める（0 番は使わない）。"""
    n = len(v)
    amps = [0.0]
    for h in range(1, HARMONICS + 1):
        w = 2 * math.pi * h * f0 * dt
        re_ = sum(x * math.cos(w * i) for i, x in enumerate(v))
        im_ = sum(x * math.sin(w * i) for i, x in enumerate(v))
        amps.append(2 * math.hypot(re_, im_) / n)
    return amps


def sine_run(
    ng: spice.Ngspice, bench: Bench, stim: str, probes: Sequence[str], f0: float
) -> list[list[float]]:
    """正弦波を入れて定常になった後、整数周期の高調波振幅を節点ごとに返す。"""
    settle, cycles, per_cycle = 1.5, 10, 600
    dt = 1 / (f0 * per_cycle)
    ng.load(board(bench, [stim]))
    ng.command(f"tran {dt:.6g} {settle + cycles / f0:.6g} {settle} {dt:.6g}")
    n = cycles * per_cycle
    waves = [ng.real(p) for p in probes]
    if any(len(v) < n for v in waves):
        msg = f"波形が {n} 点に足りない（解析が途中で止まった）"
        raise spice.SpiceError(msg)
    return [amplitudes(v[-n:], dt, f0) for v in waves]


def pct(x: float) -> str:
    """比を % の文字列にする。"""
    return f"{x * 100:.4f} %"


# ---------------------------------------------------------------------------
# 検証項目
# ---------------------------------------------------------------------------
def diode_vf(ng: spice.Ngspice, amps: float, bench: Bench) -> float:
    """モデルの順電圧（電流 amps、温度とモデルは bench）。"""
    ng.load(["vf", *models(bench), f"I1 0 a {amps}", "D1 a 0 dclamp", ".end"])
    ng.command("op")
    return ng.scalar("a")


def diode_checks(ng: spice.Ngspice) -> list[Result]:
    """ダイオードのモデルをデータシートと突き合わせる。"""
    out = []
    high = Bench(diode_is=DIODE_HV_IS, diode_rs=DIODE_HV_RS)
    for amps, vmax in DS_VF_MAX:
        vf = diode_vf(ng, amps, Bench())
        item = f"ダイオードのモデル VF @ {amps * 1e3:g} mA, 25 °C"
        out.append(Result(item, f"{vf:.3f} V", f"<= {vmax} V（表の最大）", vf <= vmax))
        vf = diode_vf(ng, amps, high)
        item = f"  高 VF 側のモデル VF @ {amps * 1e3:g} mA, 25 °C"
        limit = f"{vmax} ± {DS_VF_READ_TOL} V（表の最大）"
        out.append(Result(item, f"{vf:.3f} V", limit, abs(vf - vmax) <= DS_VF_READ_TOL))
    for temp, typ in DS_VF_1MA:
        vf = diode_vf(ng, 1e-3, Bench(temp=temp))
        item = f"ダイオードのモデル VF @ 1 mA, {temp:g} °C"
        limit = f"{typ} ± {DS_VF_READ_TOL} V（DS30086 図 2）"
        out.append(Result(item, f"{vf:.3f} V", limit, abs(vf - typ) <= DS_VF_READ_TOL))
    for amps, typ in DS_VF_UA:
        vf = diode_vf(ng, amps, Bench())
        item = f"ダイオードのモデル VF @ {amps * 1e6:g} µA, 25 °C"
        limit = f"{typ} ± {DS_VF_READ_TOL} V（onsemi 図 3）"
        out.append(Result(item, f"{vf:.3f} V", limit, abs(vf - typ) <= DS_VF_READ_TOL))
    vf = diode_vf(ng, 10e-6, Bench(temp=65.0))
    item = "ダイオードのモデル VF @ 10 µA, 65 °C"
    limit = f"{DS_VF_10UA_65C} V（onsemi 図 6。合わない分は EG の感度で見る）"
    out.append(Result(item, f"{vf:.3f} V", limit, None))
    return out


def acac_stim(vrms: float, f0: float) -> str:
    """測定用トランスの二次（理想の正弦波）。"""
    return (
        f"{SOURCE} {node(acac_in())} 0 DC 0 AC 1 SIN(0 {vrms * math.sqrt(2):.6g} {f0})"
    )


def distortion(amps: list[float]) -> tuple[float, int, float]:
    """(最大の高調波比, その次数, THD)。"""
    ratios = [a / amps[1] for a in amps[2:]]
    worst = max(range(len(ratios)), key=ratios.__getitem__)
    return ratios[worst], worst + 2, math.sqrt(sum(r * r for r in ratios))


def amps_of(ng: spice.Ngspice, bench: Bench, vin: float, probe: str) -> list[float]:
    """AC-AC 系統に vin [Vrms]・60 Hz を入れたときの probe の高調波振幅。"""
    return sine_run(ng, bench, acac_stim(vin, 60.0), [probe], 60.0)[0]


def acac_checks(ng: spice.Ngspice) -> list[Result]:
    """AC-AC 系統: レベル、数値フロア、クランプのひずみ（温度・入力・IS の感度）。"""
    f0, vinl = 60.0, node(find("acmon:PCM1808").pins["VINL"])
    probes = (vinl, node(LEVEL_NET))
    vmax = ACAC_INPUTS[-1][0]
    amps, _ = sine_run(ng, Bench(diodes=False), acac_stim(vmax, f0), probes, f0)
    worst, order, _ = distortion(amps)
    item = f"AC-AC 数値フロア（ダイオードなし, {vmax:.2f} Vrms）"
    limit = f"< {pct(FLOOR_LIMIT)}"
    out = [Result(item, f"{pct(worst)}（{order} 次）", limit, worst < FLOOR_LIMIT)]
    fs_pk = PCM_FS_PP * ldo_out() / 2
    for vin, design_rms in ACAC_INPUTS:
        for temp in TEMPS:
            amps, clamp = sine_run(ng, Bench(temp=temp), acac_stim(vin, f0), probes, f0)
            worst, order, thd = distortion(amps)
            item = f"クランプのひずみ {vin:.2f} Vrms, {temp:g} °C"
            value = f"{pct(worst)}（{order} 次）THD {pct(thd)}"
            ok = worst <= HARM_LIMIT
            out.append(Result(item, value, f"各次 <= {pct(HARM_LIMIT)}", ok))
            # 感度（判定がモデルに左右されるかを見る）なので参考扱い
            variants = [
                ("IS×10", Bench(temp=temp, diode_is=DIODE_IS * 10)),
                *((f"EG {eg}", Bench(temp=temp, diode_eg=eg)) for eg in DIODE_EG_RANGE),
            ]
            spread = "、".join(
                f"{name} {pct(distortion(amps_of(ng, b, vin, probes[0]))[0])}"
                for name, b in variants
            )
            out.append(Result(f"  感度 {vin:.2f} Vrms, {temp:g} °C", spread, "", None))
            if design_rms is None or temp != TEMPS[0]:
                continue
            rms = clamp[1] / math.sqrt(2)
            ok = abs(rms / design_rms - 1) <= LEVEL_TOL and amps[1] < fs_pk
            item = f"{LEVEL_NET} / VINL のレベル {vin:.2f} Vrms"
            value = f"{rms:.3f} Vrms / VINL のピーク {amps[1]:.3f} V"
            limit = f"{design_rms} Vrms ± {LEVEL_TOL:.0%} / < {fs_pk:.3f} V"
            out.append(Result(item, value, limit, ok))
    return out


def flat_checks(ng: spice.Ngspice) -> list[Result]:
    """AC-AC 系統の周波数特性（基本波に対する 2〜15 次の利得の差）。"""
    out = []
    probe = node(find("acmon:PCM1808").pins["VINL"])
    for f0 in (50.0, 60.0):
        ng.load(board(Bench(), [acac_stim(1.0, f0)]))
        ng.command(f"ac lin {HARMONICS} {f0} {f0 * HARMONICS}")
        h = [abs(x) for x in ng.phasor(probe)]
        dev = [h[i] / h[0] - 1 for i in range(1, HARMONICS)]
        worst = max(dev, key=abs)
        order = dev.index(worst) + 2
        item = f"AC-AC 系統の利得の平坦さ {f0:g} Hz 基準"
        value = f"{worst * 100:+.3f} %（{order} 次）、基本波 {h[0]:.4f} 倍"
        out.append(Result(item, value, f"± {FLAT_TOL:.0%}", abs(worst) <= FLAT_TOL))
    return out


def zmpt_stim(ac: float = 1.0) -> list[str]:
    """電源基板の ZMPT101B（振幅 ac の源 + 直列の負担抵抗 + C11。直流は 0 V）。

    二次の電流源と、それに並列の R3 を、電圧源と直列の R3 に置き換えたもの。
    """
    return [
        f"{SOURCE} zmpt_emf 0 DC 0 AC {ac:g}",
        f"RBURDEN zmpt_emf {node(zmpt_out())} {pwr_ohms('R3'):.6g}",
        burden_cap(),
    ]


def ac_gain(
    ng: spice.Ngspice, bench: Bench, probes: Sequence[str], f0: float
) -> list[complex]:
    """ZMPT101B の負担抵抗の電圧（無負荷）から各 probe までの利得（複素数）。"""
    ng.load(board(bench, zmpt_stim()))
    ng.command(f"ac lin 1 {f0} {f0}")
    return [ng.phasor(p)[0] for p in probes]


def in_range(lo: float, hi: float) -> bool:
    """MCP6002 の同相入力範囲に入っているか。"""
    return lo >= -OPAMP_VCM_MARGIN and hi <= V3V3 + OPAMP_VCM_MARGIN


VCM_RANGE = f"{-OPAMP_VCM_MARGIN:.1f}〜{V3V3 + OPAMP_VCM_MARGIN:.1f} V"


def zmpt_dc(ng: spice.Ngspice) -> tuple[float, list[Result]]:
    """ZMPT 系統の直流の動作点（ADC CH0 の電圧と結果）。"""
    pins = find("Analog_ADC:MCP3208").pins
    ng.load(board(Bench(), zmpt_stim()))
    ng.command("op")
    dc0, dc1 = ng.scalar(node(pins["CH0"])), ng.scalar(node(pins["CH1"]))
    ok = max(abs(dc0 - VREF / 2), abs(dc1 - VREF / 2)) <= ADC_LSB
    limit = f"{VREF / 2} V ± 1 LSB（OP アンプのオフセットは入れていない）"
    item = "ADC CH0 / CH1 の直流（VMID）"
    return dc0, [Result(item, f"{dc0:.4f} / {dc1:.4f} V", limit, ok)]


def zmpt_ac(ng: spice.Ngspice, dc0: float, f0: float) -> list[Result]:
    """ZMPT 系統の利得、上限電圧、I2S の係数（周波数 f0）。"""
    ch0 = node(find("Analog_ADC:MCP3208").pins["CH0"])
    inp = node(part("U3").pins["+"])
    vinr = node(find("acmon:PCM1808").pins["VINR"])
    g_spi, g_inp = ac_gain(ng, Bench(), (ch0, inp), f0)
    (g_i2s,) = ac_gain(ng, Bench(jp1="23"), (vinr,), f0)
    fs_pk = PCM_FS_PP * ldo_out() / 2
    # 上限は ADC の上端（VREF）と OP アンプの出力の下端の近い方
    spi_max = min(VREF - dc0, dc0 - OPAMP_SWING) / (abs(g_spi) * per_volt())
    i2s_max = fs_pk / (abs(g_i2s) * per_volt())
    cal = LINE_V / (abs(g_i2s) * zmpt_vrms() / fs_pk)
    ph = math.degrees(math.atan2(g_spi.imag, g_spi.real))
    swing = abs(g_inp) * spi_max * per_volt()  # 上限電圧のときの U3A の + 入力の振幅
    primary = spi_max / zmpt_series()  # 上限電圧のときの ZMPT101B の一次電流
    lin_lo, lin_hi = (ZMPT_RATED * k for k in ZMPT_LINEAR)
    return [
        Result(
            f"ZMPT → ADC CH0 の利得 {f0:g} Hz",
            f"{abs(g_spi):.4f} 倍（位相 {ph:+.2f}°）",
            f"{ZMPT_GAIN} 倍 ± {GAIN_TOL:.0%}",
            abs(abs(g_spi) / ZMPT_GAIN - 1) <= GAIN_TOL,
        ),
        Result(
            f"SPI の上限電圧 {f0:g} Hz（ADC の上端・OP アンプの下端）",
            f"{spi_max:.1f} V",
            f"約 {SPI_MAX_V:g} V ± {LIMIT_TOL:.0%}",
            abs(spi_max / SPI_MAX_V - 1) <= LIMIT_TOL,
        ),
        Result(
            f"I2S の上限電圧 {f0:g} Hz（PCM1808 のフルスケール）",
            f"{i2s_max:.1f} V",
            f"約 {I2S_MAX_V:g} V ± {LIMIT_TOL:.0%}",
            abs(i2s_max / I2S_MAX_V - 1) <= LIMIT_TOL,
        ),
        Result(
            f"-zmpt-i2s-cal の設計値 {f0:g} Hz",
            f"{cal:.1f}",
            f"約 {I2S_CAL:g} ± {GAIN_TOL:.0%}",
            abs(cal / I2S_CAL - 1) <= GAIN_TOL,
        ),
        Result(
            f"U3A の入力の範囲（SPI の上限電圧のとき）{f0:g} Hz",
            f"{VREF / 2 - swing:.2f}〜{VREF / 2 + swing:.2f} V",
            VCM_RANGE,
            in_range(VREF / 2 - swing, VREF / 2 + swing),
        ),
        Result(
            f"ZMPT101B の一次電流（SPI の上限電圧のとき）{f0:g} Hz",
            f"{primary * 1e3:.2f} mA",
            f"<= {lin_hi * 1e3:.1f} mA（直線性の規定 {lin_lo * 1e3:.1f}〜"
            f"{lin_hi * 1e3:.1f} mA の上端）",
            primary <= lin_hi,
        ),
    ]


def zmpt_checks(ng: spice.Ngspice) -> list[Result]:
    """ZMPT 系統: 直流の動作点、利得、上限電圧、I2S の係数、ZMPT101B の一次電流。"""
    dc0, out = zmpt_dc(ng)
    for f0 in (50.0, 60.0):
        out += zmpt_ac(ng, dc0, f0)
    lo = ZMPT_RATED * ZMPT_LINEAR[0] * zmpt_series()
    item = "ZMPT101B の直線性が規定される下限の系統電圧（定格の 20%）"
    out.append(Result(item, f"{lo:.0f} V", "", None))
    return out


def settle_time(t: Sequence[float], v: Sequence[float], tol: float) -> float:
    """最後の値から tol 以内に入ったまま出なくなる時刻。"""
    final = v[-1]
    for i in range(len(v) - 1, -1, -1):
        if abs(v[i] - final) > tol:
            return t[min(i + 1, len(t) - 1)]
    return t[0]


def startup_checks(ng: spice.Ngspice) -> list[Result]:
    """電源投入から ADC CH0 / CH1 の直流が落ち着くまで。"""
    bench = Bench(ramp=True)
    ng.load(board(bench, zmpt_stim()))
    ng.command("tran 1m 4 0 1m")
    t = ng.real("time")
    pins = find("Analog_ADC:MCP3208").pins
    out = []
    for ch in ("CH0", "CH1"):
        ts = settle_time(t, ng.real(node(pins[ch])), ADC_LSB)
        out.append(
            Result(f"起動後 ADC {ch} が 1 LSB 以内に入るまで", f"{ts:.2f} s", "", None)
        )
    inp = ng.real(node(part("U3").pins["+"]))
    lo, hi = min(inp), max(inp)
    item = "起動中の U3A の入力の範囲"
    out.append(Result(item, f"{lo:.2f}〜{hi:.2f} V", VCM_RANGE, in_range(lo, hi)))
    return out


def kick_ratio(ng: spice.Ngspice, vnow: float, vres: float) -> float:
    """取り込み後の CSAMPLE の誤差 / (残っていた電圧 - 入力)。"""
    ch0 = find("Analog_ADC:MCP3208").pins["CH0"]
    nets = [
        p
        for p in HAT_DESIGN.parts
        if p.lib_id in ("Device:R", "Device:C") and ch0 in p.pins.values()
    ]
    drive = next(p for p in nets if p.lib_id == "Device:R")
    src = next(n for n in drive.pins.values() if n != ch0)
    sample = ADC_SAMPLE_CLOCKS / SPI_HZ
    end = sample + 10e-9  # 10 ns から sample の間だけスイッチを閉じる
    lines = [
        "kick",
        ".options interp reltol=1e-6",
        # 前段は OP アンプの出力（低インピーダンス）なので理想電源にする
        f"VDRIVE {node(src)} 0 {vnow}",
        *(passive(p, Bench())[0] for p in nets),
        f"CPIN {node(ch0)} 0 {ADC_CPIN:.6g}",
        f"RSS {node(ch0)} ss {ADC_RSS:.6g}",
        "S1 ss cs ctl 0 sw",
        f"CSAMPLE cs 0 {ADC_CSAMPLE:.6g}",
        f"VCTL ctl 0 PWL(0 0 10n 0 11n 1 {end:.6g} 1 {end + 1e-9:.6g} 0)",
        ".model sw sw vt=0.5 ron=1m roff=1e12",
        f".ic v({node(ch0)})={vnow} v(cs)={vres}",
        ".end",
    ]
    ng.load(lines)
    ng.command(f"tran 1n {end:.6g} 0 1n uic")
    return (ng.real("cs")[-1] - vnow) / (vres - vnow)


def rms_with_kick(k: float, residue: Callable[[int, list[float]], float]) -> float:
    """1 窓ぶんの CH0 を取り込み誤差つきで作り、直流を除いた RMS を返す。"""
    n = round(ZMPT_WINDOW * ZMPT_RATE)
    amp = ZMPT_GAIN * zmpt_vrms() * math.sqrt(2)
    v = [VREF / 2 + amp * math.sin(2 * math.pi * 60 * i / ZMPT_RATE) for i in range(n)]
    s = [x + k * (residue(i, v) - x) for i, x in enumerate(v)]
    mean = sum(s) / n
    return math.sqrt(sum((x - mean) ** 2 for x in s) / n)


def kick_checks(ng: spice.Ngspice) -> list[Result]:
    """MCP3208 の取り込み: CH7（5V 監視）の次に CH0 を読むときの誤差。"""
    ch7 = V5 / SUPPLY_DIVIDER
    amp = ZMPT_GAIN * zmpt_vrms() * math.sqrt(2)  # 100 V のときの CH0 の振幅
    lo, hi = VREF / 2 - amp, VREF / 2 + amp
    k = max(
        kick_ratio(ng, vn, vr) for vn in (lo, VREF / 2, hi) for vr in (0.0, ch7, VREF)
    )
    every = max(ZMPT_RATE // SUPPLY_HZ, 1)

    def hold(supply_v: float | None) -> Callable[[int, list[float]], float]:
        # 前の変換の電圧が CSAMPLE に残る（tick 0 で CH0 → CH7 の順に読むので、
        # i % every == 1 の CH0 の前は CH7）
        def r(i: int, v: list[float]) -> float:
            if supply_v is not None and i % every == 1:
                return supply_v
            return v[i - 1]

        return r

    base = rms_with_kick(k, hold(None))
    on = rms_with_kick(k, hold(ch7))
    low = rms_with_kick(k, hold(PI_UNDERVOLT / SUPPLY_DIVIDER))
    return [
        Result(
            "CSAMPLE に残った電圧の CH0 への持ち込み",
            f"{k * 100:.3f} %（1 kΩ・10 nF の後で 1.5 µs 取り込み）",
            "",
            None,
        ),
        Result(
            "5V 監視あり/なしの RMS の差（前の電圧が残るモデル）",
            f"{(on / base - 1) * 100:+.4f} %",
            f"<= {pct(KICK_LIMIT)}",
            abs(on / base - 1) <= KICK_LIMIT,
        ),
        Result(
            f"5V が {V5} → {PI_UNDERVOLT} V に下がったときの RMS の変化",
            f"{(low / on - 1) * 100:+.5f} %",
            f"<= {pct(KICK_LIMIT)}",
            abs(low / on - 1) <= KICK_LIMIT,
        ),
    ]


def dip_detected(t: Sequence[float], v: Sequence[float], phase: float) -> bool:
    """時刻 phase から 1 ms ごとに読んだとき、どれかが SUPPLY_MIN を下回るか。"""
    period, step = 1 / SUPPLY_HZ, t[1] - t[0]
    i = round(phase / step)
    stride = round(period / step)
    return any(x * SUPPLY_DIVIDER < SUPPLY_MIN for x in v[i::stride])


def dip_checks(ng: spice.Ngspice) -> list[Result]:
    """5V の短い落ち込み（4.6 V まで）を 1 kSPS の 5V 監視が数えるか。"""
    ch7 = node(find("Analog_ADC:MCP3208").pins["CH7"])
    out = []
    for width in (0.5e-3, 1e-3, 2e-3, 5e-3):
        t0, edge, low = 5e-3, 20e-6, 4.6
        wave = (
            f"PWL(0 {V5} {t0} {V5} {t0 + edge} {low} {t0 + width} {low} "
            f"{t0 + width + edge} {V5})"
        )
        ng.load(board(Bench(v5=wave), []))
        ng.command("tran 10u 15m 0 10u")
        t, v = ng.real("time"), ng.real(ch7)
        phases = [i * 20e-6 for i in range(50)]
        hit = sum(dip_detected(t, v, ph) for ph in phases) / len(phases)
        floor = min(v) * SUPPLY_DIVIDER
        item = f"5V 監視: {width * 1e3:g} ms の落ち込み（{V5} → {low} V）"
        value = f"数える確率 {hit:.0%}（CH7 の最低 {floor:.2f} V 相当）"
        ok = hit == 1.0 if width >= DIP_MUST else None
        out.append(Result(item, value, "2 ms 以上は 100 %", ok))
    return out


def surge_run(ng: spice.Ngspice, bench: Bench, volts: float) -> tuple[float, ...]:
    """AC-AC の入力にサージを入れる。

    戻り値は (PCM1808 の入力保護に流れる電流, C14 両端の電圧, クランプの電流) の最大。
    """
    pcm, c14 = find("acmon:PCM1808"), part("C14")
    clamp = [
        f"@{p.ref.lower()}a[id]" for p in HAT_DESIGN.parts if p.lib_id == "Diode:BAV99"
    ]
    src = f"{SOURCE} {node(acac_in())} 0 PULSE(0 {volts:g} {SURGE_PULSE})"
    ng.load(board(bench, [src, f".save all {' '.join(clamp)}"]))
    ng.command(f"tran {SURGE_STEP:g} {SURGE_STOP:g} 0 {SURGE_STEP:g}")
    esd = [
        max(map(abs, ng.real(f"v{pcm.ref}{pin}{side}#branch".lower())))
        for pin in ("VINL", "VINR")
        for side in "HL"
    ]
    a, b = two_pin(c14)
    across = max(abs(x - y) for x, y in zip(ng.real(a), ng.real(b), strict=True))
    diode = max(max(map(abs, ng.real(name))) for name in clamp)
    return max(esd), across, diode


def surge_checks(ng: spice.Ngspice) -> list[Result]:
    """サージ: PCM1808 の入力電流、C14 の電圧、クランプの電流。

    ダイオードは既定と高 VF 側、JP1 は 1-2（VINL と VINR に分かれる）と 2-3（VINL だけ）
    の両方を流し、いちばん悪い値で判定する。
    """
    out = []
    models = (
        ("既定", Bench()),
        ("高 VF", Bench(diode_is=DIODE_HV_IS, diode_rs=DIODE_HV_RS)),
    )
    limit = (
        f"PCM1808 入力 <= {PCM_IIN_MAX * 1e3:g} mA / C14 <= {C14_RATING:g} V"
        f" / クランプ <= {DIODE_IFSM:g} A"
    )
    for volts in (SURGE_V, -SURGE_V, SURGE_REF_V, -SURGE_REF_V):
        for powered in (True, False):
            worst: dict[str, tuple[float, ...]] = {}
            for name, b in models:
                runs = [
                    surge_run(ng, replace(b, powered=powered, jp1=jp1), volts)
                    for jp1 in ("12", "23")
                ]
                worst[name] = tuple(map(max, zip(*runs, strict=True)))
            esd, across, diode = map(max, zip(*worst.values(), strict=True))
            state = "電源あり" if powered else "電源なし"
            item = f"サージ {volts:+g} V（{state}）"
            value = "、".join(f"{n} {r[0] * 1e3:.1f} mA" for n, r in worst.items())
            value += f" / C14 {across:.1f} V / クランプ {diode:.2f} A"
            ok = esd <= PCM_IIN_MAX and across <= C14_RATING and diode <= DIODE_IFSM
            judged = abs(volts) <= SURGE_V
            out.append(Result(item, value, limit, ok if judged else None))
    return out


def poe_input(
    ng: spice.Ngspice, parts: dict[str, Part], v_j5: float, power: float
) -> tuple[float, float]:
    """J5 の全入力ペア・極性で、U2 の最低入力電圧と J5 の最大消費電力を返す。"""
    # DF06S の 25 °C の順方向特性の近似。L1〜L6 は各 0.15 Ω（DCR 最大）。
    rectifier = [".model ddf D(Is=10n N=1.6 Rs=0.11)"]
    for ref in ("BR1", "BR2"):
        vp, vn, a, b = (node(parts[ref].pins[str(i)]) for i in range(1, 5))
        rectifier.extend(
            (
                f"D{ref}a {a} {vp} ddf",
                f"D{ref}b {b} {vp} ddf",
                f"D{ref}c {vn} {a} ddf",
                f"D{ref}d {vn} {b} ddf",
            )
        )
    for ref in (f"L{i}" for i in range(1, 7)):
        a, b = two_pin(parts[ref])
        rectifier.append(f"R{ref} {a} {b} 0.15")
    vp, vn = (node(parts["U2"].pins[i]) for i in ("1", "2"))
    ports = (node(net) for net in parts["J5"].pins.values())
    readings = []
    for plus, minus in permutations(ports, 2):
        ng.load(
            [
                "ACMON PoE+ input",
                f"VJ5 {plus} {minus} {v_j5}",
                f"VGND {minus} 0 0",
                *rectifier,
                f"BPD {vp} {vn} I={power:g}/max(v({vp},{vn}),30)",
                ".end",
            ]
        )
        ng.command("op")
        readings.append(
            (ng.scalar(vp) - ng.scalar(vn), -v_j5 * ng.scalar("vj5#branch"))
        )
    return min(v for v, _ in readings), max(w for _, w in readings)


# PoE の入力電圧（J5）。公称の 48 V
POE_V = 48.0


def poe_output(
    ng: spice.Ngspice, parts: dict[str, Part], tp3: float
) -> tuple[list[float], list[float]]:
    """TP3 を tp3 にし、Pi の負荷を 0.6 → 3.0 → 0 A と変えたときの (Pi, HAT) の 5V。"""
    out_caps = [
        f"C{ref} qout 0 {num(parts[ref].value):g}" for ref in ("C4", "C5", "C6")
    ]
    load = f"PWL(0 0.6 1m 0.6 1.005m {PI_LOAD_MAX:g} 4m {PI_LOAD_MAX:g} 4.005m 0)"
    ng.load(
        [
            "ACMON adjusted PoE+ output",
            f"VTP3 tp3 0 {tp3:g}",
            "VSENSE tp3 qin 0",
            # LM74700 の典型 20 mV 順方向制御と Q1 の導通抵抗の大きい方。
            f"BQ1 qin qout V=max(0.020,{R_Q1_HOT:g}*i(vsense))",
            f"RPWR qout hat {R_PWR:g}",
            f"RPI hat pi {R_HAT_PI:g}",
            f"IHAT hat 0 {HAT_LOAD:g}",
            f"IPI pi 0 {load}",
            *out_caps,
            ".end",
        ]
    )
    ng.command("tran 1u 6m 0 1u")
    return ng.real("pi"), ng.real("hat")


def poe_checks(ng: spice.Ngspice) -> list[Result]:
    """802.3at Class 4、Pi 3.0 A + HAT 0.1 A の電圧と電力を調べる。"""
    parts = {p.ref: p for p in PWR_DESIGN.parts}
    pi_v_min, pi_v_max = 4.90, 5.25
    r_max = 0.040
    u2_vin_min, pd_w_max = 40.0, 25.5
    resistance = R_PWR + R_HAT_PI + R_Q1_HOT
    load = PI_LOAD_MAX + HAT_LOAD
    results = [
        Result(
            "PoE+ 3.1 A の往復抵抗（高温側のモデル）",
            f"{resistance * 1e3:.1f} mΩ / {load * resistance * 1e3:.1f} mV",
            f"{r_max * 1e3:g} mΩ 以下",
            resistance <= r_max,
        )
    ]
    # 負荷変動時も TP3 がこの範囲にある場合の、下流の降下を評価する。
    for tp3 in (TP3_TARGET - TP3_SPAN, TP3_TARGET + TP3_SPAN):
        trace, _ = poe_output(ng, parts, tp3)
        results.append(
            Result(
                f"PoE+ TP3 {tp3:.2f} V / Pi 0.6→3.0→0 A",
                f"Pi {min(trace):.3f}〜{max(trace):.3f} V",
                f"{pi_v_min:.2f}〜{pi_v_max:.2f} V",
                min(trace) >= pi_v_min and max(trace) <= pi_v_max,
            )
        )

    input_power = (TP3_TARGET + TP3_SPAN) * load / 0.85  # Ag5405 の効率を 85% と仮定
    # 入力は PoE の公称 48 V で評価する（規格の下限 42.5 V は想定しない）。
    v_u2, w_j5 = poe_input(ng, parts, POE_V, input_power)
    results.append(
        Result(
            f"PoE+ J5 {POE_V:g} V / 12 通りの整流経路",
            f"U2 最低 {v_u2:.2f} V / J5 最大 {w_j5:.2f} W",
            f"U2 {u2_vin_min:g} V 以上 / J5 {pd_w_max:g} W 以下",
            v_u2 >= u2_vin_min and w_j5 <= pd_w_max,
        )
    )
    return results


# ---------------------------------------------------------------------------
# 振れ幅（合否は上の理想値で決め、ここは範囲を出す。Pi から来る条件は pi_checks・
# halt_checks）
# ---------------------------------------------------------------------------
def ref_tol() -> float:
    """REF2030 の VREF の振れ幅（初期精度 + 温度係数 × TEMPS の幅）。"""
    return REF_ACCURACY + REF_TEMPCO * (TEMPS[-1] - TEMPS[0])


def gain_parts() -> tuple[Tol, Tol]:
    """ZMPT 系統の非反転増幅の帰還抵抗 (Rf, Rg)。"""
    u3a = part("U3")
    out, inn = u3a.pins["~"], u3a.pins["-"]
    rf = resistor_part(out, inn)
    rg = next(
        p
        for p in HAT_DESIGN.parts
        if p.lib_id == "Device:R" and inn in p.pins.values() and p is not rf
    )
    return tolerance(rf), tolerance(rg)


def zmpt_parts() -> tuple[Tol, Tol, Tol]:
    """電源基板の ZMPT101B の直列抵抗 2 本と負担抵抗 (R1, R2, R3)。"""
    r1, r2, r3 = (tolerance(pwr_part(ref)) for ref in ("R1", "R2", "R3"))
    return r1, r2, r3


def divider_parts(top: str, mid: str) -> tuple[Tol, Tol]:
    """ネット top から mid、mid から GND への分圧抵抗 (上, 下)。"""
    return tolerance(resistor_part(top, mid)), tolerance(resistor_part(mid, "GND"))


def ldo_spread() -> Spread:
    """LDO（U5）の出力の範囲（VFB と R14・R15 の許容差）。"""
    u5 = find("Regulator_Linear:TLV75801PDBV")
    r14, r15 = divider_parts(u5.pins["OUT"], u5.pins["FB"])
    vfb = Tol(LDO_VFB, LDO_VFB_TOL)
    return spread(lambda s: vfb.at(s[0]) * (1 + r14.at(s[1]) / r15.at(s[2])), 3)


def vmid_parts() -> tuple[Tol, Tol, Tol]:
    """(VREF, R6, R7)。VMID は VREF を R6 / R7 で分圧したもの。"""
    vref = Tol(VREF, ref_tol())
    r6, r7 = divider_parts(find("acmon:REF2030").pins["Vref"], part("U3", 2).pins["+"])
    return vref, r6, r7


def bias_spreads() -> list[Result]:
    """TP1（VREF）、TP2（VMID）、CH0・CH1 の直流、C16（LDO）の範囲。"""
    vref, r6, r7 = vmid_parts()

    def vmid(s: Sequence[int]) -> float:
        top, bottom = r6.at(s[1]), r7.at(s[2])
        return vref.at(s[0]) * bottom / (top + bottom)

    items = (
        (
            "TP1 VREF（REF2030 の精度と 25〜85 °C の温度係数）",
            spread(lambda s: vref.at(s[0]), 1),
        ),
        ("TP2 VMID（VREF と R6・R7 の許容差）", spread(vmid, 3)),
        (
            "ADC CH0・CH1 の直流（VMID と MCP6002 のオフセット）",
            spread(lambda s: vmid(s) + s[3] * OPAMP_VOS, 4),
        ),
        ("C16 LDO の出力（VFB ±1%、R14・R15 の許容差）", ldo_spread()),
    )
    return [Result(name, sp.text(".4f", " V"), "", None) for name, sp in items]


def zmpt_per_volt(s: Sequence[int], r1: Tol, r2: Tol, rb: Tol) -> float:
    """系統 1 V（実効値）あたりの J2 の電圧（実効値）。s は (R1, R2, R3) の向き。"""
    return rb.at(s[2]) / (r1.at(s[0]) + r2.at(s[1]))


def limit_spreads(g_spi: float, g_i2s: float) -> list[Result]:
    """SPI・I2S の上限電圧と校正係数の範囲（60 Hz、部品の許容差の組み合わせ）。"""
    rf, rg = gain_parts()
    r1, r2, rb = zmpt_parts()
    vref, r6, r7 = vmid_parts()
    u5 = find("Regulator_Linear:TLV75801PDBV")
    r14, r15 = divider_parts(u5.pins["OUT"], u5.pins["FB"])
    vfb = Tol(LDO_VFB, LDO_VFB_TOL)
    ideal = 1 + rf.value / rg.value

    def gain(g: float, s: Sequence[int]) -> float:
        return g * (1 + rf.at(s[0]) / rg.at(s[1])) / ideal

    def spi_limit(s: Sequence[int]) -> float:
        v = vref.at(s[5])
        top, bottom = r6.at(s[6]), r7.at(s[7])
        mid = v * bottom / (top + bottom) + s[8] * OPAMP_VOS
        swing = gain(g_spi, s) * zmpt_per_volt(s[2:5], r1, r2, rb) * math.sqrt(2)
        return min(v - mid, mid - OPAMP_SWING) / swing

    def spi_cal(s: Sequence[int]) -> float:
        counts = (
            gain(g_spi, s) * zmpt_per_volt(s[2:5], r1, r2, rb) * 4096 / vref.at(s[5])
        )
        return 1 / counts

    def i2s_cal(s: Sequence[int]) -> float:
        ldo = vfb.at(s[5]) * (1 + r14.at(s[6]) / r15.at(s[7]))
        full = PCM_FS_PP * ldo / 2 / (1 + s[8] * PCM_GAIN_ERR)
        return full / (gain(g_i2s, s) * zmpt_per_volt(s[2:5], r1, r2, rb))

    spi, i2s = spread(spi_limit, 9), spread(i2s_cal, 9)
    root2 = math.sqrt(2)
    i2s_v = Spread(i2s.nominal / root2, i2s.lo / root2, i2s.hi / root2)
    swell = f">= -swell-volts の既定 {SWELL_V:g} V（下限で）"
    return [
        Result(
            "SPI の上限電圧 60 Hz（増幅・ZMPT の抵抗・VREF・VMID・オフセット）",
            spi.text(".1f", " V"),
            swell,
            spi.lo >= SWELL_V,
        ),
        Result(
            "I2S の上限電圧 60 Hz（増幅・ZMPT の抵抗・LDO・PCM1808 のゲイン誤差）",
            i2s_v.text(".1f", " V"),
            swell,
            i2s_v.lo >= SWELL_V,
        ),
        Result(
            "-zmpt-cal の設計値 60 Hz（増幅・ZMPT の抵抗・VREF）",
            spread(spi_cal, 6).text(".4f"),
            "",
            None,
        ),
        Result(
            "-zmpt-i2s-cal の設計値 60 Hz（同上の I2S 側）",
            i2s.text(".1f"),
            "",
            None,
        ),
    ]


def tolerance_checks(ng: spice.Ngspice) -> list[Result]:
    """部品の許容差による範囲（上限電圧はスウェルのしきい値と比べ、ほかは参考）。"""
    ch0 = node(find("Analog_ADC:MCP3208").pins["CH0"])
    vinr = node(find("acmon:PCM1808").pins["VINR"])
    (g_spi,) = ac_gain(ng, Bench(), (ch0,), 60.0)
    (g_i2s,) = ac_gain(ng, Bench(jp1="23"), (vinr,), 60.0)
    return [*bias_spreads(), *limit_spreads(abs(g_spi), abs(g_i2s))]


def hat_5v_range(ng: spice.Ngspice) -> tuple[float, float]:
    """PoE の計算の HAT の J1 の 5V の範囲（TP3 の調整の幅・Pi 0〜3 A）。"""
    parts = {p.ref: p for p in PWR_DESIGN.parts}
    traces = [poe_output(ng, parts, TP3_TARGET + d)[1] for d in (-TP3_SPAN, TP3_SPAN)]
    return min(map(min, traces)), max(map(max, traces))


def rail_3v3_checks() -> list[Result]:
    """Pi の 3.3V の範囲（±2%）とリップルの影響。"""
    lo, hi = V3V3 * (1 - V3V3_TOL), V3V3 * (1 + V3V3_TOL)
    vref_hi = VREF * (1 + ref_tol())
    head, top = lo - vref_hi, lo - OPAMP_SWING
    span = f"3.3V {lo:.3f}〜{hi:.3f} V（±{V3V3_TOL:.0%}）"
    ripple = "、".join(
        f"{f / 1e3:g} kHz {V3V3_RIPPLE * 10 ** (-db / 20) * 1e6:.0f} µV"
        for f, db in REF_PSRR
    )
    return [
        Result(
            f"{span}の下限での REF2030 の入力の余裕",
            f"{head * 1e3:.0f} mV（VREF の上限 {vref_hi:.4f} V に対して）",
            f">= {REF_DROPOUT * 1e3:g} mV（ドロップアウトの最大）",
            head >= REF_DROPOUT,
        ),
        Result(
            "3.3V の下限での MCP6002 の出力の上端 / MCP3208 の VDD",
            f"{top:.3f} V / {lo:.3f} V",
            f">= VREF の上限 {vref_hi:.4f} V（SPI の上限電圧が変わらない）",
            top >= vref_hi,
        ),
        Result(
            "3.3V の上限と PCM1808 の VDD",
            f"{hi:.3f} V",
            f"<= {PCM_VDD_MAX} V（推奨の上限）",
            hi <= PCM_VDD_MAX,
        ),
        Result(
            f"3.3V のリップル {V3V3_RIPPLE * 1e3:g} mV（仮定）が VREF に出る大きさ",
            ripple,
            f"参考: 1 LSB = {ADC_LSB * 1e6:.0f} µV",
            None,
        ),
    ]


def rail_5v_checks(ng: spice.Ngspice) -> list[Result]:
    """電源基板から来る 5V の範囲での LDO と 5V 監視。"""
    lo, hi = hat_5v_range(ng)
    u5 = find("Regulator_Linear:TLV75801PDBV")
    r14, r15 = divider_parts(u5.pins["OUT"], u5.pins["FB"])
    adc = find("Analog_ADC:MCP3208")
    r17, r18 = divider_parts(u5.pins["IN"], adc.pins["CH7"])
    ldo_hi = ldo_spread().hi
    i_ldo = PCM_ICC_MAX + ldo_hi / (r14.value + r15.value)
    i_fb1 = i_ldo + hi / (r17.value + r18.value)
    need = ldo_hi + i_ldo * LDO_DROP_OHMS + i_fb1 * FB1_DCR
    vref = Tol(VREF, ref_tol())

    def ch7(v5: float, s: Sequence[int]) -> float:
        """+5VF が v5 のときの CH7 の電圧。s は (R17, R18) の向き。"""
        top, bottom = r17.at(s[0]), r18.at(s[1])
        return (v5 - i_fb1 * FB1_DCR) * bottom / (top + bottom)

    def reading(v5: float, s: Sequence[int]) -> float:
        """ソフトウェアの 5V の読み（VREF と分圧比は公称値で換算する）。"""
        return ch7(v5, s) / vref.at(s[2]) * VREF * SUPPLY_DIVIDER

    read_lo = spread(lambda s: reading(lo, s), 3).lo
    read_hi = spread(lambda s: reading(hi, s), 3).hi
    ch7_hi = spread(lambda s: ch7(hi, s), 2).hi
    vref_lo = vref.at(-1)
    return [
        Result(
            f"HAT の 5V（TP3 {TP3_TARGET} ± {TP3_SPAN} V、Pi 0〜{PI_LOAD_MAX:g} A）",
            f"{lo:.3f}〜{hi:.3f} V",
            "",
            None,
        ),
        Result(
            "5V の下限での LDO（U5）の入力の余裕",
            f"{(lo - need) * 1e3:.0f} mV（LDO の上限 {ldo_hi:.3f} V に対して）",
            ">= 0（安定化が外れない）",
            lo >= need,
        ),
        Result(
            "5V の範囲での 5V 監視の読み（R17・R18・VREF の許容差込み）/ CH7",
            f"{read_lo:.3f}〜{read_hi:.3f} V / 最大 {ch7_hi:.3f} V",
            f"> -supply-min-volts {SUPPLY_MIN} V / <= VREF の下限 {vref_lo:.4f} V",
            read_lo > SUPPLY_MIN and ch7_hi <= vref_lo,
        ),
    ]


def pi_checks(ng: spice.Ngspice) -> list[Result]:
    """Pi から来る電源の範囲（3.3V は PMIC の精度、5V は PoE の計算）での動作。"""
    return [*rail_3v3_checks(), *rail_5v_checks(ng)]


def halt_checks(ng: spice.Ngspice) -> list[Result]:
    """3.3V だけ切れて 5V が残るとき（POWER_OFF_ON_HALT=1・WAKE_ON_GPIO=0 で halt）。

    3.3V は 0 V に固定する（流れ込む電流の上限側）。OP アンプは電源が無い部品の
    モデルではないので、受動部品の経路（CH7 の分圧、U3A の入力）だけを見る。
    """
    adc = find("Analog_ADC:MCP3208")
    ng.load(board(Bench(rail_3v3=False), zmpt_stim()))
    ng.command("op")
    amps = abs(ng.scalar(f"v{adc.ref}ch7h#branch".lower()))
    volts = ng.scalar(node(adc.pins["CH7"]))
    # U3A の入力は C1・R1 の受動の経路で決まり、VMID が 0 V なので 0 V が中心になる
    (g_inp,) = ac_gain(ng, Bench(), (node(part("U3").pins["+"]),), 60.0)
    swing = abs(g_inp) * per_volt() * SPI_MAX_V
    return [
        Result(
            "3.3V 切れ・5V あり: CH7 から MCP3208 の入力保護へ",
            f"{amps * 1e3:.2f} mA（CH7 {volts:.2f} V。保護ダイオードのモデル次第）",
            f"電流の規定は無い。絶対最大定格は VDD + {ADC_IN_ABS} V",
            None,
        ),
        Result(
            f"3.3V 切れ・5V あり: U3A の入力（系統 {SPI_MAX_V:g} V、VMID 0 V）",
            f"{-swing:.2f}〜{swing:.2f} V",
            f"±{OPAMP_IN_ABS} V（VDD 0 V での絶対最大定格）",
            swing <= OPAMP_IN_ABS,
        ),
    ]


# ---------------------------------------------------------------------------
# 雑音と電源のリップル（参考）。部品自身の雑音は .noise（抵抗とダイオード）と、
# 入れた源から出力までの交流の利得 × データシートの密度（OP アンプ・REF2030）で出す。
# 配線どうしの結合、GND の共通インピーダンス、トランスの漏れ磁束は入っていない
# ---------------------------------------------------------------------------
def log_interp(table: Sequence[tuple[float, float]], f: float) -> float:
    """(周波数, 値) の表を周波数の対数で直線補間する（範囲の外は端の値）。"""
    if f <= table[0][0]:
        return table[0][1]
    for (f1, v1), (f2, v2) in pairwise(table):
        if f <= f2:
            t = math.log(f / f1) / math.log(f2 / f1)
            return v1 + t * (v2 - v1)
    return table[-1][1]


def loglog_interp(f: Sequence[float], v: Sequence[float], x: float) -> float:
    """f・v の両方の対数で補間する（f の範囲の外は 0）。"""
    if x < f[0] or x > f[-1]:
        return 0.0
    for (f1, v1), (f2, v2) in pairwise(zip(f, v, strict=True)):
        if x <= f2:
            if v1 <= 0 or v2 <= 0:
                return 0.0
            t = math.log(x / f1) / math.log(f2 / f1)
            return math.exp(math.log(v1) + t * math.log(v2 / v1))
    return v[-1]


def rms_of(f: Sequence[float], psd: Sequence[float]) -> float:
    """電力密度 psd [V²/Hz] を f の範囲で積分した実効値（対数の格子の台形則）。"""
    pts = list(zip(f, psd, strict=True))
    total = sum(
        (s1 * f1 + s2 * f2) / 2 * math.log(f2 / f1)
        for (f1, s1), (f2, s2) in pairwise(pts)
    )
    return math.sqrt(total)


def opamp_en(f: float) -> float:
    """MCP6002 の入力換算雑音の密度 [V/√Hz]。"""
    return OPAMP_EN_WHITE * math.sqrt(1 + OPAMP_EN_CORNER / f)


def ref_noise(f: float) -> float:
    """REF2030 の出力雑音の密度 [V/√Hz]（図の範囲の外は 0）。"""
    fs, vs = zip(*REF_NOISE, strict=True)
    return VREF * loglog_interp(fs, vs, max(f, fs[0]))


def passive_noise(
    ng: spice.Ngspice, bench: Bench, stim: Sequence[str], probe: str, hi: float
) -> tuple[list[float], list[float]]:
    """抵抗・ダイオードの雑音の probe での電力密度（周波数, V²/Hz）。"""
    ng.load(board(bench, stim))
    # load ごとに解析 1 回なので、結果は必ず noise1（密度）と noise2（合計）に入る
    src = SOURCE.lower()
    ng.command(f"noise v({probe}) {src} dec {NOISE_PTS} {NOISE_LO:g} {hi:g}")
    f = ng.real("noise1.frequency")
    return f, [v * v for v in ng.real("noise1.onoise_spectrum")]


def ac_sweep(
    ng: spice.Ngspice, bench: Bench, stim: Sequence[str], probe: str, hi: float
) -> tuple[list[float], list[complex]]:
    """NOISE_LO〜hi の交流解析の probe の電圧（周波数, 複素数）。"""
    ng.load(board(bench, stim))
    ng.command(f"ac dec {NOISE_PTS} {NOISE_LO:g} {hi:g}")
    f = [z.real for z in ng.phasor("frequency")]
    return f, ng.phasor(probe)


def ac_at(
    ng: spice.Ngspice, bench: Bench, stim: Sequence[str], probe: str, f0: float
) -> complex:
    """周波数 f0 の交流解析の probe の電圧。"""
    ng.load(board(bench, stim))
    ng.command(f"ac lin 1 {f0:g} {f0:g}")
    return ng.phasor(probe)[0]


def same_grid(a: Sequence[float], b: Sequence[float]) -> None:
    """雑音解析と交流解析の周波数の格子が同じであることを確かめる。"""
    if len(a) != len(b) or any(
        not math.isclose(x, y, rel_tol=1e-6) for x, y in zip(a, b, strict=True)
    ):
        msg = "雑音解析と交流解析の周波数が合わない"
        raise ValueError(msg)


@dataclass(frozen=True)
class NoisePath:
    """雑音を見る経路（回路の条件、出力の節点、信号源、U3A の雑音を入れるか）。"""

    bench: Bench
    probe: str
    stim: tuple[str, ...]
    with_opamp: bool


def decade_above(x: float) -> float:
    """値 x 以上で最小の 10 のべき（解析の格子を雑音解析と交流解析でそろえるため）。"""
    return 10.0 ** math.ceil(math.log10(x) - 1e-9)


def clip(
    f: Sequence[float], psd: Sequence[float], hi: float
) -> tuple[list[float], list[float]]:
    """周波数 hi までに切り詰める（hi の点は補間で足す）。"""
    keep = [(x, v) for x, v in zip(f, psd, strict=True) if x < hi * (1 - 1e-9)]
    keep.append((hi, loglog_interp(f, psd, hi)))
    return [x for x, _ in keep], [v for _, v in keep]


def path_noise(
    ng: spice.Ngspice, path: NoisePath, hi: float
) -> tuple[list[float], dict[str, list[float]]]:
    """出力の雑音の電力密度を源ごとに、周波数 hi まで出す（抵抗・ダイオードと U3A）。"""
    top = decade_above(hi)
    f, res = passive_noise(ng, path.bench, path.stim, path.probe, top)
    parts = {"抵抗": res}
    if path.with_opamp:
        bench = replace(path.bench, inject=INJECT_OPAMP)
        fa, h = ac_sweep(ng, bench, zmpt_stim(0.0), path.probe, top)
        same_grid(f, fa)
        parts["OP アンプ"] = [
            abs(z) ** 2 * opamp_en(x) ** 2 for x, z in zip(f, h, strict=True)
        ]
    out = {k: clip(f, v, hi)[1] for k, v in parts.items()}
    return clip(f, res, hi)[0], out


def summary(parts: dict[str, list[float]], f: Sequence[float]) -> tuple[float, str]:
    """(合計の実効値, 源ごとの内訳の文字列 [µVrms])。"""
    rms = {k: rms_of(f, v) for k, v in parts.items()}
    total = math.sqrt(sum(x * x for x in rms.values()))
    detail = "、".join(f"{k} {v * 1e6:.1f}" for k, v in rms.items())
    return total, detail


def harmonic_freqs() -> list[float]:
    """高調波の周波数（60 Hz の 2〜HARMONICS 次）。"""
    return [60.0 * n for n in range(2, HARMONICS + 1)]


def small_pct(x: float) -> str:
    """小さい比を有効数字 2 桁の % の文字列にする。"""
    if x <= 0:
        return "0 %"
    digits = max(2, 1 - math.floor(math.log10(x * 100)))
    return f"{x * 100:.{digits}f} %"


def bin_ratio(density: float, fundamental: float) -> float:
    """密度 [V²/Hz] の雑音が高調波 1 本に入る大きさの、実効値 fundamental との比。

    acmon と同じく 3 bin のパワーの和どうしで比べる。bin の振幅（片側）の 2 乗の
    平均は、雑音で 2 × 密度 × 等価雑音帯域、正弦波で 2 × 実効値の 2 乗。
    """
    noise = CLUSTER_BINS * 2 * density * HANN_ENBW / ZMPT_WINDOW
    tone = HANN_CLUSTER_GAIN * 2 * fundamental**2
    return math.sqrt(noise / tone)


def folded_at(f: Sequence[float], psd: Sequence[float], x: float, fs: float) -> float:
    """サンプリング fs で周波数 x に折り返してくる密度の和（x と k·fs ± x）。"""
    total = loglog_interp(f, psd, x)
    k = 1
    while k * fs - x <= f[-1]:
        total += loglog_interp(f, psd, k * fs - x) + loglog_interp(f, psd, k * fs + x)
        k += 1
    return total


def opamp_noise_checks() -> list[Result]:
    """MCP6002 の雑音のモデルをデータシートの表と突き合わせる。"""
    en1k = opamp_en(1e3)
    lo, hi = 0.1, 10.0
    lf = OPAMP_EN_WHITE * math.sqrt((hi - lo) + OPAMP_EN_CORNER * math.log(hi / lo))
    pp = lf * PP_PER_RMS
    return [
        Result(
            "MCP6002 の雑音のモデル 1 kHz",
            f"{en1k * 1e9:.1f} nV/√Hz",
            f"{OPAMP_EN_1K * 1e9:g} nV/√Hz ± {NOISE_FIT_TOL:.0%}（DS20001733L の表）",
            abs(en1k / OPAMP_EN_1K - 1) <= NOISE_FIT_TOL,
        ),
        Result(
            "MCP6002 の雑音のモデル 0.1〜10 Hz",
            f"{pp * 1e6:.1f} µVp-p",
            f"{OPAMP_EN_LF_PP * 1e6:g} µVp-p ± {NOISE_FIT_TOL:.0%}（同。p-p は実効値の"
            f" {PP_PER_RMS} 倍とした）",
            abs(pp / OPAMP_EN_LF_PP - 1) <= NOISE_FIT_TOL,
        ),
    ]


def spi_noise_checks(ng: spice.Ngspice) -> list[Result]:
    """ZMPT 系統を MCP3208 で読むときの雑音（8 kSPS で全部が帯域に折り返す）。"""
    ch0 = node(find("Analog_ADC:MCP3208").pins["CH0"])
    spi = NoisePath(Bench(), ch0, tuple(zmpt_stim()), with_opamp=True)
    f, parts = path_noise(ng, spi, NOISE_HI)
    # VREF の雑音: 読み = CH0 / VREF。CH0 の直流（VMID）は C1・R1 の折れ点より上では
    # VREF に追従しないので、読みには (H - CH0 / VREF) × VREF の雑音が出る
    ng.load(board(Bench(), zmpt_stim()))
    ng.command("op")
    ratio = ng.scalar(ch0) / VREF
    top = decade_above(NOISE_HI)
    fv, h = ac_sweep(ng, Bench(inject=INJECT_VREF), zmpt_stim(0.0), ch0, top)
    vref_psd = [
        abs(z - ratio) ** 2 * ref_noise(x) ** 2 for x, z in zip(fv, h, strict=True)
    ]
    fv, parts["VREF"] = clip(fv, vref_psd, NOISE_HI)
    same_grid(f, fv)
    total, detail = summary(parts, f)
    (g_spi,) = ac_gain(ng, Bench(), (ch0,), 60.0)
    fundamental = abs(g_spi) * zmpt_vrms()
    quant = ADC_LSB / math.sqrt(12)
    # SPI 側は高調波を出さないので、窓ごとの RMS のばらつきを見る。ばらつきは基本波と
    # 同じ周波数に折り返してくる雑音の密度 S で決まり、窓 T の RMS の標準偏差は
    # √(S / 2T)（量子化雑音は 0〜fs/2 で白色とする）
    fs = float(ZMPT_RATE)
    psd = [sum(v) for v in zip(*parts.values(), strict=True)]
    density = folded_at(f, psd, 60.0, fs)
    density_q = quant**2 / (fs / 2)
    spread_board = math.sqrt(density / (2 * ZMPT_WINDOW)) / fundamental
    spread_all = math.sqrt((density + density_q) / (2 * ZMPT_WINDOW)) / fundamental
    return [
        Result(
            "雑音 ZMPT → CH0（SPI。1 Hz〜1 MHz を 8 kSPS で 0〜4 kHz に折り返す）",
            f"{total * 1e6:.1f} µVrms（{detail}）",
            f"参考: MCP3208 の量子化雑音 {quant * 1e6:.0f} µVrms",
            None,
        ),
        Result(
            f"同上の {ZMPT_WINDOW * 1e3:g} ms の RMS のばらつき（100 V に対して。"
            "量子化雑音を足す）",
            small_pct(spread_all),
            f"参考: 基板の雑音だけなら {small_pct(spread_board)}",
            None,
        ),
    ]


def pcm_noise() -> tuple[float, float]:
    """PCM1808 自身の雑音（実効値、電力密度）。SNR はフルスケールに対する値。"""
    full = PCM_FS_PP * ldo_out() / (2 * math.sqrt(2))
    rms = full * 10 ** (-PCM_SNR_DB / 20)
    return rms, rms**2 / PCM_SNR_BW


def noise_floor_dbfs(f: Sequence[float], psd: Sequence[float], hi: float) -> float:
    """Acmon のノイズ床（dBFS）の予想。PCM1808 のフルスケールを 1 とする。

    雑音だけの bin の振幅はレイリー分布で、2 乗の平均は 2 × 密度 × 等価雑音帯域、
    中央値はその ln 2 倍の平方根。bin ごとの値の中央値を取る（通過域の外は入れない）。
    """
    bin_hz = 1 / ZMPT_WINDOW
    enbw = HANN_ENBW * bin_hz
    amps = []
    x = math.ceil(FLOOR_LOW_CUT / bin_hz) * bin_hz
    while x <= hi:
        amps.append(math.sqrt(2 * loglog_interp(f, psd, x) * enbw * math.log(2)))
        x += bin_hz
    amps.sort()
    full = PCM_FS_PP * ldo_out() / 2
    return 20 * math.log10(amps[len(amps) // 2] / full)


def i2s_noise_checks(ng: spice.Ngspice) -> list[Result]:
    """PCM1808 の入力の雑音（通過域まで。外はデジタルフィルタで落ちる）。"""
    pcm = find("acmon:PCM1808")
    vinr, vinl = node(pcm.pins["VINR"]), node(pcm.pins["VINL"])
    hi = PCM_PASS * AUDIO_FS
    own, own_psd = pcm_noise()
    snr = f"SNR {PCM_SNR_DB:g} dB、A 特性の typ"
    own_text = f"参考: PCM1808 自身 {own * 1e6:.1f} µVrms（{snr}）"
    acac_v = ACAC_INPUTS[0][0]
    paths = (
        (
            "ZMPT → VINR（JP1 = 2-3）",
            Bench(jp1="23"),
            vinr,
            zmpt_stim(),
            "100 V",
            zmpt_vrms(),
            True,
        ),
        (
            "9VAC → VINL（信号なしの動作点）",
            Bench(),
            vinl,
            [acac_stim(acac_v, 60.0)],
            f"9VAC {acac_v:g} Vrms",
            acac_v,
            False,
        ),
    )
    out = []
    for name, bench, probe, stim, base, volts, with_opamp in paths:
        path = NoisePath(bench, probe, tuple(stim), with_opamp=with_opamp)
        f, parts = path_noise(ng, path, hi)
        total, detail = summary(parts, f)
        psd = [sum(v) for v in zip(*parts.values(), strict=True)]
        worst = max(loglog_interp(f, psd, fh) for fh in harmonic_freqs())
        fundamental = abs(ac_at(ng, bench, stim, probe, 60.0)) * volts
        with_pcm = [v + own_psd for v in psd]
        floor = noise_floor_dbfs(f, with_pcm, hi)
        floor_own = noise_floor_dbfs(f, [own_psd] * len(f), hi)
        out += [
            Result(
                f"雑音 {name}（I2S。1 Hz〜{hi / 1e3:.1f} kHz）",
                f"{total * 1e6:.1f} µVrms（{detail}）",
                own_text,
                None,
            ),
            Result(
                f"同上の高調波 1 本あたり（2〜15 次の最大。{base} の基本波に対して）",
                small_pct(bin_ratio(worst, fundamental)),
                f"参考: PCM1808 自身 {small_pct(bin_ratio(own_psd, fundamental))}",
                None,
            ),
            Result(
                "同上の acmon のノイズ床の予想（PCM1808 自身の雑音を足す）",
                f"{floor:.1f} dBFS",
                f"参考: PCM1808 自身だけなら {floor_own:.1f} dBFS",
                None,
            ),
        ]
    return out


def noise_checks(ng: spice.Ngspice) -> list[Result]:
    """部品自身の雑音（参考。OP アンプの雑音のモデルだけ表と突き合わせる）。"""
    return [*opamp_noise_checks(), *spi_noise_checks(ng), *i2s_noise_checks(ng)]


def capacitor_between(a: str, b: str) -> float:
    """ネット a・b の間のコンデンサの容量（並列なら合計）。"""
    caps = [
        num(p.value)
        for p in HAT_DESIGN.parts
        if p.lib_id == "Device:C" and {p.pins["1"], p.pins["2"]} == {a, b}
    ]
    if not caps:
        msg = f"{a} と {b} の間にコンデンサが無い"
        raise KeyError(msg)
    return sum(caps)


def amp_text(pairs: Sequence[tuple[float, float]], unit: float = 1e-6) -> str:
    """(周波数, 振幅) の列を「1 kHz 12 µV、…」にする。"""

    def freq(x: float) -> str:
        return f"{x / MHZ:g} MHz" if x >= MHZ else f"{x / 1e3:g} kHz"

    return "、".join(f"{freq(x)} {a / unit:.1f} µV" for x, a in pairs)


def ripple_checks(ng: spice.Ngspice) -> list[Result]:
    """電源のリップルが ADC の入力・電源に出る大きさ（振幅。周波数・大きさは仮定）。"""
    adc = find("Analog_ADC:MCP3208")
    ch0, ch7 = adc.pins["CH0"], adc.pins["CH7"]
    out_net = zmpt_amp().pins["~"]
    r5 = resistor_between(out_net, ch0)
    c3 = capacitor_between(ch0, "GND") + ADC_CPIN
    lsb = f"参考: 1 LSB = {ADC_LSB * 1e6:.0f} µV"
    opamp = [
        (
            x,
            V3V3_RIPPLE
            * 10 ** (-log_interp(OPAMP_PSRR, x) / 20)
            * abs(ac_at(ng, Bench(inject=INJECT_OPAMP), zmpt_stim(0.0), node(ch0), x)),
        )
        for x in RIPPLE_3V3_FREQS
    ]
    # 図の範囲の外: OP アンプは除去しない（出力に全部出る）とし、R5/C3 だけで減る
    bound = [
        (x, V3V3_RIPPLE / math.hypot(1, 2 * math.pi * x * r5 * c3)) for x in PMIC_FSW
    ]
    own = [
        (x, V3V3_RIPPLE * 10 ** (-log_interp(ADC_PSR, x) / 20))
        for x in (*RIPPLE_3V3_FREQS, *PMIC_FSW)
    ]
    amp5 = AG5405_RIPPLE_PP / 2
    ldo_out_ripple = [
        (x, amp5 * 10 ** (-log_interp(LDO_PSRR, x) / 20)) for x in RIPPLE_5V_FREQS
    ]
    ch7_ripple = [
        (
            x,
            amp5
            * abs(ac_at(ng, Bench(inject=INJECT_5V), zmpt_stim(0.0), node(ch7), x)),
        )
        for x in RIPPLE_5V_FREQS
    ]
    v3 = f"3.3V のリップル 振幅 {V3V3_RIPPLE * 1e3:g} mV（仮定）"
    return [
        Result(
            f"{v3} → CH0（MCP6002 の電源除去の図）",
            amp_text(opamp),
            lsb,
            None,
        ),
        Result(
            f"{v3} → CH0（Pi の PMIC のスイッチング。図の範囲外なので OP アンプは"
            "除去しないとし、R5/C3 だけ）",
            amp_text(bound),
            lsb,
            None,
        ),
        Result(
            f"{v3} → MCP3208 自身の電源除去（図 2-29。条件は VDD = VREF = 5 V）",
            amp_text(own),
            lsb,
            None,
        ),
        Result(
            f"5V のリップル {AG5405_RIPPLE_PP * 1e3:g} mVp-p（Ag5405。周波数は"
            "記載が無いので仮定。FB1 は素通しとした）→ C16（LDO の後）/ CH7 の振幅",
            f"{amp_text(ldo_out_ripple)} / {amp_text(ch7_ripple)}",
            "参考: PCM1808 の電源除去は規定が無い",
            None,
        ),
    ]


def alias_checks(ng: spice.Ngspice) -> list[Result]:
    """取り込みの折り返し（60 Hz に対する利得と、折り返して出る周波数）。"""
    ch0 = node(find("Analog_ADC:MCP3208").pins["CH0"])
    pcm = find("acmon:PCM1808")
    fs = float(ZMPT_RATE)
    g60 = abs(ac_at(ng, Bench(), zmpt_stim(), ch0, 60.0))
    items = []
    for x in ALIAS_FREQS:
        db = 20 * math.log10(abs(ac_at(ng, Bench(), zmpt_stim(), ch0, x)) / g60)
        alias = abs(x - round(x / fs) * fs)
        items.append(f"{x / 1e3:g} kHz {db:+.1f} dB → {alias / 1e3:g} kHz")
    mod = PCM_OSR * AUDIO_FS
    pcm_paths = (
        ("VINL", "VINL", Bench(), [acac_stim(1.0, 60.0)]),
        ("VINR", "VINR（JP1 = 2-3）", Bench(jp1="23"), zmpt_stim()),
    )
    pcm_items = []
    for pin, name, bench, stim in pcm_paths:
        probe = node(pcm.pins[pin])
        ratio = abs(ac_at(ng, bench, stim, probe, mod)) / abs(
            ac_at(ng, bench, stim, probe, 60.0)
        )
        pcm_items.append(f"{name} {20 * math.log10(ratio):+.1f} dB")
    return [
        Result(
            "折り返し ZMPT → CH0（60 Hz に対する利得 → 8 kSPS での折り返し先）",
            "、".join(items),
            "参考: R3・C11 から先だけ。ZMPT101B 自身の帯域は入っていない",
            None,
        ),
        Result(
            f"PCM1808 の変調器の周波数 {mod / 1e6:.3f} MHz での基板の RC の減衰"
            "（60 Hz に対して）",
            "、".join(pcm_items),
            "参考: PCM1808 内部のアンチエイリアス LPF は規定が無いので入っていない",
            None,
        ),
    ]


@dataclass(frozen=True)
class EarthPath:
    """PE の影響を見る経路（回路の条件、ADC の入力の節点）。"""

    name: str
    bench: Bench
    probe: str
    note: str = ""


def earth_paths() -> tuple[EarthPath, EarthPath, EarthPath]:
    """CH0（SPI）・VINR（I2S の ZMPT 系統）・VINL（9VAC 系統）。"""
    pcm = find("acmon:PCM1808").pins
    ch0 = node(find("Analog_ADC:MCP3208").pins["CH0"])
    cut = f"。{PCM_PASS * AUDIO_FS / 1e3:.1f} kHz より上はデジタルフィルタで落ちる"
    return (
        EarthPath("ZMPT → CH0", Bench(), ch0),
        EarthPath("ZMPT → VINR", Bench(jp1="23"), node(pcm["VINR"]), cut),
        EarthPath("9VAC → VINL", Bench(), node(pcm["VINL"]), cut),
    )


def earth_stim(line: float, neutral: float, farads: float, end: str) -> list[str]:
    """PE を基準にした L・N の電圧と、巻線間の容量を入れた電源基板。

    ZMPT101B の一次は R1・R2 の間の短絡（1:1 の電流で二次へ）、Block AVB は理想変圧器と
    直列の抵抗。容量は、二次の信号側の端と、一次の end 側の端（1 か 2 番ピン）の間に
    集中させる。
    """
    out, acac = node(zmpt_out()), node(acac_in())
    ratio = T1_NO_LOAD * T1_SECONDARY / T1_PRIMARY
    lines = [
        f"VLINE ac1 0 DC 0 AC {line:g}",
        f"VNEUTRAL ac2 0 DC 0 AC {neutral:g}",
        f"RPWR1 ac1 zp1 {pwr_ohms('R1'):.6g}",
        f"RPWR2 ac2 zp2 {pwr_ohms('R2'):.6g}",
        "VPRIMARY zp1 zp2 DC 0",
        f"FSECONDARY 0 {out} VPRIMARY 1",
        f"RBURDEN {out} 0 {pwr_ohms('R3'):.6g}",
        burden_cap(),
        f"EAVB avb_emf 0 ac1 ac2 {ratio:.6g}",
        f"RAVB avb_emf {acac} {T1_OHMS:.6g}",
    ]
    if farads:
        lines += [
            f"CZMPT zp{end} {out} {farads:.6g}",
            f"CAVB ac{end} {acac} {farads:.6g}",
        ]
    return lines


def earth_vectors(
    ng: spice.Ngspice, path: EarthPath, farads: float, f0: float
) -> list[complex]:
    """容量 0 のときに対する読みの比（容量の位置と、L・N の入れ替わりの 4 通り）。"""
    ref = ac_at(ng, path.bench, earth_stim(1.0, 0.0, 0.0, "1"), path.probe, f0)
    return [
        ac_at(ng, path.bench, earth_stim(*poles, farads, end), path.probe, f0) / ref
        for poles in ((1.0, 0.0), (0.0, -1.0))
        for end in ("1", "2")
    ]


def earth_shift(ng: spice.Ngspice, path: EarthPath, farads: float, f0: float) -> float:
    """容量による振幅の変化（4 通りの最大）。"""
    return max(abs(abs(z) - 1) for z in earth_vectors(ng, path, farads, f0))


def earth_c_limit(ng: spice.Ngspice, path: EarthPath, f0: float) -> str:
    """振幅の変化が HARM_LIMIT に届く容量（対数の二分法）の文字列。"""
    lo, hi = EARTH_C_RANGE
    if earth_shift(ng, path, hi, f0) < HARM_LIMIT:
        return f"{hi * 1e9:g} nF より上"
    while hi / lo > 1 + GAIN_TOL:
        mid = math.sqrt(lo * hi)
        if earth_shift(ng, path, mid, f0) < HARM_LIMIT:
            lo = mid
        else:
            hi = mid
    return f"約 {lo * 1e12:.0f} pF"


def earth_common(ng: spice.Ngspice, path: EarthPath, f0: float) -> float:
    """L・N がそろって PE に対して 1 V 動いたときの読み（容量 EARTH_C、最大の位置）。"""
    return max(
        abs(ac_at(ng, path.bench, earth_stim(1.0, 1.0, EARTH_C, e), path.probe, f0))
        for e in ("1", "2")
    )


def earth_checks(ng: spice.Ngspice) -> list[Result]:
    """GND を PE に落としたとき、巻線間の容量で読みがずれる大きさ。"""
    f0, top = 60.0, 60.0 * HARMONICS
    paths = earth_paths()
    pf = f"{EARTH_C * 1e12:g} pF"
    # 容量の電流の半分は R1・R2 の一方を通って一次電流も変えるので、直接の分の 1.5 倍
    hand = 1.5 * 2 * math.pi * f0 * EARTH_C * zmpt_series() / 2
    got = max(abs(z - 1) for z in earth_vectors(ng, paths[0], EARTH_C, f0))
    out = [
        Result(
            f"PE の結合のモデル（{paths[0].name}、{pf}、{f0:g} Hz のベクトルのずれ）",
            pct(got),
            f"手計算 {pct(hand)} ± {GAIN_TOL:.0%}",
            abs(got / hand - 1) <= GAIN_TOL,
        )
    ]
    for path in paths:
        base = LINE_V * abs(
            ac_at(ng, path.bench, earth_stim(1.0, 0.0, 0.0, "1"), path.probe, f0)
        )
        shift = [earth_shift(ng, path, EARTH_C, x) for x in (f0, top)]
        third = earth_common(ng, path, EARTH_CM_HARMONIC) / base
        noise = [(x, earth_common(ng, path, x)) for x in EARTH_CM_FREQS]
        worst = max(v for _, v in noise)
        limit = earth_c_limit(ng, path, f0)
        out += [
            Result(
                f"PE: {path.name} の振幅の変化（{pf} あたり、最大）",
                f"{f0:g} Hz {small_pct(shift[0])}、{top:g} Hz {small_pct(shift[1])}"
                "（その次数自身に対して）",
                f"参考: {f0:g} Hz で {pct(HARM_LIMIT)} に届く容量は {limit}",
                None,
            ),
            Result(
                f"PE: N の対地電圧 1 V（{EARTH_CM_HARMONIC:g} Hz）が {path.name} に"
                f"出る大きさ（{pf} あたり）",
                f"{LINE_V:g} V に対して {small_pct(third)}",
                f"参考: {pct(HARM_LIMIT)} に届く対地電圧 {HARM_LIMIT / third:.1f} V",
                None,
            ),
            Result(
                f"PE: L・N にそろって乗る雑音 1 V が {path.name} に出る大きさ"
                f"（{pf} あたり）",
                f"{amp_text(noise)}（{LINE_V:g} V の RMS への上乗せは"
                f"最大 {small_pct(math.hypot(1, worst / base) - 1)}）",
                f"参考: {LINE_V:g} V のとき {base * 1e3:.0f} mV{path.note}",
                None,
            ),
        ]
    return out


def main() -> int:
    """全項目を実行して表を出す。"""
    ng = spice.Ngspice()
    results: list[Result] = []
    for check in (
        diode_checks,
        acac_checks,
        flat_checks,
        zmpt_checks,
        startup_checks,
        kick_checks,
        dip_checks,
        surge_checks,
        poe_checks,
        tolerance_checks,
        pi_checks,
        halt_checks,
        noise_checks,
        ripple_checks,
        alias_checks,
        earth_checks,
    ):
        results += check(ng)
    for r in results:
        mark = {True: "OK  ", False: "FAIL", None: "参考"}[r.ok]
        limit = f"  [{r.limit}]" if r.limit else ""
        print(f"{mark} {r.item}: {r.value}{limit}")
    failed = [r for r in results if r.ok is False]
    print(f"\n{len(results)} 項目、不合格 {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
