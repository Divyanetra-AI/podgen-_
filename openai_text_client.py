"""
OpenAI Text Client — drop-in adapter matching the subset of the legacy
`google.generativeai` interface this codebase's text-generation call sites
actually use: `configure(api_key)` + `GenerativeModel(name).generate_content(
prompt, generation_config=None) -> response.text`. Backed by OpenAI's Chat
Completions API instead of Gemini, so every caller built against that
interface (ai_content_service.py, ads_agent_service.py, business_routes.py,
main.py, social_routes.py, whatsapp_workflow_routes.py, content_generator.py,
research_agent.py) needed only its import + model/key source swapped, not
its prompt or parsing logic.

generation_config's response_mime_type is intentionally NOT translated into
OpenAI's response_format={"type": "json_object"} constraint: that constraint
requires a JSON *object* at the top level, but several callers here prompt
for a JSON *array* (ai_research_service.py's topic pool among them) —
forcing json_object against an array-shaped prompt produced
outright refusals in testing (verified 2026-08). Every JSON-returning caller
here already prompts explicitly for the exact shape it wants and has a
json_repair fallback for near-valid output, so this shim leaves the shape
to the prompt text, same as it worked under Gemini.

No imports from main.py, routes, or DB helpers.
"""
from __future__ import annotations

import os

_api_key: str = ""


def configure(api_key: str) -> None:
    """Sets the default key used by GenerativeModel() when none is passed
    directly — mirrors google.generativeai.configure()'s module-global
    pattern so call sites didn't need restructuring, just a swapped import."""
    global _api_key
    _api_key = api_key


class _Response:
    def __init__(self, text: str):
        self.text = text


class GenerativeModel:
    def __init__(self, model_name: str, api_key: str = ""):
        self._model = model_name
        self._api_key = api_key or _api_key

    def generate_content(self, prompt: str, generation_config: dict | None = None) -> _Response:
        from openai import OpenAI

        client = OpenAI(api_key=self._api_key or os.getenv("OPENAI_API_KEY", ""))
        resp = client.chat.completions.create(
            model=self._model,
            messages=[{"role": "user", "content": prompt}],
        )
        return _Response(resp.choices[0].message.content or "")
