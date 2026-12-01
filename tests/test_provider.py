"""No network: cost cap and first-run .env setup."""
import pytest

from cad.llm.provider import CostCapExceeded, CostMeter, ProviderError, ensure_env, read_env

PRICES = {"m": {"input": 1.0, "output": 5.0}}      # synthetic USD per million tokens


def test_unpriced_model_refused_unless_allowed():
    with pytest.raises(ProviderError):
        CostMeter("m2", PRICES, 3.0, allow_unpriced=False)
    assert not CostMeter("m2", PRICES, 3.0, allow_unpriced=True).usage.priced


def test_hard_stop_at_cap():
    m = CostMeter("m", PRICES, cap_usd=0.01, allow_unpriced=False)
    m.check(1000, 1000)                       # $0.006 projected: ok
    m.add(1000, 1000)
    with pytest.raises(CostCapExceeded):
        m.check(1000, 1000)                   # would reach $0.012 > $0.01


def test_first_run_writes_env(tmp_path):
    p = tmp_path / ".env"
    answers = iter(["openrouter", "some/model-id"])
    s = ensure_env(p, {"openrouter": None}, input_fn=lambda _: next(answers), secret_fn=lambda _: "k-test")
    assert s == {"provider": "openrouter", "api_key": "k-test", "model": "some/model-id"}
    env = read_env(p)
    assert env["LLM_PROVIDER"] == "openrouter" and env["OPENROUTER_API_KEY"] == "k-test"
    # second run: no prompts
    assert ensure_env(p, {}, input_fn=lambda _: pytest.fail("prompted"))["model"] == "some/model-id"
