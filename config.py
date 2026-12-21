"""piSynapse Configuration
Single source of truth for all settings. Reads from .env once at startup.
Every module imports from here instead of reading os.getenv() directly.
"""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("piSynapse")

# HuggingFace download timeout (seconds): model-weight fetches must fail fast
# on flaky links instead of stalling chats indefinitely. The embedding layer
# treats load failure as best-effort (keyword fallbacks take over) and retries
# on a cooldown — see embedding.get_model.
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "30")


def get(key: str, default=None):
    """Dynamically read a config value.

    Returns the current module attribute (live after sync_config()) instead of
    an import-time copy, so consumers calling this per-request pick up settings
    changes made from the UI without a server restart.
    """
    import config as _cfg
    return getattr(_cfg, key, default)


def _safe_int(key: str, default: int) -> int:
    """Parse an int env var with fallback and logging on invalid values."""
    raw = os.getenv(key)
    if raw is None:
        return default
    try:
        return int(raw)
    except (ValueError, TypeError):
        logger.warning(f"Invalid {key}={raw!r}, using default {default}")
        return default


def _safe_float(key: str, default: float) -> float:
    """Parse a float env var with fallback and logging on invalid values."""
    raw = os.getenv(key)
    if raw is None:
        return default
    try:
        return float(raw)
    except (ValueError, TypeError):
        logger.warning(f"Invalid {key}={raw!r}, using default {default}")
        return default

# -- Paths --
# Resolved against the repo root (not CWD): a different working directory
# must never silently fork a second DB/.env (split-brain). Explicit absolute
# ENV_PATH/DB_PATH env values are honored as-is.
_REPO_ROOT = Path(__file__).resolve().parent
ENV_PATH = Path(os.getenv("ENV_PATH", _REPO_ROOT / ".env"))
DB_PATH = os.getenv("DB_PATH", str(_REPO_ROOT / "assistant.db"))

# -- LLM Backend --
# "ollama" — Ollama server (default, http://localhost:11434)
# "litert" — LiteRT-LM server (http://localhost:9379, OpenAI-compatible)
LLM_BACKEND = os.getenv("LLM_BACKEND", "litert").lower()
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
LITERT_BASE_URL = os.getenv("LITERT_BASE_URL", "http://localhost:9379")
# -- Groq (opt-in cloud backend, OpenAI-compatible) --
# Enabled only when the operator saves a key (Settings -> Advanced or .env).
# An empty key means the backend is unavailable and probe_backend explains it.
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
# Shared secret for piServe when PISERVE_ADMIN_TOKEN is set in .env: the
# server then requires X-Admin-Token from every caller (admin AND chat).
PISERVE_ADMIN_TOKEN = os.getenv("PISERVE_ADMIN_TOKEN", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gemma4-e2b")
# Single source of truth for LLM window defaults: SETTINGS_SCHEMA, _NUMERIC_KEYS,
# install.py's .env template and every inline fallback must match these values.
DEFAULT_LLM_NUM_CTX = 8192
DEFAULT_LLM_MAX_OUTPUT_TOKENS = 4096
LLM_NUM_CTX = _safe_int("LLM_NUM_CTX", DEFAULT_LLM_NUM_CTX)
LLM_NUM_BATCH = _safe_int("LLM_NUM_BATCH", 256)
LLM_TEMPERATURE = _safe_float("LLM_TEMPERATURE", 0.6)
LLM_TOP_P = _safe_float("LLM_TOP_P", 0.85)
LLM_TOP_K = _safe_int("LLM_TOP_K", 40)
LLM_MAX_TOOL_ITERATIONS = _safe_int("LLM_MAX_TOOL_ITERATIONS", 5)
LLM_KEEP_ALIVE = os.getenv("LLM_KEEP_ALIVE", "4h")
LLM_TIMEOUT = _safe_int("LLM_TIMEOUT", 600)
# Idle gap (seconds) allowed between SSE stream chunks before the stream is
# aborted. Protects against the LLM server silently hanging mid-response.
SSE_READ_IDLE_TIMEOUT = _safe_float("SSE_READ_IDLE_TIMEOUT", 300.0)
LLM_REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "medium").strip().lower()
# Cap on generated output tokens per response (litert-lm reads this via
# max_completion_tokens; its own default ~600 was truncating long answers).
LLM_MAX_OUTPUT_TOKENS = _safe_int("LLM_MAX_OUTPUT_TOKENS", DEFAULT_LLM_MAX_OUTPUT_TOKENS)

# -- TTS (Piper) --
TTS_VOICE = os.getenv("TTS_VOICE", "en_US-lessac-medium")

# -- TTS Engine --
# "piper"  — Piper TTS local model (~50MB per voice, fully offline)
#            Pros: consistent quality, no internet needed, privacy-safe
#            Cons: limited voice selection, requires model download
# "browser" — Web Speech API (browser built-in, sends text to cloud)
#            Pros: many voices, no model download, responsive
#            Cons: sends text to Google/Apple servers, quality varies
TTS_ENGINE = os.getenv("TTS_ENGINE", "piper")

# -- STT (Speech-to-Text) --
# "gemma4" — Gemma 4 E2B/E4B native audio via /v1/chat/completions
#           Pros: captures emotion/tone, no extra model download, fully local
#           Cons: slower (~5-15s on Pi), less accurate transcription than Whisper
# "whisper" — faster-whisper (local Whisper C++ port, tiny model ~75MB)
#           Pros: fast (~1-2s), very accurate transcription, lightweight
#           Cons: no emotion/tone, text-only output
STT_ENGINE = os.getenv("STT_ENGINE", "whisper")

# -- Voice Input Behavior --
# "on" — auto-send message after voice transcription (no manual send needed)
# "off" — show transcription in input, user presses send
AUTO_SEND_ON_VOICE = os.getenv("AUTO_SEND_ON_VOICE", "off")
# "on" — auto-speak response when input was voice (uses TTS_ENGINE setting)
# "off" — text-only response even if input was voice
AUTO_TTS_ON_VOICE = os.getenv("AUTO_TTS_ON_VOICE", "off")

LLM_TITLE_ENRICHMENT = os.getenv("LLM_TITLE_ENRICHMENT", "on")

# -- Security --
API_KEY = os.getenv("API_KEY", "")
# Open registration for new users ("on"/"off"). Closed by default
# (invite-only); the very first account can always register so a fresh
# instance can bootstrap its admin. The admin toggles this.
REGISTRATION_OPEN = os.getenv("REGISTRATION_OPEN", "off")
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
# Empty by default: main.py auto-allows this machine's local hostnames/IPs
# and logs a warning. Set TRUSTED_HOSTS explicitly (e.g. your LAN IP or
# hostname) to restrict further — see README.md.
TRUSTED_HOSTS = {h.strip() for h in os.getenv("TRUSTED_HOSTS", "").split(",") if h.strip()}
MEDIA_MAX_MB = _safe_int("MEDIA_MAX_MB", 100)

# -- Personal vs system settings (multi-user) --
# Personal keys live per-user (user_settings table, every user incl. admins);
# everything else is system-wide (.env, admins only). Precedence everywhere:
# user row -> global env value -> code default. Mirrors the Nextcloud /
# Open WebUI split: admins own the building, users own their thermostat.
PERSONAL_KEYS = frozenset({
    "UI_LANGUAGE",
    "ASSISTANT_USER",
    "DEFAULT_CITY",
    "STT_ENGINE",
    "TTS_ENGINE",
    "TTS_VOICE",
    "AUTO_SEND_ON_VOICE",
    "AUTO_TTS_ON_VOICE",
})
# -- Rate limits (requests/min per bucket; raise on bigger hardware) --
RATE_LIMIT_RPM = _safe_int("RATE_LIMIT_RPM", 30)
RATE_LIMIT_SESSION_RPM = _safe_int("RATE_LIMIT_SESSION_RPM", 20)
RATE_LIMIT_PUBLIC_RPM = _safe_int("RATE_LIMIT_PUBLIC_RPM", 120)
# Token budget per user per minute (OWASP LLM10 "Unbounded Consumption").
# RPM alone cannot bound cost: one long-context request can burn orders of
# magnitude more compute than many short ones. Counting is an estimate
# (~3 chars/token) — good enough as a cost/DoS guard, not billing-grade.
RATE_LIMIT_TPM = _safe_int("RATE_LIMIT_TPM", 200000)
# Hard budget for one-shot intent/classification LLM calls (analysis A2):
# they ride the shared client whose LLM_TIMEOUT is 600s — a stalled engine
# must not freeze the chat setup phase for minutes on a 20-token call.
INTENT_LLM_TIMEOUT = _safe_int("INTENT_LLM_TIMEOUT", 10)
# Only trust X-Forwarded-For when running behind a trusted reverse proxy.
# Enabled by default: LAN users must not be able to spoof their IP to bypass rate limits.
TRUST_X_FORWARDED_FOR = os.getenv("TRUST_X_FORWARDED_FOR", "").strip().lower() in ("1", "true", "yes", "on")
# Session cookie Secure flag: enable ONLY behind HTTPS (Caddy/domain setups).
# On plain-HTTP LAN the browser would never send a Secure cookie (lockout).
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes", "on")
# /health shows dependency detail + the model name to authenticated callers;
# this flag opens the same detail for unauthenticated probes (debugging only).
HEALTH_DEBUG = os.getenv("HEALTH_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")
# Per-user credential encryption key (Fernet). Generated by the installer;
# auto-created on first use if missing (old installs).
MAIL_CREDS_KEY = os.getenv("MAIL_CREDS_KEY", "")

# -- Chat --
HISTORY_LIMIT = _safe_int("HISTORY_LIMIT", 12)
MEMORY_LIMIT = _safe_int("MEMORY_LIMIT", 10)
SUMMARY_BATCH_SIZE = _safe_int("SUMMARY_BATCH_SIZE", 5)
SUMMARY_EARLY_TRIGGER = _safe_int("SUMMARY_EARLY_TRIGGER", 6)
SUMMARY_TOKEN_TRIGGER_PCT = _safe_int("SUMMARY_TOKEN_TRIGGER_PCT", 75)
SUMMARY_PRESSURE_KEEP = _safe_int("SUMMARY_PRESSURE_KEEP", 6)
INTENT_LLM_FALLBACK = os.getenv("INTENT_LLM_FALLBACK", "off")

# -- Memory / identity --
# ASSISTANT_USER must exist as a module attribute: get("ASSISTANT_USER") reads
# module attrs dynamically, and without this line the display name silently
# fell back to "" at boot (DEFAULT_USER alone was not enough).
ASSISTANT_USER = os.getenv("ASSISTANT_USER", "")
DEFAULT_USER = os.getenv("ASSISTANT_USER", "default") or "default"
MEMORY_SIMILARITY_THRESHOLD = _safe_float("MEMORY_SIMILARITY_THRESHOLD", 0.68)
# Cosine threshold for the corpus-feeder "conflict" check: when a confirmed/
# corrected trigger's nearest example of a DIFFERENT group scores at or above
# this, the corpus disagrees with the proposed group and the row is routed to
# conflict resolution instead of being added silently. Calibrated against the
# live embedding model + real audit commands (own-group 0.19-0.71 vs cross-group
# 0.16-0.65) and aligned with the intent classifier's best_sim>=0.50 decision
# boundary, so the conflict/LLM-resolution path actually fires on real data.
CONFLICT_COSINE = _safe_float("CONFLICT_COSINE", 0.50)
# Data retention (days). 0 = disabled (keep forever).
CONVERSATION_RETENTION_DAYS = _safe_int("CONVERSATION_RETENTION_DAYS", 0)
MEMORY_RETENTION_DAYS = _safe_int("MEMORY_RETENTION_DAYS", 0)
# Tool-audit DETAIL retention (days): how long per-call rows stay in the DB
# before the daily rollup exports them to CSV and replaces them with one
# summary row. Exported CSVs live independently (see AUDIT_ARCHIVE_*).
AUDIT_RETENTION_DAYS = _safe_int("AUDIT_RETENTION_DAYS", 14)
# Audit ARCHIVE retention (days) for the exported per-day files (csv +
# ndjson.gz + manifest). 0 = keep forever (default — the archive is the only
# full-detail copy left after the rollup; deleting it loses the evidence).
AUDIT_ARCHIVE_RETENTION_DAYS = _safe_int("AUDIT_ARCHIVE_RETENTION_DAYS", 0)
# Error-rate alert threshold (fraction 0..1) over the rolling 24h audit
# window. 0 disables. Fires when total calls >= AUDIT_ALERT_MIN_CALLS.
AUDIT_ERROR_RATE_ALERT = _safe_float("AUDIT_ERROR_RATE_ALERT", 0.2)
# Corpus-feeder automation (data flywheel): spawn corpus_feeder.py as a
# sandboxed subprocess every N hours. 0 = manual-only.
FEEDER_AUTO_INTERVAL_HOURS = _safe_int("FEEDER_AUTO_INTERVAL_HOURS", 168)
# Two-way CalDAV sync loop: minutes between runs, 0 = manual only.
SYNC_INTERVAL_MINUTES = _safe_int("SYNC_INTERVAL_MINUTES", 15)
# Embedded CalDAV server (Radicale) so phones sync straight to piSynapse.
# CALDAV_DATA_DIR holds the generated config, htpasswd file, collections and
# the child log; it is gitignored and never ships.
CALDAV_EMBEDDED = os.getenv("CALDAV_EMBEDDED", "on").strip().lower()
CALDAV_HOST = os.getenv("CALDAV_HOST", "0.0.0.0")
CALDAV_PORT = _safe_int("CALDAV_PORT", 5232)
CALDAV_DATA_DIR = Path(os.getenv("CALDAV_DATA_DIR", str(_REPO_ROOT / "caldav_data")))
EMBED_MODEL = os.getenv("EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")

# -- Weather --
DEFAULT_CITY = os.getenv("DEFAULT_CITY", "")
WEATHER_TIMEOUT = _safe_int("WEATHER_TIMEOUT", 10)

# -- Web search --
# Provider: "auto" (default chain) or one of duckduckgo/bing/wikipedia/
# brave/searxng. Keyless providers always work as a fallback chain.
WEB_SEARCH_BACKEND = os.getenv("WEB_SEARCH_BACKEND", "auto")
WEB_SEARCH_MAX_RESULTS = _safe_int("WEB_SEARCH_MAX_RESULTS", 5)
WEB_SEARCH_TIMEOUT = _safe_int("WEB_SEARCH_TIMEOUT", 10)
# Per-user searches per minute (sliding window).
WEB_SEARCH_RPM = _safe_int("WEB_SEARCH_RPM", 6)
# In-memory result cache TTL (seconds; 0 disables).
WEB_SEARCH_CACHE_TTL = _safe_int("WEB_SEARCH_CACHE_TTL", 300)
# How many top result pages to fetch for richer snippets (0 = off). One page
# by default: the fetched page is where the actual answer usually lives, and
# the SSRF guard + untrusted framing make it safe.
WEB_SEARCH_FETCH_PAGES = _safe_int("WEB_SEARCH_FETCH_PAGES", 2)
# Optional upgrades: a user-run SearXNG instance and/or the Brave API.
WEB_SEARCH_SEARXNG_URL = os.getenv("WEB_SEARCH_SEARXNG_URL", "")
BRAVE_API_KEY = os.getenv("BRAVE_API_KEY", "")

# -- Nextcloud --
NEXTCLOUD_URL = os.getenv("NEXTCLOUD_URL", "")
NEXTCLOUD_USER = os.getenv("NEXTCLOUD_USER", "")
NEXTCLOUD_PASSWORD = os.getenv("NEXTCLOUD_PASSWORD", "")
NEXTCLOUD_TIMEOUT = _safe_int("NEXTCLOUD_TIMEOUT", 10)

# -- Gmail --
GMAIL_USER = os.getenv("GMAIL_USER", "")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
IMAP_PORT = _safe_int("IMAP_PORT", 993)
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = _safe_int("SMTP_PORT", 465)
IMAP_TIMEOUT = _safe_int("IMAP_TIMEOUT", 20)
SMTP_TIMEOUT = _safe_int("SMTP_TIMEOUT", 20)

# -- ProtonMail --
# Empty = disabled (opt-in, matching the "privacy by default" philosophy).
MAIL_PROVIDER = os.getenv("MAIL_PROVIDER", "")
PROTON_USER = os.getenv("PROTON_USER", "")
PROTON_PASSWORD = os.getenv("PROTON_PASSWORD", "")
PROTON_IMAP_HOST = os.getenv("PROTON_IMAP_HOST", "localhost")
PROTON_IMAP_PORT = _safe_int("PROTON_IMAP_PORT", 1143)
PROTON_SMTP_HOST = os.getenv("PROTON_SMTP_HOST", "localhost")
PROTON_SMTP_PORT = _safe_int("PROTON_SMTP_PORT", 1025)

# -- Model options per backend --
# LiteRT uses dashes, Ollama uses colons in model names.
# Tried live queries first (litert /v1/models, ollama list), then fallback to these.
LITERT_MODEL_OPTIONS = [
    {"value": "gemma4-e2b", "label": {"tr": "Gemma4 E2B (gorsel, ses, tool calling)",  "en": "Gemma4 E2B (vision, audio, tool calling)"}},
    {"value": "gemma4-e4b", "label": {"tr": "Gemma4 E4B (gorsel, ses, tool calling)",  "en": "Gemma4 E4B (vision, audio, tool calling)"}},
]
OLLAMA_MODEL_OPTIONS = [
    {"value": "gemma4:e2b",      "label": {"tr": "Gemma4 E2B (gorsel, ses, tool calling)",  "en": "Gemma4 E2B (vision, audio, tool calling)"}},
    {"value": "qwen2.5:3b",     "label": {"tr": "Qwen2.5 3B (hizli, tool calling, ~2GB)",  "en": "Qwen2.5 3B (fast, tool calling, ~2GB)"}},
    {"value": "qwen3:4b",        "label": {"tr": "Qwen3 4B (hizli, 119 dil)",              "en": "Qwen3 4B (fast, 119 languages)"}},
]
# Offline fallback only - the live /models list of the account wins.
GROQ_MODEL_OPTIONS = [
    {"value": "openai/gpt-oss-20b",  "label": {"tr": "GPT-OSS 20B (hızlı)", "en": "GPT-OSS 20B (fast)"}},
    {"value": "openai/gpt-oss-120b", "label": {"tr": "GPT-OSS 120B", "en": "GPT-OSS 120B"}},
    {"value": "qwen/qwen3.8-27b",    "label": {"tr": "Qwen3.8 27B", "en": "Qwen3.8 27B"}},
    {"value": "allam-2-7b",          "label": {"tr": "Allam 2 7B", "en": "Allam 2 7B"}},
]


# Cache for get_llm_model_options — 30s TTL to avoid hammering the backend on every settings load.
_MODEL_OPTIONS_CACHE: dict = {"data": [], "ts": 0.0, "backend": ""}


async def get_llm_model_options(backend: str | None = None) -> dict:
    """Return LLM_MODEL options dict keyed by backend (async).

    Queries the live backend (curl/ollama list) off the event loop via
    to_thread; results cached 30s. Falls back to static lists on failure.
    ``backend`` overrides the current process backend — used when a settings
    update switches LLM_BACKEND and models must be listed for the NEW daemon.
    """
    import asyncio
    target = (backend or os.getenv("LLM_BACKEND") or "litert").strip().lower()
    return await asyncio.to_thread(_query_model_options_sync, target)


def _groq_models_url() -> str:
    return f"{os.getenv('GROQ_BASE_URL', GROQ_BASE_URL).rstrip('/')}/models"


# Groq sits behind Cloudflare, which answers the default Python/urllib
# User-Agent with HTTP 403 "error code: 1010". A browser-like UA is required
# for the plain-urllib probe/model listing (httpx is not affected).
_GROQ_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def _groq_models_request():
    import urllib.request

    key = _groq_key()
    return urllib.request.Request(
        _groq_models_url(),
        headers={"Authorization": f"Bearer {key}", "User-Agent": _GROQ_UA},
    )


def _groq_key() -> str:
    return os.getenv("GROQ_API_KEY", GROQ_API_KEY) or ""


def _probe_groq() -> tuple[bool, str]:
    """Reachability + key check for Groq (sync, <=5s). Never raises.

    urllib instead of the curl subprocess used for local daemons: the API key
    must never appear in argv (visible to every process on the machine).
    """
    import urllib.error
    import urllib.request

    key = _groq_key()
    if not key:
        return False, "GROQ_API_KEY is not set (add it in settings)"
    url = _groq_models_url()
    try:
        with urllib.request.urlopen(_groq_models_request(), timeout=4) as r:
            r.read(2048)
        return True, ""
    except urllib.error.HTTPError as e:
        return False, f"Groq API error HTTP {e.code} at {url}"
    except Exception:
        return False, f"Groq not reachable at {url}"


def probe_backend(backend: str) -> tuple[bool, str]:
    """Reachability check against a backend's model endpoint (sync, ≤5s).

    Used as a PATCH pre-flight gate: switching LLM_BACKEND to a dead daemon
    must fail loudly INSTEAD of persisting — otherwise every chat 404s.
    Returns (ok, detail). Never raises.
    """
    import subprocess

    backend = (backend or "").strip().lower()
    if backend == "groq":
        return _probe_groq()
    url = f"{LITERT_BASE_URL}/v1/models" if backend == "litert" else f"{OLLAMA_BASE_URL}/api/tags"
    try:
        r = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "3", url],
            capture_output=True, text=True, timeout=5,
        )
        code = (r.stdout or "").strip()
        if r.returncode == 0 and code and code[0] in ("2", "3"):
            return True, ""
        return False, f"{backend} daemon not reachable at {url} (http {code or 'error'})"
    except Exception:
        return False, f"{backend} daemon not reachable at {url}"


def start_backend(backend: str, wait_s: float = 25.0) -> tuple[bool, str]:
    """Start an LLM backend daemon and wait until it answers. Never raises.

    Only 'litert' (piserve unit) and 'ollama' (ollama unit) are allowed —
    the unit name is a literal, not user input. Used when a switch request
    meets a down daemon and the user confirmed auto-start.
    """
    import subprocess
    import time as _time

    units = {"litert": "piserve", "ollama": "ollama"}
    backend = (backend or "").strip().lower()
    if backend == "groq":
        return False, "Groq is a cloud API — nothing to start (check GROQ_API_KEY)"
    if backend not in units:
        return False, f"unknown backend: {backend}"
    unit = units[backend]
    try:
        subprocess.run(["sudo", "-n", "systemctl", "start", f"{unit}.service"],
                       capture_output=True, text=True, timeout=20)
    except Exception:
        return False, f"cannot start {unit}: sudo systemctl failed (start it manually)"
    deadline = _time.time() + wait_s
    while _time.time() < deadline:
        ok, _ = probe_backend(backend)
        if ok:
            return True, ""
        _time.sleep(1.0)
    return False, f"{unit}.service started but no response within {int(wait_s)}s — check: journalctl -u {unit}"


def _query_model_options_sync(backend: str) -> dict:
    """Blocking backend query — always call via get_llm_model_options()."""
    import time as _time
    now = _time.time()
    if _MODEL_OPTIONS_CACHE["backend"] == backend and (now - _MODEL_OPTIONS_CACHE["ts"]) < 30:
        return _MODEL_OPTIONS_CACHE["data"]

    result: list | None = None
    if backend == "litert":
        try:
            import subprocess
            r = subprocess.run(
                ["curl", "-s", "--max-time", "3", f"{LITERT_BASE_URL}/v1/models"],
                capture_output=True, text=True, timeout=5,
            )
            if r.returncode == 0:
                import json as _json
                data = _json.loads(r.stdout)
                ids = [m["id"] for m in data.get("data", []) if "id" in m]
                if ids:
                    result = [{"value": mid, "label": {"tr": mid, "en": mid}} for mid in ids]
        except Exception:
            pass
        if result is None:
            result = LITERT_MODEL_OPTIONS

    elif backend == "ollama":
        try:
            import subprocess
            r = subprocess.run(
                ["ollama", "list"], capture_output=True, text=True, timeout=10,
            )
            if r.returncode == 0:
                names = []
                for line in r.stdout.strip().split("\n")[1:]:
                    parts = line.split()
                    if parts:
                        names.append(parts[0])
                if names:
                    result = [{"value": n, "label": {"tr": n, "en": n}} for n in names]
        except Exception:
            pass
        if result is None:
            result = OLLAMA_MODEL_OPTIONS

    elif backend == "groq":
        try:
            if _groq_key():
                info = _refresh_model_info("groq")
                if info:
                    result = []
                    for mid in sorted(info):
                        cw = int(info[mid].get("context_window") or 0)
                        label = f"{mid} · {_fmt_ctx(cw)}" if cw else mid
                        result.append({"value": mid, "label": {"tr": label, "en": label}})
        except Exception:
            pass
        if result is None:
            result = GROQ_MODEL_OPTIONS

    else:
        result = OLLAMA_MODEL_OPTIONS

    _MODEL_OPTIONS_CACHE["data"] = result
    _MODEL_OPTIONS_CACHE["ts"] = now
    _MODEL_OPTIONS_CACHE["backend"] = backend
    return result


# -- Model metadata (context capacity per backend) --
# Groq publishes each model's real context window and max output on /models;
# local engines are capped by LLM_NUM_CTX (our own serving configuration).
# The cache is refreshed off the event loop at startup and after settings
# changes, so the chat path only ever reads it (never blocks on HTTP).
_MODEL_INFO_CACHE: dict = {"backend": "", "ts": 0.0, "info": {}}
_MODEL_INFO_TTL = 300.0


def _fmt_ctx(n: int) -> str:
    return f"{n // 1000}k" if n >= 1000 else str(n)


def _groq_models_payload() -> list[dict]:
    """Raw /models entries from Groq (sync, <=5s). Raises on failure."""
    import json as _json
    import urllib.request

    with urllib.request.urlopen(_groq_models_request(), timeout=5) as r:
        data = _json.loads(r.read().decode("utf-8", "replace"))
    return data.get("data") or []


def _refresh_model_info(backend: str) -> dict:
    """Fetch and cache per-model metadata (currently Groq only)."""
    import time as _time
    now = _time.time()
    if _MODEL_INFO_CACHE["backend"] == backend and now - _MODEL_INFO_CACHE["ts"] < _MODEL_INFO_TTL:
        return _MODEL_INFO_CACHE["info"]
    info: dict = {}
    if backend == "groq" and _groq_key():
        try:
            for m in _groq_models_payload():
                mid = m.get("id")
                if mid:
                    info[mid] = {
                        "context_window": int(m.get("context_window") or m.get("context_length") or 0),
                        "max_completion_tokens": int(m.get("max_completion_tokens") or m.get("max_output_length") or 0),
                        "label": m.get("name") or mid,
                    }
        except Exception as e:
            logger.warning(f"Groq model metadata fetch failed: {e}")
    _MODEL_INFO_CACHE.update(backend=backend, ts=now, info=info)
    return info


async def warm_model_info(backend: str | None = None) -> None:
    """Refresh model metadata off the event loop (startup / settings switch)."""
    import asyncio
    target = (backend or os.getenv("LLM_BACKEND") or "litert").strip().lower()
    if target == "groq":
        await asyncio.to_thread(_refresh_model_info, target)


def get_model_info(model: str | None = None, backend: str | None = None) -> dict:
    """Cached metadata for the active (or given) model; {} for local engines."""
    target = (backend or os.getenv("LLM_BACKEND") or "litert").strip().lower()
    if target != "groq":
        return {}
    info = _MODEL_INFO_CACHE["info"] if _MODEL_INFO_CACHE["backend"] == "groq" else {}
    return info.get(model or os.getenv("LLM_MODEL", "") or "") or {}


def effective_context_window(model: str | None = None, backend: str | None = None) -> int:
    """Context budget for the active backend/model.

    Groq's real per-model window when known (131072 for gpt-oss-*), otherwise
    LLM_NUM_CTX - the local serving cap. Cache-only by design.
    """
    cw = int(get_model_info(model, backend).get("context_window") or 0)
    import config as _cfg
    local = int(getattr(_cfg, "LLM_NUM_CTX", DEFAULT_LLM_NUM_CTX) or DEFAULT_LLM_NUM_CTX)
    return cw if cw > 0 else local


def effective_reserved_output(model: str | None = None, backend: str | None = None) -> int:
    """Output tokens reserved by the trimmer and the context gauge.

    Same math as trim_messages_for_context (max output, at most a quarter of
    the window) additionally capped by the provider's own completion limit.
    """
    ctx = effective_context_window(model, backend)
    max_out = int(get("LLM_MAX_OUTPUT_TOKENS", DEFAULT_LLM_MAX_OUTPUT_TOKENS) or DEFAULT_LLM_MAX_OUTPUT_TOKENS)
    reserve = min(max_out, max(128, ctx // 4))
    mct = int(get_model_info(model, backend).get("max_completion_tokens") or 0)
    return min(reserve, mct) if mct > 0 else reserve


def reset_model_info_cache() -> None:
    """Forget cached model metadata (tests, key/model changes)."""
    _MODEL_INFO_CACHE.update(backend="", ts=0.0, info={})


# -- Settings API (for PATCH /config/settings) --
SETTINGS_SCHEMA: dict = {
    "DEFAULT_CITY":        {"type": "str",   "default": "",     "label": {"tr": "Varsayılan Şehir",          "en": "Default City"}},
    "LLM_TEMPERATURE":    {"type": "float", "default": "0.6",  "label": {"tr": "Sıcaklık (Temperature)",     "en": "Temperature"},           "min": 0.0, "max": 2.0, "step": 0.05},
    "LLM_TOP_P":          {"type": "float", "default": "0.85", "label": {"tr": "Top P",                      "en": "Top P"},                  "min": 0.1, "max": 1.0, "step": 0.05},
    "LLM_TOP_K":          {"type": "int",   "default": "40",   "label": {"tr": "Top K",                      "en": "Top K"},                  "min": 1, "max": 200, "step": 1},
    "LLM_NUM_CTX":        {"type": "int",   "default": str(DEFAULT_LLM_NUM_CTX), "label": {"tr": "Bağlam Penceresi (Tokens)",  "en": "Context Window (Tokens)"},"min": 2048, "max": 32768, "step": 512,
        "desc": {"tr": "Modelin toplam token hafızası. Sunucu tavanı modelin kapasitesine göre değişir; geçmiş kırpma bütçesi ve sunucu bağlam ayarı bu değerle belirlenir.", "en": "Total token memory of the model. Server ceiling depends on the model capacity; the history trimming budget and the server context setting follow this value."}},
    "LLM_MAX_OUTPUT_TOKENS": {"type": "int", "default": str(DEFAULT_LLM_MAX_OUTPUT_TOKENS), "label": {"tr": "Maks Çıktı (Tokens)", "en": "Max Output (Tokens)"}, "min": 256, "max": 16384, "step": 256,
        "desc": {"tr": "Asistanın tek yanıttaki maksimum üretim uzunluğu (token). Daha uzun cevaplar için artırabilirsiniz.", "en": "Maximum length of a single assistant reply (tokens). Raise for longer answers."}},
    "HISTORY_LIMIT":      {"type": "int",   "default": "12",   "label": {"tr": "Geçmiş Mesaj Sayısı",        "en": "History Message Limit"},  "min": 4, "max": 50, "step": 1},
    "MEMORY_LIMIT":       {"type": "int",   "default": "10",   "label": {"tr": "Hafıza Kartı Sayısı",        "en": "Memory Card Limit"},      "min": 1, "max": 30, "step": 1},
    "MEMORY_SIMILARITY_THRESHOLD": {"type": "float", "default": "0.68", "label": {"tr": "Bellek Benzerlik Eşiği", "en": "Memory Similarity Threshold"}, "min": 0.1, "max": 0.99, "step": 0.01},
    "CONVERSATION_RETENTION_DAYS": {"type": "int", "default": "0", "label": {"tr": "Sohbet Saklama (Gün, 0=kapalı)", "en": "Chat Retention (days, 0=off)"}, "min": 0, "max": 3650, "step": 1},
    "MEMORY_RETENTION_DAYS":       {"type": "int", "default": "0", "label": {"tr": "Bellek Saklama (Gün, 0=kapalı)", "en": "Memory Retention (days, 0=off)"}, "min": 0, "max": 3650, "step": 1},
    "AUDIT_RETENTION_DAYS":        {"type": "int", "default": "14", "label": {"tr": "Araç Kaydı Detayı Saklama (Gün)", "en": "Tool Audit Detail Retention (days)"}, "min": 1, "max": 3650, "step": 1,
        "desc": {"tr": "Tek tek araç çağrıları bu kadar gün veritabanında detay olarak kalır; sonrası günlük özet satırına sıkıştırılır ve CSV'ye dışa aktarılır. Panodaki trend bu pencereyi gösterir.", "en": "Per-call tool rows stay detailed in the DB for this many days; older ones are compressed into a daily summary row and exported to CSV. The dashboard trend window follows this value."}},
    "AUDIT_ARCHIVE_RETENTION_DAYS": {"type": "int", "default": "0", "label": {"tr": "Araç Kaydı Arşivi Saklama (Gün, 0=sonsuz)", "en": "Tool Audit Archive Retention (days, 0=forever)"}, "min": 0, "max": 3650, "step": 1,
        "desc": {"tr": "Günlük dışa aktarılan dosyalar (csv + ndjson.gz + manifest). Özet sıkıştırıldıktan sonra arşiv tek tam detay kopyasıdır; 0 = asla silinmez.", "en": "Per-day exported files (csv + ndjson.gz + manifest). After the rollup compresses a day, the archive is the only full-detail copy; 0 = never deleted."}},
    "AUDIT_ERROR_RATE_ALERT":      {"type": "float", "default": "0.2", "label": {"tr": "Hata Oranı Uyarı Eşiği (0=kapat)", "en": "Error-Rate Alert Threshold (0=off)"}, "min": 0.0, "max": 1.0, "step": 0.05,
        "desc": {"tr": "Son 24 saatte araç hata oranı bu değeri aşarsa (en az 10 çağrıda) log uyarısı ve panelde kırmızı bant görünür.", "en": "When the 24h tool error rate exceeds this fraction (min 10 calls), a log warning fires and a red banner appears on the dashboard."}},
    "FEEDER_AUTO_INTERVAL_HOURS": {"type": "int", "default": "168", "label": {"tr": "Otomatik Corpus Besleme (Saat, 0=kapalı)", "en": "Auto Corpus Feeder (hours, 0=off)"}, "min": 0, "max": 720, "step": 1,
        "desc": {"tr": "Kullanıcı düzeltme/onay sinyallerini toplayan corpus_feeder.py bu aralıkla ayrı bir süreçte otomatik çalışır (haftalık varsayılan).", "en": "corpus_feeder.py — which mines user correction/confirmation signals into intent examples — runs automatically in a separate process at this interval (weekly by default)."}},
    "SUMMARY_BATCH_SIZE": {"type": "int",   "default": "5",    "label": {"tr": "Özetleme Batch Boyutu",       "en": "Summary Batch Size"},     "min": 2, "max": 20, "step": 1},
    "SUMMARY_EARLY_TRIGGER": {"type": "int", "default": "6",   "label": {"tr": "Erken Özet Tetikleyici",      "en": "Early Summary Trigger"},    "min": 1, "max": 20, "step": 1},
    "SUMMARY_TOKEN_TRIGGER_PCT": {"type": "int", "default": "75", "label": {"tr": "Baskı Özeti Eşiği (%)",     "en": "Pressure Summary Threshold (%)"}, "min": 10, "max": 100, "step": 5,
        "desc": {"tr": "Prompt token kullanımı bu yüzdeye ulaşınca özetleyici baskı moduna geçer: son birkaç mesaj dışındaki geçmişi beklemeksizin katlar.",
                  "en": "When prompt-token usage reaches this percent of the usable context, the summarizer switches to pressure mode: it folds aged-out history immediately, keeping only the last few messages verbatim."}},
    "SUMMARY_PRESSURE_KEEP": {"type": "int", "default": "6",   "label": {"tr": "Baskı Modunda Korunan Mesaj", "en": "Messages Kept in Pressure Mode"}, "min": 2, "max": 20, "step": 1},
    "LLM_BACKEND":        {"type": "select", "default": "litert", "label": {"tr": "LLM Motoru",                 "en": "LLM Engine"},
    "options": [
        {"value": "litert", "label": {"tr": "LiteRT (yerel, hızlı)", "en": "LiteRT (local, fast)"}},
        {"value": "ollama", "label": {"tr": "Ollama (yerel)", "en": "Ollama (local)"}},
        {"value": "groq", "label": {"tr": "Groq (bulut, API anahtarı gerekir)", "en": "Groq (cloud, API key required)"}},
    ]},
    "GROQ_API_KEY":       {"type": "str",   "default": "",   "label": {"tr": "Groq API Anahtarı", "en": "Groq API Key"},
        "desc": {"tr": "Yalnızca Groq motorunu kullanmak isterseniz girin (gsk_...). Boş = Groq devre dışı. Anahtar .env dosyasında saklanır ve arayüzde maskelenir.", "en": "Enter only if you want to use the Groq engine (gsk_...). Empty = Groq disabled. The key is stored in .env and masked in the UI."}},
    # Read live by messages.get_message() — deliberately NOT restart-required.
    "UI_LANGUAGE":        {"type": "select", "default": "en", "label": {"tr": "Asistan Dili (sistem mesajları)", "en": "Assistant Language (system messages)"}, "options": [
        {"value": "tr", "label": {"tr": "Türkçe",   "en": "Turkish"}},
        {"value": "en", "label": {"tr": "İngilizce", "en": "English"}},
    ]},
    "LLM_MODEL":          {"type": "select", "default": "gemma4-e2b", "label": {"tr": "LLM Model",              "en": "LLM Model"}},
    "LLM_REASONING_EFFORT": {"type": "select", "default": "medium", "label": {"tr": "Düşünce Seviyesi (Gemma4)", "en": "Thinking Level (Gemma4)"}, "options": [
        {"value": "none",     "label": {"tr": "Kapalı (düşünme yok)",   "en": "Off (no thinking)"}},
        {"value": "minimal",  "label": {"tr": "Minimal",                "en": "Minimal"}},
        {"value": "low",      "label": {"tr": "Düşük",                  "en": "Low"}},
        {"value": "medium",   "label": {"tr": "Orta (varsayılan)",      "en": "Medium (default)"}},
        {"value": "high",     "label": {"tr": "Yüksek",                 "en": "High"}},
        {"value": "xhigh",    "label": {"tr": "En Yüksek (yavaş)",      "en": "X-High (slow)"}},
    ]},
    "LLM_KEEP_ALIVE":     {"type": "str",   "default": "4h",   "label": {"tr": "Model Saklama Süresi",       "en": "Model Keep Alive"}},
    "ASSISTANT_USER":     {"type": "str",   "default": "",     "label": {"tr": "Kullanıcı Adı",              "en": "Username"}},
    "MAIL_PROVIDER":      {"type": "select", "default": "", "label": {"tr": "E-posta Sağlayıcı", "en": "Mail Provider"}, "options": [
        {"value": "", "label": {"tr": "Kapalı (e-posta yok)", "en": "Off (no email)"}},
        {"value": "gmail", "label": {"tr": "Gmail", "en": "Gmail"}},
        {"value": "proton", "label": {"tr": "ProtonMail (ProtonBridge)", "en": "ProtonMail (ProtonBridge)"}},
        {"value": "auto", "label": {"tr": "Otomatik (Proton varsa onu kullan)", "en": "Auto (Proton if available)"}},
    ]},
    "TTS_VOICE":           {"type": "select", "default": "en_US-lessac-medium", "label": {"tr": "Ses (Piper TTS)",  "en": "Voice (Piper TTS)"}, "options": [
        {"value": "tr_TR-dfki-medium",      "label": {"tr": "Türkçe — Erkek (DFKI)",       "en": "Turkish — Male (DFKI)"}},
        {"value": "en_US-lessac-medium",     "label": {"tr": "İngilizce — Erkek (Lessac)",  "en": "English — Male (Lessac)"}},
        {"value": "en_US-amy-medium",        "label": {"tr": "İngilizce — Kadın (Amy)",     "en": "English — Female (Amy)"}},
    ]},
    "TTS_ENGINE":          {"type": "select", "default": "piper", "label": {"tr": "Ses Motoru (TTS)", "en": "Speech Engine (TTS)"}, "options": [
        {"value": "piper",   "label": {"tr": "Piper (local, offline)",           "en": "Piper (local, offline)"}},
        {"value": "browser", "label": {"tr": "Tarayıcı (online, daha birçok ses)","en": "Browser (online, more voices)"}},
    ]},
    "STT_ENGINE":          {"type": "select", "default": "whisper", "label": {"tr": "Ses Motoru (STT)", "en": "Speech Engine (STT)"}, "options": [
        {"value": "gemma4",  "label": {"tr": "Gemma4 Native (duygu: metin içeriğinden)",  "en": "Gemma4 Native (emotion from text content)"}},
        {"value": "whisper", "label": {"tr": "Whisper (hızlı, tam transkribe)",    "en": "Whisper (fast, full transcription)"}},
        {"value": "browser", "label": {"tr": "Tarayıcı (Web Speech API)",          "en": "Browser (Web Speech API)"}},
    ]},
    "AUTO_SEND_ON_VOICE":  {"type": "select", "default": "off", "label": {"tr": "Sesle Giri\u015fte Otomatik G\u00f6nder", "en": "Auto-Send on Voice Input"}, "options": [
        {"value": "off",  "label": {"tr": "Kapal\u0131", "en": "Off"}},
        {"value": "on",   "label": {"tr": "A\u00e7\u0131k (transkripsiyonu otomatik g\u00f6nder)", "en": "On (auto-send transcription)"}},
    ]},
    "AUTO_TTS_ON_VOICE":   {"type": "select", "default": "off", "label": {"tr": "Sesli Giri\u015fte Sesli Yan\u0131t", "en": "Auto-TTS on Voice Input"}, "options": [
        {"value": "off",  "label": {"tr": "Kapal\u0131", "en": "Off"}},
        {"value": "on",   "label": {"tr": "A\u00e7\u0131k (sesli giri\u015fse sesli yan\u0131t ver)", "en": "On (speak response if voice input)"}},
    ]},
    "LLM_TITLE_ENRICHMENT": {"type": "select", "default": "on", "label": {"tr": "Akıllı Başlık Oluşturma", "en": "Smart Title Generation"}, "options": [
        {"value": "on",   "label": {"tr": "Açık (anlık + arka planda LLM başlık)", "en": "On (instant + background LLM title)"}},
        {"value": "off",  "label": {"tr": "Kapalı (sadece anlık başlık)", "en": "Off (instant title only)"}},
    ]},
    "REGISTRATION_OPEN": {"type": "select", "default": "off", "label": {"tr": "Yeni Kayıtlar", "en": "Open Registration"}, "options": [
        {"value": "on",   "label": {"tr": "Açık (herkes kaydolabilir)", "en": "On (anyone can register)"}},
        {"value": "off",  "label": {"tr": "Kapalı (yalnızca davetliler)", "en": "Off (invite-only)"}},
    ]},
    "INTENT_LLM_FALLBACK": {"type": "select", "default": "off", "label": {"tr": "Niyet Tespiti LLM Kullan\u0131m\u0131", "en": "Intent LLM Fallback"}, "options": [
        {"value": "off",  "label": {"tr": "Kapal\u0131 (h\u0131zl\u0131, embedding+keywords yeterli)", "en": "Off (fast, embedding+keywords)"}},
        {"value": "on",   "label": {"tr": "A\u00e7\u0131k (daha do\u011fru ama yan\u0131t +15sn gecikir)", "en": "On (more accurate, but +15s delay)"}},
    ]},
    "NEXTCLOUD_URL":      {"type": "str",   "default": "", "label": {"tr": "Nextcloud Sunucu", "en": "Nextcloud Server"},
        "desc": {"tr": "Sunucu ayarlarından telefona pull edilen Nextcloud adresi.", "en": "Nextcloud address pulled to the phone from the server settings."}},
    "NEXTCLOUD_USER":     {"type": "str",   "default": "", "label": {"tr": "Nextcloud Kullanıcı", "en": "Nextcloud User"}},
    "NEXTCLOUD_PASSWORD": {"type": "str",   "default": "", "label": {"tr": "Nextcloud Parola", "en": "Nextcloud Password"},
        "desc": {"tr": "Sunucudaki parola yalnız telefona okunur, buradan değiştirilemez.", "en": "Password from the server is read-only here, not editable from here."}},
    "WEB_SEARCH_BACKEND": {"type": "select", "default": "auto", "label": {"tr": "Web Araması Motoru", "en": "Web Search Backend"}, "options": [
        {"value": "auto", "label": {"tr": "Otomatik (anahtarsız zincir)", "en": "Auto (keyless chain)"}},
        {"value": "duckduckgo", "label": {"tr": "DuckDuckGo", "en": "DuckDuckGo"}},
        {"value": "bing", "label": {"tr": "Bing", "en": "Bing"}},
        {"value": "wikipedia", "label": {"tr": "Wikipedia", "en": "Wikipedia"}},
        {"value": "brave", "label": {"tr": "Brave (API anahtarı gerekir)", "en": "Brave (API key required)"}},
        {"value": "searxng", "label": {"tr": "SearXNG (kendi sunucun)", "en": "SearXNG (your own instance)"}},
    ],
        "desc": {"tr": "Birincil motor; başarısız olursa otomatik olarak yedeğe düşer. Brave/SearXNG için anahtar ya da URL gerekir.", "en": "Primary engine; falls back automatically when it fails. Brave/SearXNG need a key or URL."}},
    "WEB_SEARCH_MAX_RESULTS": {"type": "int", "default": "5", "label": {"tr": "Web Araması Sonuç Sayısı", "en": "Web Search Results"}, "min": 1, "max": 8, "step": 1},
    "WEB_SEARCH_TIMEOUT": {"type": "int", "default": "10", "label": {"tr": "Web Araması Zaman Aşımı (sn)", "en": "Web Search Timeout (s)"}, "min": 3, "max": 30, "step": 1},
    "WEB_SEARCH_RPM": {"type": "int", "default": "6", "label": {"tr": "Web Araması Limiti (dakikada/kullanıcı)", "en": "Web Search Limit (per minute/user)"}, "min": 0, "max": 60, "step": 1},
    "WEB_SEARCH_FETCH_PAGES": {"type": "int", "default": "2", "label": {"tr": "Sayfa Zenginleştirme (sonuç sayısı, 0=kapalı)", "en": "Page Enrichment (results, 0=off)"}, "min": 0, "max": 3, "step": 1,
        "desc": {"tr": "Açıksa en üstteki sonuçların sayfaları SSRF korumasıyla getirilir ve sorguyla ilgili bölümler özete eklenir. Yavaşlatır.", "en": "When on, the top result pages are fetched with SSRF protection and the parts relevant to the query are added to the snippet. Slower."}},
    "WEB_SEARCH_SEARXNG_URL": {"type": "str", "default": "", "label": {"tr": "SearXNG Adresi", "en": "SearXNG URL"},
        "desc": {"tr": "Kendi SearXNG sunucunun adresi (örn. http://localhost:8888). Halka açık instance'lar güvenilmez.", "en": "Address of your own SearXNG instance (e.g. http://localhost:8888). Public instances are unreliable."}},
}

# Settings that require a server restart to take effect. Only keys settable
# via PATCH /config/settings belong here — LLM_NUM_BATCH is not exposed in
# SETTINGS_SCHEMA, so it could never be marked restart-required here.
RESTART_REQUIRED_KEYS = {"LLM_BACKEND"}

# Settings that must NEVER be changed via the API (security-sensitive).
# LLM_BACKEND is intentionally NOT here: switching engines via PATCH
# /config/settings triggers model auto-mapping (routers/config.py) so the
# stored LLM_MODEL always matches the active daemon's registry format.
PROTECTED_SETTINGS = {"OLLAMA_BASE_URL", "LITERT_BASE_URL", "API_KEY", "CORS_ORIGINS", "TRUSTED_HOSTS", "TRUST_X_FORWARDED_FOR", "MEDIA_MAX_MB", "NEXTCLOUD_URL", "NEXTCLOUD_USER", "NEXTCLOUD_PASSWORD", "BRAVE_API_KEY"}

# All integer/float config keys that should be re-synced after .env updates
_NUMERIC_KEYS = {
    "LLM_NUM_CTX": (int, DEFAULT_LLM_NUM_CTX), "LLM_NUM_BATCH": (int, 256),
    "LLM_TEMPERATURE": (float, 0.6), "LLM_TOP_P": (float, 0.85), "LLM_TOP_K": (int, 40),
    "LLM_MAX_TOOL_ITERATIONS": (int, 5), "LLM_TIMEOUT": (int, 600),
    "LLM_MAX_OUTPUT_TOKENS": (int, DEFAULT_LLM_MAX_OUTPUT_TOKENS),
    "SSE_READ_IDLE_TIMEOUT": (float, 300.0),
    "HISTORY_LIMIT": (int, 12), "MEMORY_LIMIT": (int, 10),
    "SUMMARY_BATCH_SIZE": (int, 5), "SUMMARY_EARLY_TRIGGER": (int, 6),
    "SUMMARY_TOKEN_TRIGGER_PCT": (int, 75), "SUMMARY_PRESSURE_KEEP": (int, 6),
    "WEATHER_TIMEOUT": (int, 10), "NEXTCLOUD_TIMEOUT": (int, 10),
    "WEB_SEARCH_MAX_RESULTS": (int, 5), "WEB_SEARCH_TIMEOUT": (int, 10),
    "WEB_SEARCH_RPM": (int, 6), "WEB_SEARCH_CACHE_TTL": (int, 300),
    "WEB_SEARCH_FETCH_PAGES": (int, 2),
    "IMAP_PORT": (int, 993), "SMTP_PORT": (int, 465),
    "IMAP_TIMEOUT": (int, 20), "SMTP_TIMEOUT": (int, 20),
    "PROTON_IMAP_PORT": (int, 1143), "PROTON_SMTP_PORT": (int, 1025),
    "MEMORY_SIMILARITY_THRESHOLD": (float, 0.68),
    "CONFLICT_COSINE": (float, 0.50),
    "CONVERSATION_RETENTION_DAYS": (int, 0),
    "MEMORY_RETENTION_DAYS": (int, 0),
    "AUDIT_RETENTION_DAYS": (int, 14),
    "AUDIT_ARCHIVE_RETENTION_DAYS": (int, 0),
    "AUDIT_ERROR_RATE_ALERT": (float, 0.2),
    "FEEDER_AUTO_INTERVAL_HOURS": (int, 168),
    "MEDIA_MAX_MB": (int, 100),
    "RATE_LIMIT_RPM": (int, 30),
    "RATE_LIMIT_SESSION_RPM": (int, 20),
    "RATE_LIMIT_PUBLIC_RPM": (int, 120),
    "RATE_LIMIT_TPM": (int, 200000),
    "INTENT_LLM_TIMEOUT": (int, 10),
}


def sync_config():
    """Re-read env vars into module-level globals after a .env PATCH.

    Called by the settings API after writing new values to .env so that
    running process picks up changes without a restart.
    """
    import config as _cfg
    for key, (converter, default) in _NUMERIC_KEYS.items():
        raw = os.getenv(key)
        if raw is not None:
            try:
                setattr(_cfg, key, converter(raw))
            except (ValueError, TypeError):
                logger.warning(f"sync_config: invalid {key}={raw!r}, keeping current value")

    # Sync string settings that can change at runtime (config var -> env key)
    for var, env_key in (
        ("LLM_BACKEND", "LLM_BACKEND"),
        ("LLM_MODEL", "LLM_MODEL"),
        ("LLM_KEEP_ALIVE", "LLM_KEEP_ALIVE"),
        ("LLM_REASONING_EFFORT", "LLM_REASONING_EFFORT"),
        ("STT_ENGINE", "STT_ENGINE"),
        ("TTS_ENGINE", "TTS_ENGINE"),
        ("TTS_VOICE", "TTS_VOICE"),
        ("AUTO_SEND_ON_VOICE", "AUTO_SEND_ON_VOICE"),
        ("AUTO_TTS_ON_VOICE", "AUTO_TTS_ON_VOICE"),
        ("INTENT_LLM_FALLBACK", "INTENT_LLM_FALLBACK"),
        ("LLM_TITLE_ENRICHMENT", "LLM_TITLE_ENRICHMENT"),
        ("REGISTRATION_OPEN", "REGISTRATION_OPEN"),
        ("UI_LANGUAGE", "UI_LANGUAGE"),
        ("DEFAULT_CITY", "DEFAULT_CITY"),
        # Both names matter: DEFAULT_USER is the legacy user-id fallback,
        # ASSISTANT_USER is the live display name read by get("ASSISTANT_USER").
        # Without this line an admin username edit stayed stale in-process.
        ("ASSISTANT_USER", "ASSISTANT_USER"),
        ("DEFAULT_USER", "ASSISTANT_USER"),
        ("MAIL_PROVIDER", "MAIL_PROVIDER"),
        ("GROQ_API_KEY", "GROQ_API_KEY"),
        ("GROQ_BASE_URL", "GROQ_BASE_URL"),
        ("WEB_SEARCH_BACKEND", "WEB_SEARCH_BACKEND"),
        ("WEB_SEARCH_SEARXNG_URL", "WEB_SEARCH_SEARXNG_URL"),
        ("BRAVE_API_KEY", "BRAVE_API_KEY"),
    ):
        raw = os.getenv(env_key)
        if raw is not None:
            setattr(_cfg, var, raw)
