"""Intent classification pipeline across both backends.

Layers: FastEmbed embedding (backend-agnostic, local ONNX) -> keyword
heuristics -> optional LLM fallback (branches litert vs ollama).
"""

import asyncio

import numpy as np

import llm.intent as li


def _vec(*vals):
    return np.array(vals, dtype=np.float32).tobytes()


class _Resp:
    def raise_for_status(self):
        return None

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


class _IntentClient:
    def __init__(self, body=None, fail=False):
        self.body = body or {}
        self.fail = fail
        self.posts = []

    async def post(self, url, json=None, headers=None):
        self.posts.append((url, json))
        if self.fail:
            raise RuntimeError("backend down")
        return _Resp(self.body)


def _patch_cfg(monkeypatch, *, backend="litert", llm_fallback="off"):
    def fake_get(key, default=None):
        if key == "LLM_BACKEND":
            return backend
        if key == "INTENT_LLM_FALLBACK":
            return llm_fallback
        if key == "LLM_MODEL":
            return "gemma4-e2b"
        if key == "LLM_KEEP_ALIVE":
            return "4h"
        return default

    monkeypatch.setattr(li, "get", fake_get)


def test_embedding_hit_routes_action_without_llm(monkeypatch):
    v_notes, v_weather = _vec(1, 0, 0), _vec(0, 1, 0)

    async def fake_corpus():
        return [("notes", "notes desc", v_notes), ("weather", "w desc", v_weather)]

    async def fake_embed(text):
        return v_notes

    monkeypatch.setattr(li, "_get_tool_embeddings", fake_corpus)
    import embedding as emb_mod
    monkeypatch.setattr(emb_mod, "embed_async", fake_embed)
    _patch_cfg(monkeypatch)

    intent, group = asyncio.run(li._classify_intent("notlarımı listele"))
    assert (intent, group) == ("action", "notes")


def test_keyword_path_when_corpus_empty(monkeypatch):
    monkeypatch.setattr(li, "_tool_embed_cache", [])
    _patch_cfg(monkeypatch, llm_fallback="off")

    intent, group = asyncio.run(li._classify_intent("yarın için hava tahmini"))
    assert (intent, group) == ("action", "weather")


def test_keyword_group_english_routing():
    cases = {
        "set up a meeting for tomorrow": "calendar",
        "add an event to my calendar": "calendar",
        "what is the weather forecast in berlin": "weather",
        "today's temperature": "weather",
        "add buy milk to my to-do list": "tasks",
        "complete the report assignment": "tasks",
        "send an email to alice": "email",
        "write down a note for me": "notes",
        "please remember my wifi password": "memory",
    }
    for msg, expected in cases.items():
        assert li._keyword_group(msg) == expected, f"{msg!r} -> {expected}"


def test_keyword_group_english_does_not_collide_negation():
    # Bare english "not" must NOT route a negation into the notes group.
    assert li._keyword_group("i could not find the file") is None


def test_keyword_group_web_routing():
    import llm.intent as li

    cases = {
        "search the web for asyncio docs": "web",
        "internette istanbul deprem haberleri": "web",
        "what are the latest news about the election": "web",
        "google'da python öğreticisi ara": "web",
        "look up the opening hours of the museum": "web",
        "wikipedia'da izmir ne demek": "web",
    }
    for msg, expected in cases.items():
        assert li._keyword_group(msg) == expected, f"{msg!r} -> {expected}"


def test_keyword_group_web_does_not_hijack_existing_domains():
    import llm.intent as li

    # Bare "search"/"ara" are deliberately not web markers.
    assert li._keyword_group("search my emails for the invoice") == "email"
    assert li._keyword_group("notlarımda asyncio ara") == "notes"
    assert li._keyword_group("hava durumu nasıl") == "weather"


def test_llm_fallback_litert_branch(monkeypatch):
    monkeypatch.setattr(li, "_tool_embed_cache", [])
    _patch_cfg(monkeypatch, backend="litert", llm_fallback="on")
    client = _IntentClient(body={"choices": [{"message": {"content": "Notes"}}]})
    monkeypatch.setattr(li, "_get_client", lambda: client)

    intent, group = asyncio.run(li._classify_intent("bana bir şarkı önerir misin"))

    assert (intent, group) == ("action", "notes")
    url, payload = client.posts[0]
    assert url.endswith("/v1/chat/completions")
    assert payload["max_completion_tokens"] == 20


def test_llm_fallback_ollama_branch(monkeypatch):
    monkeypatch.setattr(li, "_tool_embed_cache", [])
    _patch_cfg(monkeypatch, backend="ollama", llm_fallback="on")
    client = _IntentClient(body={"message": {"content": "question"}})
    monkeypatch.setattr(li, "_get_client", lambda: client)

    intent, group = asyncio.run(li._classify_intent("bana bir şarkı önerir misin"))

    assert (intent, group) == ("question", None)
    url, payload = client.posts[0]
    assert url.endswith("/api/chat")
    assert payload["options"]["num_predict"] == 20
    assert "keep_alive" in payload


def test_llm_fallback_failure_defaults_to_question(monkeypatch):
    monkeypatch.setattr(li, "_tool_embed_cache", [])
    _patch_cfg(monkeypatch, backend="litert", llm_fallback="on")
    client = _IntentClient(fail=True)
    monkeypatch.setattr(li, "_get_client", lambda: client)

    intent, group = asyncio.run(li._classify_intent("bana bir şarkı önerir misin"))
    assert (intent, group) == ("question", None)


def test_topic_followup_detection():
    import llm.intent as li

    assert li.is_topic_followup("oyuncular hakkında daha detaylı bilgi verir misin")
    assert li.is_topic_followup("tell me more about that")
    assert li.is_topic_followup("peki ya sezon sayısı")
    assert not li.is_topic_followup("notlarımı göster")
    assert not li.is_topic_followup("send an email to ali@example.com")


def test_relaxed_resume_uses_last_executed_tool(monkeypatch):
    import llm.intent as li

    msg = "oyuncular hakkında daha detaylı bilgi ver"
    # premise: the strict anaphora gate stays closed for this message
    assert not li._is_context_dependent(msg)

    async def fake_last(session_id, user_id="default"):
        return "web"

    monkeypatch.setattr(li, "_last_executed_tool_group", fake_last)
    assert asyncio.run(li.resolve_resume_context(msg, [], session_id="s", user_id="u")) is None
    assert asyncio.run(li.resolve_resume_context(
        msg, [], session_id="s", user_id="u", relaxed=True)) == "web"


def test_relaxed_resume_falls_back_to_history_markers(monkeypatch):
    import llm.intent as li

    async def none_last(session_id, user_id="default"):
        return None

    monkeypatch.setattr(li, "_last_executed_tool_group", none_last)
    history = [{"role": "user", "content": "internette person of interest araştır"}]
    assert asyncio.run(li.resolve_resume_context(
        "hakkında daha fazla bilgi", history, session_id="s", user_id="u", relaxed=True)) == "web"


def test_intent_prompt_routes_external_factual_lookup_to_web():
    # 2026-12-28: "list the actors of Person of Interest" was classified
    # `question` (general knowledge) even with INTENT_LLM_FALLBACK=on; the
    # web category must own external/public factual lookups instead.
    assert "external/public factual lookup" in li._INTENT_PROMPT
    assert "cast/actors" in li._INTENT_PROMPT
    assert "answerable without lookup" in li._INTENT_PROMPT


def test_llm_fallback_groq_branch(monkeypatch):
    import config

    monkeypatch.setattr(li, "_tool_embed_cache", [])
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_x")
    _patch_cfg(monkeypatch, backend="groq", llm_fallback="on")
    client = _IntentClient(body={"choices": [{"message": {"content": "Web"}}]})
    monkeypatch.setattr(li, "_get_client", lambda: client)

    intent, group = asyncio.run(li._classify_intent("bana bir şarkı önerir misin"))

    assert (intent, group) == ("action", "web")
    url, _payload = client.posts[0]
    assert url == "https://api.groq.com/openai/v1/chat/completions"
