"""acmon 電源基板の設計データ（回路図・基板・BOM の唯一の正）。

AC100V を受けて、Pi と HAT の 5V（Mean Well IRM-20-5 → 理想ダイオード → 40 ピンの
5V）と、
HAT の 2 系統の測定入力（ZMPT101B の負担抵抗の両端 → HAT J2、Block AVB 1,5/2/9 の
9V 巻線 → HAT J3）を作る。HAT の上に 40 ピンのソケット（裏面）で重ねる。

書式は design.py と同じ（座標は回路図のグリッド単位、pins はピン名か番号 → ネット名）。

測定系の二次側（ZMPT_OUT/ZMPT_RET、AC9_A/AC9_B）はこの基板の GND に接続しない。
基準は HAT 側で取る（HAT の J2-3/4 と J3-2 が HAT の GND）。この基板の GND には Pi の
戻り電流（最大 3A）が流れ、40 ピンの接点で十数 mV の差が出るので、ここで GND に
落とすとその差が測定信号に直列に乗る。
"""

from __future__ import annotations

from design import CAPS, FP_C0603, FP_C0805, FP_TP, G, Part

__all__ = ["NOTES", "NOTES_POS", "PARTS", "TEXTS", "TITLE_BLOCK", "G"]

PARTS: list[Part] = []

FP_R0603 = "Resistor_SMD:R_0603_1608Metric"
FP_R0414 = "Resistor_THT:R_Axial_DIN0414_L11.9mm_D4.5mm_P15.24mm_Horizontal"
FP_HDR = "Connector_PinHeader_2.54mm:PinHeader_1x{n:02d}_P2.54mm_Vertical"


def add(p: Part) -> Part:
    """部品を PARTS に登録して返す。"""
    PARTS.append(p)
    return p


def cap(
    ref: str,
    value: str,
    at: tuple[float, float, int],
    nets: tuple[str, str],
    *,
    fp: str = FP_C0603,
) -> Part:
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
# A. AC100V 入力 → ヒューズ（一次側。ここから F1・PS1・T1・R1/R2・T2 の一次まで）
# ==========================================================================
# 筐体の C8 インレットからの線を受ける。C8 は極性が無いので L/N の区別はしない
# （AC1 = ヒューズを通す側、AC2 = 他方）。端子台は 1 番（左）を AC2、2 番（右）を
# ヒューズ側にする（基板右端の縦の幹線で AC1 を右、AC2 を左に並べるため）。
add(
    Part(
        "J4",
        "Connector_Generic:Conn_01x02",
        "AC100V",
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal",
        8,
        20,
        0,
        {"1": "AC2", "2": "AC1_IN"},
        mirror=True,
        mpn="Phoenix Contact MKDS 1,5/2-5,08 (1715721)",
        desc="AC100V 入力 端子台 2P 5.08mm（C8 インレットから配線）",
        assembly="HAND",
    ),
)
# 突入（IRM-20: 20A/115Vac コールドスタート）の I²t に対し、Littelfuse の選定指針
# （パルスの I²t をヒューズの溶断 I²t の 20% 以下）を時定数 4ms 程度まで満たす 1.6A。
# 遮断容量 1500A（H 型、セラミック管）。定常は 100V で約 0.7A。
add(
    Part(
        "F1",
        "Device:Fuse",
        "T1.6A H 250V",
        "Fuse:Fuseholder_Cylinder-5x20mm_Schurter_FAB_0031-355x_Horizontal_Closed",
        16,
        19,
        90,
        {"1": "AC1_IN", "2": "AC1"},
        mpn="Schurter FAB 0031.3551 + 5x20 T1.6A H（Schurter 0001.2506 など）",
        desc="ヒューズホルダ（閉鎖型 250V 10A）+ 管ヒューズ 5x20 T1.6A 1500A@250V",
        assembly="HAND",
    ),
)

# ==========================================================================
# B. AC → 5V（Mean Well IRM-20-5、5V 4A、85〜305Vac、I/P-O/P 4.2kVac）
# ==========================================================================
add(
    Part(
        "PS1",
        "Converter_ACDC:IRM-20-5",
        "IRM-20-5",
        "Converter_ACDC:Converter_ACDC_MeanWell_IRM-20-xx_THT",
        30,
        21,
        0,
        {"AC/L": "AC1", "AC/N": "AC2", "-Vo": "GND", "+Vo": "VIRM"},
        mpn="Mean Well IRM-20-5",
        desc="AC-DC 電源モジュール 5V 4A 20W 基板実装",
        assembly="HAND",
    ),
)

# ==========================================================================
# C. 理想ダイオード（LM74700-Q1 + N-ch MOSFET）→ 40 ピンの 5V
# ==========================================================================
# Pi の USB-C からも給電されたとき、IRM-20 へ逆流させない（HAT 設計指針の
# back-powering の要件）。EN は ANODE につないで常時有効。
add(
    Part(
        "U1",
        "Power_Management:LM74700",
        "LM74700QDBVRQ1",
        "Package_TO_SOT_SMD:SOT-23-6",
        56,
        22,
        0,
        {
            "VCAP": "VCAP",
            "GND": "GND",
            "EN": "VIRM",
            "CATHODE": "+5V",
            "GATE": "GATE",
            "ANODE": "VIRM",
        },
        lcsc="C2941042",
        mpn="LM74700QDBVRQ1",
        desc="理想ダイオードコントローラ 3.2〜65V SOT-23-6",
    ),
)
add(
    Part(
        "Q1",
        # シンボルは同じ外形・同じピン配置の CSD17577Q3A のものを使う（CSD17578Q3A は
        # KiCad の標準ライブラリに Q3A 版のシンボルが無い）
        "Transistor_FET:CSD17577Q3A",
        "CSD17578Q3A",
        "acmon:TI_SON-8_3.3x3.3mm_Q3A",
        56,
        14,
        0,
        {"1": "VIRM", "2": "VIRM", "3": "VIRM", "4": "GATE", "5": "+5V"},
        lcsc="C205986",
        mpn="CSD17578Q3A",
        # LM74700-Q1 の選定指針（3A で RDS(on) 6.7〜16.7mΩ、Vth 最大 2V）を満たす
        desc="N-ch MOSFET 30V 9.4mΩ@4.5V Vth≤1.9V（理想ダイオード。ソース = IRM 側）",
    ),
)
# 40 ピンの 5V の最悪値（HAT の LDO U5 は 4.63V 以上で安定化する。Pi が 3A 引くとき）:
#   IRM-20-5 の出力 5V ±2.5%（設定・入力・負荷変動を含む。IRM-20-SPEC）→ 4.875V
#   Q1 の降下 3A × 9.4mΩ（VGS 4.5V・25°C の最大。高温では増える）≈ 0.03V
#   J1 の接点（5V 2 本・GND 8 本）3A × 12.5mΩ ≈ 0.04V。1 接点 20mΩ は HAT の
#   スタッキングヘッダ（Adafruit #2223）の図面の最大値で、このソケットの値は未確認
#   → HAT の J1 で約 4.8V。Pi 側はさらに HAT と Pi の間の接点の分（約 0.04V）下がる。
#   リップル（最大 200mVp-p、20MHz 帯域）の谷はさらに約 0.1V 低い
# データシートの最小値: VCAP 0.1µF（Ciss の 10 倍以上）、入力 22nF、出力 100nF
cap("C1", "100n", (62, 19, 0), ("VCAP", "VIRM"))
cap("C2", "10u", (44, 26.5, 0), ("VIRM", "GND"), fp=FP_C0805)
cap("C3", "100n", (48, 26.5, 0), ("VIRM", "GND"))
cap("C4", "10u", (70, 26.5, 0), ("+5V", "GND"), fp=FP_C0805)
cap("C5", "10u", (74, 26.5, 0), ("+5V", "GND"), fp=FP_C0805)
cap("C6", "100n", (78, 26.5, 0), ("+5V", "GND"))
tp("TP1", (84, 22), "+5V")
tp("TP2", (84, 30), "GND")
tp("TP3", (40, 20), "VIRM")

# ==========================================================================
# D. Raspberry Pi 40 ピン（J1、裏面のソケット。HAT の J1 の延長ピンに挿す）
# ==========================================================================
J1_NETS: dict[str, str | None] = {str(i): None for i in range(1, 41)}
J1_NETS.update({"2": "+5V", "4": "+5V"})
for _g in ("6", "9", "14", "20", "25", "30", "34", "39"):
    J1_NETS[_g] = "GND"
add(
    Part(
        "J1",
        "Connector_Generic:Conn_02x20_Odd_Even",
        "RPi_GPIO_2x20",
        "Connector_PinSocket_2.54mm:PinSocket_2x20_P2.54mm_Vertical",
        104,
        30,
        0,
        J1_NETS,
        mpn="2x20 ピンソケット 高さ8.5mm（秋月 FH-2x20SG / LCSC C5124634）",
        desc="40 ピン メス 2x20（裏面実装。HAT のスタッキングヘッダに挿す）",
        assembly="HAND",
    ),
)

# ==========================================================================
# E. 測定用トランス 2 系統（一次は AC1/AC2、二次は HAT へ。この基板の GND とは別）
# ==========================================================================
# Block AVB 1,5/2/9（2×115V / 2×9V、EN 61558-2-6 安全絶縁トランス、短絡保護不要）。
# 一次・二次とも 1 巻線だけ使う（並列接続の極性を問わずに済む）。使う巻線はピン列の
# 端の 2 本（一次 1-2、二次 10-9）。未使用の一次 4-5 も 100V が誘起される充電部、
# 二次 7-6 は浮かせる。8 は内部で無接続。
add(
    Part(
        "T1",
        "acmon:AVB_2x115V_2x9V",
        "AVB 1,5/2/9",
        "acmon:Transformer_Block_AVB_EI30",
        30,
        46,
        0,
        {
            "1": "AC1",
            "2": "AC2",
            "4": None,
            "5": None,
            "10": "AC9_A",
            "9": "AC9_B",
            "8": None,
            "7": None,
            "6": None,
        },
        mpn="Block AVB 1,5/2/9",
        desc="安全絶縁トランス 1.5VA 2×115V/2×9V EI30（HAT の AC-AC 入力用）",
        assembly="HAND",
    ),
)
add(
    Part(
        "J3",
        "Connector_Generic:Conn_01x02",
        "9VAC_OUT",
        FP_HDR.format(n=2),
        46,
        46,
        0,
        {"1": "AC9_A", "2": "AC9_B"},
        mpn="1x2 ピンヘッダ 2.54mm",
        desc="9VAC 出力 → HAT J3（極性なし。HAT 側で 2 番が GND になる）",
        assembly="HAND",
    ),
)
# ZMPT101B（2mA/2mA、1000:1000）。仕様（誤差・直線性・位相）は負担抵抗 100Ω の条件で
# だけ規定されているので 100Ω に固定する。一次電流は 100V で 1.70mA、140V で 2.38mA
# （定格 2mA の 119%、直線性の規定範囲 20〜120% の内側）。直列抵抗は L 側と N 側に 1 本
# ずつ置き、どちらの線が当たっても一次電流を抵抗 1 本で制限する。
for _ref, _x, _nets in (("R1", 14, ("AC1", "ZP1")), ("R2", 14, ("AC2", "ZP2"))):
    add(
        Part(
            _ref,
            "Device:R",
            "29.4k",
            FP_R0414,
            _x,
            62 if _ref == "R1" else 68,
            90,
            {"1": _nets[0], "2": _nets[1]},
            mpn="Vishay MBE04140C2942FC100（MBE/SMA 0414）",
            desc="金属皮膜 29.4kΩ 1% 1W 50ppm 500V、1.2/50µs サージ定格あり",
            assembly="HAND",
        ),
    )
add(
    Part(
        "T2",
        "Transformer:ZMPT101K",
        "ZMPT101B",
        "Transformer_THT:Transformer_Zeming_ZMPT101K",
        30,
        65,
        0,
        # 1-2 一次、3-4 二次（1 と 3 が同極性）
        {"1": "ZP1", "2": "ZP2", "3": "ZMPT_OUT", "4": "ZMPT_RET"},
        lcsc="C111858",
        mpn="ZMPT101B",
        desc="電圧検出用 電流トランス 2mA/2mA 4kV（HAT の ZMPT 入力用）",
        assembly="HAND",
    ),
)
add(
    Part(
        "R3",
        "Device:R",
        "100",
        FP_R0603,
        40,
        65,
        0,
        {"1": "ZMPT_OUT", "2": "ZMPT_RET"},
        lcsc="C122970",
        mpn="Yageo RT0603BRD07100RL",
        desc="ZMPT101B の負担抵抗 100Ω 0.1% 25ppm 薄膜",
    ),
)
add(
    Part(
        "J2",
        "Connector_Generic:Conn_01x04",
        "ZMPT_OUT",
        FP_HDR.format(n=4),
        48,
        64,
        0,
        # HAT J2 と同じ並び。1 番（HAT の 5V）はこちらでは無接続
        {"1": None, "2": "ZMPT_OUT", "3": "ZMPT_RET", "4": "ZMPT_RET"},
        mpn="1x4 ピンヘッダ 2.54mm",
        desc="ZMPT 出力 → HAT J2（4P ストレート結線。1=無接続 2=OUT 3,4=RET）",
        assembly="HAND",
    ),
)

# ==========================================================================
# F. 取付穴（HAT と同じ 4 か所 + 上の張り出し）
# ==========================================================================
for _i, _x in enumerate((90, 96, 102, 108, 114), start=1):
    add(
        Part(
            f"H{_i}",
            "Mechanical:MountingHole",
            "M2.5",
            "MountingHole:MountingHole_2.7mm_M2.5",
            _x,
            72,
            0,
            {},
            assembly="NONE",
            in_bom=False,
        ),
    )

TEXTS = [
    (4, 6, "A. AC100V 入力（一次側）", 2.0),
    (26, 6, "B. AC → 5V（IRM-20-5）", 2.0),
    (50, 6, "C. 理想ダイオード → Pi の 5V", 2.0),
    (96, 6, "D. Raspberry Pi 40ピン（裏面ソケット）", 2.0),
    (4, 38, "E. 測定用トランス（二次は HAT へ。この基板の GND とは別）", 2.0),
    (86, 66, "F. 取付穴", 2.0),
]

NOTES = (
    "設計メモ\n"
    "・この基板は AC100V（一次側）を扱う。一次側の銅箔と二次側の銅箔・取付金具の\n"
    "  距離は 6mm 以上（acmon-pwr.kicad_dru で検査）。\n"
    "・HAT の上にスペーサ 12mm で重ね、40 ピンは HAT のスタッキングヘッダ\n"
    "  （延長ピン）に裏面のソケットで挿す。5V は 2・4 番、GND は 8 本。\n"
    "・IRM-20 の取付け（Mean Well の取付けマニュアル）: 下面に 5mm 以上の\n"
    "  絶縁距離と Mylar フィルム、周囲に 10mm の絶縁距離。\n"
    "・ZMPT101B: 一次 29.4k×2（L/N 各 1 本）、負担 100Ω。100V で 0.170Vrms。\n"
    "  HAT 側の利得で ADC 入力を今までと同じ 0.75Vrms/100V に合わせる。\n"
    "・測定系の二次（ZMPT_OUT/RET、AC9_A/B）はこの基板の GND に落とさない。"
)
NOTES_POS = (62, 40)
# 電源シンボルと PWR_FLAG（ネット, x, y）。+5V は FET（受動素子）の先なので PWR_FLAG を
# 置く（GND と VIRM は IRM-20 の出力ピンが駆動する）
SUPPLY_FLAGS: list[tuple[str, float, float]] = [("+5V", 90, 22)]
# AC1/AC2 は端子台（受動素子）経由で基板の外から来る
PWR_FLAG_NETS: list[tuple[str, float, float]] = [("AC1", 12, 28), ("AC2", 18, 28)]

TITLE_BLOCK = {
    "title": "acmon 電源基板（AC100V → 5V / 測定用トランス）",
    "date": "2026-12-06",
    "rev": "1.0",
    "comments": [
        (
            "IRM-20-5 + LM74700 理想ダイオード → Pi 40ピン 5V"
            " / ZMPT101B / Block AVB 1,5/2/9"
        ),
        "一次側（AC100V）を含む。筐体に収め、通電中は触れない。",
    ],
}
