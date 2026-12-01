import re

from fastapi.testclient import TestClient

from cad.api import Answer, create_app
from cad.llm.mock import MockExtractor
from conftest import ROOT

def interview_kb(make_kb, data):
    data["actions"]["actions"][0]["red_flag"] = True
    return make_kb(data)


INTAKE = {"age": 30, "sex": "female"}


def client(kb, cfg, tmp_path):
    cfg = dict(cfg, default_case={"statement": "I have alpha sign", "age": 30, "sex": "female", "lang": "en"})
    app = create_app(kb, cfg, lambda: (MockExtractor(kb), "mock", None), runs_dir=tmp_path / "runs")
    return TestClient(app)


def test_health_and_kb(make_kb, cfg, tmp_path):
    c = client(make_kb(), cfg, tmp_path)
    assert c.get("/health").json()["status"] == "ok"
    assert c.get("/kb").json()["rules"] == 2


def test_full_session_flow(make_kb, base_kb_data, cfg, tmp_path):
    c = client(interview_kb(make_kb, base_kb_data), cfg, tmp_path)
    r = c.post("/sessions", json={"statement": "I have alpha sign", "lang": "en", **INTAKE}).json()
    assert not r["done"] and r["question"]["action_id"] == "A_T2"
    assert r["question"]["phase"] == "S1" and r["question"]["selection"]["phase_reason"]
    assert r["intake"] == INTAKE
    led = {f["finding"]: f for f in r["findings"]}
    assert led["F_T1"]["state"] == "present" and led["F_T1"]["span"] == "alpha sign"
    assert led["F_T2"]["state"] == "unknown"
    assert led["D_AGE"]["origin"] == "intake"
    sid = r["session_id"]
    r = c.post(f"/sessions/{sid}/answer", json={"answer": "yes"}).json()
    assert r["done"] and r["actions_used"] == 1
    res = r["result"]
    assert res["ddx"][0]["line"]["id"] == "H_T1" and res["stop_reason"] and res["phases"]
    assert res["ddx"][0]["line"]["chains"][0]["evidence"][0]["span"] == "alpha sign"
    html = c.get(f"/sessions/{sid}/report")
    assert html.status_code == 200 and "H_T1" in html.text and "Question strategy log" in html.text
    assert c.post(f"/sessions/{sid}/answer", json={"answer": "x"}).status_code == 409
    for f in ("report.html", "transcript.json", "manifest.json"):
        assert c.get(f"/sessions/{sid}/files/{f}").status_code == 200
    assert c.get(f"/sessions/{sid}/files/config.yaml").status_code == 404
    assert c.get(f"/sessions/{sid}/files/..%2Fconfig.yaml").status_code == 404


def test_errors(make_kb, base_kb_data, cfg, tmp_path):
    c = client(interview_kb(make_kb, base_kb_data), cfg, tmp_path)
    assert c.post("/sessions", json={"statement": "  ", **INTAKE}).status_code == 422
    assert c.post("/sessions", json={"statement": "x", "lang": "de", **INTAKE}).status_code == 422
    assert c.post("/sessions", json={"statement": "x"}).status_code == 422                 # intake required
    assert c.post("/sessions", json={"statement": "x", "age": 30}).status_code == 422
    assert c.post("/sessions", json={"statement": "x", "age": 30, "sex": "x"}).status_code == 422
    assert c.get("/sessions/nope").status_code == 404
    sid = c.post("/sessions", json={"statement": "alpha sign", **INTAKE}).json()["session_id"]
    assert c.get(f"/sessions/{sid}/report").status_code == 409     # not finished yet
    assert c.post(f"/sessions/{sid}/answer", json={"answer": "  "}).status_code == 422


def test_ui_config_prefill_and_source_viewer(make_kb, cfg, tmp_path):
    c = client(make_kb(), cfg, tmp_path)
    r = c.get("/")
    assert r.status_code == 200 and "<html" in r.text and "Case" in r.text
    conf = c.get("/config").json()
    assert conf["default_case"]["age"] == 30 and conf["provider"] and conf["max_actions"] == 5
    p = c.post("/prefill", json={"statement": "I am a 41 year old male with alpha sign"}).json()
    assert p["intake"] == {"age": 41, "sex": "male"}
    s = c.get("/sources/S_T1").json()
    assert s["citation"] == "Test source 1" and s["claims"][0]["id"] == "C1"
    assert c.get("/sources/S_NOPE").status_code == 404


def test_api_has_no_path_that_injects_stored_answers(make_kb, cfg, tmp_path):
    """The UI/API never answers on its own: only human-typed `answer` text reaches the interview."""
    c = client(make_kb(), cfg, tmp_path)
    sid = c.post("/sessions", json={"statement": "alpha sign", **INTAKE}).json()["session_id"]
    # extra fields that could smuggle a stored extraction / scripted answer are rejected
    for extra in ({"extraction": {"findings": []}}, {"stored": {}}, {"answers": {"A_T2": "yes"}},
                  {"vignette": "official_case"}, {"replay": "x"}):
        assert c.post(f"/sessions/{sid}/answer", json={"answer": "yes", **extra}).status_code == 422
    assert c.post("/sessions", json={"statement": "x", **INTAKE, "answers": {"A_T2": "yes"}}).status_code == 422
    assert set(Answer.model_fields) == {"answer"}
    # no route takes answers from anywhere but the request body; no route mentions vignettes / replay / scripts
    paths = {r.path for r in c.app.routes}
    assert not any(re.search(r"vignette|replay|script|auto|answers", p) for p in paths), paths
    # the code serving the UI/API does not reference the CLI's scripted / replay answer sources
    for p in [ROOT / "cad" / "api.py", *(ROOT / "cad" / "static").rglob("*")]:
        if p.is_file():
            text = p.read_text(encoding="utf-8")
            for needle in ("ScriptedAnswers", "ReplayAnswers", "default_answer", "eval/vignettes", "vignettes"):
                assert needle not in text, f"{needle} in {p}"
