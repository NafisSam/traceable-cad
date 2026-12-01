"""Load and validate the knowledge base (kb/*.yaml) with pydantic.

Validation errors (KB refused):
  * duplicate YAML keys (unless lenient=True -> downgraded to a warning, last value kept)
  * a rule / plan step / branch / safety-net item / hypothesis `prove` cites an unknown source or claim
  * a cited claim (or its source) has status `to_verify`
  * an action / hypothesis / rule / plan step references an unknown finding / hypothesis / plan step
  * a lab has no unit
Warnings (KB loads, item is inert and listed in the uncertainty ledger):
  * a condition string that is not machine-readable (free text)
  * missing claim-level citation where the trace needs one
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import conditions as C

KB_FILES = ["sources", "findings", "hypotheses", "rules", "plan", "safety_net", "labs"]
# actions.yaml (legacy / test fixtures) and features.yaml + scripts.yaml (v0.4 illness scripts) are both accepted.
EXTRA_FILES = ["actions", "features", "scripts", "_placeholders", "_draft_machine_conditions", "approach"]
SOURCE_STATUSES = {"verified_primary", "verified_secondary", "to_verify", "n/a"}
CITABLE_STATUSES = {"verified_primary", "verified_secondary"}

# Engine built-in findings (demographics). Not medical content: plain patient descriptors.
BUILTIN_FINDINGS = [
    {"id": "D_AGE", "value_type": "numeric", "unit": "year", "builtin": True,
     "note": "Engine demographic: age in years, from the patient statement."},
    {"id": "D_SEX", "value_type": "categorical", "values": ["female", "male", "other"], "builtin": True,
     "note": "Engine demographic, from the patient statement or the intake form."},
]


DEMOGRAPHICS = ("D_AGE", "D_SEX")
PHASES = ("safety", "core", "discriminating", "lab")
MAX_ALWAYS_ASK = 2


class KBError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("KB validation failed:\n  - " + "\n  - ".join(errors))
        self.errors = errors


def is_placeholder(status: Any) -> bool:
    return isinstance(status, str) and status.strip().upper().startswith("PLACEHOLDER")


# ---------------------------------------------------------------- YAML loader with duplicate-key detection

class _DupKeyLoader(yaml.SafeLoader):
    duplicates: list[str]


def _construct_mapping(loader: _DupKeyLoader, node, deep=False):
    seen = {}
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            loader.duplicates.append(
                f"duplicate key '{key}' at line {key_node.start_mark.line + 1} "
                f"(first at line {seen[key] + 1}) in {loader.name}")
        seen[key] = key_node.start_mark.line
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_DupKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def load_yaml(path: Path) -> tuple[Any, list[str]]:
    text = path.read_text(encoding="utf-8")
    loader = _DupKeyLoader(text)
    loader.name = path.name
    loader.duplicates = []
    try:
        data = loader.get_single_data()
    finally:
        loader.dispose()
    return data, loader.duplicates


# ---------------------------------------------------------------- models

class _M(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)


class Claim(_M):
    id: str
    text: str
    locator: Optional[str] = None
    status: Optional[str] = None
    quote: Optional[str] = None          # verbatim (<=25 words) from the fetched source
    url: Optional[str] = None
    fetched_on: Optional[str] = None


class Source(_M):
    id: str
    citation: str
    type: Optional[str] = None
    status: str
    applies_when: Optional[str] = None
    do_not_use_when: Optional[str] = None
    claims: list[Claim] = Field(default_factory=list)

    def claim(self, cid: str) -> Optional[Claim]:
        return next((c for c in self.claims if c.id == cid), None)


class Finding(_M):
    id: str
    value_type: Literal["boolean", "categorical", "numeric"]
    values: Optional[list[str]] = None
    unit: Optional[str] = None
    subtype: Optional[list[str]] = None
    synonyms: dict[str, list[str]] = Field(default_factory=dict)
    note: Optional[str] = None
    status: Optional[str] = None
    builtin: bool = False

    @property
    def placeholder(self) -> bool:
        return is_placeholder(self.status)


Text = Union[str, dict]          # plain text or {en, fa}


class Prove(_M):
    how: Text
    source: str


class Hypothesis(_M):
    id: str
    display: dict[str, str] = Field(default_factory=dict)
    urgency: Optional[str] = None
    base_tier: Optional[str] = None
    gate: Optional[str] = None
    prove: list[Prove] = Field(default_factory=list)
    how_to_rule_out: list[Prove] = Field(default_factory=list)
    rule_out_limits: Optional[Text] = None
    differential_source: Optional[str] = None     # claim that lists this as a differential of panic-like episodes
    sources: list[str] = Field(default_factory=list)
    status: Optional[str] = None
    review: Optional[dict[str, Any]] = None
    key_features: list[str] = Field(default_factory=list)   # set from scripts.yaml
    next_steps: list[str] = Field(default_factory=list)     # plan.yaml step ids

    @property
    def placeholder(self) -> bool:
        return is_placeholder(self.status)


class Separates(_M):
    pair: list[str]
    strength: float


class Action(_M):
    id: str
    type: Literal["history", "exam", "lab"]
    text: dict[str, str]
    eligible_when: Optional[str] = None
    rationale: Optional[str] = None
    updates: list[str] = Field(default_factory=list)
    separates: list[Separates] = Field(default_factory=list)
    changes_management: Optional[str] = None
    burden: Literal["low", "medium", "high"] = "low"
    source: Optional[str] = None
    lab_id: Optional[str] = None
    phase: Literal["safety", "core", "discriminating", "lab"] = "discriminating"
    always_ask: bool = False
    always_ask_source: Optional[str] = None   # claim that says this item must be asked (required if always_ask)
    status: Optional[str] = None              # "PLACEHOLDER ..." = inert, never selected
    review: Optional[dict[str, Any]] = None
    red_flag: bool = False                    # selector S1
    requires: Optional[str] = None            # follow-up condition (features.yaml)
    feature: Optional[str] = None             # finding id this action observes

    @property
    def placeholder(self) -> bool:
        return is_placeholder(self.status)


class Feature(_M):
    id: str                                   # == finding id
    action: str
    type: Literal["history", "exam"]
    question: dict[str, str]
    requires: Optional[str] = None
    red_flag: bool = False
    burden: Literal["low", "medium", "high"] = "low"
    source: Optional[str] = None
    status: Optional[str] = None
    review: Optional[dict[str, Any]] = None

    def to_action(self) -> "Action":
        cond = f"{self.id} = unknown" + (f" AND ({self.requires})" if self.requires else "")
        return Action(id=self.action, type=self.type, text=self.question, eligible_when=cond, updates=[self.id],
                      burden=self.burden, source=self.source, status=self.status, review=self.review,
                      red_flag=self.red_flag, requires=self.requires, feature=self.id)
    status: Optional[str] = None              # "PLACEHOLDER ..." = inert, never selected
    review: Optional[dict[str, Any]] = None

    @property
    def placeholder(self) -> bool:
        return is_placeholder(self.status)


class Rule(_M):
    id: str
    kind: Optional[str] = None
    when: str
    then: dict[str, Any]
    basis: Optional[str] = None
    source: Union[str, list[str], None] = None
    review: Optional[dict[str, Any]] = None

    @property
    def sources(self) -> list[str]:
        if self.source is None:
            return []
        return [self.source] if isinstance(self.source, str) else list(self.source)

    @property
    def rtype(self) -> str:
        if self.kind == "safety":
            return "safety"
        if "block_label" in self.then:
            return "block"
        if "hypothesis" in self.then:
            return "score"
        return "unknown"


class Branch(_M):
    if_: Text = Field(alias="if")
    then: Text
    source: Optional[str] = None


class PlanStep(_M):
    id: str
    order: int
    indication: Optional[str] = None
    do: Text
    branches: list[Branch] = Field(default_factory=list)
    must_not: Optional[Text] = None
    source: Union[str, list[str], None] = None
    status: Optional[str] = None
    mandatory: bool = False                 # only when a fetched claim says it must be done for this presentation
    mandatory_source: Optional[str] = None
    review: Optional[dict[str, Any]] = None

    @property
    def sources(self) -> list[str]:
        if self.source is None:
            return []
        return [self.source] if isinstance(self.source, str) else list(self.source)

    @property
    def placeholder(self) -> bool:
        return is_placeholder(self.status)


class SafetyNetItem(_M):
    id: str
    trigger: str
    instruction: dict[str, str]
    urgency: Optional[str] = None
    source: Optional[str] = None
    review: Optional[dict[str, Any]] = None


class LabYield(_M):
    if_: str = Field(alias="if")
    finding: str


class Lab(_M):
    id: str
    name: str
    unit: Optional[str] = None
    alt_units: dict[str, float] = Field(default_factory=dict)
    ref_range: dict[str, Any] = Field(default_factory=dict)
    noise_band: float = 0.05
    yields_findings: list[LabYield] = Field(default_factory=list)
    indicated_when: Optional[str] = None
    source: Optional[str] = None
    burden: Optional[str] = None
    outcome_finding: Optional[str] = None     # categorical finding set to low | normal | high
    question: Optional[dict[str, str]] = None

    @property
    def is_template(self) -> bool:
        return self.id == "L_TEMPLATE" or "<" in (self.name or "")


@dataclass
class Applicability:
    source_id: str
    applies_text: Optional[str]
    applies_ast: Optional[C.Node]
    dnu_text: Optional[str]
    dnu_ast: Optional[C.Node]
    draft: bool


@dataclass
class KB:
    root: Path
    sources: dict[str, Source]
    findings: dict[str, Finding]
    hypotheses: dict[str, Hypothesis]
    actions: dict[str, Action]
    rules: list[Rule]
    plan_steps: dict[str, PlanStep]
    safety_net: dict[str, SafetyNetItem]
    labs: dict[str, Lab]
    applicability: dict[str, Applicability]
    sn_show_when: dict[str, tuple[Optional[str], Optional[C.Node]]]
    categorical_synonyms: dict[str, dict[str, list[str]]]
    asts: dict[str, Optional[C.Node]] = field(default_factory=dict)   # condition text -> AST (None = unparseable)
    warnings: list[str] = field(default_factory=list)
    kb_hash: str = ""
    approach: dict = field(default_factory=dict)
    scripts: dict = field(default_factory=dict)

    # -------- helpers
    def ast(self, text: Optional[str]) -> Optional[C.Node]:
        if text is None:
            return None
        if text not in self.asts:
            self.asts[text], _ = C.try_parse(text)
        return self.asts[text]

    def extractable_findings(self) -> list[Finding]:
        return [f for f in self.findings.values() if not f.placeholder]

    def citation(self, ref: str) -> tuple[Optional[Source], Optional[Claim]]:
        sid, _, cid = ref.partition("/")
        src = self.sources.get(sid)
        return src, (src.claim(cid) if (src and cid) else None)

    def citation_status(self, ref: str) -> Optional[str]:
        src, claim = self.citation(ref)
        if not src:
            return None
        return (claim.status if claim and claim.status else src.status)

    def all_conditions(self) -> list[tuple[str, str]]:
        """(where, condition_text) for every machine condition in the KB."""
        out = []
        for h in self.hypotheses.values():
            if h.gate:
                out.append((f"hypothesis {h.id}.gate", h.gate))
        for a in self.actions.values():
            if a.eligible_when:
                out.append((f"action {a.id}.eligible_when", a.eligible_when))
        for r in self.rules:
            out.append((f"rule {r.id}.when", r.when))
        for p in self.plan_steps.values():
            if p.indication:
                out.append((f"plan {p.id}.indication", p.indication))
        for sid, ap in self.applicability.items():
            if ap.applies_ast is not None:
                out.append((f"source {sid}.applies_when (draft expr)", C.describe(ap.applies_ast)))
            if ap.dnu_ast is not None:
                out.append((f"source {sid}.do_not_use_when (draft expr)", C.describe(ap.dnu_ast)))
        for sid, (txt, _) in self.sn_show_when.items():
            if txt:
                out.append((f"safety_net {sid}.show_when (draft expr)", txt))
        for lab in self.labs.values():
            if lab.indicated_when:
                out.append((f"lab {lab.id}.indicated_when", lab.indicated_when))
        return out


# ---------------------------------------------------------------- loading

def _hash_kb(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.glob("*.yaml")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def _lab_to_action(lab: Lab, burden: str) -> Action:
    updates = [y.finding for y in lab.yields_findings] + ([lab.outcome_finding] if lab.outcome_finding else [])
    cond = lab.indicated_when
    if cond and lab.outcome_finding:
        cond = f"{lab.outcome_finding} = unknown AND ({cond})"
    return Action(
        id=f"A_L_{lab.id}", type="lab",
        text=lab.question or {"en": f"{lab.name} ({lab.unit})", "fa": f"{lab.name} ({lab.unit})"},
        eligible_when=cond, updates=updates, feature=lab.outcome_finding, requires=lab.indicated_when,
        burden=lab.burden or burden, source=lab.source, lab_id=lab.id, phase="lab",
        status=lab.model_extra.get("status"), review=lab.model_extra.get("review"))


def _outcome_condition(fid: str, key: str) -> str:
    if key == "if_present":
        return f"{fid} = present"
    if key == "if_absent":
        return f"{fid} = absent"
    k = str(key).strip()
    if k[:1] in "<>":
        return f"{fid} {k}"
    return f"{fid} = {k}"


def _slug(k: str) -> str:
    return {"if_present": "present", "if_absent": "absent"}.get(k, str(k).replace(">", "gt").replace("<", "lt")
                                                                  .replace(" ", "").replace(".", "_"))


def compile_scripts(scripts: dict, errors: list[str]) -> list[dict]:
    """scripts.yaml cells -> traced score rules. Empty / zero cells produce nothing."""
    out = []
    for hid, sc in (scripts or {}).items():
        for fid, cell in ((sc or {}).get("cells") or {}).items():
            vals = {}
            for k in ("if_present", "if_absent"):
                if cell.get(k) is not None:
                    vals[k] = cell[k]
            for k, v in (cell.get("outcomes") or {}).items():
                vals[k] = v
            if not vals:
                errors.append(f"scripts.yaml {hid} x {fid}: empty cell (omit it instead)")
            for k, v in vals.items():
                if not isinstance(v, int) or not -2 <= v <= 2:
                    errors.append(f"scripts.yaml {hid} x {fid} [{k}]: value must be an integer -2..+2")
                    continue
                if v == 0:
                    continue
                when = _outcome_condition(fid, k)
                if cell.get("when"):
                    when = f"({when}) AND ({cell['when']})"
                out.append({"id": f"C_{hid}__{fid}__{_slug(k)}", "when": when,
                            "then": {"hypothesis": hid, "delta": v}, "basis": cell.get("basis"),
                            "source": cell.get("src"), "review": cell.get("review"),
                            "cell": {"hypothesis": hid, "feature": fid, "outcome": k, "value": v}})
    return out


def load_kb(root: str | Path = "kb", lenient: bool = False, lab_default_burden: str = "medium") -> KB:
    root = Path(root)
    errors: list[str] = []
    warnings: list[str] = []
    raw: dict[str, Any] = {}

    for name in KB_FILES + EXTRA_FILES:
        p = root / f"{name}.yaml"
        if not p.exists():
            if name in KB_FILES:
                errors.append(f"missing KB file {p.name}")
            raw[name] = {}
            continue
        try:
            data, dups = load_yaml(p)
        except yaml.YAMLError as e:
            errors.append(f"{p.name}: YAML error: {e}")
            raw[name] = {}
            continue
        for d in dups:
            (warnings if lenient else errors).append(
                d + (" — LENIENT: last value kept; physician must resolve" if lenient else ""))
        raw[name] = data or {}

    def models(cls, items, where):
        out = []
        for it in items or []:
            try:
                out.append(cls.model_validate(it))
            except ValidationError as e:
                ident = it.get("id") if isinstance(it, dict) else it
                errors.append(f"{where} {ident}: schema error: {e.errors()[0]['loc']} {e.errors()[0]['msg']}")
        return out

    ph = raw.get("_placeholders", {}) or {}
    scripts = (raw.get("scripts") or {}).get("scripts") or {}
    compiled = compile_scripts(scripts, errors)
    sources = models(Source, raw["sources"].get("sources"), "source")
    findings = models(Finding, BUILTIN_FINDINGS + list(raw["findings"].get("findings") or [])
                      + list(ph.get("findings") or []), "finding")
    hyps = models(Hypothesis, list(raw["hypotheses"].get("hypotheses") or []) + list(ph.get("hypotheses") or []),
                  "hypothesis")
    actions = models(Action, (raw.get("actions") or {}).get("actions"), "action")
    features = models(Feature, (raw.get("features") or {}).get("features"), "feature")
    actions += [f.to_action() for f in features]
    rules = models(Rule, list(raw["rules"].get("rules") or []) + compiled, "rule")
    steps = models(PlanStep, list(raw["plan"].get("plan_steps") or []) + list(ph.get("plan_steps") or []), "plan step")
    sn = models(SafetyNetItem, raw["safety_net"].get("safety_net"), "safety_net")
    labs_all = models(Lab, raw["labs"].get("labs"), "lab")

    def index(items, kind):
        d = {}
        for it in items:
            if it.id in d:
                errors.append(f"duplicate {kind} id {it.id}")
            d[it.id] = it
        return d

    kb = KB(
        root=root,
        sources=index(sources, "source"),
        findings=index(findings, "finding"),
        hypotheses=index(hyps, "hypothesis"),
        actions=index(actions, "action"),
        rules=rules,
        plan_steps=index(steps, "plan step"),
        safety_net=index(sn, "safety_net"),
        labs={},
        applicability={},
        sn_show_when={},
        categorical_synonyms={},
        warnings=warnings,
    )

    # labs: template entries are skipped; real labs need a unit and become lab actions
    for lab in labs_all:
        if lab.is_template:
            warnings.append(f"lab {lab.id}: template entry skipped (organizer lab list pending — PLACEHOLDER)")
            continue
        if not lab.unit or "<" in lab.unit:
            errors.append(f"lab {lab.id}: no unit")
            continue
        kb.labs[lab.id] = lab
        act = _lab_to_action(lab, lab_default_burden)
        kb.actions[act.id] = act

    # illness scripts: key features per hypothesis; features must be findings
    for f in features:
        if f.id not in kb.findings:
            errors.append(f"feature {f.id}: not a finding id")
    for hid, sc in scripts.items():
        if hid not in kb.hypotheses:
            errors.append(f"scripts.yaml: unknown hypothesis {hid}")
            continue
        kb.hypotheses[hid].key_features = list((sc or {}).get("key_features") or [])
        for fid in kb.hypotheses[hid].key_features + list(((sc or {}).get("cells") or {})):
            if fid not in kb.findings:
                errors.append(f"scripts.yaml {hid}: unknown feature {fid}")
    kb.scripts = scripts
    for h in kb.hypotheses.values():
        for pid in h.next_steps:
            if pid not in kb.plan_steps:
                errors.append(f"hypothesis {h.id}: next_step {pid} is not a plan step")

    # published approach: the ordered algorithm assigns each action's phase
    appr = raw.get("approach", {}) or {}
    kb.approach = appr
    for step in appr.get("approach") or []:
        ph = step.get("phase")
        if ph not in PHASES:
            errors.append(f"approach.yaml: unknown phase {ph!r}")
            continue
        nodes = list(step.get("nodes") or [])
        for g in step.get("groups") or []:
            if g.get("hypothesis") and g["hypothesis"] not in kb.hypotheses:
                errors.append(f"approach.yaml: unknown hypothesis {g['hypothesis']}")
            nodes += list(g.get("nodes") or [])
        for n in nodes:
            aid = n.get("action")
            a = kb.actions.get(aid)
            if a is None:
                errors.append(f"approach.yaml: unknown action {aid}")
                continue
            if "phase" in a.model_fields_set and a.phase != ph:
                errors.append(f"action {aid}: phase {a.phase!r} in actions.yaml but {ph!r} in approach.yaml")
            a.phase = ph
            if n.get("source"):
                _check_ref(kb, n["source"], f"approach node {aid}", errors, warnings, need_claim=True)
        for pid in step.get("plan_steps") or []:
            if pid not in kb.plan_steps:
                errors.append(f"approach.yaml: unknown plan step {pid}")
    if appr:
        placed = {n.get("action") for st in appr.get("approach") or []
                  for n in list(st.get("nodes") or []) + [x for g in st.get("groups") or [] for x in g.get("nodes") or []]}
        for aid, a in kb.actions.items():
            if a.type != "lab" and aid not in placed:
                errors.append(f"action {aid} is not placed in approach.yaml")

    # published approach: the ordered algorithm assigns each action's phase
    appr = raw.get("approach", {}) or {}
    kb.approach = appr
    for step in appr.get("approach") or []:
        ph = step.get("phase")
        if ph not in PHASES:
            errors.append(f"approach.yaml: unknown phase {ph!r}")
            continue
        nodes = list(step.get("nodes") or [])
        for g in step.get("groups") or []:
            if g.get("hypothesis") and g["hypothesis"] not in kb.hypotheses:
                errors.append(f"approach.yaml: unknown hypothesis {g['hypothesis']}")
            nodes += list(g.get("nodes") or [])
        for n in nodes:
            aid = n.get("action")
            a = kb.actions.get(aid)
            if a is None:
                errors.append(f"approach.yaml: unknown action {aid}")
                continue
            if "phase" in a.model_fields_set and a.phase != ph:
                errors.append(f"action {aid}: phase {a.phase!r} in actions.yaml but {ph!r} in approach.yaml")
            a.phase = ph
            if n.get("source"):
                _check_ref(kb, n["source"], f"approach node {aid}", errors, warnings, need_claim=True)
        for pid in step.get("plan_steps") or []:
            if pid not in kb.plan_steps:
                errors.append(f"approach.yaml: unknown plan step {pid}")
    if appr:
        placed = {n.get("action") for st in appr.get("approach") or []
                  for n in list(st.get("nodes") or []) + [x for g in st.get("groups") or [] for x in g.get("nodes") or []]}
        for aid, a in kb.actions.items():
            if a.type != "lab" and aid not in placed:
                errors.append(f"action {aid} is not placed in approach.yaml")

    # draft machine conditions
    draft = raw.get("_draft_machine_conditions", {}) or {}
    aw, dnu = draft.get("applies_when") or {}, draft.get("do_not_use_when") or {}
    for sid, src in kb.sources.items():
        a_entry, d_entry = aw.get(sid) or {}, dnu.get(sid) or {}
        a_txt, d_txt = a_entry.get("expr"), d_entry.get("expr")
        a_ast = d_ast = None
        if a_txt:
            a_ast, err = C.try_parse(a_txt)
            if err:
                errors.append(f"draft applies_when for {sid}: {err}")
        else:
            warnings.append(f"source {sid}: applies_when not machine-readable ({src.applies_when!r}) — "
                            f"PLACEHOLDER; rules citing it never fire")
        if d_txt:
            d_ast, err = C.try_parse(d_txt)
            if err:
                errors.append(f"draft do_not_use_when for {sid}: {err}")
        elif src.do_not_use_when:
            warnings.append(f"source {sid}: do_not_use_when not machine-readable ({src.do_not_use_when!r}) — PLACEHOLDER")
        kb.applicability[sid] = Applicability(sid, a_txt, a_ast, d_txt, d_ast, draft=True)
    for sid in list(aw) + list(dnu):
        if sid not in kb.sources:
            errors.append(f"draft applicability refers to unknown source {sid}")

    for sid, item in kb.safety_net.items():
        entry = (draft.get("safety_net_show_when") or {}).get(sid) or {}
        txt = entry.get("expr")
        ast = None
        if txt:
            ast, err = C.try_parse(txt)
            if err:
                errors.append(f"draft show_when for {sid}: {err}")
        else:
            warnings.append(f"safety_net {sid}: no machine show_when (trigger is free text) — PLACEHOLDER; never shown")
        kb.sn_show_when[sid] = (txt, ast)

    for fid, mapping in (draft.get("categorical_synonym_values") or {}).items():
        vals = {k: v for k, v in mapping.items() if k not in ("note", "review")}
        f = kb.findings.get(fid)
        if not f or f.value_type != "categorical":
            errors.append(f"categorical_synonym_values: {fid} is not a categorical finding")
            continue
        for v in vals:
            if v not in (f.values or []):
                errors.append(f"categorical_synonym_values: {fid} has no value {v}")
        kb.categorical_synonyms[fid] = vals

    _validate(kb, errors, warnings)
    kb.kb_hash = _hash_kb(root)
    if errors:
        raise KBError(errors)
    return kb


def _check_ref(kb: KB, ref: str, where: str, errors: list[str], warnings: list[str], need_claim: bool):
    sid, _, cid = ref.partition("/")
    src = kb.sources.get(sid)
    if not src:
        errors.append(f"{where}: unknown source {sid}")
        return
    if src.status not in SOURCE_STATUSES:
        errors.append(f"{where}: source {sid} has unknown status {src.status!r}")
    if cid:
        claim = src.claim(cid)
        if not claim:
            errors.append(f"{where}: unknown claim {ref}")
            return
        status = claim.status or src.status
        if status == "to_verify":
            errors.append(f"{where}: cites {ref} whose status is to_verify")
    else:
        if src.status == "to_verify":
            errors.append(f"{where}: cites source {sid} whose status is to_verify")
        if need_claim:
            warnings.append(f"{where}: cites source {sid} without a claim id — trace incomplete, line will be dropped")


def _validate(kb: KB, errors: list[str], warnings: list[str]):
    findings, hyps, steps = kb.findings, kb.hypotheses, kb.plan_steps

    def check_cond(where: str, text: Optional[str]):
        if text is None:
            return
        ast, err = C.try_parse(text)
        kb.asts[text] = ast
        if err:
            warnings.append(f"{where}: condition not machine-readable ({text!r}) — PLACEHOLDER; evaluates false")
            return
        for atom in C.iter_atoms(ast):
            if atom.op in ("gated", "in_output"):
                if atom.ident not in hyps:
                    errors.append(f"{where}: unknown hypothesis {atom.ident}")
            elif atom.ident not in findings:
                errors.append(f"{where}: unknown finding {atom.ident}")
            else:
                f = findings[atom.ident]
                if f.value_type == "categorical" and atom.op in ("=", "in"):
                    for v in atom.values:
                        if v not in (f.values or []) and v != "unknown":
                            errors.append(f"{where}: {atom.ident} has no value {v!r}")

    for h in hyps.values():
        check_cond(f"hypothesis {h.id}.gate", h.gate)
        for p in h.prove:
            _check_ref(kb, p.source, f"hypothesis {h.id}.prove", errors, warnings, need_claim=True)
        for s in h.sources:
            _check_ref(kb, s, f"hypothesis {h.id}.sources", errors, warnings, need_claim=False)
        for p in h.how_to_rule_out:
            _check_ref(kb, p.source, f"hypothesis {h.id}.how_to_rule_out", errors, warnings, need_claim=True)
        if h.differential_source:
            _check_ref(kb, h.differential_source, f"hypothesis {h.id}.differential_source", errors, warnings,
                       need_claim=True)
        for p in h.how_to_rule_out:
            _check_ref(kb, p.source, f"hypothesis {h.id}.how_to_rule_out", errors, warnings, need_claim=True)
        if h.differential_source:
            _check_ref(kb, h.differential_source, f"hypothesis {h.id}.differential_source", errors, warnings,
                       need_claim=True)
        if h.gate and not h.prove:
            warnings.append(f"hypothesis {h.id}: no `prove` entry — no claim-level gate citation (PLACEHOLDER); "
                            f"DDx line will be dropped by the audit gate")

    for a in kb.actions.values():
        check_cond(f"action {a.id}.eligible_when", a.eligible_when)
        for fid in a.updates:
            if fid not in findings:
                errors.append(f"action {a.id}: updates unknown finding {fid}")
        for sp in a.separates:
            for hid in sp.pair:
                if hid not in hyps:
                    errors.append(f"action {a.id}: separates unknown hypothesis {hid}")
        if a.source:
            _check_ref(kb, a.source, f"action {a.id}", errors, warnings, need_claim=False)
        if a.always_ask:
            ref = a.always_ask_source
            if not ref or "/" not in ref:
                errors.append(f"action {a.id}: always_ask requires `always_ask_source` = a source/claim that says "
                              f"the item must be asked")
            else:
                _check_ref(kb, ref, f"action {a.id}.always_ask_source", errors, warnings, need_claim=True)
                _, claim = kb.citation(ref)
                if claim is not None and not (claim.quote or "").strip():
                    errors.append(f"action {a.id}: always_ask_source {ref} has no fetched verbatim `quote`")
    n_always = [a.id for a in kb.actions.values() if a.always_ask]
    if len(n_always) > MAX_ALWAYS_ASK:
        errors.append(f"too many always_ask actions ({len(n_always)} > {MAX_ALWAYS_ASK}): {n_always}")

    for r in kb.rules:
        check_cond(f"rule {r.id}.when", r.when)
        if not r.sources:
            errors.append(f"rule {r.id}: no source")
        for s in r.sources:
            _check_ref(kb, s, f"rule {r.id}", errors, warnings, need_claim=True)
        t = r.rtype
        if t == "score":
            if r.then["hypothesis"] not in hyps:
                errors.append(f"rule {r.id}: unknown hypothesis {r.then['hypothesis']}")
            d = r.then.get("delta")
            if not isinstance(d, int) or not -2 <= d <= 2:
                errors.append(f"rule {r.id}: delta must be an integer in -2..+2")
        elif t == "block":
            if r.then["block_label"] not in hyps:
                errors.append(f"rule {r.id}: blocks unknown hypothesis {r.then['block_label']}")
        elif t == "safety":
            fp = r.then.get("force_plan")
            if fp and fp not in steps:
                errors.append(f"rule {r.id}: force_plan unknown plan step {fp}")
        else:
            errors.append(f"rule {r.id}: cannot tell rule type from `then`")

    for p in steps.values():
        check_cond(f"plan {p.id}.indication", p.indication)
        for s in p.sources:
            _check_ref(kb, s, f"plan {p.id}", errors, warnings, need_claim=True)
        for b in p.branches:
            if b.source:
                _check_ref(kb, b.source, f"plan {p.id} branch", errors, warnings, need_claim=True)
        if p.placeholder:
            warnings.append(f"plan step {p.id}: PLACEHOLDER stub")
        if p.mandatory:
            if not p.mandatory_source or "/" not in p.mandatory_source:
                errors.append(f"plan {p.id}: mandatory requires `mandatory_source` (a fetched claim saying it must be done)")
            else:
                _check_ref(kb, p.mandatory_source, f"plan {p.id}.mandatory_source", errors, warnings, need_claim=True)
                _, claim = kb.citation(p.mandatory_source)
                q = (claim.quote or "").strip() if claim is not None else ""
                if claim is not None and (not q or q.startswith("PLACEHOLDER")):
                    errors.append(f"plan {p.id}: mandatory_source {p.mandatory_source} has no fetched verbatim quote")

    for s in kb.safety_net.values():
        if s.source:
            _check_ref(kb, s.source, f"safety_net {s.id}", errors, warnings, need_claim=True)
        else:
            errors.append(f"safety_net {s.id}: no source")
    for sid, (txt, ast) in kb.sn_show_when.items():
        if txt:
            check_cond(f"safety_net {sid}.show_when", txt)

    for sid, ap in kb.applicability.items():
        for txt in (ap.applies_text, ap.dnu_text):
            if txt:
                check_cond(f"source {sid} applicability", txt)

    for lab in kb.labs.values():
        check_cond(f"lab {lab.id}.indicated_when", lab.indicated_when)
        for y in lab.yields_findings:
            if y.finding not in findings:
                errors.append(f"lab {lab.id}: yields unknown finding {y.finding}")
        if lab.source:
            _check_ref(kb, lab.source, f"lab {lab.id}", errors, warnings, need_claim=True)

    for f in findings.values():
        if f.placeholder:
            warnings.append(f"finding {f.id}: PLACEHOLDER stub (never extracted)")
    for h in hyps.values():
        if h.placeholder:
            warnings.append(f"hypothesis {h.id}: PLACEHOLDER stub (no gate, never output)")
