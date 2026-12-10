"""両基板の設計データ（design.py・design_pwr.py）が使う部品表と、部品の足し方。

LCSC 部品番号は 2026-12-06 に JLCPCB/LCSC の部品ページで型番・パッケージ・仕様を
確認済み。設計データは PartList に部品を回路図に置く順に足し、最後に
domain.circuit.Design にまとめる。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from domain.circuit import Assembly, Part

if TYPE_CHECKING:
    from domain.circuit import Nets, Pos

FP_R0603 = "Resistor_SMD:R_0603_1608Metric"
FP_R1206 = "Resistor_SMD:R_1206_3216Metric"
FP_C0603 = "Capacitor_SMD:C_0603_1608Metric"
FP_C0805 = "Capacitor_SMD:C_0805_2012Metric"
FP_SOT23 = "Package_TO_SOT_SMD:SOT-23"
FP_TP = "TestPoint:TestPoint_Pad_D1.5mm"

# 値 → (LCSC, 型番, 説明)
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
# (値, フットプリント) → (LCSC, 型番, 説明)
CAPS = {
    ("100n", FP_C0603): ("C14663", "CC0603KRX7R9BB104", "100nF 50V X7R 0603"),
    ("10n", FP_C0603): ("C57112", "0603B103K500NT", "10nF 50V X7R 0603"),
    ("1u", FP_C0603): ("C15849", "CL10A105KB8NNNC", "1µF 50V X5R 0603"),
    ("10u", FP_C0805): ("C15850", "CL21A106KAYNNNE", "10µF 25V X5R 0805"),
    ("4.7u", FP_C0805): ("C1779", "CL21A475KAQNNNE", "4.7µF 25V X5R 0805"),
}


class PartList:
    """基板 1 枚の部品表。足した順が回路図の部品の順になる。

    設計データでは、メソッドを関数として取り出して（add = parts.add など）部品を
    1 行ずつ書く。
    """

    def __init__(self) -> None:
        """空の部品表を作る。"""
        self.parts: list[Part] = []

    def add(self, p: Part) -> Part:
        """部品を足して返す。"""
        self.parts.append(p)
        return p

    def res(
        self, ref: str, value: str, at: Pos, nets: Nets, *, fp: str = FP_R0603
    ) -> Part:
        """抵抗を足す。nets は (1 番ピン, 2 番ピン) のネット。"""
        table = R1206 if fp == FP_R1206 else R0603
        lcsc, mpn, desc = table[value]
        x, y, rot = at
        pins = {"1": nets[0], "2": nets[1]}
        return self.add(
            Part(
                ref,
                "Device:R",
                value,
                fp,
                x,
                y,
                rot,
                pins,
                lcsc=lcsc,
                mpn=mpn,
                desc=desc,
            )
        )

    def cap(
        self, ref: str, value: str, at: Pos, nets: Nets, *, fp: str = FP_C0603
    ) -> Part:
        """コンデンサを足す。nets は (1 番ピン, 2 番ピン) のネット。"""
        lcsc, mpn, desc = CAPS[value, fp]
        x, y, rot = at
        pins = {"1": nets[0], "2": nets[1]}
        return self.add(
            Part(
                ref,
                "Device:C",
                value,
                fp,
                x,
                y,
                rot,
                pins,
                lcsc=lcsc,
                mpn=mpn,
                desc=desc,
            )
        )

    def dual_diode(self, ref: str, at: Pos, nets: Nets) -> Part:
        """BAV99（2 個直列）を足す。nets は (アノード端, カソード端) のネット。

        ピン 1 = 一方のダイオードのアノード、2 = もう一方のカソード、
        3 = 中点（使わない）。
        """
        x, y, rot = at
        return self.add(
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

    def tp(self, ref: str, at: tuple[float, float], net: str) -> Part:
        """テストポイント（パッドのみ、部品なし）を足す。"""
        x, y = at
        return self.add(
            Part(
                ref,
                "Connector:TestPoint",
                net.lstrip("/+"),
                FP_TP,
                x,
                y,
                0,
                {"1": net},
                assembly=Assembly.NONE,
                in_bom=False,
            ),
        )
