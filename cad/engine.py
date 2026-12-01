"""Deterministic rule engine.

Order: (1) safety rules, (2) scoring rules (sum ordinal deltas per hypothesis, keep every contribution),
(3) blocks, (4) gates -> output set. Applicability: every source a rule cites must satisfy its
`applies_when` (and not its `do_not_use_when`); otherwise the rule does not fire and the event is logged.
`run()` is a pure function of (kb, store) so the selector can simulate answers.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from . import conditions as C
from .kb import DEMOGRAPHICS, KB
from .state import FindingStore
from .trace import Chain, Citation, Evidence

URGENCY_RANK = {"emergency": 0, "high": 1, "urgent": 1, "moderate": 2, "routine": 3}
AI_DRAFT_NOTE = "review: ai_draft — AI-drafted, pending physician review"


def is_ai_draft(item) -> bool:
    rv = getattr(item, "review", None)
    return isinstance(rv, dict) and rv.get("status") == "ai_draft"


# De-anchoring (physician decision; basis: physician_opinion + S_CRYER_2009/C1): a hypothesis reaches +2 only with
# objective evidence (exam/lab) or >=2 independent supporting history findings from different rules; else +1.
OBJECTIVE_ORIGINS = {"exam", "lab"}
CAP_BASIS = "physician_opinion + S_CRYER_2009/C1 (history alone does not establish e.g. hypoglycemia; Whipple needs a measured glucose)"


def _support_findings(c) -> set[str]:
    return {e.finding_id for e in c.chain.all_evidence() if not e.finding_id.startswith("D_")}


def priority_cap(contribs) -> tuple[int, str]:
    """-> (max allowed priority, reason). Only positive contributions count as support."""
    pos = [c for c in contribs if c.delta > 0]
    if any(e.origin in OBJECTIVE_ORIGINS for c in pos for e in c.chain.all_evidence()):
        return 2, "objective evidence (exam/lab) present"
    for i, a in enumerate(pos):
        for b in pos[i + 1:]:
            if a.rule_id != b.rule_id and any(fa != fb for fa in _support_findings(a) for fb in _support_findings(b)):
                return 2, f"independent history support from {a.rule_id} and {b.rule_id}"
    return 1, ("history-only cap: +2 needs objective (exam/lab) evidence or >=2 independent supporting history "
               "findings from different rules")


GATE_CITATION_NOTE = "gate citation = hypothesis' first `prove` claim (DRAFT per plan Q4 — physician to confirm)"


def review_status(src, claim) -> Optional[str]:
    """`ai_draft` when the source or claim was drafted by the AI build (pending physician review)."""
    for item in (claim, src):
        rv = getattr(item, "review", None) if item is not None else None
        if isinstance(rv, dict) and rv.get("status"):
            return rv["status"]
    return None


class Ctx:
    """Condition-evaluation context over a finding store."""

    def __init__(self, kb: KB, store: FindingStore, output: Optional[set[str]] = None,
                 missing_demographic: Optional[bool] = None):
        self.kb, self.store, self.output = kb, store, output
        # None = normal (a missing demographic never matches). True/False = treat every atom on a missing
        # demographic as true/false: used only to detect "applicability unknown (missing D_AGE)".
        self.missing_demographic = missing_demographic
        self._gate_cache: dict[str, bool] = {}
        self._stack: set[str] = set()

    def variant(self, missing_demographic: bool) -> "Ctx":
        return Ctx(self.kb, self.store, self.output, missing_demographic)

    def missing_demographics(self, ast) -> list[str]:
        return sorted({a.ident for a in C.iter_atoms(ast)
                       if a.ident in DEMOGRAPHICS and self.store.get(a.ident) is None})

    def gated(self, hid: str) -> bool:
        if hid in self._gate_cache:
            return self._gate_cache[hid]
        h = self.kb.hypotheses.get(hid)
        ast = self.kb.ast(h.gate) if (h and h.gate) else None
        if ast is None or hid in self._stack:
            return False
        self._stack.add(hid)
        ok, _ = C.evaluate(ast, self)
        self._stack.discard(hid)
        self._gate_cache[hid] = ok
        return ok

    def in_output(self, hid: str) -> bool:
        return (hid in self.output) if self.output is not None else self.gated(hid)

    def _match(self, fid: str, v) -> bool:
        ob = self.store.get(fid)
        f = self.kb.findings.get(fid)
        state = ob.state if ob else "unknown"
        if v == "unknown":
            return state == "unknown" or (ob is not None and ob.value == "unknown")
        if v == "uncertain":
            return state == "present" and ob is not None and ob.certainty == "uncertain"
        if v in ("present", "absent"):
            return state == v
        if f is None or ob is None or state != "present":
            return False
        if f.value_type == "numeric":
            try:
                return float(ob.value) == float(v)
            except (TypeError, ValueError):
                return False
        return ob.value == v

    def atom_value(self, atom: C.Atom) -> bool:
        if (self.missing_demographic is not None and atom.ident in DEMOGRAPHICS
                and self.store.get(atom.ident) is None):
            return self.missing_demographic
        if atom.op == "gated":
            return self.gated(atom.ident)
        if atom.op == "in_output":
            return self.in_output(atom.ident)
        if atom.op in ("=", "in"):
            return any(self._match(atom.ident, v) for v in atom.values)
        ob = self.store.get(atom.ident)
        if ob is None or ob.state != "present":
            return False
        try:
            x = float(ob.value)
        except (TypeError, ValueError):
            return False
        return x < atom.values[0] if atom.op == "<" else x > atom.values[0]


@dataclass
class Contribution:
    rule_id: str
    hypothesis: str
    delta: int
    basis: Optional[str]
    chain: Chain


@dataclass
class Block:
    rule_id: str
    hypothesis: str
    reason: str
    chain: Chain


@dataclass
class EngineResult:
    fired: list[str] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)           # applicability rejections etc.
    pathways: dict[str, Chain] = field(default_factory=dict)
    forced_plans: dict[str, Chain] = field(default_factory=dict)
    contributions: dict[str, list[Contribution]] = field(default_factory=dict)
    blocks: dict[str, list[Block]] = field(default_factory=dict)
    gate_chains: dict[str, Chain] = field(default_factory=dict)
    gated: list[str] = field(default_factory=list)
    output: list[str] = field(default_factory=list)
    score: dict[str, int] = field(default_factory=dict)
    priority: dict[str, int] = field(default_factory=dict)
    caps: dict[str, str] = field(default_factory=dict)          # hypothesis -> why its priority was capped
    ctx: Optional[Ctx] = None


class Engine:
    def __init__(self, kb: KB):
        self.kb = kb

    # ------------------------------------------------------------ citations / applicability
    def citation(self, ref: str, ctx: Ctx) -> Citation:
        kb = self.kb
        src, claim = kb.citation(ref)
        sid, _, cid = ref.partition("/")
        if src is None:
            return Citation(ref, sid, cid or None, None, None, None, False, "unknown source")
        ap = kb.applicability.get(sid)
        applicable, note, unknown = True, "applies_when holds", False
        if ap is None or ap.applies_ast is None:
            applicable, note = False, f"applies_when not machine-readable: {src.applies_when!r} (PLACEHOLDER)"
        else:
            ok, _ = C.evaluate(ap.applies_ast, ctx)
            missing = ctx.missing_demographics(ap.applies_ast)
            if not ok and missing and C.evaluate(ap.applies_ast, ctx.variant(True))[0]:
                # an unknown demographic must never silently drop a line: fire, but flag it
                ok, unknown = True, True
                note = f"applicability: unknown (missing {', '.join(missing)}) — applies_when: {ap.applies_text}"
            if not ok:
                applicable, note = False, f"applies_when false: {ap.applies_text}"
            elif ap.dnu_ast is not None:
                if C.evaluate(ap.dnu_ast, ctx)[0]:
                    applicable, note, unknown = False, f"do_not_use_when true: {ap.dnu_text}", False
                elif (ctx.missing_demographics(ap.dnu_ast)
                      and C.evaluate(ap.dnu_ast, ctx.variant(True))[0]):
                    unknown = True
                    note = (f"applicability: unknown (missing {', '.join(ctx.missing_demographics(ap.dnu_ast))})"
                            f" — do_not_use_when: {ap.dnu_text}")
        if ap is not None and ap.draft and applicable:
            note += " (draft machine expression)"
        status = (claim.status if claim and claim.status else src.status)
        extra = "secondary source — physician to check original" if status == "verified_secondary" else ""
        c = Citation(ref, sid, cid or None, claim.text if claim else None,
                     (claim.locator if claim else None), status, applicable, note, extra)
        c.applicability_unknown = unknown
        c.review_status = review_status(src, claim)
        return c

    def _evidence(self, atoms: list[C.Atom], store: FindingStore) -> list[Evidence]:
        seen, out = set(), []
        for a in atoms:
            if a.op in ("gated", "in_output") or a.ident in seen:
                continue
            seen.add(a.ident)
            out.append(Evidence.from_obs(store.get(a.ident), a.ident))
        return out

    def _upstream(self, atoms: list[C.Atom], res: EngineResult) -> list[Chain]:
        out = []
        for a in atoms:
            if a.op in ("gated", "in_output") and a.ident in res.gate_chains:
                out.append(res.gate_chains[a.ident])
        return out

    # ------------------------------------------------------------ main
    def run(self, store: FindingStore) -> EngineResult:
        kb = self.kb
        ctx = Ctx(kb, store)
        res = EngineResult(ctx=ctx)

        # gate chains first: gates depend only on findings, and rule/plan conditions may refer to them
        for hid, h in kb.hypotheses.items():
            if not ctx.gated(hid):
                continue
            ok, atoms = C.evaluate(kb.ast(h.gate), ctx)
            cits = [self.citation(h.prove[0].source, ctx)] if h.prove else []
            res.gate_chains[hid] = Chain(link=f"gate:{hid}", link_kind="gate", condition=h.gate,
                                         evidence=self._evidence(atoms, store), citations=cits,
                                         notes=([GATE_CITATION_NOTE] if h.prove else
                                                ["no `prove` claim -> no gate citation (PLACEHOLDER)"])
                                         + ([AI_DRAFT_NOTE] if is_ai_draft(h) else []))
            res.gated.append(hid)

        order = {"safety": 0, "score": 1, "block": 2}
        for r in sorted(kb.rules, key=lambda r: order.get(r.rtype, 9)):
            ast = kb.ast(r.when)
            if ast is None:
                res.events.append({"rule": r.id, "event": "condition_unparseable", "detail": r.when})
                continue
            ok, atoms = C.evaluate(ast, ctx)
            if not ok:
                continue
            cits = [self.citation(s, ctx) for s in r.sources]
            bad = [c for c in cits if not c.applicable]
            if bad:
                for c in bad:
                    res.events.append({"rule": r.id, "event": "applicability_rejected", "source": c.ref,
                                       "detail": c.applicability_note})
                continue
            for c in cits:
                if c.applicability_unknown:
                    res.events.append({"rule": r.id, "event": "applicability_unknown", "source": c.ref,
                                       "detail": c.applicability_note})
            chain = Chain(link=r.id, link_kind="safety" if r.rtype == "safety" else "rule", condition=r.when,
                          evidence=self._evidence(atoms, store), citations=cits,
                          upstream=self._upstream(atoms, res))
            if r.review and r.review.get("status") == "draft":
                chain.notes.append("rule review status: draft")
            if is_ai_draft(r):
                chain.notes.append(AI_DRAFT_NOTE)
            cell = (r.model_extra or {}).get("cell")
            if cell:
                chain.notes.append(f"matrix cell scripts.yaml: {cell['hypothesis']} x {cell['feature']} "
                                   f"[{cell['outcome']}] = {cell['value']:+d}")
            res.fired.append(r.id)
            t = r.rtype
            if t == "safety":
                pw = r.then.get("activate_pathway")
                if pw and pw not in res.pathways:
                    res.pathways[pw] = chain
                fp = r.then.get("force_plan")
                if fp and fp not in res.forced_plans:
                    res.forced_plans[fp] = chain
            elif t == "score":
                hid = r.then["hypothesis"]
                res.contributions.setdefault(hid, []).append(
                    Contribution(r.id, hid, int(r.then["delta"]), r.basis, chain))
            elif t == "block":
                hid = r.then["block_label"]
                res.blocks.setdefault(hid, []).append(Block(r.id, hid, r.then.get("reason", ""), chain))

        res.output = [h for h in res.gated if h not in res.blocks]
        ctx.output = set(res.output)
        for hid in kb.hypotheses:
            s = sum(c.delta for c in res.contributions.get(hid, []))
            res.score[hid] = s
            if hid in res.output:
                p = max(-2, min(2, s))
                cap, why = priority_cap(res.contributions.get(hid, []))
                if p > cap:
                    res.caps[hid] = f"score {s:+d} capped at {cap:+d}: {why} [basis: {CAP_BASIS}]"
                    res.gate_chains[hid].notes.append(res.caps[hid])
                    p = cap
                res.priority[hid] = p
        return res

    def ddx_order(self, res: EngineResult) -> list[str]:
        idx = {h: i for i, h in enumerate(self.kb.hypotheses)}
        return sorted(res.output, key=lambda h: (-res.priority.get(h, 0),
                                                 URGENCY_RANK.get(self.kb.hypotheses[h].urgency or "", 9), idx[h]))
