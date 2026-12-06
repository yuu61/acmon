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
FP_SOD123 = "Diode_SMD:D_SOD-123"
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
    "100k": ("C25803", "0603WAF1003T5E", "100kΩ ±1% 0603"),
}
R1206 = {
    "1.8k": ("C22108", "1206W4F1801T5E", "1.8kΩ ±1% 250mW 1206"),
}
CAPS = {
    ("100n", FP_C0603): ("C14663", "CC0603KRX7R9BB104", "100nF 50V X7R 0603"),
    ("10n", FP_C0603): ("C57112", "0603B103K500NT", "10nF 50V X7R 0603"),
    ("1u", FP_C0603): ("C15849", "CL10A105KB8NNNC", "1µF 50V X5R 0603"),
    ("10u", FP_C0805): ("C15850", "CL21A106KAYNNNE", "10µF 25V X5R 0805"),
    ("4.7u", FP_C0805): ("C1779", "CL21A475KAQNNNE", "4.7µF 25V X5R 0805"),
}
MCP6002 = {"lcsc": "C7377", "mpn": "MCP6002T-I/SN"}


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


def diode(ref: str, at: Pos, nets: Nets) -> Part:
    """1N4148W を追加する。nets は (カソード, アノード) のネット。"""
    x, y, rot = at
    return add(
        Part(
            ref,
            "Diode:1N4148W",
            "1N4148W",
            FP_SOD123,
            x,
            y,
            rot,
            {"1": nets[0], "2": nets[1]},
            lcsc="C81598",
            mpn="1N4148W",
            desc="75V 150mA スイッチングダイオード SOD-123",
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
        mpn="2x20 ピンソケット 2.54mm (高さ8.5mm)",
        desc="Raspberry Pi 40ピン用 メス 2x20",
        assembly="HAND",
    ),
)
# 電源フラグ（ERC 用。部品ではない）は gen_sch.py 側で置く。

# ==========================================================================
# B. 精密基準電圧 VREF=3.000V（行 y=18）と 中点 VMID=1.500V（行 y=21）
# ==========================================================================
add(
    Part(
        "U2",
        "Reference_Voltage:REF3030",
        "REF3030AIDBZR",
        "Package_TO_SOT_SMD:SOT-23",
        42,
        18,
        0,
        {"IN": "+3V3", "OUT": "VREF", "GND": "GND"},
        lcsc="C38423",
        mpn="REF3030AIDBZR",
        desc="3.0V 直列型基準 SOT-23",
    ),
)
cap("C9", "100n", (37, 18, 0), ("+3V3", "GND"))  # REF3030 入力
cap("C7", "1u", (48, 19.5, 0), ("VREF", "GND"))  # VREF 主デカップリング
cap("C8", "100n", (52, 19.5, 0), ("VREF", "GND"))  # VREF HF デカップリング
tp("TP1", (56, 18), "VREF")
res("R6", "10k", (60, 19.5, 0), ("VREF", "VMID"))  # 中点分圧 上
res("R7", "10k", (63, 22.5, 0), ("VMID", "GND"))  # 中点分圧 下
# 中点 平滑 (5kΩ·10µF → fc≈3Hz)
cap("C6", "10u", (66, 22.5, 0), ("VMID", "GND"), fp=FP_C0805)
tp("TP2", (69, 21), "VMID")

# ==========================================================================
# C. ZMPT101B モジュール入力 → AC結合 → 1.5V 再バイアス → ×1.5 → ADC CH0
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
        {"1": "+5V", "2": "ZMPT_OUT", "3": "GND", "4": "GND"},
        mirror=True,
        mpn="1x4 ピンヘッダ 2.54mm",
        desc=(
            "ZMPT101B モジュール接続"
            "（モジュールと同順 VCC/OUT/GND/GND、4P ストレート結線）"
        ),
        assembly="HAND",
    ),
)
cap("C4", "100n", (36, 54, 0), ("+5V", "GND"))
cap("C5", "10u", (40, 54, 0), ("+5V", "GND"), fp=FP_C0805)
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
res("R4", "20k", (67, 50.5, 0), ("ZFB", "ZFB_AC"))  # Rg → ゲイン 1+10k/20k = 1.5
# DC ゲイン 1 (fc≈0.8Hz)
cap("C2", "10u", (67, 55.5, 0), ("ZFB_AC", "GND"), fp=FP_C0805)
res("R3", "10k", (78, 47.5, 0), ("ZAMP_OUT", "ZFB"))  # Rf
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
        "MCP3208-CI/SL",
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
        lcsc="C16939",
        mpn="MCP3208-CI/SL",
        desc=(
            "12bit 8ch SAR ADC SOIC-16（在庫少: 代替 C626764=同T&R品 / C2979740=BI/SL）"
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
        "Connector_Generic:Conn_01x07",
        "ADC_EXP",
        "Connector_PinHeader_2.54mm:PinHeader_1x07_P2.54mm_Vertical",
        112,
        46,
        0,
        {
            "1": "ADC_CH2",
            "2": "ADC_CH3",
            "3": "ADC_CH4",
            "4": "ADC_CH5",
            "5": "ADC_CH6",
            "6": "ADC_CH7",
            "7": "GND",
        },
        mpn="1x7 ピンヘッダ 2.54mm",
        desc="ADC 拡張 CH2-7（未実装）",
        assembly="DNP",
    ),
)

# ==========================================================================
# E. AC-ACアダプタ二次 → 分圧 → AC結合 → クランプ → 3.5mm ライン出力（行 y=86）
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
        mpn="2P 端子台 5.08mm",
        desc="AC-AC アダプタ二次 9VAC 入力（SELVのみ）",
        assembly="HAND",
    ),
)
# Rtop: 13Vrms 時 84mW
res("R9", "1.8k", (22, 86, 90), ("AC_IN", "AC_DIV"), fp=FP_R1206)
res("R10", "100", (27, 87.5, 0), ("AC_DIV", "GND"))  # Rbottom
cap("C14", "4.7u", (32, 86, 90), ("AC_DIV", "AUDIO_OUT"), fp=FP_C0805)  # AC 結合
res("R11", "100k", (37, 87.5, 0), ("AUDIO_OUT", "GND"))  # 結合後ノードの DC ブリーダ
# 正側クランプ（3段直列）: AUDIO_OUT → D1 → D2 → D3 → GND
diode("D1", (42, 87.5, 90), ("CLAMP_P1", "AUDIO_OUT"))
diode("D2", (42, 92.5, 90), ("CLAMP_P2", "CLAMP_P1"))
diode("D3", (42, 97.5, 90), ("GND", "CLAMP_P2"))
# 負側クランプ（3段直列）: GND → D4 → D5 → D6 → AUDIO_OUT
diode("D6", (48, 87.5, 270), ("AUDIO_OUT", "CLAMP_N2"))
diode("D5", (48, 92.5, 270), ("CLAMP_N2", "CLAMP_N1"))
diode("D4", (48, 97.5, 270), ("CLAMP_N1", "GND"))
tp("TP5", (54, 86), "AUDIO_OUT")
add(
    Part(
        "J4",
        "Connector_Audio:AudioJack4",
        "PJ-320D-4A",
        "Connector_Audio:Jack_3.5mm_KoreanHropartsElec_PJ-320D-4A_Horizontal",
        68,
        84,
        0,
        {"T": "AUDIO_OUT", "R1": "AUDIO_OUT", "R2": "GND", "S": "GND"},
        mirror=True,
        lcsc="C95562",
        mpn="PJ-320D-4A",
        desc="3.5mm ジャック SMD（L/R 同一信号、USBカード LINE IN へ）",
    ),
)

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
    (30, 36, "C. ZMPT101B 入力: AC結合 → 1.5V再バイアス → ×1.5 → ADC CH0", 2.0),
    (106, 6, "D. ADC MCP3208 (SPI0 CE0)", 2.0),
    (6, 78, "E. AC-ACアダプタ二次 → 分圧/AC結合/クランプ → USBカード LINE IN", 2.0),
    (128, 74, "F. テストポイント / 取付穴", 2.0),
]

NOTES = (
    "設計メモ\n"
    "・100V(一次側)はこの基板に一切来ない。"
    "ZMPT101Bモジュールと AC-ACアダプタが各1段の絶縁。\n"
    "・ZMPT101B モジュールは 5V 給電"
    "（搭載LM358は3.3Vだと同相入力範囲/出力振幅が足りない）。\n"
    "  出力(2.5V中心)を C1 で切り離し、VMID=1.5V に再バイアスして MCP6002 で ×1.5。\n"
    "・目標レベル: 100Vrms 入力で モジュール出力 0.50Vrms → ADC 0.75Vrms(1.06Vpk)。\n"
    "  ADC 上限 1.5Vpk まで +41%（スウェル 107V は +7%）。"
    "モジュールの半固定で合わせる。\n"
    "・CH1 = VMID 監視（バイアス健全性の診断用）。CH2-7 は J5（未実装）へ。\n"
    "・音声系: 9VAC公称で 0.47Vrms、無負荷13Vrms+15%でも 0.78Vrms(1.1Vpk)。\n"
    "  クランプは 1N4148W 3段直列×逆並列（通常レベルで導通させない）。\n"
    "・acmon 起動は -audio-format S16_LE（UCA222 は 16bit）。"
)
NOTES_POS = (106, 72)
