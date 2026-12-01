import pytest

from cad import conditions as C


class Ctx:
    def __init__(self, vals, gated=(), output=()):
        self.vals, self.g, self.o = vals, set(gated), set(output)

    def atom_value(self, a):
        if a.op == "gated":
            return a.ident in self.g
        if a.op == "in_output":
            return a.ident in self.o
        v = self.vals.get(a.ident)
        if a.op in ("=", "in"):
            return v in a.values
        if v is None:
            return False
        return v < a.values[0] if a.op == "<" else v > a.values[0]


def ev(expr, **vals):
    return C.evaluate(C.parse(expr), Ctx(vals))[0]


def test_eq_in_lt_gt():
    assert ev("A = present", A="present")
    assert not ev("A = present", A="absent")
    assert ev("T in [wakes_from_sleep, both]", T="both")
    assert ev("N < 30", N=7) and not ev("N < 30", N=30)
    assert ev("N > 5", N=6)


def test_and_or_precedence_and_parens():
    # AND binds tighter than OR
    assert ev("A = x OR B = y AND C = z", A="x", B="n", C="n")
    assert not ev("(A = x OR B = y) AND C = z", A="x", B="n", C="n")


def test_gated_and_in_output():
    ctx = Ctx({}, gated={"H1"}, output={"H2"})
    assert C.evaluate(C.parse("H1 gated AND H2 in output"), ctx)[0]
    assert not C.evaluate(C.parse("H2 gated"), ctx)[0]


def test_true_atoms_are_reported_for_trace():
    ok, atoms = C.evaluate(C.parse("A = x OR B = y"), Ctx({"A": "x", "B": "y"}))
    assert ok and {a.ident for a in atoms} == {"A", "B"}


def test_unknown_numeric_is_false():
    assert not ev("N < 30")


@pytest.mark.parametrize("bad", ["acute physical causes addressed", "__import__('os').system('x')",
                                 "A = ", "A in [x", "(A = x", "A == x"])
def test_rejects_free_text_and_code(bad):
    with pytest.raises(C.ConditionError):
        C.parse(bad)


def test_numeric_thresholds():
    assert C.numeric_thresholds(C.parse("F < 30 AND G > 2"), "F") == {30.0}
