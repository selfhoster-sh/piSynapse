"""Settings CRUD: GET/PATCH settings, type validation, .env persistence."""
import asyncio
import logging
import os

try:
    import fcntl
    _HAS_FCNTL = True
except ImportError:
    _HAS_FCNTL = False
    fcntl = None  # type: ignore[assignment]
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from auth import current_user as _authed_uid
from auth import require_admin
from config import ENV_PATH, PROTECTED_SETTINGS, RESTART_REQUIRED_KEYS, SETTINGS_SCHEMA, get, get_llm_model_options
from llm.payload import invalidate_litert_cache

logger = logging.getLogger("piSynapse")

router = APIRouter(prefix="/config", tags=["config"])


def _write_env_file(validated: dict[str, str]) -> None:
    """Rewrite .env key=value lines under an exclusive lock (sync, thread-only)."""
    if _HAS_FCNTL:
        with open(ENV_PATH, "r+", encoding="utf-8") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                # Read inside lock to prevent TOCTOU (lost-update)
                lines = f.read().splitlines()
                for key, value in validated.items():
                    found = False
                    for i, line in enumerate(lines):
                        stripped = line.strip()
                        if stripped.startswith(f"{key}=") or stripped.startswith(f"{key} ="):
                            lines[i] = f"{key}={value}"
                            found = True
                            break
                    if not found:
                        lines.append(f"{key}={value}")
                new_content = "\n".join(lines) + "\n"
                f.seek(0)
                f.truncate()
                f.write(new_content)
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
    else:
        logger.warning("fcntl not available (Windows?) — .env writes are not file-locked")
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
        for key, value in validated.items():
            found = False
            for i, line in enumerate(lines):
                stripped = line.strip()
                if stripped.startswith(f"{key}=") or stripped.startswith(f"{key} ="):
                    lines[i] = f"{key}={value}"
                    found = True
                    break
            if not found:
                lines.append(f"{key}={value}")
        new_content = "\n".join(lines) + "\n"
        ENV_PATH.write_text(new_content, encoding="utf-8")


@router.get("")
async def get_config(request: Request = None):
    """Return UI bootstrap config, resolving personal keys per caller.

    The old version read every value from global env, so a user's own
    ASSISTANT_USER / DEFAULT_CITY / voice preferences were invisible here —
    the username showed the admin's global value and the personal keys had
    no runtime consumer outside the settings form. Backend/model keys stay
    global. Direct in-process calls (no request) keep the global behaviour.
    """
    from db import effective_setting

    uid = getattr(request.state, "user_id", None) if request is not None else None

    async def personal(key: str, default: str) -> str:
        return await effective_setting(uid, key, default)

    return {
        # Empty when unset — the UI falls back to a localized "You" label
        # instead of ever displaying a placeholder like "User"/"default".
        "username": (await personal("ASSISTANT_USER", "")).strip(),
        "default_city": await personal("DEFAULT_CITY", ""),
        "model": get("LLM_MODEL", "gemma4-e2b"),
        "llm_backend": get("LLM_BACKEND", "litert"),
        "stt_engine": await personal("STT_ENGINE", "whisper"),
        "tts_engine": await personal("TTS_ENGINE", "piper"),
        "auto_send_on_voice": await personal("AUTO_SEND_ON_VOICE", "off"),
        "auto_tts_on_voice": await personal("AUTO_TTS_ON_VOICE", "off"),
        "llm_title_enrichment": get("LLM_TITLE_ENRICHMENT", "on"),
        # The settings screen needs the caller's role to decide between the
        # admin PATCH and the personal PUT (and to hide the admin page).
        "is_admin": bool(getattr(request.state, "is_admin", False)) if request is not None else True,
    }


@router.get("/settings")
async def get_settings(request: Request = None):
    """System settings (admins) or personal subset (regular users).

    Non-admin callers receive only PERSONAL_KEYS. Admins see the full view,
    but PERSONAL_KEYS are still overlaid with THEIR OWN user_settings row —
    otherwise an admin's personal choice was silently replaced by the global
    .env value in the settings form. Backend/model keys always come from .env.
    A missing request (direct in-process calls) returns the full global view.
    """
    from config import PERSONAL_KEYS

    is_admin = True
    uid: str | None = None
    if request is not None:
        is_admin = bool(getattr(request.state, "is_admin", False))
        uid = getattr(request.state, "user_id", None) or None
    personal: dict[str, str] = {}
    if uid:
        from db import get_user_settings

        personal = await get_user_settings(uid)
    result = {}
    for key, schema in SETTINGS_SCHEMA.items():
        if not is_admin and key not in PERSONAL_KEYS:
            continue
        if key in PERSONAL_KEYS and key in personal:
            value = personal[key]
        else:
            raw = os.getenv(key, schema["default"])
            # Secret-bearing keys are never returned in plaintext: any API-key
            # holder could otherwise read them straight off this endpoint and
            # pivot (e.g. NEXTCLOUD_PASSWORD). The UI shows a placeholder; the
            # values themselves are managed via installer/.env (PATCH ignores
            # PROTECTED_SETTINGS anyway).
            if any(h in key for h in ("PASSWORD", "SECRET", "TOKEN", "API_KEY")):
                value = "********" if raw else ""
            else:
                value = raw
        entry = {"value": value, "type": schema["type"], "label": schema.get("label", {})}
        if key == "LLM_MODEL":
            entry["options"] = await get_llm_model_options()
            # Normalize value to match backend format so dropdown shows correct selection
            backend = (os.getenv("LLM_BACKEND") or "litert").strip().lower()
            current = entry["value"]
            normalized = current.replace(":", "-") if backend == "litert" else current
            if normalized != current:
                entry["value"] = normalized
        elif "options" in schema:
            entry["options"] = schema["options"]
        if "min" in schema:
            entry["min"] = schema["min"]
        if "max" in schema:
            entry["max"] = schema["max"]
        if "step" in schema:
            entry["step"] = schema["step"]
        if "desc" in schema:
            entry["desc"] = schema["desc"]
        result[key] = entry
    return result


class SettingsUpdate(BaseModel):
    values: dict[str, str]
    # When true, a down target backend is started (systemd) instead of
    # only erroring — set by the client after the user confirms in the UI.
    start_backend: bool = False


@router.get("/my-settings")
async def get_my_settings(request: Request):
    """Return the caller's personal settings with effective values."""
    from config import PERSONAL_KEYS
    from config import get as _get
    from db import get_user_settings

    uid = _authed_uid(request)
    stored = await get_user_settings(uid)
    result = {}
    for key in sorted(PERSONAL_KEYS):
        schema = SETTINGS_SCHEMA.get(key, {})
        entry = {
            "value": stored.get(key, _get(key, schema.get("default", ""))),
            "type": schema.get("type", "str"),
            "label": schema.get("label", {}),
        }
        if "options" in schema:
            entry["options"] = schema["options"]
        result[key] = entry
    return {"user_id": uid, "settings": result}


@router.put("/my-settings")
async def put_my_settings(body: SettingsUpdate, request: Request):
    """Save the caller's personal settings (validated like system ones)."""
    from config import PERSONAL_KEYS
    from db import set_user_setting

    uid = _authed_uid(request)
    updated = []
    for key, value in body.values.items():
        if key not in PERSONAL_KEYS:
            raise HTTPException(status_code=400, detail=f"Not a personal setting: {key}")
        await set_user_setting(uid, key, await _validate_setting_value(key, value))
        updated.append(key)
    return {"ok": True, "updated": updated}


async def _validate_setting_value(key: str, value: str, new_backend: str | None = None,
                                    current_backend: str | None = None) -> str:
    """Validate one setting value against SETTINGS_SCHEMA. Returns normalized str.

    Shared by system PATCH and personal PUT so both surfaces enforce
    identical rules. Raises HTTPException(400) on any violation.
    """
    from config import SETTINGS_SCHEMA as _SCHEMA

    schema = _SCHEMA.get(key)
    if schema is None:
        raise HTTPException(status_code=400, detail=f"Unknown setting: {key}")
    try:
        if schema["type"] == "int":
            value = str(int(float(value)))
        elif schema["type"] == "float":
            value = str(float(value))
        elif schema["type"] == "select":
            allowed = [o["value"] for o in schema.get("options", [])]
            if key == "LLM_MODEL":
                allowed = [o["value"] for o in await get_llm_model_options(new_backend or current_backend)]
            if allowed and value not in allowed:
                raise HTTPException(status_code=400, detail=f"Invalid option for {key}: {value}. Allowed: {allowed}")
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail=f"Invalid value for {key}: {value}")
    if "min" in schema and schema["type"] in ("int", "float") and float(value) < schema["min"]:
        raise HTTPException(status_code=400, detail=f"{key} must be >= {schema['min']}")
    if "max" in schema and schema["type"] in ("int", "float") and float(value) > schema["max"]:
        raise HTTPException(status_code=400, detail=f"{key} must be <= {schema['max']}")
    # Never allow line breaks: a "\n" in a value could inject a new
    # key=value line into .env on the next read.
    if "\n" in value or "\r" in value:
        raise HTTPException(status_code=400, detail=f"Invalid value for {key}: newlines are not allowed")
    return value


@router.patch("/settings")
async def update_settings(body: SettingsUpdate, request: Request):
    require_admin(request, detail="System settings are admin-only")
    if not ENV_PATH.exists():
        raise HTTPException(status_code=500, detail=".env file not found")

    updated_keys: list[str] = []

    # Backend switch in the same request? Model validation and auto-mapping
    # must target the NEW backend's daemon, not the currently running one.
    current_backend = (os.getenv("LLM_BACKEND") or "litert").strip().lower()
    new_backend = None
    if "LLM_BACKEND" in body.values:
        candidate = body.values["LLM_BACKEND"].strip().lower()
        if candidate != current_backend:
            new_backend = candidate

    # Validate + apply each value to os.environ
    validated: dict[str, str] = {}
    for key, value in body.values.items():
        if key not in SETTINGS_SCHEMA or key in PROTECTED_SETTINGS:
            continue
        validated[key] = await _validate_setting_value(
            key, value, new_backend=new_backend, current_backend=current_backend)
        updated_keys.append(key)

    # All values validated OK — only now mutate the running process.
    # Applying os.environ inside the loop would leave a partial update if a
    # later key raised HTTPException (os.environ changed, .env + module
    # attributes stale → three-way divergence).
    if new_backend:
        # Pre-flight: never persist a switch to a dead daemon — that bricks
        # every chat call until switched back. Offer a one-tap fix instead.
        from config import probe_backend, start_backend

        ok, detail = await asyncio.to_thread(probe_backend, new_backend)
        if not ok:
            autostart = bool(getattr(body, "start_backend", False))
            if not autostart:
                # 409 + daemon name in the detail: UI asks "start it?" and
                # re-sends with start_backend=true on confirmation.
                raise HTTPException(
                    status_code=409,
                    detail=f"{new_backend.capitalize()} is not running ({detail}). Start it now?",
                )
            start_ok, start_detail = await asyncio.to_thread(start_backend, new_backend)
            if not start_ok:
                raise HTTPException(status_code=400, detail=f"Could not start {new_backend}: {start_detail}")
            ok, detail = await asyncio.to_thread(probe_backend, new_backend)
            if not ok:
                raise HTTPException(status_code=400, detail=f"{new_backend} started but still unreachable: {detail}")

    if new_backend and "LLM_MODEL" not in validated:
        # Auto-map the current model to the new backend's registry by
        # separator-insensitive match (litert "gemma4-e2b" ↔ ollama
        # "gemma4:e2b"). Without this, switching backends leaves the old
        # model id in place and every LLM call 404s on the new daemon.
        old_model = os.getenv("LLM_MODEL", "")
        try:
            options = await get_llm_model_options(new_backend)

            def norm(s: str) -> str:
                return s.replace(":", "-").strip().lower()

            match = next((o["value"] for o in options if norm(o["value"]) == norm(old_model)), None)
            if match:
                validated["LLM_MODEL"] = match
                updated_keys.append("LLM_MODEL")
                logger.info(f"Backend switch {current_backend}→{new_backend}: mapped LLM_MODEL {old_model!r} → {match!r}")
            else:
                logger.warning(
                    f"Backend switch {current_backend}→{new_backend}: no equivalent "
                    f"model for {old_model!r} — manual model selection required"
                )
        except Exception as e:
            logger.warning(f"Backend switch: model auto-map failed ({e}) — keeping {old_model!r}")

    # Capture old values for personal keys BEFORE overwriting os.environ,
    # so we can propagate the change to user_settings only for users who
    # were still using the system default (not those who explicitly chose
    # a different value).
    from config import PERSONAL_KEYS
    old_personal_values = {k: os.getenv(k, "") for k in validated if k in PERSONAL_KEYS}

    for key, value in validated.items():
        os.environ[key] = value

    # Persist to .env on a worker thread: flock(LOCK_EX) + file I/O are
    # blocking and would stall the event loop while waiting on a lock.
    await asyncio.to_thread(_write_env_file, validated)

    # If an admin updates a system setting that is also a personal key,
    # propagate the new value to user_settings rows whose stored value still
    # matches the OLD system default. Users who explicitly chose a different
    # value keep theirs. This prevents stale per-user values (e.g. an old
    # city) from silently overriding the admin's change.
    personal_updated = {k: v for k, v in validated.items() if k in PERSONAL_KEYS}
    if personal_updated:
        from db import _commit_with_retry, _write_lock, get_db
        db = await get_db()
        # One shared aiosqlite connection: keep all propagation writes in the
        # process write lock so an admin PATCH cannot interleave with a user's
        # set_user_setting / save_message transaction. The raw db.commit()
        # that used to live here was the only commit outside db.py.
        async with _write_lock():
            for key, value in personal_updated.items():
                old_norm = str(old_personal_values.get(key, "") or "").strip().casefold()
                cur = await db.execute(
                    "SELECT user_id, value FROM user_settings WHERE key = ?", (key,)
                )
                for user_id, stored in await cur.fetchall():
                    # A stale row written when the default was "Bergama" must
                    # not survive an admin change to "bergama" just because of
                    # letter case. Explicitly different values are untouched.
                    if str(stored or "").strip().casefold() != old_norm:
                        continue
                    await db.execute(
                        "UPDATE user_settings SET value = ?, updated_at = datetime('now') "
                        "WHERE user_id = ? AND key = ?",
                        (value, user_id, key),
                    )
            await _commit_with_retry(db)

    # A backend/model switch leaves piserve conversations behind that were
    # created for the previous model. Other settings are already covered by
    # the conversation fingerprint (system prompt / tools / sampler), so only
    # these two keys need a global epoch bump.
    if any(k in validated for k in ("LLM_BACKEND", "LLM_MODEL")):
        invalidate_litert_cache()

    # Sync numeric config values into running process (avoids restart)
    from config import sync_config
    sync_config()

    # A backend/model switch must refresh the provider's per-model metadata
    # (Groq context windows) right away, so the gauge and the trimmer use the
    # real capacity from the next request on.
    if any(k in validated for k in ("LLM_BACKEND", "LLM_MODEL", "GROQ_API_KEY")):
        from config import reset_model_info_cache, warm_model_info
        reset_model_info_cache()
        await warm_model_info(os.getenv("LLM_BACKEND"))

    restart_keys = [k for k in updated_keys if k in RESTART_REQUIRED_KEYS]
    return {"ok": True, "updated": updated_keys, "restart_required": restart_keys}
