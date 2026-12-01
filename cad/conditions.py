"""Tiny safe expression evaluator for KB condition strings (no `eval`).

Grammar
    expr   := term (OR term)*
    term   := factor (AND factor)*
    factor := '(' expr ')' | TRUE | FALSE | IDENT tail
    tail   := '=' value
            | 'in' '[' value (',' value)* ']'
            | 'in' 'output'          # hypothesis passed its gate and is not blocked
            | 'gated'                # hypothesis gate expression is true
            | '<' NUMBER | '>' NUMBER
    value  := IDENT | NUMBER

Evaluation returns (truth, atoms) where `atoms` are the atoms that made the expression true,
so every decision can be traced back to the findings that caused it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Protocol, Union


class ConditionError(ValueError):
    pass


# ---------------------------------------------------------------- AST

@dataclass(frozen=True)
class Atom:
    ident: str
    op: str                       # '=', 'in', '<', '>', 'gated', 'in_output'
    values: tuple = ()

    def describe(self) -> str:
        if self.op == "in":
            return f"{self.ident} in [{', '.join(map(str, self.values))}]"
        if self.op == "gated":
            return f"{self.ident} gated"
        if self.op == "in_output":
            return f"{self.ident} in output"
        return f"{self.ident} {self.op} {self.values[0]}"


@dataclass(frozen=True)
class Const:
    value: bool


@dataclass(frozen=True)
class BoolOp:
    op: str                       # 'AND' | 'OR'
    items: tuple


Node = Union[Atom, Const, BoolOp]


# ---------------------------------------------------------------- tokenizer

_TOKEN = re.compile(r"\s*(?:(?P<num>-?\d+(?:\.\d+)?)|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)|(?P<sym>[=<>\[\](),]))")


def _tokenize(text: str) -> list[tuple[str, str]]:
    pos, out = 0, []
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ConditionError(f"unexpected character at {pos}: {text[pos:pos + 15]!r}")
        pos = m.end()
        if m.group("num") is not None:
            out.append(("num", m.group("num")))
        elif m.group("ident") is not None:
            out.append(("ident", m.group("ident")))
        else:
            out.append(("sym", m.group("sym")))
        # skip trailing whitespace
        while pos < len(text) and text[pos].isspace():
            pos += 1
    return out


# ---------------------------------------------------------------- parser

class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.toks = _tokenize(text)
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self):
        tok = self.peek()
        if tok[0] is None:
            raise ConditionError(f"unexpected end of condition: {self.text!r}")
        self.i += 1
        return tok

    def expect(self, kind, val=None):
        k, v = self.take()
        if k != kind or (val is not None and v != val):
            raise ConditionError(f"expected {val or kind}, got {v!r} in {self.text!r}")
        return v

    @staticmethod
    def _kw(tok, word):
        return tok[0] == "ident" and tok[1].upper() == word

    def parse(self) -> Node:
        node = self.expr()
        if self.i != len(self.toks):
            raise ConditionError(f"unexpected token {self.toks[self.i][1]!r} in {self.text!r}")
        return node

    def expr(self) -> Node:
        items = [self.term()]
        while self._kw(self.peek(), "OR"):
            self.take()
            items.append(self.term())
        return items[0] if len(items) == 1 else BoolOp("OR", tuple(items))

    def term(self) -> Node:
        items = [self.factor()]
        while self._kw(self.peek(), "AND"):
            self.take()
            items.append(self.factor())
        return items[0] if len(items) == 1 else BoolOp("AND", tuple(items))

    def value(self):
        k, v = self.take()
        if k == "num":
            return float(v) if "." in v else int(v)
        if k == "ident":
            return v
        raise ConditionError(f"expected a value, got {v!r} in {self.text!r}")

    def factor(self) -> Node:
        tok = self.peek()
        if tok == ("sym", "("):
            self.take()
            node = self.expr()
            self.expect("sym", ")")
            return node
        if self._kw(tok, "TRUE"):
            self.take()
            return Const(True)
        if self._kw(tok, "FALSE"):
            self.take()
            return Const(False)
        ident = self.expect("ident")
        k, v = self.take()
        if (k, v) == ("sym", "="):
            return Atom(ident, "=", (self.value(),))
        if (k, v) == ("sym", "<"):
            return Atom(ident, "<", (self._number(),))
        if (k, v) == ("sym", ">"):
            return Atom(ident, ">", (self._number(),))
        if k == "ident" and v == "gated":
            return Atom(ident, "gated")
        if k == "ident" and v == "in":
            nxt = self.peek()
            if nxt[0] == "ident" and nxt[1] == "output":
                self.take()
                return Atom(ident, "in_output")
            self.expect("sym", "[")
            vals = [self.value()]
            while self.peek() == ("sym", ","):
                self.take()
                vals.append(self.value())
            self.expect("sym", "]")
            return Atom(ident, "in", tuple(vals))
        raise ConditionError(f"unexpected {v!r} after {ident} in {self.text!r}")

    def _number(self):
        k, v = self.take()
        if k != "num":
            raise ConditionError(f"expected a number, got {v!r} in {self.text!r}")
        return float(v) if "." in v else int(v)


def parse(text: str) -> Node:
    if text is None or not str(text).strip():
        raise ConditionError("empty condition")
    return _Parser(str(text)).parse()


def try_parse(text) -> tuple[Node | None, str | None]:
    try:
        return parse(text), None
    except ConditionError as e:
        return None, str(e)


# ---------------------------------------------------------------- evaluation

class EvalContext(Protocol):
    def atom_value(self, atom: Atom) -> bool: ...


def evaluate(node: Node, ctx: EvalContext) -> tuple[bool, list[Atom]]:
    """Return (truth, atoms_that_made_it_true)."""
    if isinstance(node, Const):
        return node.value, []
    if isinstance(node, Atom):
        ok = bool(ctx.atom_value(node))
        return ok, ([node] if ok else [])
    if node.op == "AND":
        atoms: list[Atom] = []
        for it in node.items:
            ok, a = evaluate(it, ctx)
            if not ok:
                return False, []
            atoms += a
        return True, atoms
    # OR: keep all true branches (every reason that holds is part of the trace)
    atoms, any_true = [], False
    for it in node.items:
        ok, a = evaluate(it, ctx)
        if ok:
            any_true = True
            atoms += a
    return any_true, (atoms if any_true else [])


def iter_atoms(node: Node) -> Iterable[Atom]:
    if isinstance(node, Atom):
        yield node
    elif isinstance(node, BoolOp):
        for it in node.items:
            yield from iter_atoms(it)


def referenced_ids(node: Node) -> set[str]:
    return {a.ident for a in iter_atoms(node)}


def numeric_thresholds(node: Node, ident: str) -> set[float]:
    """Constants a numeric finding is compared against (used to enumerate counterfactual answers)."""
    out = set()
    for a in iter_atoms(node):
        if a.ident == ident and a.op in ("<", ">", "="):
            if isinstance(a.values[0], (int, float)):
                out.add(float(a.values[0]))
        if a.ident == ident and a.op == "in":
            out |= {float(v) for v in a.values if isinstance(v, (int, float))}
    return out


def describe(node: Node) -> str:
    if isinstance(node, Const):
        return "TRUE" if node.value else "FALSE"
    if isinstance(node, Atom):
        return node.describe()
    return "(" + f" {node.op} ".join(describe(i) for i in node.items) + ")"
