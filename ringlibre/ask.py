"""Ask any model about your data, with your own key or a model running on your Mac.

Only what the provider's grant allows is sent, and each send is in the access
log. For a local model (LM Studio or Ollama) the request never leaves your Mac.
Keys come from environment variables and are never stored by ring-libre.
"""

from __future__ import annotations

import json
import os
import urllib.request

from .access import AccessDenied, Gate

PROVIDERS = {
    # name: (style, base url, key env var or None, default model)
    "anthropic": ("anthropic", "https://api.anthropic.com/v1/messages", "ANTHROPIC_API_KEY", "claude-sonnet-5-6"),
    "openai": ("openai", "https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY", "gpt-5"),
    "lm-studio": ("openai", "http://127.0.0.1:1234/v1/chat/completions", None, "local-model"),
    "ollama": ("openai", "http://127.0.0.1:11434/v1/chat/completions", None, "llama3.2"),
}
LOCAL = {"lm-studio", "ollama"}

SYSTEM = ("You help a person understand data from their own smart ring. The numbers are estimates "
          "from raw ring data, not medical measurements. Describe patterns plainly, compare with "
          "their own baseline, never diagnose, and suggest seeing a clinician if something worries them.")


def gather(gate: Gate) -> dict:
    """Whatever this provider's grant allows. Each part is checked and logged by the gate."""
    out: dict = {}
    for name, fn in (("morning_readout", gate.morning_readout),
                     ("nights", lambda: gate.nights(14)),
                     ("signals", gate.signals),
                     ("activity", lambda: gate.activity(7))):
        try:
            out[name] = fn()
        except AccessDenied:
            continue
    return out


def _post(url: str, body: dict, headers: dict, timeout: int = 120) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def ask(provider: str, question: str, gate: Gate, model: str | None = None, post=_post) -> str:
    if provider not in PROVIDERS:
        raise ValueError(f"Unknown provider. Choose from {', '.join(PROVIDERS)}.")
    style, url, key_env, default_model = PROVIDERS[provider]
    key = os.environ.get(key_env) if key_env else None
    if key_env and not key:
        raise ValueError(f"Set {key_env} in your shell first. ring-libre doesn't store keys.")
    data = gather(gate)
    if not data:
        raise AccessDenied(f"{provider} has no grant. Run: ringlibre grant {gate.client} --metrics sleep,hrv")
    context = "My ring data, as JSON:\n" + json.dumps(data, indent=1)
    model = model or default_model
    if style == "anthropic":
        res = post(url, {"model": model, "max_tokens": 1200, "system": SYSTEM,
                         "messages": [{"role": "user", "content": f"{context}\n\n{question}"}]},
                   {"x-api-key": key, "anthropic-version": "2023-06-01"})
        return "".join(b.get("text", "") for b in res.get("content", []))
    headers = {"authorization": f"Bearer {key}"} if key else {}
    res = post(url, {"model": model, "messages": [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"{context}\n\n{question}"}]}, headers)
    return res["choices"][0]["message"]["content"]
