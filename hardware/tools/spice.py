"""KiCad 同梱の ngspice（共有ライブラリ ngspice.dll）を ctypes で動かす薄いラッパ。

ngspice のコンソール版は要らない。回路は行のリストで渡し、解析コマンドを順に
実行して、結果のベクトルを受け取る。ngspice は meas の失敗や収束エラーでも
処理を続けるので、エラー出力（"Error" / "failed" / "too small" / "singular"
を含む行）を見つけたら例外にする。
"""

from __future__ import annotations

import ctypes
import os
import threading
from ctypes import (
    CFUNCTYPE,
    POINTER,
    Structure,
    c_bool,
    c_char_p,
    c_double,
    c_int,
    c_short,
    c_void_p,
)

import kcli

DLL = kcli.KICAD_BIN / "ngspice.dll"
CODE_MODELS = kcli.KICAD_BIN.parent / "lib" / "ngspice"
ERROR_MARKS = ("error", "failed", "too small", "singular", "aborted")
TIMEOUT = 120.0  # 解析 1 回の上限 [s]。収束しないと ngspice は戻ってこない


class SpiceError(RuntimeError):
    """ngspice がエラーを出した（解析が信用できない）。"""


class _Complex(Structure):
    _fields_ = (("real", c_double), ("imag", c_double))


class _VectorInfo(Structure):
    _fields_ = (
        ("name", c_char_p),
        ("type", c_int),
        ("flags", c_short),
        ("realdata", POINTER(c_double)),
        ("compdata", POINTER(_Complex)),
        ("length", c_int),
    )


_SEND_CHAR = CFUNCTYPE(c_int, c_char_p, c_int, c_void_p)
_SEND_STAT = CFUNCTYPE(c_int, c_char_p, c_int, c_void_p)
_EXIT = CFUNCTYPE(c_int, c_int, c_bool, c_bool, c_int, c_void_p)
_BG_RUNNING = CFUNCTYPE(c_int, c_bool, c_int, c_void_p)


class Ngspice:
    """ngspice の共有ライブラリ 1 個（プロセスに 1 個だけ作る）。"""

    def __init__(self) -> None:
        """ngspice.dll を読み込んで初期化する。"""
        os.environ.setdefault("SPICE_LIB_DIR", str(CODE_MODELS))
        os.add_dll_directory(str(kcli.KICAD_BIN))
        self._lib = ctypes.CDLL(str(DLL))
        self._lib.ngGet_Vec_Info.restype = POINTER(_VectorInfo)
        self.log: list[str] = []
        # コールバックは ngspice が呼ぶ間ずっと生きている必要があるので属性に持つ
        self._callbacks = (
            _SEND_CHAR(self._on_output),
            _SEND_STAT(lambda *_: 0),
            _EXIT(lambda *_: 0),
            _BG_RUNNING(lambda *_: 0),
        )
        send_char, send_stat, on_exit, bg_running = self._callbacks
        self._lib.ngSpice_Init(
            send_char, send_stat, on_exit, None, None, bg_running, None
        )

    def _on_output(self, text: bytes, _ident: int, _user: object) -> int:
        self.log.append(text.decode(errors="replace"))
        return 0

    def command(self, cmd: str) -> None:
        """コマンドを 1 個実行する。エラー出力があれば SpiceError。"""
        start = len(self.log)
        # ngspice は収束しないと戻ってこないことがあるので、別スレッドで動かして待つ
        # （時間切れのときスレッドは止められないので、例外にしてプロセスごと終える）
        worker = threading.Thread(
            target=self._lib.ngSpice_Command, args=(cmd.encode(),), daemon=True
        )
        worker.start()
        worker.join(TIMEOUT)
        if worker.is_alive():
            msg = f"{cmd}: {TIMEOUT:g} 秒で終わらない（収束しない）"
            raise SpiceError(msg)
        errors = [
            line
            for line in self.log[start:]
            if line.startswith("stderr") and any(m in line.lower() for m in ERROR_MARKS)
        ]
        if errors:
            msg = f"{cmd}: " + " / ".join(errors)
            raise SpiceError(msg)

    def load(self, lines: list[str]) -> None:
        """前の回路とデータを捨てて、回路（1 行目はタイトル、最後は .end）を読む。"""
        self._lib.ngSpice_Command(b"destroy all")
        self._lib.ngSpice_Command(b"remcirc")
        self.log.clear()
        arr = (c_char_p * (len(lines) + 1))(*[line.encode() for line in lines], None)
        self._lib.ngSpice_Circ(arr)
        bad = [line for line in self.log if any(m in line.lower() for m in ERROR_MARKS)]
        if bad:
            raise SpiceError(" / ".join(bad))

    def _info(self, name: str) -> _VectorInfo:
        p = self._lib.ngGet_Vec_Info(name.encode())
        if not p:
            msg = f"ベクトルが無い: {name}"
            raise SpiceError(msg)
        return p.contents

    def real(self, name: str) -> list[float]:
        """実数ベクトル（過渡解析の電圧・時刻、meas の結果など）を返す。"""
        v = self._info(name)
        if not v.realdata:
            msg = f"実数ベクトルではない: {name}"
            raise SpiceError(msg)
        return [v.realdata[i] for i in range(v.length)]

    def phasor(self, name: str) -> list[complex]:
        """複素ベクトル（AC 解析の電圧）を返す。"""
        v = self._info(name)
        if not v.compdata:
            return [complex(x) for x in self.real(name)]
        return [
            complex(v.compdata[i].real, v.compdata[i].imag) for i in range(v.length)
        ]

    def scalar(self, name: str) -> float:
        """長さ 1 のベクトル（meas の結果など）の値を返す。"""
        return self.real(name)[0]
