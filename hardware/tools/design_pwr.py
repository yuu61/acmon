"""acmon 電源基板の設計データ（回路図・基板・BOM の唯一の正）。

Pi と HAT の 5V は PoE から作る（Pi の PoE ヘッダ J14 のセンタータップ 4 本 → HAT の
J6 を通って J5 → ブリッジ整流 → Silvertel Ag5405 → 理想ダイオード → 40 ピンの 5V）。
AC100V は測定だけに使い、HAT の 2 系統の測定入力（ZMPT101B の負担抵抗の両端 → HAT J2、
Block AVB 1,5/2/9 の 9V 巻線 → HAT J3）を作る。HAT の上に 40 ピンのソケット（裏面）で
重ねる。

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
FP_SOCK = "Connector_PinSocket_2.54mm:PinSocket_1x{n:02d}_P2.54mm_Vertical"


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
# A. AC100V 入力 → ヒューズ（一次側。ここから F1・T1・R1/R2・T2 の一次まで）
# ==========================================================================
# 筐体の IEC C8 インレットからの線を受ける。C8 は極性が無いので L/N を区別しない
# （AC1 = ヒューズを通す側、AC2 = 他方）。端子台は 1 番（左）をヒューズ側、2 番（右）を
# AC2 にする（左隣の F1 の後ろのピンへ最短でつなぎ、AC2 は右から T1・R2 へ回すため）。
add(
    Part(
        "J4",
        "Connector_Generic:Conn_01x02",
        "AC100V",
        "TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal",
        8,
        20,
        0,
        {"1": "AC1_IN", "2": "AC2"},
        mirror=True,
        mpn="Phoenix Contact MKDS 1,5/2-5,08 (1715721)",
        desc="AC100V 入力 端子台 2P 5.08mm（IEC C8 インレットから配線）",
        assembly="HAND",
    ),
)
# AC100V の負荷は T1（1.5VA）と ZMPT（約 2mA）だけで、定常は数十 mA。ヒューズの役目は
# 基板・配線の短絡の遮断（遮断容量 1500A、H 型、セラミック管）。T1 の突入電流のデータが
# 無いので定格は前の版（IRM-20 の突入に合わせた 1.6A）のままにしている。もっと小さい
# 定格にできる見込みはあるが未確認。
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
# B. PoE 受電（Pi の J14 → HAT J6 → J5 → ブリッジ → Ag5405 → VPD）
# ==========================================================================
# J5 は Pi 4 の PoE ヘッダ J14（Ethernet トランスの 4 組のセンタータップ）を HAT の J6
# （2x2 スタッキングヘッダ）経由で受ける。ブリッジ 2 個の出力を並列にしているので、
# 4 本のうちどの 2 本に給電されても整流される（ペアの組み合わせ・J14 のピン番号の
# 向きに依存しない）。ブリッジ・フィルタ・Y コンデンサは Ag5400 データシート
# （V1.3 Nov 2023）Figure 13 の推奨回路のまま。Ag5405 は TVS を内蔵する（5.1 節）。
add(
    Part(
        "J5",
        "Connector_Generic:Conn_02x02_Odd_Even",
        "PoE_J14",
        "Connector_PinSocket_2.54mm:PinSocket_2x02_P2.54mm_Vertical",
        10,
        92,
        0,
        {"1": "POE1", "2": "POE2", "3": "POE3", "4": "POE4"},
        mpn="2x2 ピンソケット 高さ8.5mm（J1 と同じ FH-2x20SG を 2x2 に切る）",
        desc="PoE 入力（裏面実装。HAT J6 の延長ピンに挿す。Pi J14 のセンタータップ）",
        assembly="HAND",
    ),
)
for _ref, _y, _ac in (("BR1", 88, ("POE3", "POE4")), ("BR2", 103, ("POE1", "POE2"))):
    add(
        Part(
            _ref,
            "Diode_Bridge:DF06S",
            "DF06S",
            "Diode_SMD:Diode_Bridge_OnSemi_SDIP-4L",
            24,
            _y,
            0,
            {"1": "VIN_P", "2": "VIN_N", "3": _ac[0], "4": _ac[1]},
            lcsc="C105154",
            mpn="onsemi DF06S",
            desc="ブリッジ整流 600V 1.5A SDIP-4L（PoE 入力）",
        ),
    )
add(
    Part(
        "C7",
        "Device:C",
        "10n 100V",
        FP_C0603,
        34,
        94,
        0,
        {"1": "VIN_P", "2": "VIN_N"},
        lcsc="C107059",
        mpn="Yageo CC0603KRX7R0BB103",
        desc="10nF 100V X7R 0603（Figure 13 の C4）",
    ),
)
# フェライトビーズ 3 個ずつを + と - に直列（Figure 13 の L1-L3 / L4-L6）。
# TDK MPZ2012S102A: 1000Ω ±25%@100MHz、直流抵抗 最大 0.150Ω、定格 1.5A
_FB_CHAINS = (
    (("L1", "L2", "L3"), ("VIN_P", "FB_P1", "FB_P2", "PD_VP"), 86),
    (("L4", "L5", "L6"), ("VIN_N", "FB_N1", "FB_N2", "PD_VN"), 102),
)
for _refs, _nets, _y in _FB_CHAINS:
    for _j, _ref in enumerate(_refs):
        add(
            Part(
                _ref,
                "Device:FerriteBead",
                "1k@100MHz",
                "Inductor_SMD:L_0805_2012Metric",
                42 + 6 * _j,
                _y,
                90,
                {"1": _nets[_j], "2": _nets[_j + 1]},
                lcsc="C76817",
                mpn="TDK MPZ2012S102AT000",
                desc="フェライトビーズ 1kΩ@100MHz 1.5A 0805（PoE 入力のフィルタ）",
            ),
        )
# Y コンデンサ（Figure 13 の C2/C3）: VIN+ / VIN- と -VDC（この基板の GND）の間。
# 絶縁バリアをまたぐので、基板ではモジュールの外側を回した GND の線につなぐ
for _ref, _y, _net in (("C9", 88, "PD_VP"), ("C10", 100, "PD_VN")):
    add(
        Part(
            _ref,
            "Device:C",
            "4.7n 2kV",
            "Capacitor_SMD:C_1812_4532Metric",
            64,
            _y,
            0,
            {"1": _net, "2": "GND"},
            lcsc="C309511",
            mpn="Yageo CC1812KKX7RDBB472",
            desc="4.7nF 2kV X7R 1812（Figure 13 の C2/C3。絶縁バリアをまたぐ）",
        ),
    )
add(
    Part(
        "U2",
        "acmon:Ag5405",
        "Ag5405",
        "acmon:Silvertel_Ag5400_SIL10",
        78,
        94,
        0,
        {
            "1": "PD_VP",
            "2": "PD_VN",
            "3": None,  # AT-DET（未使用。下の「設計メモ」）
            "4": None,
            "5": None,
            "6": None,
            "7": "GND",
            "8": "VPD",
            "9": "ADJ",
            "10": "GND",
        },
        mpn="Silvertel Ag5405",
        desc="PoE 受電モジュール 5V 25.5W（802.3at Type 2 Class 4、入出力 1500Vpk）",
        assembly="HAND",
    ),
)
# 出力容量: データシート 8.2 の Ag5405 は 470〜1000µF、ESR 300mΩ 以下（100kHz）。
# 680µF ±20%（544〜816µF）、インピーダンス 0.056Ω（100kHz、20°C）
add(
    Part(
        "C8",
        "Device:C_Polarized",
        "680u 10V",
        "Capacitor_THT:CP_Radial_D8.0mm_P3.50mm",
        90,
        95,
        0,
        {"1": "VPD", "2": "GND"},
        mpn="Panasonic EEU-FR1A681（FR、φ8×11.5、リード間 3.5mm）",
        desc="電解 680µF 10V 低インピーダンス（Ag5405 の出力容量）",
        assembly="HAND",
    ),
)
# ADJ: -VDC との間に抵抗を入れると出力が上がる（データシート 2.3.2 Table 4: 開放で
# 5.0V、0Ω で 5.8V。途中の値の表は無い）。通常は未実装。実測の出力が低いときに値を
# 決めて付ける
add(
    Part(
        "R4",
        "Device:R",
        "DNP",
        FP_R0603,
        96,
        99,
        0,
        {"1": "ADJ", "2": "GND"},
        desc="Ag5405 の出力電圧の調整用（ADJ - -VDC。未実装。実測して値を決める）",
        assembly="DNP",
    ),
)

# ==========================================================================
# C. 理想ダイオード（LM74700-Q1 + N-ch MOSFET）→ 40 ピンの 5V
# ==========================================================================
# Pi の USB-C からも給電されたとき、Ag5405 へ逆流させない（HAT 設計指針の
# back-powering の要件。Ag5400 データシート 5.2 も、外部の電源があるときは出力に
# 阻止ダイオードを必須とし、モジュールが無給電のときだけ外部電源がある場合も含む）。
# EN は ANODE につないで常時有効。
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
            "EN": "VPD",
            "CATHODE": "+5V",
            "GATE": "GATE",
            "ANODE": "VPD",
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
        {"1": "VPD", "2": "VPD", "3": "VPD", "4": "GATE", "5": "+5V"},
        lcsc="C205986",
        mpn="CSD17578Q3A",
        # LM74700-Q1 の選定指針（3A で RDS(on) 6.7〜16.7mΩ、Vth 最大 2V）を満たす
        desc="N-ch MOSFET 30V 9.4mΩ@4.5V Vth≤1.9V（理想ダイオード、S が Ag5405 側）",
    ),
)
# 40 ピンの 5V の最悪値（HAT の LDO U5 は 4.63V 以上で安定化する。Pi が 3A 引くとき）:
#   Ag5405 の出力 最小 4.75V（データシート 8.3 の Nominal Output Voltage、4.75〜5.25V）
#   Q1 の降下 3A × 9.4mΩ（VGS 4.5V・25°C の最大。高温では増える）≈ 0.03V
#   J1 の接点（5V 2 本・GND 8 本）3A × 12.5mΩ ≈ 0.04V。1 接点 20mΩ は HAT の
#   スタッキングヘッダ（Adafruit #2223）の図面の最大値で、このソケットの値は未確認
#   リップル 40mVp-p（データシートの typ。最大値は無い）の谷 ≈ 0.02V
#   → HAT の J1 で 4.66V。Pi 側はさらに HAT と Pi の間の接点の分（約 0.04V）下がって
#   約 4.62V（Pi の低電圧警告の閾値 4.63V ±5% の中心をわずかに下回る）。典型値（5.0V）
#   なら Pi 側で約 4.87V。最悪値に近い個体は R4（ADJ）で上げる
# 3A は Pi 4 Model B の推奨電源容量（USB 機器の合計の上限 1.2A を含む。ボード単体の
# 典型は 600mA）。USB 機器なしの典型 600mA なら、Q1 と接点の降下が 1/5 になり Pi 側で
# 約 4.71V（Ag5405 が最小 4.75V のとき）
# データシートの最小値: VCAP 0.1µF（Ciss の 10 倍以上）、入力 22nF、出力 100nF
cap("C1", "100n", (62, 19, 0), ("VCAP", "VPD"))
cap("C2", "10u", (44, 26.5, 0), ("VPD", "GND"), fp=FP_C0805)
cap("C3", "100n", (48, 26.5, 0), ("VPD", "GND"))
cap("C4", "10u", (70, 26.5, 0), ("+5V", "GND"), fp=FP_C0805)
cap("C5", "10u", (74, 26.5, 0), ("+5V", "GND"), fp=FP_C0805)
cap("C6", "100n", (78, 26.5, 0), ("+5V", "GND"))
tp("TP1", (84, 22), "+5V")
tp("TP2", (84, 30), "GND")
tp("TP3", (40, 20), "VPD")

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
        "Connector_Generic:Conn_01x03",
        "9VAC_OUT",
        FP_SOCK.format(n=3),
        46,
        46,
        0,
        # HAT J3 の 2 穴（5.08mm 間隔）に立てる 1x3 ヘッダ（中央のピンを抜く）を受ける。
        # 2 番は無接続
        {"1": "AC9_A", "2": None, "3": "AC9_B"},
        mpn="1x3 ピンソケット 高さ8.5mm（秋月 FH-1x3SG/RH）",
        desc=(
            "9VAC 出力（裏面実装。HAT J3 のヘッダに挿す。極性なし。"
            "3 番が HAT の GND（HAT J3 の 2 番）に当たる）"
        ),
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
        FP_SOCK.format(n=4),
        48,
        64,
        0,
        # HAT J2 と同じ並び。1 番（HAT の 5V）はこちらでは無接続
        {"1": None, "2": "ZMPT_OUT", "3": "ZMPT_RET", "4": "ZMPT_RET"},
        mpn="1x4 ピンソケット 高さ8.5mm（秋月 FH-1x4SG/RH）",
        desc="ZMPT 出力（裏面実装。HAT J2 のヘッダに挿す。1=無接続 2=OUT 3,4=RET）",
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
            60,
            0,
            {},
            assembly="NONE",
            in_bom=False,
        ),
    )

TEXTS = [
    (4, 6, "A. AC100V 入力（一次側）", 2.0),
    (50, 6, "C. 理想ダイオード → Pi の 5V", 2.0),
    (96, 6, "D. Raspberry Pi 40ピン（裏面ソケット）", 2.0),
    (4, 38, "E. 測定用トランス（二次は HAT へ。この基板の GND とは別）", 2.0),
    (86, 54, "F. 取付穴", 2.0),
    (4, 80, "B. PoE 受電（Pi の J14 → HAT J6 → J5）→ 5V（Ag5405）", 2.0),
]

NOTES = (
    "設計メモ\n"
    "・この基板は AC100V（一次側）を扱う。一次側の銅箔と二次側の銅箔・取付金具の\n"
    "  距離は 6mm 以上（acmon-pwr.kicad_dru で検査）。\n"
    "・HAT の上にスペーサ 12mm で重ね、40 ピンは HAT のスタッキングヘッダ\n"
    "  （延長ピン）に裏面のソケットで挿す。5V は 2・4 番、GND は 8 本。\n"
    "・PoE（J5・ブリッジ・フィルタ・Ag5405 の入力側）とほかの銅箔は 2mm 以上\n"
    "  （設計上の目標）。Ag5405 の 1 番から 15.3〜42.1mm は絶縁バリアの禁止域。\n"
    "・AT-DET は使わない。LLDP で Type 2 を確認するまで 15.4W に制限する PSE がある\n"
    "  （データシート 2.2.3）。\n"
    "・ZMPT101B: 一次 29.4k×2（L/N 各 1 本）、負担 100Ω。100V で 0.170Vrms。\n"
    "  HAT 側の利得で ADC 入力を今までと同じ 0.75Vrms/100V に合わせる。\n"
    "・測定系の二次（ZMPT_OUT/RET、AC9_A/B）はこの基板の GND に落とさない。"
)
NOTES_POS = (100, 78)
# 電源シンボルと PWR_FLAG（ネット, x, y）。+5V は FET（受動素子）の先なので PWR_FLAG を
# 置く（GND と VPD は Ag5405 の出力ピンが駆動する）
SUPPLY_FLAGS: list[tuple[str, float, float]] = [("+5V", 90, 22)]
# AC1/AC2 は端子台（受動素子）経由で基板の外から来る
PWR_FLAG_NETS: list[tuple[str, float, float]] = [("AC1", 12, 28), ("AC2", 18, 28)]

TITLE_BLOCK = {
    "title": "acmon 電源基板（PoE → 5V / 測定用トランス）",
    "date": "2026-12-07",
    "rev": "1.0",
    "comments": [
        (
            "PoE（Ag5405）+ LM74700 理想ダイオード → Pi 40ピン 5V"
            " / ZMPT101B / Block AVB 1,5/2/9"
        ),
        "一次側（AC100V）を含む。筐体に収め、通電中は触れない。",
    ],
}
