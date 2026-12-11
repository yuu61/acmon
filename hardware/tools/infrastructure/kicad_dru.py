"""KiCad の独自の DRC 規則（.kicad_dru）を読み、domain.placement.CustomRule にする。

読むのは配置で決まる制約（clearance・hole_clearance・courtyard_clearance）だけで、
配線やベタだけに効く制約（ROUTING_ONLY）は読み飛ばす。それ以外の制約や、条件式の
知らない語は、規則の名前をつけて例外にする（読み飛ばすと、守るべき距離を知らないまま
「違反なし」と言ってしまう）。

条件式は、今の規則が使う範囲だけを読む: A.・B. の属性（Reference・Parent・Pad_Number・
NetClass・Layer・Type）と isPlated()、== と !=、&&・||・!、括弧。
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import sexpr
from domain.placement import (
    CLEARANCE,
    COURTYARD_CLEARANCE,
    FOOTPRINT,
    HOLE_CLEARANCE,
    PAD,
    CustomRule,
    Item,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    Value = Callable[[Item, Item], str | bool | None]
    Condition = Callable[[Item, Item], bool]

PLACEMENT = {CLEARANCE, HOLE_CLEARANCE, COURTYARD_CLEARANCE}
ROUTING_ONLY = {
    "min_resolved_spokes",
    "thermal_relief_gap",
    "thermal_spoke_width",
    "zone_connection",
    "track_width",
    "via_diameter",
}
SIDES = {"F.Cu": "F", "B.Cu": "B"}
_TOKEN = re.compile(r"\s*(&&|\|\||==|!=|!|\(|\)|'[^']*'|[AB]\.\w+)")


def _attr(name: str) -> Callable[[Item], str | bool | None]:
    """A.・B. の後の属性名を、Item から値を取り出す関数にする（無い属性は None）。"""
    getters: dict[str, Callable[[Item], str | bool | None]] = {
        "isPlated": lambda i: i.plated,  # 関数（後に () が続く）
        "Reference": lambda i: i.ref if i.kind == FOOTPRINT else None,
        "Parent": lambda i: i.ref if i.kind == PAD else None,
        "Pad_Number": lambda i: i.pad if i.kind == PAD else None,
        "NetClass": lambda i: i.netclass if i.kind == PAD else None,
        "Layer": lambda i: f"{i.side}.Cu" if i.kind == FOOTPRINT else None,
        "Type": lambda i: i.kind,
    }
    if name not in getters:
        msg = f"知らない属性: {name}"
        raise ValueError(msg)
    return getters[name]


class _Parser:
    """条件式を (A, B) → bool の関数にする（再帰下降）。"""

    def __init__(self, text: str) -> None:
        self.tokens = []
        pos = 0
        text = text.strip()
        while pos < len(text):
            m = _TOKEN.match(text, pos)
            if m is None:
                msg = f"読めない条件式: {text[pos : pos + 30]!r}"
                raise ValueError(msg)
            self.tokens.append(m.group(1))
            pos = m.end()
        self.pos = 0

    def _peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _take(self, want: str | None = None) -> str:
        tok = self._peek()
        if tok is None or (want is not None and tok != want):
            msg = f"条件式の {self.pos} 語目に {want or '語'} が要る: {tok!r}"
            raise ValueError(msg)
        self.pos += 1
        return tok

    def parse(self) -> Condition:
        cond = self._or()
        if self._peek() is not None:
            msg = f"条件式の後ろに余分な語: {self.tokens[self.pos :]}"
            raise ValueError(msg)
        return cond

    def _or(self) -> Condition:
        terms = [self._and()]
        while self._peek() == "||":
            self._take()
            terms.append(self._and())
        return terms[0] if len(terms) == 1 else lambda a, b: any(t(a, b) for t in terms)

    def _and(self) -> Condition:
        terms = [self._not()]
        while self._peek() == "&&":
            self._take()
            terms.append(self._not())
        return terms[0] if len(terms) == 1 else lambda a, b: all(t(a, b) for t in terms)

    def _not(self) -> Condition:
        if self._peek() == "!":
            self._take()
            inner = self._not()
            return lambda a, b: not inner(a, b)
        return self._atom()

    def _atom(self) -> Condition:
        if self._peek() == "(":
            self._take()
            inner = self._or()
            self._take(")")
            return inner
        left = self._operand()
        if self._peek() == "(":  # 関数の呼び出し（真偽を返す）
            self._take()
            self._take(")")
            return lambda a, b: bool(left(a, b))
        op = self._take()
        if op not in {"==", "!="}:
            msg = f"知らない演算子: {op}"
            raise ValueError(msg)
        right = self._operand()
        if op == "==":
            return lambda a, b: left(a, b) == right(a, b)
        return lambda a, b: left(a, b) != right(a, b)

    def _operand(self) -> Value:
        tok = self._take()
        if tok.startswith("'"):
            text = tok[1:-1]
            return lambda _a, _b: text
        if not tok.startswith(("A.", "B.")):
            msg = f"知らない語: {tok}"
            raise ValueError(msg)
        which, name = tok.split(".", 1)
        if (name == "isPlated") != (self._peek() == "("):
            msg = f"関数として使えるのは isPlated() だけ: {tok}"
            raise ValueError(msg)
        fn = _attr(name)
        return (lambda a, _b: fn(a)) if which == "A" else (lambda _a, b: fn(b))


def _mm(text: str) -> float:
    return float(text.removesuffix("mm"))


def _side(node: list[sexpr.Node]) -> str | None:
    """規則の層の面（層の指定が無ければ None）。"""
    layer = sexpr.find(node, "layer")
    if layer is None:
        return None
    if str(layer[1]) not in SIDES:
        msg = f"知らない層: {layer[1]}"
        raise ValueError(msg)
    return SIDES[str(layer[1])]


def _constraint(node: list[sexpr.Node]) -> tuple[str, float] | None:
    """制約の種類と最小値（配線だけに効く制約は None）。"""
    kind = str(node[1])
    if kind in ROUTING_ONLY:
        return None
    minimum = sexpr.find(node, "min")
    if kind not in PLACEMENT or minimum is None:
        msg = f"対応していない制約: {node}"
        raise ValueError(msg)
    return kind, _mm(str(minimum[1]))


def _always(_a: Item, _b: Item) -> bool:
    return True


def _rule(node: list[sexpr.Node]) -> list[CustomRule]:
    name = str(node[1])
    side = _side(node)
    cond = sexpr.find(node, "condition")
    when = _Parser(str(cond[1])).parse() if cond else _always
    found = [_constraint(c) for c in sexpr.findall(node, "constraint")]
    return [CustomRule(name, k, m, side, when) for k, m in filter(None, found)]


def parse(text: str) -> list[CustomRule]:
    """.kicad_dru のテキストを読む（# で始まる行はコメント）。"""
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    top = sexpr.parse("\n".join(lines))
    rules = []
    for node in sexpr.findall(top, "rule"):
        try:
            rules += _rule(node)
        except ValueError as e:
            msg = f"規則 {node[1]}: {e}"
            raise ValueError(msg) from e
    return rules


def read(dru: Path) -> list[CustomRule]:
    """独自規則のファイルを読む（無ければ規則は無い）。"""
    return parse(dru.read_text(encoding="utf-8")) if dru.exists() else []
