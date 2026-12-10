"""期待ネットリスト（検証の正）。

design.py とは独立に、各部品データシートのピン番号から手で書き起こした表。
generate 後に kicad-cli が出力したネットリストとこの表を突き合わせ、
完全一致を合格とする。

ピン番号の出典:
  MCP3208 (SOIC-16, DS21298): 1-8=CH0-7, 9=DGND, 10=CS/SHDN, 11=DIN, 12=DOUT,
                              13=CLK, 14=AGND, 15=VREF, 16=VDD
  REF2030 (SOT-23-5 DDC, ZHCSCM7E): 1=VBIAS, 2=GND, 3=EN, 4=VIN, 5=VREF
  PCM1808 (TSSOP-14 PW, SLES177A):  1=VREF, 2=AGND, 3=VCC, 4=VDD, 5=DGND,
                              6=SCKI, 7=LRCK, 8=BCK, 9=DOUT, 10=MD0,
                              11=MD1, 12=FMT, 13=VINL, 14=VINR
  SG-210STF (Epson 2520):     1=ST, 2=GND, 3=OUT, 4=VCC
  TLV758P (SOT-23-5 DBV, SBVS351D Figure 4-2): 1=IN, 2=GND, 3=EN, 4=FB, 5=OUT
  MCP6002 (SOIC-8):           1=OUTA, 2=VINA-, 3=VINA+, 4=VSS,
                              5=VINB+, 6=VINB-, 7=OUTB, 8=VDD
  Raspberry Pi 40pin:         1,17=3V3 / 2,4=5V /
                              6,9,14,20,25,30,34,39=GND /
                              19=GPIO10 MOSI, 21=GPIO9 MISO,
                              23=GPIO11 SCLK, 24=GPIO8 CE0 /
                              12=GPIO18 PCM_CLK, 35=GPIO19 PCM_FS,
                              38=GPIO20 PCM_DIN
  BAV99 (SOT-23):             1=アノード, 2=カソード, 3=中点（2 個の接続点）。
                              Diodes Inc DS12007 の内部結線図で確かめられるのは
                              「1 本だけ出ている側のピン（3）が中点」まで（図に
                              ピン番号が無い）。1 と 2 は KiCad の Diode:BAV99 と同じ
                              番号付け。6 個とも 1↔2 が入れ替わっていても正負の列が
                              入れ替わるだけで、回路は同じ（6 段直列の逆並列）
  Raspberry Pi 4 の J14（PoE ヘッダ）: J6 はこの基板では 4 本とも無接続（電源基板の
                              J5 へ通すだけ）
  2端子受動部品（フェライトビーズ・PTC 含む）: 1,2
  3 パッドはんだジャンパ（KiCad Jumper:SolderJumper-3_P1.3mm_Bridged12）:
                              1=A(端), 2=C(中央・共通), 3=B(端)。
                              1-2 は銅箔で短絡済み（net tie）だがネットは別
"""

from domain.netcheck import NetSpec

EXPECTED: dict[str, set[str]] = {
    "+5V": {"J1.2", "J1.4", "F1.1", "FB1.1"},
    # PTC（F1）の後で J2 から ZMPT モジュールへ出す 5V
    "/ZMPT_5V": {"F1.2", "J2.1", "C4.1", "C5.1"},
    # フェライトビーズ後の 5V（LDO 入力）。U5.3 = EN（IN に接続して常時有効）、
    # R17 は 5V 監視の分圧上側
    "/+5VF": {"FB1.2", "C23.1", "U5.1", "U5.3", "R17.1"},
    # PCM1808 アナログ電源（LDO 出力 4.57V）
    "/+4V7A": {"U5.5", "R14.1", "C25.1", "C16.1", "C15.1", "U4.3"},
    # LDO 帰還（R14 66.5k / R15 9.09k の分圧点、C25 はフィードフォワード）
    "/LDO_FB": {"U5.4", "R14.2", "R15.1", "C25.2"},
    "+3V3": {
        "J1.1",
        "J1.17",
        "U1.16",  # MCP3208 VDD
        "U2.4",  # REF2030 VIN
        "U2.3",  # REF2030 EN（有効）
        "U3.8",  # MCP6002 VDD
        "U4.4",  # PCM1808 VDD
        "U4.10",  # PCM1808 MD0=H
        "U4.11",  # PCM1808 MD1=H（マスタ 256fs）
        "Y1.1",  # 発振器 ST=H（発振）
        "Y1.4",  # 発振器 VCC
        "R8.2",  # CS プルアップ
        "C9.1",
        "C10.1",
        "C12.1",
        "C13.1",
        "C17.1",
        "C18.1",
        "C24.1",
    },
    "GND": {
        "J1.6",
        "J1.9",
        "J1.14",
        "J1.20",
        "J1.25",
        "J1.30",
        "J1.34",
        "J1.39",
        "J2.3",
        "J2.4",
        "J3.2",
        "J5.6",
        "U1.9",
        "U1.14",  # DGND, AGND
        "U2.2",  # REF2030 GND
        "U4.2",  # PCM1808 AGND
        "U4.5",  # PCM1808 DGND
        "U4.12",  # PCM1808 FMT=L（I2S）
        "Y1.2",  # 発振器 GND
        "U5.2",  # LDO GND
        "U3.4",  # VSS
        "R7.2",
        "R10.2",
        "R11.2",
        "R15.2",
        "R18.2",
        "C2.2",
        "C3.2",
        "C4.2",
        "C5.2",
        "C6.2",
        "C7.2",
        "C8.2",
        "C9.2",
        "C10.2",
        "C11.2",
        "C12.2",
        "C13.2",
        "C15.2",
        "C16.2",
        "C17.2",
        "C18.2",
        "C19.2",
        "C20.2",
        "C21.2",
        "C23.2",
        "C24.2",
        "C26.2",
        "C28.2",
        "D3.2",
        "D4.1",  # 正側クランプ列の終端(K→GND) / 負側クランプ列の始端(GND→A)
        "TP6.1",
        "TP7.1",
    },
    # SPI
    "/SPI_MOSI": {"J1.19", "U1.11"},
    "/SPI_MISO": {"J1.21", "U1.12"},
    "/SPI_SCLK": {"J1.23", "U1.13"},
    "/SPI_CE0": {"J1.24", "U1.10", "R8.1"},
    # 基準電圧
    "/VREF": {"U2.5", "U1.15", "C7.1", "C8.1", "R6.1", "TP1.1"},
    "/VMID": {"R6.2", "R7.1", "C6.1", "R1.2", "U3.5", "TP2.1"},
    # ZMPT 系統
    "/ZMPT_OUT": {"J2.2", "C1.1", "TP3.1"},
    "/ZIN_AC": {"C1.2", "R1.1", "R2.1"},
    "/ZIN_BUF": {"R2.2", "U3.3"},
    "/ZFB": {"U3.2", "R3.2", "R4.1"},
    "/ZFB_AC": {"R4.2", "C2.1"},
    "/ZAMP_OUT": {"U3.1", "R3.1", "R5.1", "R16.1"},
    "/ADC_CH0": {"R5.2", "C3.1", "U1.1", "TP4.1"},
    "/VMID_BUF": {"U3.7", "U3.6", "R12.1"},
    "/ADC_CH1": {"R12.2", "C11.1", "U1.2"},
    # 拡張用。J5 は未実装のヘッダ
    "/ADC_CH2": {"U1.3", "J5.1"},
    "/ADC_CH3": {"U1.4", "J5.2"},
    "/ADC_CH4": {"U1.5", "J5.3"},
    "/ADC_CH5": {"U1.6", "J5.4"},
    "/ADC_CH6": {"U1.7", "J5.5"},
    # Pi の 5V 監視: +5VF -R17- CH7 -R18- GND、C28 は CH7 のデカップリング
    "/ADC_CH7": {"U1.8", "R17.2", "R18.1", "C28.1"},
    # サウンドカード系統
    "/AC_IN": {"J3.1", "R9.1"},
    # 分圧点。クランプ（BAV99×3 の 6 段直列×逆並列）もここに付く
    "/AC_DIV": {"R9.2", "R10.1", "C14.1", "D1.1", "D6.2"},
    "/AUDIO_OUT": {"C14.2", "R11.1", "R13.1", "TP5.1"},
    # クランプ: AC_DIV -> D1 -> D2 -> D3 -> GND（正側, 1=A → 2=K 向き）
    "/CLAMP_P1": {"D1.2", "D2.1"},
    "/CLAMP_P2": {"D2.2", "D3.1"},
    # クランプ: GND -> D4 -> D5 -> D6 -> AC_DIV（負側）
    "/CLAMP_N1": {"D4.2", "D5.1"},
    "/CLAMP_N2": {"D5.2", "D6.1"},
    # PCM1808 入力: 1k + 10n → 1µ で AC 結合 → VINL。JP1 の端 A にも出す
    "/AUD_FILT": {"R13.2", "C21.1", "C22.1"},
    "/AUD_IN": {"C22.2", "U4.13", "JP1.1"},
    # VINR は JP1 の中央（既定は A=AUD_IN と短絡、B=ZI2S_IN に替えられる）
    "/AUD_INR": {"U4.14", "JP1.2"},
    # ZMPT 系統（U3A 出力）→ 1k + 10n → 1µ で AC 結合 → JP1 の端 B
    "/ZI2S_FILT": {"R16.2", "C26.1", "C27.1"},
    "/ZI2S_IN": {"C27.2", "JP1.3"},
    "/AUD_VREF": {"U4.1", "C19.1", "C20.1"},
    "/AUD_SCKI": {"Y1.3", "U4.6"},
    # I2S（PCM1808 がマスタ、Pi は受信）
    "/I2S_BCK": {"U4.8", "J1.12"},
    "/I2S_LRCK": {"U4.7", "J1.35"},
    "/I2S_DOUT": {"U4.9", "J1.38"},
}

# 無接続であるべき J1 ピン（Pi 側の他機能は使わない）
J1_UNUSED = {str(p) for p in range(1, 41)} - {
    "1",
    "2",
    "4",
    "6",
    "9",
    "12",
    "14",
    "17",
    "19",
    "20",
    "21",
    "23",
    "24",
    "25",
    "30",
    "34",
    "35",
    "38",
    "39",
}

# J1 以外で無接続であるべきピン
OTHER_UNUSED = {
    "U2.1",  # REF2030 VBIAS（VMID は分圧で作るので使わない）
    # BAV99 の中点（2 個を直列のまま使うので外へは出さない）
    "D1.3",
    "D2.3",
    "D3.3",
    "D4.3",
    "D5.3",
    "D6.3",
}

# 無接続であるべきピンすべて
UNCONNECTED = (
    {f"J1.{p}" for p in J1_UNUSED} | {f"J6.{p}" for p in range(1, 5)} | OTHER_UNUSED
)

# 照合に使う表（check_netlist.py が project.Board.expected() で受け取る）
SPEC = NetSpec(EXPECTED, UNCONNECTED)
