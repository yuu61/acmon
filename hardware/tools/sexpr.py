"""最小限の S 式パーサ/シリアライザ（KiCad の .kicad_sym / .kicad_sch / netlist 用）。

アトムは str。引用符付き文字列は Q(str) で保持し、書き戻し時に再クォートする。
"""

from __future__ import annotations

import re

# 書き出し時は bool を yes/no、float を小数 6 桁までに整形する
Atom = str | float | bool
Node = Atom | list["Node"]


class Q(str):
    """引用符付き文字列アトム。"""

    __slots__ = ()


_TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.DOTALL)


def _unescape(s: str) -> str:
    out = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            out.append({"n": "\n", "t": "\t"}.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def parse(text: str) -> list[Node]:
    """S 式テキストを入れ子のリストに変換する。

    トップレベルのリストが 1 個ならそれ自体を、それ以外はトップレベル要素の並びを返す。
    """
    stack: list[list[Node]] = [[]]
    pos = 0
    n = len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            if not text[pos:].strip():
                break
            msg = f"parse error at {pos}: {text[pos : pos + 40]!r}"
            raise ValueError(msg)
        pos = m.end()
        if m.group(1):
            stack.append([])
        elif m.group(2):
            done = stack.pop()
            stack[-1].append(done)
        elif m.group(3) is not None:
            stack[-1].append(Q(_unescape(m.group(3))))
        elif m.group(4) is not None:
            stack[-1].append(m.group(4))
    if len(stack) != 1:
        msg = "unbalanced parens"
        raise ValueError(msg)
    top = stack[0]
    if len(top) == 1 and isinstance(top[0], list):
        return top[0]
    return top


def _atom(a: Atom) -> str:
    if isinstance(a, Q):
        return (
            '"' + a.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
        )
    if isinstance(a, bool):
        return "yes" if a else "no"
    if isinstance(a, float):
        s = f"{a:.6f}".rstrip("0").rstrip(".")
        return "0" if s in {"-0", ""} else s
    return str(a)


def dumps(node: Node, indent: int = 0) -> str:
    """KiCad と同じ体裁（タブ字下げ、葉だけのリストは 1 行）で S 式に書き戻す。"""
    if not isinstance(node, list):
        return _atom(node)
    if all(not isinstance(c, list) for c in node):
        return "(" + " ".join(_atom(c) for c in node) + ")"
    pad = "\t" * (indent + 1)
    head = []
    rest = []
    for c in node:
        if not rest and not isinstance(c, list):
            head.append(_atom(c))
        else:
            rest.append(c)
    out = "(" + " ".join(head)
    for c in rest:
        out += "\n" + pad + dumps(c, indent + 1)
    out += "\n" + "\t" * indent + ")"
    return out


def find(node: list[Node], key: str) -> list[Node] | None:
    """直下の子から key で始まる最初のリストを返す。"""
    for c in node:
        if isinstance(c, list) and c and c[0] == key:
            return c
    return None


def findall(node: list[Node], key: str) -> list[list[Node]]:
    """直下の子から key で始まるリストをすべて返す。"""
    return [c for c in node if isinstance(c, list) and c and c[0] == key]
