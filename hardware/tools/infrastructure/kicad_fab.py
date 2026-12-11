"""kicad-cli で基板から発注・確認用のファイルを書き出す。

ガーバーとドリル（zip にまとめる）、部品の座標、回路図の PDF、3D 外観、
表裏の配線図（SVG）。

基板が同じなら、作り直しても git 上で差分が出ないようにする。kicad-cli が入れる
作成日時は固定の値に置き換え（ガーバー・ドリル・ジョブファイル・回路図の PDF・SVG）、
zip の中のファイルの日時も固定する。3D 外観は高品質の描画（レイトレーシング）が描く
たびに画素を少し変えるので、描いた画像に入力のハッシュを書き込み、入力が変わったとき
だけ描き直す。
"""

from __future__ import annotations

import csv
import functools
import hashlib
import io
import re
import shutil
import struct
import zipfile
import zlib
from typing import TYPE_CHECKING

import kcli
from domain.fabrication import Placement

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

GERBER_LAYERS = (
    "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"
)
GERBER_ARGS = ["--check-zones", "--subtract-soldermask", "--no-x2", "-l", GERBER_LAYERS]
DRILL_ARGS = [
    "--format",
    "excellon",
    "--excellon-units",
    "mm",
    "--drill-origin",
    "absolute",
    "--excellon-separate-th",
    "--generate-map",
    "--map-format",
    "gerberx2",
]
RENDER_ARGS = [
    "-w",
    "1600",
    "-h",
    "1150",
    "--background",
    "opaque",
    "--quality",
    "high",
    "--rotate",
    "-50,0,30",
    "--perspective",
]
# 真上・裏面の 3D は正射影（寸法どおり）で、基板の縦横比（65 × 56）に合わせた画像サイズ
FLAT_RENDER_ARGS = ["-w", "1600", "-h", "1380", "--background", "opaque"]
FLAT_RENDER_ARGS += ["--quality", "high"]
RENDERS = {
    "3d": RENDER_ARGS,
    "3d-top": [*FLAT_RENDER_ARGS, "--side", "top"],
    "3d-bottom": [*FLAT_RENDER_ARGS, "--side", "bottom"],
}
# 2D の配線図。配色は KiCad の個人設定に左右されないよう組み込みの既定テーマに固定する
PLOT_ARGS = ["--mode-single", "--page-size-mode", "2", "--exclude-drawing-sheet"]
PLOT_ARGS += ["--check-zones", "--theme", "_builtin_default"]
PLOTS = {
    "layout-top": ["--layers", "F.Cu,F.Silkscreen,F.Mask,Edge.Cuts"],
    "layout-bottom": ["--mirror", "--layers", "B.Cu,B.Silkscreen,B.Mask,Edge.Cuts"],
}
# kicad-cli は SVG の <title> にファイル名と作成日時を入れる。再生成のたびに差分が
# 出ないよう固定の題に置き換える
SVG_TITLE = re.compile(rb"<title>SVG Image created as [^<]*</title>")
# 出力に入る作成日時の代わりの値（assembly.py の STEP_STAMP と同じ日時）
FIXED_DATE = "2000-01-01T00:00:00"
ZIP_DATE = (2000, 1, 1, 0, 0, 0)
# ガーバー・ドリル・ドリル図・ジョブファイルの作成日時
# （--no-x2 でも X2 属性はコメントで残る）
GERBER_DATES = (
    (re.compile(rb"(TF\.CreationDate,)[^*\r\n]*"), f"{FIXED_DATE}+00:00"),
    (
        re.compile(rb"(G04 Created by KiCad \([^)]*\) date )[^*\r\n]*"),
        FIXED_DATE.replace("T", " "),
    ),
    (re.compile(rb"(; DRILL file .* date )[^\r\n]*"), FIXED_DATE),
    (re.compile(rb'("CreationDate": ")[^"]*'), f"{FIXED_DATE}+00:00"),
)
# 置き換えた後に残る日時（KiCad が日時を入れる場所を増やしたら止めるため）
ANY_DATE = re.compile(rb"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
# 回路図の PDF の作成日時。xref の位置がずれないよう、同じ長さの値に置き換える
PDF_DATE = re.compile(rb"/CreationDate \(D:[0-9:]{19}\)")
FIXED_PDF_DATE = b"/CreationDate (D:2000:01:01:00:00:00)"
# 3D 外観の PNG に書き込む、描いたときの入力のハッシュ（tEXt チャンクのキー）
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
STAMP_KEY = b"acmon-inputs"


def _pin_dates(name: str, data: bytes) -> bytes:
    """ガーバー・ドリル・ジョブファイルの作成日時を固定の値にする。"""
    count = 0
    for pattern, fixed in GERBER_DATES:
        data, n = pattern.subn(rb"\g<1>" + fixed.encode(), data)
        count += n
    day = FIXED_DATE[:10].encode()
    left = [m.group() for m in ANY_DATE.finditer(data) if not m.group().startswith(day)]
    if count == 0 or left:
        msg = f"{name} の作成日時を固定できない（置き換え {count} 件、残り {left}）"
        raise RuntimeError(msg)
    return data


def gerber_zip(pcb: Path, work: Path, out: Path) -> list[str]:
    """ガーバーとドリルを work に書き出して out の zip にまとめる。

    zip には作成日時を固定した中身を、固定の日時で入れる。戻り値は zip の中身の
    ファイル名。
    """
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    args = ["-o", str(work) + "/", str(pcb)]
    kcli.run("pcb", "export", "gerbers", *GERBER_ARGS, *args)
    kcli.run("pcb", "export", "drill", *DRILL_ARGS, *args)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(work.iterdir()):
            info = zipfile.ZipInfo(f.name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, _pin_dates(f.name, f.read_bytes()))
        return zf.namelist()


def placements(pcb: Path, out: Path) -> list[Placement]:
    """部品の座標ファイル（表裏とも）を out に書き出して読み込む。"""
    args = ["--format", "csv", "--units", "mm", "--side", "both", "-o", str(out)]
    kcli.run("pcb", "export", "pos", *args, str(pcb))
    rows = csv.DictReader(io.StringIO(out.read_text(encoding="utf-8")))
    return [
        Placement(
            ref=r["Ref"],
            x=float(r["PosX"]),
            y=float(r["PosY"]),
            rotation=float(r["Rot"]),
            package=r["Package"],
            top=r["Side"].lower() == "top",
        )
        for r in rows
    ]


def schematic_pdf(sch: Path, out: Path) -> None:
    """回路図を PDF に書き出す（作成日時は固定の値にする）。"""
    kcli.run("sch", "export", "pdf", "-o", str(out), str(sch))
    data, n = PDF_DATE.subn(FIXED_PDF_DATE, out.read_bytes())
    if n != 1:
        msg = f"{out.name} に作成日時がちょうど 1 つ無い（{n} 個）"
        raise RuntimeError(msg)
    out.write_bytes(data)


@functools.cache
def _kicad_version() -> str:
    """kicad-cli の版（標準ライブラリの 3D モデルと描き方は版で決まる）。"""
    return kcli.run("version").stdout.strip()


def _files(path: Path) -> list[Path]:
    """入力のファイル（フォルダなら中のファイルすべて）。"""
    if path.is_dir():
        return sorted(p for p in path.rglob("*") if p.is_file())
    if not path.is_file():
        msg = f"描画の入力が無い: {path}"
        raise FileNotFoundError(msg)
    return [path]


def _inputs_digest(args: Sequence[str], inputs: Sequence[Path]) -> str:
    """描画の入力（kicad-cli の版・引数・ファイルの中身）のハッシュ。

    ファイルは hardware/ からの相対パスで区別し、改行は LF にそろえて読む（pcbnew は
    Windows で CRLF で保存し、git は LF で取り出す）。
    """
    h = hashlib.sha256()

    def add(part: bytes) -> None:
        h.update(len(part).to_bytes(8, "big"))
        h.update(part)

    add(_kicad_version().encode())
    for arg in args:
        add(arg.encode())
    for path in inputs:
        for f in _files(path):
            add(f.resolve().relative_to(kcli.ROOT).as_posix().encode())
            add(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _png_chunks(data: bytes) -> Iterator[tuple[bytes, bytes]]:
    """PNG のチャンク（種類, 中身）を先頭から順に返す。"""
    pos = len(PNG_SIGNATURE)
    while pos < len(data):
        (size,) = struct.unpack_from(">I", data, pos)
        yield data[pos + 4 : pos + 8], data[pos + 8 : pos + 8 + size]
        pos += 12 + size


def _png_stamp(path: Path) -> str | None:
    """PNG に書き込んだ入力のハッシュ（ファイルかハッシュが無ければ None）。"""
    if not path.is_file():
        return None
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        return None
    for kind, body in _png_chunks(data):
        key, _, text = body.partition(b"\0")
        if kind == b"tEXt" and key == STAMP_KEY:
            return text.decode("ascii")
    return None


def _stamp_png(path: Path, digest: str) -> None:
    """PNG の IHDR の直後に、入力のハッシュを書いた tEXt チャンクを入れる。"""
    data = path.read_bytes()
    kind, body = next(_png_chunks(data), (b"", b""))
    if not data.startswith(PNG_SIGNATURE) or kind != b"IHDR":
        msg = f"{path.name} が PNG ではない"
        raise RuntimeError(msg)
    end = len(PNG_SIGNATURE) + 12 + len(body)
    typed = b"tEXt" + STAMP_KEY + b"\0" + digest.encode("ascii")
    chunk = struct.pack(">I", len(typed) - 4) + typed
    chunk += struct.pack(">I", zlib.crc32(typed))
    path.write_bytes(data[:end] + chunk + data[end:])


def render(pcb: Path, out: Path, args: Sequence[str], inputs: Sequence[Path]) -> bool:
    """基板の 3D 外観を描いて out に書く。描いたときと入力が同じなら描かずに残す。

    inputs は描いた結果を決めるファイルとフォルダ（基板、プロジェクトの設定、3D モデルの
    フォルダなど）。pcb が中間ファイルなら、それを作る元のファイルを渡す。戻り値は
    描いたか。
    """
    digest = _inputs_digest(args, inputs)
    if _png_stamp(out) == digest:
        return False
    kcli.run("pcb", "render", "-o", str(out), *args, str(pcb))
    _stamp_png(out, digest)
    return True


def images(
    pcb: Path, out_dir: Path, name: str, inputs: Sequence[Path]
) -> tuple[list[Path], list[Path]]:
    """3D 外観（斜め・真上・裏面）と 2D 配線図（表・裏）を書き出す。

    ファイル名は out_dir/<name>-<種類>.png / .svg。3D 外観は inputs（基板のほかに描いた
    結果を決めるもの）が前に描いたときと同じなら描かずに残す。戻り値は出力したファイルと、
    そのうち描き直した 3D 外観。
    """
    out = []
    redrawn = []
    for kind, args in RENDERS.items():
        path = out_dir / f"{name}-{kind}.png"
        if render(pcb, path, args, [pcb, *inputs]):
            redrawn.append(path)
        out.append(path)
    for kind, args in PLOTS.items():
        path = out_dir / f"{name}-{kind}.svg"
        kcli.run("pcb", "export", "svg", *PLOT_ARGS, *args, "-o", str(path), str(pcb))
        title = f"<title>{name} {kind}</title>".encode()
        svg = SVG_TITLE.sub(title, path.read_bytes(), count=1)
        # kicad-cli は Windows では CRLF で書くので、git と同じ LF にそろえる
        path.write_bytes(svg.replace(b"\r\n", b"\n"))
        out.append(path)
    return out, redrawn
