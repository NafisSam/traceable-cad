"""Anthropic and OpenRouter clients with a token/cost counter and a hard cost cap.

First run: if `.env` holds no key, ask for provider + key + model and write `.env`.
Temperature is always 0.
"""
from __future__ import annotations

import getpass
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import httpx

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class CostCapExceeded(RuntimeError):
    pass


class ProviderError(RuntimeError):
    pass


# ---------------------------------------------------------------- .env handling

def read_env(path: Path) -> dict[str, str]:
    env = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip() if not line.strip().startswith("#") else ""
            if "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def ensure_env(path: Path, default_models: dict, input_fn=input, secret_fn=getpass.getpass) -> dict[str, str]:
    """Return provider settings; on first run ask the user and write `.env`."""
    env = read_env(path)
    provider = env.get("LLM_PROVIDER", "").lower()
    key_name = {"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}.get(provider)
    if provider and key_name and env.get(key_name) and env.get("LLM_MODEL"):
        return {"provider": provider, "api_key": env[key_name], "model": env["LLM_MODEL"]}

    print("No LLM API key found in .env — first-run setup.")
    while provider not in ("anthropic", "openrouter"):
        provider = input_fn("Provider [anthropic/openrouter]: ").strip().lower() or "anthropic"
    key_name = "ANTHROPIC_API_KEY" if provider == "anthropic" else "OPENROUTER_API_KEY"
    key = secret_fn(f"{key_name} (input hidden): ").strip()
    default = default_models.get(provider) or ""
    model = input_fn(f"Model id [{default}]: ").strip() or default
    if not key or not model:
        raise ProviderError("API key and model id are required")
    env.update({"LLM_PROVIDER": provider, key_name: key, "LLM_MODEL": model})
    path.write_text("".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
    print(f"Saved settings to {path} (keep this file private; it is git-ignored).")
    return {"provider": provider, "api_key": key, "model": model}


# ---------------------------------------------------------------- cost counter

@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    priced: bool = True
    log: list[dict] = field(default_factory=list)

    def to_dict(self):
        d = asdict(self)
        d["cost_usd"] = round(self.cost_usd, 6)
        return d


class CostMeter:
    def __init__(self, model: str, prices: dict, cap_usd: float, allow_unpriced: bool,
                 max_total_tokens: Optional[int] = None):
        p = (prices or {}).get(model) or {}
        self.price_in, self.price_out = p.get("input"), p.get("output")
        self.cap = cap_usd
        # hard token budget per run: enforced even when the model is unpriced (--allow-unpriced)
        self.max_total_tokens = int(max_total_tokens) if max_total_tokens else None
        self.usage = Usage(priced=self.price_in is not None and self.price_out is not None)
        if not self.usage.priced and not allow_unpriced:
            raise ProviderError(
                f"No price configured for model {model!r} in config.yaml (llm.prices_usd_per_mtok). "
                f"The cost cap cannot be enforced. Fill the price, or pass --allow-unpriced to count tokens only.")

    def cost(self, tin: int, tout: int) -> float:
        if not self.usage.priced:
            return 0.0
        return tin / 1e6 * self.price_in + tout / 1e6 * self.price_out

    @property
    def total_tokens(self) -> int:
        return self.usage.input_tokens + self.usage.output_tokens

    def check(self, est_in: int, est_out: int):
        if self.max_total_tokens is not None and self.total_tokens + est_in + est_out > self.max_total_tokens:
            raise CostCapExceeded(f"token budget: projected {self.total_tokens + est_in + est_out} tokens would "
                                  f"exceed max_total_tokens={self.max_total_tokens}")
        projected = self.usage.cost_usd + self.cost(est_in, est_out)
        if projected > self.cap:
            raise CostCapExceeded(f"projected cost ${projected:.4f} would exceed the cap ${self.cap:.2f}")

    def add(self, tin: int, tout: int, reported_cost: Optional[float] = None):
        c = reported_cost if reported_cost is not None else self.cost(tin, tout)
        self.usage.calls += 1
        self.usage.input_tokens += tin
        self.usage.output_tokens += tout
        self.usage.cost_usd += c
        self.usage.log.append({"input_tokens": tin, "output_tokens": tout, "cost_usd": round(c, 6)})
        if self.usage.cost_usd > self.cap:
            raise CostCapExceeded(f"cost ${self.usage.cost_usd:.4f} exceeded the cap ${self.cap:.2f}")
        if self.max_total_tokens is not None and self.total_tokens > self.max_total_tokens:
            raise CostCapExceeded(f"token budget: {self.total_tokens} tokens exceeded "
                                  f"max_total_tokens={self.max_total_tokens}")


# ---------------------------------------------------------------- providers

class LLMClient:
    def __init__(self, provider: str, api_key: str, model: str, meter: CostMeter,
                 max_tokens: int = 1500, timeout_s: float = 60):
        self.provider, self.api_key, self.model = provider, api_key, model
        self.meter, self.max_tokens = meter, max_tokens
        self.http = httpx.Client(timeout=timeout_s)
        self._or_json_schema_ok = True

    @property
    def model_id(self) -> str:
        return f"{self.provider}:{self.model}"

    def structured(self, system: str, user: str, schema: dict, name: str = "record_findings") -> dict:
        """One call that must return a JSON object matching `schema`."""
        self.meter.check(est_in=(len(system) + len(user) + len(json.dumps(schema))) // 3, est_out=self.max_tokens)
        if self.provider == "anthropic":
            return self._anthropic(system, user, schema, name)
        return self._openrouter(system, user, schema, name)

    def _anthropic(self, system, user, schema, name) -> dict:
        payload = {
            "model": self.model, "max_tokens": self.max_tokens, "temperature": 0,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "tools": [{"name": name, "description": "Record the extracted findings.", "input_schema": schema}],
            "tool_choice": {"type": "tool", "name": name},
        }
        r = self.http.post(ANTHROPIC_URL, json=payload, headers={
            "x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        if r.status_code != 200:
            raise ProviderError(f"Anthropic HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        u = data.get("usage", {})
        self.meter.add(u.get("input_tokens", 0), u.get("output_tokens", 0))
        for block in data.get("content", []):
            if block.get("type") == "tool_use" and block.get("name") == name:
                return block.get("input") or {}
        raise ProviderError("Anthropic response had no tool_use block")

    def _openrouter(self, system, user, schema, name) -> dict:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        payload = {"model": self.model, "temperature": 0, "max_tokens": self.max_tokens, "messages": messages,
                   "usage": {"include": True}}
        if self._or_json_schema_ok:
            payload["response_format"] = {"type": "json_schema",
                                          "json_schema": {"name": name, "strict": True, "schema": schema}}
        else:
            messages[0] = {"role": "system", "content": system + "\n\nReturn ONLY a JSON object matching this "
                           "JSON schema, no prose:\n" + json.dumps(schema, ensure_ascii=False)}
        r = self.http.post(OPENROUTER_URL, json=payload, headers={"Authorization": f"Bearer {self.api_key}"})
        if r.status_code == 400 and self._or_json_schema_ok and "response_format" in r.text:
            self._or_json_schema_ok = False          # model lacks json_schema support -> prompt-only JSON
            return self._openrouter(system, user, schema, name)
        if r.status_code != 200:
            raise ProviderError(f"OpenRouter HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        u = data.get("usage", {}) or {}
        self.meter.add(u.get("prompt_tokens", 0), u.get("completion_tokens", 0), u.get("cost"))
        content = data["choices"][0]["message"].get("content") or ""
        content = content.strip()
        if content.startswith("```"):
            content = content.strip("`")
            content = content[content.find("{"):]
        try:
            return json.loads(content[content.find("{"): content.rfind("}") + 1])
        except json.JSONDecodeError as e:
            raise ProviderError(f"OpenRouter returned non-JSON content: {e}") from e
