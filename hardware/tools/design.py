"""acmon HAT の設計データ（回路図・基板・BOM の唯一の正）。

座標は回路図シート上の位置で、単位は 2.54mm グリッド。rot は反時計回りの度数、
mirror=True は左右反転（rot=0 のときのみ使う）。
pins はピン名またはピン番号からネット名への対応。None は無接続（no_connect）。
ネット名 GND/+3V3/+5V は電源シンボル、それ以外はローカルラベルで、一直線に並んだ
同一ネットのピンは gen_sch.py が実線ワイヤで結ぶ。
"""

from __future__ import annotations

from dataclasses import dataclass, field

G = 2.54  # 回路図グリッド[mm]

Pos = tuple[float, float, int]  # 回路図上の x, y（グリッド単位）と回転角（度）
Nets = tuple[str, str]  # 2 端子部品の各ピンのネット

FP_R0603 = "Resistor_SMD:R_0603_1608Metric"
FP_R1206 = "Resistor_SMD:R_1206_3216Metric"
FP_C0603 = "Capacitor_SMD:C_0603_1608Metric"
FP_C0805 = "Capacitor_SMD:C_0805_2012Metric"
FP_SOT23 = "Package_TO_SOT_SMD:SOT-23"
FP_TP = "TestPoint:TestPoint_Pad_D1.5mm"


@dataclass
class Part:
    """回路図シンボル 1 個（複数ユニットの部品はユニットごとに 1 個）。"""

    ref: str
    lib_id: str
    value: str
    footprint: str
    x: float  # グリッド単位
    y: float
    rot: int = 0
    pins: dict[str, str | None] = field(default_factory=dict)
    unit: int = 1
    lcsc: str = ""
    mpn: str = ""
    desc: str = ""
    # JLC=JLCPCB で SMT 実装 / HAND=手はんだ / NONE=部品なし(TP・穴) / DNP=未実装
    assembly: str = "JLC"
    in_bom: bool = True
    on_board: bool = True
    mirror: bool = False


PARTS: list[Part] = []


def add(p: Part) -> Part:
    """部品を PARTS に登録して返す。"""
    PARTS.append(p)
    return p


# --------------------------------------------------------------------------
# LCSC 部品番号
# （2026-12-06 に JLCPCB/LCSC の部品ページで型番・パッケージ・仕様を確認済み）
# --------------------------------------------------------------------------
R0603 = {
    "100": ("C22775", "0603WAF1000T5E", "100Ω ±1% 0603"),
    "1k": ("C21190", "0603WAF1001T5E", "1kΩ ±1% 0603"),
    "10k": ("C25804", "0603WAF1002T5E", "10kΩ ±1% 0603"),
    "20k": ("C4184", "0603WAF2002T5E", "20kΩ ±1% 0603"),
    "68k": ("C23231", "0603WAF6802T5E", "68kΩ ±1% 0603"),
    # LDO（U5）の分圧は ±0.1% 薄膜（出力の最悪値を PCM1808 の下限 4.5V の上に保つ）
    "9.09k": ("C861611", "RT0603BRD079K09L", "9.09kΩ ±0.1% 25ppm 薄膜 0603"),
    "66.5k": ("C861515", "RT0603BRD0766K5L", "66.5kΩ ±0.1% 25ppm 薄膜 0603"),
    "100k": ("C25803", "0603WAF1003T5E", "100kΩ ±1% 0603"),
}
R1206 = {
    "2k": ("C17944", "1206W4F2001T5E", "2kΩ ±1% 250mW 1206"),
}
CAPS = {
    ("100n", FP_C0603): ("C14663", "CC0603KRX7R9BB104", "100nF 50V X7R 0603"),
    ("10n", FP_C0603): ("C57112", "0603B103K500NT", "10nF 50V X7R 0603"),
    ("1u", FP_C0603): ("C15849", "CL10A105KB8NNNC", "1µF 50V X5R 0603"),
    ("10u", FP_C0805): ("C15850", "CL21A106KAYNNNE", "10µF 25V X5R 0805"),
    ("4.7u", FP_C0805): ("C1779", "CL21A475KAQNNNE", "4.7µF 25V X5R 0805"),
}
MCP6002 = {"lcsc": "C7377", "mpn": "MCP6002T-I/SN"}
FP_L0603 = "Inductor_SMD:L_0603_1608Metric"


def res(ref: str, value: str, at: Pos, nets: Nets, *, fp: str = FP_R0603) -> Part:
    """抵抗を追加する。nets は (1 番ピン, 2 番ピン) のネット。"""
    table = R1206 if fp == FP_R1206 else R0603
    lcsc, mpn, desc = table[value]
    x, y, rot = at
    return add(
        Part(
            ref,
            "Device:R",
            value,
            fp,
            x,
            y,
            rot,
            {"1": nets[0], "2": nets[1]},
            lcsc=lcsc,
            mpn=mpn,
            desc=desc,
        ),
    )


def cap(ref: str, value: str, at: Pos, nets: Nets, *, fp: str = FP_C0603) -> Part:
    """コンデンサを追加する。nets は (1 番ピン, 2 番ピン) のネット。"""
    lcsc, mpn, desc = CAPS[value, fp]
    x, y, rot = at
    return add(
        Part(
            ref,
            "Device:C",
            value,
            fp,
            x,
            y,
            rot,
            {"1": nets[0], "2": nets[1]},
            lcsc=lcsc,
            mpn=mpn,
            desc=desc,
        ),
    )


def dual_diode(ref: str, at: Pos, nets: Nets) -> Part:
    """BAV99（2 個直列）を追加する。nets は (アノード端, カソード端) のネット。

    ピン 1 = 一方のダイオードのアノード、2 = もう一方のカソード、3 = 中点（使わない）。
    """
    x, y, rot = at
    return add(
        Part(
            ref,
            "Diode:BAV99",
            "BAV99",
            FP_SOT23,
            x,
            y,
            rot,
            {"1": nets[0], "2": nets[1], "3": None},
            lcsc="C2500",
            mpn="BAV99,215",
            desc="スイッチングダイオード 2 個直列 100V 215mA SOT-23（1N4148 相当）",
        ),
    )


def tp(ref: str, at: tuple[float, float], net: str) -> Part:
    """テストポイント（パッドのみ、部品なし）を追加する。"""
    x, y = at
    return add(
        Part(
            ref,
            "Connector:TestPoint",
            net.lstrip("/+"),
            FP_TP,
            x,
            y,
            0,
            {"1": net},
            assembly="NONE",
            in_bom=False,
        ),
    )


# ==========================================================================
# A. Raspberry Pi 40 ピン（J1）
# ==========================================================================
J1_NETS: dict[str, str | None] = {str(i): None for i in range(1, 41)}
J1_NETS.update(
    {
        "1": "+3V3",
        "17": "+3V3",
        "2": "+5V",
        "4": "+5V",
        "19": "SPI_MOSI",
        "21": "SPI_MISO",
        "23": "SPI_SCLK",
        "24": "SPI_CE0",
        # I2S（Pi はクロックを受ける側。PCM1808 がマスタ）
        "12": "I2S_BCK",  # GPIO18 PCM_CLK
        "35": "I2S_LRCK",  # GPIO19 PCM_FS
        "38": "I2S_DOUT",  # GPIO20 PCM_DIN
    },
)
for _g in ("6", "9", "14", "20", "25", "30", "34", "39"):
    J1_NETS[_g] = "GND"

add(
    Part(
        "J1",
        "Connector_Generic:Conn_02x20_Odd_Even",
        "RPi_GPIO_2x20",
        "Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical",
        20,
        36,
        0,
        J1_NETS,
        mpn="2x20 スタッキングヘッダ 2.54mm 本体 8.5mm・尾 11mm（Adafruit #2223）",
        desc=(
            "Raspberry Pi 40ピン用 メス 2x20、上へ延長ピン"
            "（電源基板 acmon-pwr のソケットを挿す）"
        ),
        assembly="HAND",
    ),
)
# Pi 4 の J14（PoE: Ethernet トランスのセンタータップ 4 本）を電源基板の J5 へ通すだけの
# 2x2 スタッキングヘッダ。この基板では無接続で、ほかの銅箔から 2mm 離す
# （acmon-hat.kicad_dru）。ピン n は Pi の J14 の n 番と電源基板の J5 の n 番に重なる
add(
    Part(
        "J6",
        "Connector_Generic:Conn_02x02_Odd_Even",
        "PoE_J14",
        "Connector_PinSocket_2.54mm:PinSocket_2x02_P2.54mm_Vertical",
        18,
        58,
        0,
        {"1": None, "2": None, "3": None, "4": None},
        mpn="2x2 スタッキングヘッダ 2.54mm 本体 8.5mm・尾 11mm（J1 と同じ物を切る）",
        desc="Pi の J14（PoE）を電源基板 J5 へ通す（この基板では無接続）",
        assembly="HAND",
    ),
)
# 電源フラグ（ERC 用。部品ではない）は gen_sch.py 側で置く。

# ==========================================================================
# B. 精密基準電圧 VREF=3.000V（行 y=18）と 中点 VMID=1.500V（行 y=21）
# ==========================================================================
# 3.3V から給電する（ドロップアウト最大 20mV）。5V 給電の基準は 3.3V が無い間も
# MCP3208 の VREF に電圧をかけ、絶対最大定格（VDD+0.6V）を超えるので使わない。
add(
    Part(
        "U2",
        # Vref ピンを power_out にしたプロジェクト版（acmon-hat/acmon.kicad_sym）
        "acmon:REF2030",
        "REF2030AIDDCR",
        "Package_TO_SOT_SMD:SOT-23-5",
        42,
        18,
        0,
        # EN は VIN-0.7V 以上で動作。Vbias(=VREF/2) は使わない（VMID は分圧で作る）
        {"IN": "+3V3", "EN": "+3V3", "GND": "GND", "Vref": "VREF", "Vbias": None},
        lcsc="C528704",
        mpn="REF2030AIDDCR",
        desc="3.0V 低ドリフト基準 8ppm/°C ±0.05% SOT-23-5",
    ),
)
cap("C9", "100n", (35, 18, 0), ("+3V3", "GND"))  # REF2030 入力
cap("C7", "1u", (48, 19.5, 0), ("VREF", "GND"))  # VREF 主デカップリング
cap("C8", "100n", (52, 19.5, 0), ("VREF", "GND"))  # VREF HF デカップリング
tp("TP1", (56, 18), "VREF")
res("R6", "10k", (60, 19.5, 0), ("VREF", "VMID"))  # 中点分圧 上
res("R7", "10k", (63, 22.5, 0), ("VMID", "GND"))  # 中点分圧 下
# 中点 平滑 (5kΩ·10µF → fc≈3Hz)
cap("C6", "10u", (66, 22.5, 0), ("VMID", "GND"), fp=FP_C0805)
tp("TP2", (69, 21), "VMID")

# ==========================================================================
# C. ZMPT101B（電源基板）入力 → AC結合 → 1.5V 再バイアス → ×4.4 → ADC CH0
#    （行 y=45/46）
# ==========================================================================
add(
    Part(
        "J2",
        "Connector_Generic:Conn_01x04",
        "ZMPT101B",
        "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical",
        35,
        45,
        0,
        {"1": "ZMPT_5V", "2": "ZMPT_OUT", "3": "GND", "4": "GND"},
        mirror=True,
        mpn="1x4 ピンヘッダ 2.54mm（秋月 PH-1x40SG を切る。嵌合側のピン 6.1mm）",
        desc=(
            "ZMPT 入力（電源基板の裏面の J2 のソケットに挿さる。"
            "1=5V（電源基板では無接続）2=OUT 3,4=GND）"
        ),
        assembly="HAND",
    ),
)
# 基板の外（ケーブル・モジュール）へ出す 5V の保護。短絡すると PTC が自己発熱で
# 高抵抗になり、電流は約 0.1A（5V × 0.1A が PTC の消費電力 0.5W 程度で釣り合う）に
# 絞られて、Pi の 5V が下がったままにならない。遮断するまでの間は大きな電流が流れる
# ので、Pi の 5V の一時的な低下までは防げない。
# 電源基板（acmon-pwr）の J2 は 1 番が無接続なので、電源基板と組むときは使われない
add(
    Part(
        "F1",
        "Device:Polyfuse_Small",
        "100mA",
        "Fuse:Fuse_0805_2012Metric",
        41,
        40,
        90,
        {"1": "+5V", "2": "ZMPT_5V"},
        lcsc="C20975",
        mpn="SMD0805P010TF",
        desc="自己復帰型ヒューズ（PTC）保持 100mA / 遮断 300mA 15V 0805（J2 の 5V 用）",
    ),
)
cap("C4", "100n", (36, 54, 0), ("ZMPT_5V", "GND"))
cap("C5", "10u", (40, 54, 0), ("ZMPT_5V", "GND"), fp=FP_C0805)
tp("TP3", (44, 45), "ZMPT_OUT")
cap("C1", "1u", (50, 45, 90), ("ZMPT_OUT", "ZIN_AC"))  # AC結合 (100k と fc≈1.6Hz)
res("R1", "100k", (55, 43.5, 180), ("ZIN_AC", "VMID"))  # 再バイアス
res("R2", "10k", (60, 45, 90), ("ZIN_AC", "ZIN_BUF"))  # 入力保護(過大入力時の電流制限)
add(
    Part(
        "U3",
        "Amplifier_Operational:MCP6002-xSN",
        "MCP6002T-I/SN",
        "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
        70,
        46,
        0,
        {"+": "ZIN_BUF", "-": "ZFB", "~": "ZAMP_OUT"},
        unit=1,
        desc="1MHz RRIO デュアルOPアンプ SOIC-8",
        **MCP6002,
    ),
)
res("R4", "20k", (67, 50.5, 0), ("ZFB", "ZFB_AC"))  # Rg → ゲイン 1+68k/20k = 4.4
# DC ゲイン 1 (fc≈0.8Hz)
cap("C2", "10u", (67, 55.5, 0), ("ZFB_AC", "GND"), fp=FP_C0805)
res("R3", "68k", (78, 47.5, 0), ("ZAMP_OUT", "ZFB"))  # Rf
res("R5", "1k", (84, 46, 90), ("ZAMP_OUT", "ADC_CH0"))  # ADC 駆動分離
tp("TP4", (88, 46), "ADC_CH0")
cap("C3", "10n", (91, 47.5, 0), ("ADC_CH0", "GND"))  # キックバック吸収 (1k と fc≈16kHz)

# U3B: VMID のボルテージフォロワ → CH1（バイアス監視用）
add(
    Part(
        "U3",
        "Amplifier_Operational:MCP6002-xSN",
        "MCP6002T-I/SN",
        "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
        70,
        66,
        0,
        {"+": "VMID", "-": "VMID_BUF", "~": "VMID_BUF"},
        unit=2,
        **MCP6002,
    ),
)
res("R12", "1k", (84, 66, 90), ("VMID_BUF", "ADC_CH1"))
cap("C11", "10n", (91, 67.5, 0), ("ADC_CH1", "GND"))
# U3 電源ユニット
add(
    Part(
        "U3",
        "Amplifier_Operational:MCP6002-xSN",
        "MCP6002T-I/SN",
        "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
        98,
        64,
        0,
        {"V+": "+3V3", "V-": "GND"},
        unit=3,
        **MCP6002,
    ),
)
cap("C13", "100n", (103, 64, 0), ("+3V3", "GND"))

# ==========================================================================
# D. ADC MCP3208（VDD=3.3V, VREF=3.0V, SPI0 CE0）
# ==========================================================================
add(
    Part(
        "U1",
        "Analog_ADC:MCP3208",
        "MCP3208T-CI/SL",
        "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm",
        116,
        24,
        0,
        {
            "CH0": "ADC_CH0",
            "CH1": "ADC_CH1",
            "CH2": "ADC_CH2",
            "CH3": "ADC_CH3",
            "CH4": "ADC_CH4",
            "CH5": "ADC_CH5",
            "CH6": "ADC_CH6",
            "CH7": "ADC_CH7",
            "DGND": "GND",
            "AGND": "GND",
            "Vref": "VREF",
            "Vdd": "+3V3",
            "~{CS}/SHDN": "SPI_CE0",
            "Din": "SPI_MOSI",
            "Dout": "SPI_MISO",
            "CLK": "SPI_SCLK",
        },
        lcsc="C626764",
        mpn="MCP3208T-CI/SL",
        desc=(
            "12bit 8ch SAR ADC SOIC-16 テープ品"
            "（欠品時の代替: C16939=同チューブ品 / C2979740=BI/SL）"
        ),
    ),
)
cap("C10", "100n", (126, 15, 0), ("+3V3", "GND"))
cap("C12", "10u", (130, 15, 0), ("+3V3", "GND"), fp=FP_C0805)
# CS プルアップ（起動時に非選択）
res("R8", "10k", (132, 24.5, 180), ("SPI_CE0", "+3V3"))
add(
    Part(
        "J5",
        "Connector_Generic:Conn_01x06",
        "ADC_EXP",
        "Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical",
        112,
        46,
        0,
        {
            "1": "ADC_CH2",
            "2": "ADC_CH3",
            "3": "ADC_CH4",
            "4": "ADC_CH5",
            "5": "ADC_CH6",
            "6": "GND",
        },
        mpn="1x6 ピンヘッダ 2.54mm",
        desc="ADC 拡張 CH2-6（未実装）",
        assembly="DNP",
    ),
)
# CH7: Pi の 5V 監視。LDO 入力（+5VF、フェライトビーズ後）を 1/2 に分圧して 2.5V にする
# （測れる上限は VREF×2 = 6.0V）。+5V を ADC・VREF のまわりへ引き込まないよう、
# 上側の R17 は LDO のそばに置き、分圧後の線（2.5V、100n で低インピーダンス）だけを
# U1 まで引く。抵抗 ±1% の比の誤差は最大 ±1% なので、acmon の -supply-divider で
# 校正できる
res("R17", "10k", (128, 44.5, 0), ("+5VF", "ADC_CH7"))
res("R18", "10k", (128, 49.5, 0), ("ADC_CH7", "GND"))
cap("C28", "100n", (132, 49.5, 0), ("ADC_CH7", "GND"))

# ==========================================================================
# E. 9VAC（電源基板の Block AVB）→ 分圧 → AC結合 → クランプ → PCM1808 → I2S（行 y=86）
# ==========================================================================
add(
    Part(
        "J3",
        "Connector_Generic:Conn_01x02",
        "AC_9VAC_IN",
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal",
        14,
        86,
        0,
        {"1": "AC_IN", "2": "GND"},
        mirror=True,
        # フットプリントは端子台のまま（2 穴、5.08mm 間隔）。電源基板と重ねるので、
        # 端子台の代わりに 1x3 ピンヘッダの中央のピンを抜いて立てる
        mpn=(
            "1x3 ピンヘッダ 2.54mm の中央のピンを抜いたもの"
            "（秋月 PH-1x40SG を切る。端子台の穴に立てる）"
        ),
        desc=(
            "9VAC 入力（電源基板の裏面の J3 のソケットに挿さる。"
            "測定用トランスの二次、SELV のみ）"
        ),
        assembly="HAND",
    ),
)
# Rtop: 13Vrms 時 77mW、さらに +15% で 102mW（定格 250mW）。1206 の Basic 部品
res("R9", "2k", (22, 86, 90), ("AC_IN", "AC_DIV"), fp=FP_R1206)
res("R10", "100", (27, 87.5, 0), ("AC_DIV", "GND"))  # Rbottom
# 過電圧クランプ: BAV99（1N4148 相当 2 個直列）×3 で 6 段直列、それを逆並列に 2 組。
# 分圧点 AC_DIV（C14 の前）に置く。通常の振幅（無負荷 13Vrms の +15% で 1.0Vpk、1 段
# 0.17V）でもダイオードは µA 域で流れ、温度が上がると波形の頭を削って 3 次高調波を
# 足す（tools/sim.py）。段数を増やし、C14 の後ろより信号源インピーダンスの低い分圧点
# （R9‖R10 = 95Ω）に置いて、85°C・ばらつき込みでも各次 0.05% 以内にした。
# サージは 6 段でも PCM1808 の入力電流を定格 10mA 以内に抑える（±300V で 6mA 程度）
# 正側: AC_DIV → D1 → D2 → D3 → GND
dual_diode("D1", (33, 89, 270), ("AC_DIV", "CLAMP_P1"))
dual_diode("D2", (33, 97, 270), ("CLAMP_P1", "CLAMP_P2"))
dual_diode("D3", (33, 105, 270), ("CLAMP_P2", "GND"))
# 負側: GND → D4 → D5 → D6 → AC_DIV
dual_diode("D6", (42, 89, 90), ("CLAMP_N2", "AC_DIV"))
dual_diode("D5", (42, 97, 90), ("CLAMP_N1", "CLAMP_N2"))
dual_diode("D4", (42, 105, 90), ("GND", "CLAMP_N1"))
cap("C14", "4.7u", (47, 86, 90), ("AC_DIV", "AUDIO_OUT"), fp=FP_C0805)  # AC 結合
res("R11", "100k", (51, 87.5, 0), ("AUDIO_OUT", "GND"))  # 結合後ノードの DC ブリーダ
tp("TP5", (55, 86), "AUDIO_OUT")
# 1k: Pi 停止中（PCM1808 無給電）に入力保護ダイオードへ流れる電流を 1mA 程度に制限。
# 10n と合わせて fc≈16kHz の前段フィルタ（データシート推奨範囲 100Ω/10nF〜1k/1nF）
res("R13", "1k", (58, 86, 90), ("AUDIO_OUT", "AUD_FILT"))
cap("C21", "10n", (65, 87.5, 0), ("AUD_FILT", "GND"))
# AC 結合（入力の中心は内部で 0.5VCC≈2.34V）。JP1 が既定（1-2）のとき L/R に同じ信号が
# 入る（Pi の I2S は 2ch 固定。plughw で 1ch にしたとき平均でも片側でも同じ値になる）。
# 入力抵抗 60k×2 並列=30k と fc≈5Hz（JP1 を 2-3 にすると VINL だけで 60k、fc≈2.7Hz）
cap("C22", "1u", (69, 86, 90), ("AUD_FILT", "AUD_IN"))
add(
    Part(
        "U4",
        "acmon:PCM1808",
        "PCM1808PWR",
        "Package_SO:TSSOP-14_4.4x5mm_P0.65mm",
        80,
        89,
        0,
        {
            "VINL": "AUD_IN",
            "VINR": "AUD_INR",  # JP1 で AC-AC 系統（既定）と ZMPT 系統を切り替える
            "VREF": "AUD_VREF",
            # MD1=MD0=H: マスタ 256fs（12.288MHz → fs=48kHz, BCK=64fs）
            "MD0": "+3V3",
            "MD1": "+3V3",
            "FMT": "GND",  # L: I2S 24bit
            "SCKI": "AUD_SCKI",
            "BCK": "I2S_BCK",
            "LRCK": "I2S_LRCK",
            "DOUT": "I2S_DOUT",
            "VCC": "+4V7A",
            "VDD": "+3V3",
            "AGND": "GND",
            "DGND": "GND",
        },
        lcsc="C55513",
        mpn="PCM1808PWR",
        desc="24bit 96kHz ステレオ ΔΣ ADC TSSOP-14（I2S マスタで使用）",
    ),
)
# ZMPT 系統を PCM1808 の R ch へ（JP1 を 2-3 にしたとき）。U3A の出力（ADC 用の R5 の
# 手前、低インピーダンス）から取り、VINL と同じ 1k + 10n の前段フィルタと 1µ の AC 結合
# を U4 のそばに置く（入力抵抗 60k の節点を短くする）。ADC_CH0 から取ると 60k が R5 の
# 後ろに付いて MCP3208 側の振幅が約 1.6% 変わり、PCM1808 の入力の充放電も C3 に乗る。
# 振幅は 100V で 0.748Vrms（ADC_CH0 と同じ）× 60k/(1k+60k) = 0.736Vrms = フルスケール
# 2.74Vpp（VCC 4.57V）の約 76%、約 132V でフルスケールに達する（MCP3208 側は OP アンプの
# 出力の下限で決まる 139.6V。docs/ハードウェア設計.md §7.2）。
res("R16", "1k", (58, 105, 90), ("ZAMP_OUT", "ZI2S_FILT"))
cap("C26", "10n", (64, 106.5, 0), ("ZI2S_FILT", "GND"))
cap("C27", "1u", (69, 105, 90), ("ZI2S_FILT", "ZI2S_IN"))
# VINR の入力元の切替。既定は 1-2 が銅箔でつながっている（VINR = AC-AC 系統で今までと
# 同じ L/R 同一）。2-3 に替えるには 1-2 間の銅箔をカッターで切り、2-3 をはんだで
# 橋渡しする
add(
    Part(
        "JP1",
        "Jumper:SolderJumper_3_Bridged12",
        "VINR_SEL",
        "Jumper:SolderJumper-3_P1.3mm_Bridged12_Pad1.0x1.5mm",
        77,
        105,
        0,
        {"1": "AUD_IN", "2": "AUD_INR", "3": "ZI2S_IN"},
        mirror=True,
        mpn="はんだジャンパ（基板パターン）",
        desc="PCM1808 VINR の入力元: 1-2=AC-AC 系統（既定）/ 2-3=ZMPT 系統",
        assembly="NONE",
        in_bom=False,
    ),
)
# VREF(=0.5VCC) のデカップリング（データシート推奨 0.1µ + 10µ）
cap("C19", "10u", (69, 95.5, 0), ("AUD_VREF", "GND"), fp=FP_C0805)
cap("C20", "100n", (64, 95.5, 0), ("AUD_VREF", "GND"))
# アナログ電源 VCC: Pi の 5V をフェライトビーズで濾し、LDO で 4.57V に安定化する。
# PCM1808 のフルスケールは 0.6×VCC なので、5V のままだと音声系の振幅が Pi の 5V の
# 変動（負荷変化・ケーブルの電圧降下）に比例して動き、フリッカ等の値に乗る。
add(
    Part(
        "FB1",
        "Device:FerriteBead_Small",
        "600R@100MHz",
        FP_L0603,
        44,
        72,
        90,
        {"1": "+5V", "2": "+5VF"},
        lcsc="C1002",
        mpn="GZ1608D601TF",
        desc="フェライトビーズ 600Ω@100MHz 200mA 0603",
    ),
)
cap("C23", "1u", (48, 73.5, 0), ("+5VF", "GND"))  # LDO 入力（推奨 1µF 以上）
# VOUT = 0.55V × (1 + R14/R15) = 4.574V。VFB ±1%（-40〜85°C）と抵抗 ±0.1% の最悪値で
# 4.520〜4.628V で、PCM1808 の推奨下限 4.5V を下回らない。負荷 ~10mA でドロップアウトは
# 数 mV なので、5V が約 4.58V（最悪 4.63V）以上あれば安定化される。電源基板と組んだ
# ときの 5V は、TP3 を 5.12V に合わせて Pi 側で 3A のとき 4.97〜5.03V の見積もりで
# （docs/ハードウェア設計.md §4.2）、HAT の J1 はそれより電源基板に近いぶん高い。
add(
    Part(
        "U5",
        "Regulator_Linear:TLV75801PDBV",
        "TLV75801PDBVR",
        "Package_TO_SOT_SMD:SOT-23-5",
        55,
        73,
        0,
        {"IN": "+5VF", "EN": "+5VF", "GND": "GND", "FB": "LDO_FB", "OUT": "+4V7A"},
        lcsc="C2877852",
        mpn="TLV75801PDBVR",
        desc="可変 LDO 500mA VFB=0.55V ±1% SOT-23-5（PCM1808 VCC 用）",
    ),
)
res("R14", "66.5k", (63, 73.5, 0), ("+4V7A", "LDO_FB"))
res("R15", "9.09k", (63, 77.5, 0), ("LDO_FB", "GND"))
cap("C25", "10n", (68, 73.5, 0), ("+4V7A", "LDO_FB"))  # フィードフォワード（雑音低減）
cap("C16", "10u", (72, 73.5, 0), ("+4V7A", "GND"), fp=FP_C0805)  # LDO 出力兼 VCC
cap("C15", "100n", (76, 73.5, 0), ("+4V7A", "GND"))
# デジタル電源 VDD
cap("C18", "10u", (88, 77.5, 0), ("+3V3", "GND"), fp=FP_C0805)
cap("C17", "100n", (84, 77.5, 0), ("+3V3", "GND"))
# システムクロック 12.288MHz（Pi は MCLK を出さないので基板上で作る）
add(
    Part(
        "Y1",
        "Oscillator:SG-210STF",
        "12.288MHz",
        "Oscillator:Oscillator_SMD_SeikoEpson_SG210-4Pin_2.5x2.0mm",
        95,
        85,
        0,
        {"~{ST}": "+3V3", "OUT": "AUD_SCKI", "Vcc": "+3V3", "GND": "GND"},
        mirror=True,
        lcsc="C255992",
        mpn="X1G0041710019 (SG-210STF 12.288MHz)",
        desc="CMOS 水晶発振器 12.288MHz ±50ppm 2520（ST=H で発振）",
    ),
)
cap("C24", "100n", (102, 85.5, 0), ("+3V3", "GND"))

# ==========================================================================
# F. GND テストポイントと取付穴
# ==========================================================================
tp("TP6", (132, 80), "GND")
tp("TP7", (136, 80), "GND")
for _i, _x in enumerate((132, 138, 144, 150), start=1):
    add(
        Part(
            f"H{_i}",
            "Mechanical:MountingHole",
            "M2.5",
            "MountingHole:MountingHole_2.7mm_M2.5",
            _x,
            92,
            0,
            {},
            assembly="NONE",
            in_bom=False,
        ),
    )

# 回路図上の見出しテキスト（x, y はグリッド単位）
TEXTS = [
    (8, 6, "A. Raspberry Pi 40ピン", 2.0),
    (34, 6, "B. 精密基準 VREF=3.000V / 中点 VMID=1.500V", 2.0),
    (30, 36, "C. ZMPT101B 入力: AC結合 → 1.5V再バイアス → ×4.4 → ADC CH0", 2.0),
    (106, 6, "D. ADC MCP3208 (SPI0 CE0)", 2.0),
    (6, 78, "E. 9VAC（電源基板）→ 分圧/AC結合/クランプ → PCM1808 (I2S)", 2.0),
    (128, 75.5, "F. テストポイント / 取付穴", 2.0),
    (124, 40, "Pi 5V 監視: +5VF を 1/2 に分圧 → CH7", 1.5),
    (52, 101, "ZMPT → PCM1808 R ch（JP1: 既定 1-2 = AC-AC、2-3 = ZMPT）", 1.5),
]

NOTES = (
    "設計メモ\n"
    "・100V(一次側)はこの基板に一切来ない。J6 は Pi の J14（PoE）を通すだけ。\n"
    "  ZMPT101B と測定用トランスは電源基板\n"
    "  （acmon-pwr）に載り、それぞれ絶縁 1 段。電源基板からは 40 ピンで 5V を受ける。\n"
    "・J2 には電源基板の ZMPT101B の負担抵抗 100Ω の両端が来る（GND 基準）。\n"
    "  C1 で切り離し、VMID=1.5V に再バイアスして MCP6002 で ×4.4。\n"
    "・目標レベル: 100Vrms で J2 0.170Vrms → ADC 0.748Vrms(1.06Vpk)。\n"
    "  ADC 上限 1.5Vpk まで +41%（スウェル 107V は +7%）。"
    "半固定は無く、-zmpt-cal で校正する。\n"
    "・CH1 = VMID 監視（バイアス健全性の診断用）。CH7 = Pi の 5V 監視\n"
    "  （LDO 入力 +5VF を 1/2 に分圧）。CH2-6 は J5（未実装）へ。\n"
    "・F1: J2 の 1 番に出す 5V の PTC（保持 100mA。電源基板では使わない）。\n"
    "・音声系: J3 は電源基板の Block AVB の 9V 巻線"
    "（100V で最大約 11.4Vrms の推定）で\n"
    "  約 0.54Vrms、14.95Vrms でも 0.71Vrms(1.0Vpk)。クランプは BAV99×3（6 段直列）\n"
    "  ×逆並列を分圧点に。µA 域の導通によるひずみを"
    " 85°C でも各次 0.05% 以内に抑える。\n"
    "・PCM1808 は I2S マスタ（MD1=MD0=H: 256fs、12.288MHz → 48kHz、64BCK/フレーム）。\n"
    "  Pi: dtoverlay=ugreen-dabboard,card-name=acmon\n"
    "  acmon: -audio-device plughw:CARD=acmon -audio-format S32_LE -audio-rate 48000\n"
    "  （S32_LE 以外は Pi 側のフレーム長が 64BCK と合わず、R ch がずれる）\n"
    "・JP1: VINR の入力元。既定 1-2 は AC-AC 系統（L/R 同一）。2-3 にすると\n"
    "  ZMPT 系統が R ch に入る（acmon -audio-channels 2 -zmpt-source i2s）。\n"
    "・PCM1808 のフルスケールは 0.6×VCC。VCC は LDO(U5) で 4.57V に安定化\n"
    "  （フルスケール 2.74Vpp）。Pi の 5V が約 4.6V を下回ると LDO が効かず、\n"
    "  音声系の振幅が 5V に比例して変わる（CH7 の 5V 監視で分かる）。"
)
NOTES_POS = (106, 73.5)
# 基板の外（Pi）から供給される電源の電源シンボルと PWR_FLAG（ネット, x, y）
SUPPLY_FLAGS = [("+5V", 8, 66), ("+3V3", 14, 66), ("GND", 20, 66)]
# 受動部品経由でしか給電されない電源ネットの PWR_FLAG（ネット, x, y）
PWR_FLAG_NETS = [("+5VF", 26, 66)]

# 回路図の表題欄
TITLE_BLOCK = {
    "title": "acmon AC100V 電源品質モニタ HAT",
    "date": "2026-12-06",
    "rev": "1.0",
    "comments": [
        "Raspberry Pi 4 / ZMPT101B + MCP3208 / AC-AC → PCM1808 (I2S)",
        "一次側(100V)は基板に載せない（電源基板 acmon-pwr に載せる）。SELV のみ。",
    ],
}
