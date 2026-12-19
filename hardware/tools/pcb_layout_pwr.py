"""Pi 4 と同じ外形の電源基板。単位 mm、KiCad 座標の x は右、y は下。"""

from domain.layout import BoardLayout, Outline
from pcb_copper_pwr import PREROUTES, ZONES

# J4（JST VH）の適合基板厚。シムを挟む T1（ピン 5.0mm）とソケット（4.57mm）、
# U2（3.0mm）のピンも、この厚さを貫通してはんだ付けできる
# （docs/ハードウェア設計.md §3.3）。
THICKNESS = 1.6
# 外層の銅は 2 oz（70 µm）で発注する。5V の経路の抵抗の大半は銅箔とソケットの
# 接点で、銅箔の分が 1 oz のほぼ半分になる（docs/ハードウェア設計.md §4.2）。
COPPER = 0.070
HAT_GAP = 25.0
SOCKET_HEIGHT = 18.67
SOCKET_SHIM = 2.0
SOCKET_REFS = {"J1", "J2", "J3", "J5"}
DRILLS = dict.fromkeys(SOCKET_REFS, 1.02)
OUTLINE = Outline(x0=100.0, y0=44.0, x1=185.0, y1=100.0, r=3.0)

ZONE_PAD_CONNECTION = "tht_thermal"

NETCLASSES = {
    "Mains": (2.0, 1.5, ("/AC1_IN", "/AC1", "/AC2", "/ZP1", "/ZP2")),
    "Power": (0.2, 0.5, ("+5V", "GND", "/VPD")),
    "PoE": (
        0.3,
        0.5,
        (
            "/POE1",
            "/POE2",
            "/POE3",
            "/POE4",
            "/VIN_P",
            "/VIN_N",
            "/FB_P1",
            "/FB_P2",
            "/FB_N1",
            "/FB_N2",
            "/PD_VP",
            "/PD_VN",
        ),
    ),
}

# 自動配線はしない（一次側と PoE の経路を固定するため、すべて PREROUTES で引く）
AUTOROUTE = False

# スティッチングビアをパッドから離す距離（部品 → ビアの中心とパッドの距離 mm）。
# ビアは表裏の GND ベタが両方ある所にだけ立ち、ベタは acmon-pwr.kicad_dru の規則で
# 一次側から 6 mm、PoE から 2 mm 離れるので、指定しない
STITCH_KEEP_PADS: dict[str, float] = {}

# 4 か所のソケットと取付穴は HAT と位置を合わせる。
PLACE: dict[str, tuple[float, float, float]] = {
    "J1": (108.37, 48.77, -90),
    "H1": (103.5, 47.5, 0),
    "H2": (161.5, 47.5, 0),
    "H3": (103.5, 96.5, 0),
    "H4": (161.5, 96.5, 0),
    "J5": (160.23, 54.91, -90),
    "U2": (177.5, 66.95, 180),
    "BR1": (178.8, 51.6, 90),
    "BR2": (170.0, 53.95, 90),
    "C7": (175.15, 58.55, 270),
    "L1": (170.75, 61.4, 270),
    "L2": (169.4, 64.6, 180),
    "L3": (168.9, 62.0, 90),
    "L4": (177.65, 58.55, 0),
    "L5": (180.25, 59.25, 270),
    "L6": (178.55, 61.2, 270),
    "C9": (165.0, 61.35, 180),
    "C10": (182.9, 64.65, 270),
    "F1": (137.4, 88.25, 180),
    "J4": (146.0, 88.25, 270),
    "R1": (153.75, 82.65, 0),
    "R2": (173.2, 88.9, 0),
    "T2": (166.35, 82.75, 90),
    "T1": (114.3, 96.0, 90),
    # R3（ZMPT101B の負担抵抗）は J2 の隣に置く。T2 から J2 までの長い配線に誘起される
    # 電圧は、T2 側から見た出力インピーダンスが約 36 kΩ なので、R3 の 100 Ω で
    # 約 1/360 になる。T2 の隣に置くと、誘起された電圧はそのまま HAT に入る
    "R3": (103.85, 55.91, 90),
    # R3 と並列の C11 は、J2 から見て R3 の外側に並べる。R3 のパッドは J2 の手はんだの
    # パッドから 0.3 mm 離す
    "C11": (105.35, 55.9, 90),
    "J2": (102.2, 59.85, 0),
    "J3": (112.4, 71.15, 270),
    "C8": (126.55, 57.3, 90),
    "R4": (129.95, 68.35, 0),
    "R5": (129.75, 65.65, 0),
    "Q1": (117.2, 60.05, 90),
    "U1": (121.15, 61.35, 180),
    "C1": (124.75, 61.1, 0),
    "C2": (116.15, 63.85, 270),
    "C3": (118.35, 63.55, 270),
    "C4": (116.95, 57.0, 0),
    "C5": (113.05, 53.25, 0),
    "C6": (113.7, 55.1, 0),
    "TP1": (112.7, 50.7, 0),
    "TP2": (106.5, 61.0, 0),
    "TP3": (127.5, 62.95, 270),
    "J7": (105.5, 65.9, 0),
}
BOTTOM = {"F1", "J1", "J2", "J3", "J5", "R1", "R2", "U2"}

# 基板単体と組立の両方で使う簡易 STEP。assembly.py が生成する。
# U2 の配布 STEP はフットプリントで、F1 の配布 STEP はここで指定する。どちらも
# 公開しない local/ に置く（README.md の「配布 STEP」）。手元に無くても同じ基板データを
# 生成し、その環境では 3D にその部品が写らないだけにする。
MODEL_DIR = "acmon.3dshapes"
# T1 の下に出る F1 のリードとはんだを逃がす絶縁シムの厚さ。
T1_SHIM = 1.6
BODY_MODELS = {
    "T1": "Transformer_Block_AVB_EI30",
    "T2": "Transformer_ZMPT101B",
    "J4": "JST_VH_B2P3-VH_mated",
    "J7": "Keystone_1212",
}
SOCKET_MODELS = {
    "J1": "Samtec_ESQ-120-44-G-D",
    "J2": "Samtec_ESQ-104-44-G-S",
    "J3": "Samtec_ESQ-103-44-G-S",
    "J5": "Samtec_ESQ-102-44-G-D",
}
MODEL_ROTATIONS = {"F1": (-90, 0, 90)}
MODELS = {
    **{
        ref: [
            (
                f"${{KIPRJMOD}}/{MODEL_DIR}/{name}.step",
                (0, 0, T1_SHIM if ref == "T1" else 0),
            )
        ]
        for ref, name in BODY_MODELS.items()
    },
    **{
        ref: [
            (f"${{KIPRJMOD}}/{MODEL_DIR}/{name}_shim.step", (0, 0, 0)),
            (f"${{KIPRJMOD}}/{MODEL_DIR}/{name}.step", (0, 0, SOCKET_SHIM)),
        ]
        for ref, name in SOCKET_MODELS.items()
    },
}
MODELS["T1"].append(
    (f"${{KIPRJMOD}}/{MODEL_DIR}/{BODY_MODELS['T1']}_shim.step", (0, 0, 0))
)
# 端子を切りそろえた F1 の配布 STEP（README.md の「配布 STEP」）
MODELS["F1"] = [
    (f"${{KIPRJMOD}}/{MODEL_DIR}/local/0031.3551-assembled.stp", (26.2, 0, 5.74))
]

SILK = [
    (147.25, 58.2, "acmon power board", 1.0, "F.SilkS", 0),
    (147.25, 63.0, "DANGER: AC100V", 1.0, "F.SilkS", 0),
    (147.25, 65.5, "Disconnect mains before touching", 0.85, "F.SilkS", 0),
    (156.0, 92.2, "AC IN", 1.0, "F.SilkS", 0),
    # J7 の下（リファレンスの次の行）
    (105.0, 70.9, "PE (EARTH)", 0.8, "F.SilkS", 0),
    # J4 の電線の行き先（L がヒューズ側。端子の右に置く）
    (151.6, 88.25, "L", 1.0, "F.SilkS", 0),
    (151.6, 96.17, "N", 1.0, "F.SilkS", 0),
    # 裏面のソケットが何を HAT のどこへ渡すか（矢印は信号の向き）
    (105.0, 56.0, "ZMPT -> HAT J2", 0.8, "B.SilkS", 90),
    (115.0, 73.8, "9VAC -> HAT J3", 0.8, "B.SilkS", 0),
]

# リファレンスの位置を決めておく部品（参照 → (x, y, 角度)）。ほかは gen_pcb.py が自動で
# 置く。BR1・BR2 は自動だと隣のブリッジの枠の中に置かれて紛らわしいので、それぞれの
# 上に置く
REF_POS = {"BR1": (178.8, 45.2, 0), "BR2": (170.0, 47.6, 0)}


# gen_pcb.py・route.py が読むのはこの LAYOUT だけ。上に定数を足したらここにも渡す
# （渡さない項目は domain.layout.BoardLayout の既定値になる）
LAYOUT = BoardLayout(
    outline=OUTLINE,
    place=PLACE,
    bottom=BOTTOM,
    zones=ZONES,
    zone_pad_connection=ZONE_PAD_CONNECTION,
    netclasses=NETCLASSES,
    autoroute=AUTOROUTE,
    silk=SILK,
    preroutes=PREROUTES,
    stitch_keep_pads=STITCH_KEEP_PADS,
    thickness=THICKNESS,
    copper=COPPER,
    models=MODELS,
    model_rotations=MODEL_ROTATIONS,
    drills=DRILLS,
    ref_pos=REF_POS,
)
