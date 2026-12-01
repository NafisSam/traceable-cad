from fastapi.testclient import TestClient

from cad.api import create_app
from cad.llm.mock import MockExtractor


def client(kb, cfg, tmp_path):
    app = create_app(kb, cfg, lambda: (MockExtractor(kb), "mock", None), runs_dir=tmp_path / "runs")
    return TestClient(app)


def test_health_and_kb(make_kb, cfg, tmp_path):
    c = client(make_kb(), cfg, tmp_path)
    assert c.get("/health").json()["status"] == "ok"
    assert c.get("/kb").json()["rules"] == 2


def test_full_session_flow(make_kb, cfg, tmp_path):
    c = client(make_kb(), cfg, tmp_path)
    r = c.post("/sessions", json={"statement": "I have alpha sign", "lang": "en"}).json()
    assert not r["done"] and r["question"]["action_id"] == "A_T2"
    sid = r["session_id"]
    r = c.post(f"/sessions/{sid}/answer", json={"answer": "yes"}).json()
    assert r["done"] and r["actions_used"] == 1
    res = r["result"]
    assert res["ddx"][0]["line"]["id"] == "H_T1" and res["stop_reason"]
    assert res["ddx"][0]["line"]["chains"][0]["evidence"][0]["span"] == "alpha sign"
    html = c.get(f"/sessions/{sid}/report")
    assert html.status_code == 200 and "H_T1" in html.text
    assert c.post(f"/sessions/{sid}/answer", json={"answer": "x"}).status_code == 409


def test_errors(make_kb, cfg, tmp_path):
    c = client(make_kb(), cfg, tmp_path)
    assert c.post("/sessions", json={"statement": "  "}).status_code == 422
    assert c.post("/sessions", json={"statement": "x", "lang": "de"}).status_code == 422
    assert c.get("/sessions/nope").status_code == 404
    sid = c.post("/sessions", json={"statement": "alpha sign"}).json()["session_id"]
    assert c.get(f"/sessions/{sid}/report").status_code == 409     # not finished yet
