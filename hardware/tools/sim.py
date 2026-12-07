"""回路シミュレーション（KiCad 同梱の ngspice）でアナログ部の設計値を確かめる。

受動部品（R / C / BAV99）は design.py の部品表から作るので、値を変えれば結果も
変わる。IC と基板の外のものは次の簡易モデルに置き換えるので、確かめられるのは
このモデルの範囲だけ（IC の内部、LDO・REF2030 の安定性と電源除去、PTC の遮断、
配線間の結合は対象外）。

- MCP6002: 利得帯域幅 1 MHz・DC 利得 112 dB の 1 次遅れ。出力は電源から 25 mV で
  飽和（DS20001733L の typ）。オフセットは入れない
- REF2030 / LDO（U5）/ +3V3 / +5V: 理想電源
- PCM1808 の VINL / VINR: 60 kΩ で内部の 0.5 VCC へ。入力保護のダイオード（VCC と
  AGND へ）は特性が公表されていないので一般的な値（ESD_PARAMS）
- MCP3208: 入力モデル（DS21298E 図 4-1: CPIN 7 pF、RSS 1 kΩ、CSAMPLE 20 pF、
  取り込み 1.5 クロック）
- BAV99（1N4148 相当 2 個直列）: 1 個ずつ 1N4148W のモデル（VF の表・図と突き合わせる
  項目つき）。中点のピン 3 は基板では使わないので内部の節点にする
- ZMPT101B（電源基板 design_pwr.py）: 一次電流 = 系統電圧 / 直列抵抗（R1 + R2）が
  巻数比 1:1 で二次へ流れ、負担抵抗（R3）に電圧を作る。その等価回路（正弦波源 +
  直列の負担抵抗）。一次巻線の抵抗、比誤差・位相誤差、励磁電流は入れない
  （-zmpt-cal で校正する分）
- 9VAC（電源基板の測定用トランス Block AVB の二次）: 理想の正弦波源
- PoE: 公称 48 V の DC 入力を整流して定電力負荷へ供給し、5V 側は調整済み TP3 の
  電圧範囲を与えて配線・接点・Q1 の降下を調べる。Ag5405 の起動・負荷過渡応答は実測する。

使い方: python sim.py   （結果の表を出し、不合格があれば終了コード 1）
"""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass, replace
from itertools import permutations
from typing import TYPE_CHECKING

import design
import design_pwr
import spice

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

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
    temp: float = 25.0
    ramp: bool = False  # 電源を 0 V から 1 ms で立ち上げる
    v5: str = f"{V5}"
    # 台形法だと温度・入力によって過渡解析が終わらなくなる（9 Vrms・40 °C など）ので
    # Gear 法にする。abstol は 1e-13 や reltol 1e-7 にしても結果は変わらない
    options: str = "reltol=1e-6 abstol=1e-12 vntol=1e-9 method=gear"


# ---------------------------------------------------------------------------
# design.py の部品表 → SPICE の行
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


def part(ref: str, unit: int = 1) -> design.Part:
    """参照番号（とユニット）で部品を探す。"""
    for p in design.PARTS:
        if p.ref == ref and p.unit == unit:
            return p
    msg = f"部品が無い: {ref}"
    raise KeyError(msg)


def pwr_ohms(ref: str) -> float:
    """電源基板（design_pwr.py）の抵抗の値。"""
    for p in design_pwr.PARTS:
        if p.ref == ref and p.lib_id == "Device:R":
            return num(p.value)
    msg = f"電源基板に抵抗が無い: {ref}"
    raise KeyError(msg)


def zmpt_series() -> float:
    """ZMPT101B の一次側の直列抵抗（L 側と N 側の 1 本ずつ）。"""
    return pwr_ohms("R1") + pwr_ohms("R2")


def zmpt_vrms(line_v: float = LINE_V) -> float:
    """系統 line_v [Vrms] のときの負担抵抗の両端の電圧（HAT の J2 に来る）。"""
    return line_v / zmpt_series() * pwr_ohms("R3")


def per_volt() -> float:
    """系統 1 V（実効値）あたりの J2 の電圧の尖頭値。"""
    return zmpt_vrms(1.0) * math.sqrt(2)


def find(lib_id: str) -> design.Part:
    """lib_id で部品を 1 個探す。"""
    found = [p for p in design.PARTS if p.lib_id == lib_id]
    if len(found) != 1:
        msg = f"{lib_id} が {len(found)} 個ある"
        raise KeyError(msg)
    return found[0]


def two_pin(p: design.Part) -> tuple[str, str]:
    """2 端子部品の節点。"""
    return node(p.pins["1"]), node(p.pins["2"])


def resistor_between(a: str, b: str) -> float:
    """ネット a・b の間の抵抗値。"""
    for p in design.PARTS:
        if p.lib_id == "Device:R" and {p.pins["1"], p.pins["2"]} == {a, b}:
            return num(p.value)
    msg = f"{a} と {b} の間に抵抗が無い"
    raise KeyError(msg)


def ldo_out() -> float:
    """LDO（U5）の出力電圧（FB の分圧抵抗から）。"""
    u5 = find("Regulator_Linear:TLV75801PDBV")
    out, fb = u5.pins["OUT"], u5.pins["FB"]
    return LDO_VFB * (1 + resistor_between(out, fb) / resistor_between(fb, "GND"))


def rail(volts: float, bench: Bench) -> float:
    """電源の電圧（Pi が止まっている条件では 0 V）。"""
    return volts if bench.powered else 0.0


def supply(name: str, net: str, volts: float | str, bench: Bench) -> str:
    """電源 1 個（ramp のときは 0 V から 1 ms で立ち上げる）。"""
    if bench.ramp and not isinstance(volts, str):
        return f"V{name} {node(net)} 0 PWL(0 0 1m {volts})"
    return f"V{name} {node(net)} 0 {volts}"


def passive(p: design.Part, _bench: Bench) -> list[str]:
    """抵抗・コンデンサ。"""
    a, b = two_pin(p)
    return [f"{p.ref} {a} {b} {num(p.value):.6g}"]


def dual_diode(p: design.Part, bench: Bench) -> list[str]:
    """クランプの BAV99（2 個直列、diodes=False なら外す）。中点は内部の節点。"""
    if not bench.diodes:
        return []
    anode, cathode = two_pin(p)
    mid = f"{p.ref.lower()}_mid"
    return [f"{p.ref}A {anode} {mid} dclamp", f"{p.ref}B {mid} {cathode} dclamp"]


def opamp(p: design.Part, _bench: Bench) -> list[str]:
    """MCP6002 の 1 ユニット（電源ユニットは opamp の端子に回す）。"""
    if p.unit == OPAMP_POWER_UNIT:
        return []
    pwr = part(p.ref, OPAMP_POWER_UNIT).pins
    pins = " ".join(node(p.pins[k]) for k in ("+", "-", "~"))
    return [f"X{p.ref}{p.unit} {pins} {node(pwr['V+'])} {node(pwr['V-'])} mcp6002"]


def reference(p: design.Part, bench: Bench) -> list[str]:
    """REF2030 は理想電源。"""
    return [supply(p.ref, p.pins["Vref"], rail(VREF, bench), bench)]


def ldo(p: design.Part, bench: Bench) -> list[str]:
    """LDO（U5）は理想電源。"""
    return [supply(p.ref, p.pins["OUT"], rail(ldo_out(), bench), bench)]


def audio_adc(p: design.Part, bench: Bench) -> list[str]:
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


def adc(p: design.Part, _bench: Bench) -> list[str]:
    """MCP3208 の入力は CPIN だけ（取り込みは kick_ratio で別に扱う）。"""
    chans = [k for k in p.pins if k.startswith("CH")]
    return [f"C{p.ref}{k} {node(p.pins[k])} 0 {ADC_CPIN:.6g}" for k in chans]


def wire(p: design.Part, _bench: Bench) -> list[str]:
    """フェライトビーズと PTC は直流の経路としてだけ入れる。"""
    # ここで流れる電流では電圧降下は無視できる（部品の特性は対象外）
    a, b = two_pin(p)
    return [f"R{p.ref} {a} {b} 1m"]


def jumper(p: design.Part, bench: Bench) -> list[str]:
    """はんだジャンパはつないだ側を 1 mΩ に。"""
    a, b = (p.pins[k] for k in bench.jp1)
    return [f"R{p.ref} {node(a)} {node(b)} 1m"]


ELEMENTS: dict[str, Callable[[design.Part, Bench], list[str]]] = {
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
    for p in design.PARTS:
        if p.assembly == "DNP" or p.lib_id.startswith(IGNORED):
            continue
        if p.lib_id not in ELEMENTS:
            msg = f"{p.ref} {p.lib_id} のモデルが無い"
            raise KeyError(msg)
        lines += ELEMENTS[p.lib_id](p, bench)
    v5 = bench.v5 if bench.powered else "0"
    lines += [
        supply("P3V3", "+3V3", rail(V3V3, bench), bench),
        supply("P5V", "+5V", float(v5) if bench.ramp else v5, bench),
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


def zmpt_stim() -> list[str]:
    """電源基板の ZMPT101B（交流解析の振幅 1 V の源 + 直列の負担抵抗。直流は 0 V）。"""
    return [
        f"{SOURCE} zmpt_emf 0 DC 0 AC 1",
        f"RBURDEN zmpt_emf {node(zmpt_out())} {pwr_ohms('R3'):.6g}",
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
        for p in design.PARTS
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
        f"@{p.ref.lower()}a[id]" for p in design.PARTS if p.lib_id == "Diode:BAV99"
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
    ng: spice.Ngspice, parts: dict[str, design.Part], v_j5: float, power: float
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


def poe_checks(ng: spice.Ngspice) -> list[Result]:
    """802.3at Class 4、Pi 3.0 A + HAT 0.1 A の電圧と電力を調べる。"""
    parts = {p.ref: p for p in design_pwr.PARTS}
    tp3_target = 5.12
    pi_max, hat = 3.0, 0.1
    pi_v_min, pi_v_max = 4.90, 5.25
    r_max = 0.040
    u2_vin_min, pd_w_max = 40.0, 25.5
    # PWR の銅箔と ESQ 接点込みの 85 °C の概算 11.2 mΩ を 12 mΩ に切り上げる。
    # HAT と Pi の接続は 1 接点 20 mΩ、5V 2 本、GND 8 本の並列で 12.5 mΩ。
    r_pwr, r_hat_pi = 0.012, 0.0125
    r_q1_hot = 0.0094 * 1.5  # VGS 4.5 V の 25 °C 最大値 × 高温の感度係数
    resistance = r_pwr + r_hat_pi + r_q1_hot
    results = [
        Result(
            "PoE+ 3.1 A の往復抵抗（高温側のモデル）",
            f"{resistance * 1e3:.1f} mΩ / {(pi_max + hat) * resistance * 1e3:.1f} mV",
            f"{r_max * 1e3:g} mΩ 以下",
            resistance <= r_max,
        )
    ]
    # 5.12 V ±30 mV を TP3 に与える。うち ±20 mV は Ag5405 の典型リップルの振幅。
    # 負荷変動時も TP3 がこの範囲にある場合の、下流の降下を評価する。
    for tp3 in (tp3_target - 0.03, tp3_target + 0.03):
        out_caps = [
            f"C{ref} qout 0 {num(parts[ref].value):g}" for ref in ("C4", "C5", "C6")
        ]
        ng.load(
            [
                "ACMON adjusted PoE+ output",
                f"VTP3 tp3 0 {tp3:g}",
                "VSENSE tp3 qin 0",
                # LM74700 の典型 20 mV 順方向制御と Q1 の導通抵抗の大きい方。
                f"BQ1 qin qout V=max(0.020,{r_q1_hot:g}*i(vsense))",
                f"RPWR qout hat {r_pwr:g}",
                f"RPI hat pi {r_hat_pi:g}",
                f"IHAT hat 0 {hat:g}",
                f"IPI pi 0 PWL(0 0.6 1m 0.6 1.005m {pi_max:g} 4m {pi_max:g} 4.005m 0)",
                *out_caps,
                ".end",
            ]
        )
        ng.command("tran 1u 6m 0 1u")
        trace = ng.real("pi")
        results.append(
            Result(
                f"PoE+ TP3 {tp3:.2f} V / Pi 0.6→3.0→0 A",
                f"Pi {min(trace):.3f}〜{max(trace):.3f} V",
                f"{pi_v_min:.2f}〜{pi_v_max:.2f} V",
                min(trace) >= pi_v_min and max(trace) <= pi_v_max,
            )
        )

    input_power = (
        (tp3_target + 0.03) * (pi_max + hat) / 0.85
    )  # Ag5405 の効率を 85% と仮定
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
