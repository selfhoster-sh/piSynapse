"""Context gauge (2026-12-18).

The chip consumes the exact prompt usage from the last turn's done event
(piServe tokenizer / ollama prompt_eval_count) plus the context budget the
backend sends with it. The summary endpoint feeds the popover on demand;
summary text never rides in SSE events. Static/unit guards.
"""
import asyncio
import types
from pathlib import Path

import pytest

import db as dbmod
import routers.chat as rc

ROOT = Path(__file__).resolve().parent.parent
UI_CSS = ROOT / "static" / "ui.css"
UI_JS = ROOT / "static" / "ui.js"


def test_gauge_markup_and_logic():
    for shell in ("web.html", "app.html"):
        html = (ROOT / "static" / shell).read_text(encoding="utf-8")
        assert 'id="ctx-chip"' in html and 'id="ctx-popover"' in html
        assert 'role="meter"' in html
        # Gallery-style live metrics bar: speed/tokens + context bar with 75% tick.
        assert 'id="live-metrics"' in html and 'id="lm-fill"' in html
        assert 'class="lm-tick"' in html and 'class="ctxp-tick"' in html
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _setCtxUsage" in js
    assert "_setCtxUsage(sid, data.usage, data.context)" in js
    # Threshold ladder: info >=50, warn >=70, crit >=75, over >=100.
    assert "pct>=100?'over':pct>=75?'crit':pct>=70?'warn':pct>=50?'info':'ok'" in js
    # Privacy: summary text cleared when the popover closes.
    assert "sum.innerHTML = ''" in js


def test_live_context_indicator_updates_during_generation():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _liveBegin(sid)" in js
    assert "function _setCtxLive(sid, lu)" in js
    assert "function _renderLiveMetrics()" in js
    assert "if(data.live_usage){" in js
    assert "_setCtxLive(sid, data.live_usage)" in js
    assert "lm-context" not in js  # markup ids are lm-ctx-text / lm-fill
    assert "usage.context_tokens" in js
    assert "const _r = (typeof d.reasoning === 'string'" in js
    # Native context chip toggles the new live panel instead of the old popover.
    assert "const _liveOpen = {};" in js
    assert "if(sid && _NATIVE && _serverMode !== 'only-server'){" in js
    assert "const isOpen = !!(lmEl && !lmEl.classList.contains('hidden'));" in js
    assert "_liveOpen[sid] = !isOpen;" in js
    assert "_liveOpen[currentSid] === false" in js
    css = UI_CSS.read_text(encoding="utf-8")
    assert "#live-metrics{" in css and ".lm-tick{" in css and ".ctxp-tick{" in css
    assert "body.generating:not(.glass-mode)" in css


def test_heads_up_banner_logic():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _renderCtxBanner(pct)" in js
    assert "pct >= 70 && !_ctxBannerDismissed[currentSid]" in js
    assert "if(pct < 60) delete _ctxBannerDismissed[currentSid]" in js
    for shell in ("web.html", "app.html"):
        assert 'id="ctx-banner"' in (ROOT / "static" / shell).read_text(encoding="utf-8")


def test_summary_divider_logic():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _insertSummaryDivider(sid)" in js
    assert "function toggleSummarySep(btn)" in js
    # Text is rendered only while expanded and removed again on collapse.
    assert "sep._text = d.summary" in js
    assert "cur.remove()" in js
    assert ".summary-sep{" in UI_CSS.read_text(encoding="utf-8")


def test_sidebar_summary_badge_removed_from_ui():
    # The API still reports has_summary, but the row badge was confusing and
    # collided with the row actions (user feedback 2026-12-19).
    js = UI_JS.read_text(encoding="utf-8")
    assert "sess-badge" not in js
    assert "sess-badge" not in UI_CSS.read_text(encoding="utf-8")


def test_sessions_list_marks_summarized(own_db):
    async def seed():
        db = await own_db.get_db()
        await db.execute("INSERT INTO sessions (id, name, user_id, summary, summarized_until) VALUES ('a', 'a', 'u1', 'özet', 3)")
        await db.execute("INSERT INTO sessions (id, name, user_id) VALUES ('b', 'b', 'u1')")
        await db.commit()
    asyncio.run(seed())
    rows = {s["session_id"]: s for s in asyncio.run(dbmod.get_all_sessions("u1"))}
    assert rows["a"]["has_summary"] == 1
    assert rows["b"]["has_summary"] == 0


def test_ring_and_levels_styled():
    css = UI_CSS.read_text(encoding="utf-8")
    assert "#ctx-chip[data-level=\"crit\"],#ctx-chip[data-level=\"over\"]{color:var(--md-sys-color-error)}" in css
    assert "#ctx-popover{" in css


@pytest.fixture
def own_db(tmp_path, monkeypatch):
    monkeypatch.setattr(dbmod, "DB_PATH", str(tmp_path / "ctx.db"))
    asyncio.run(dbmod.close_db())
    asyncio.run(dbmod.init_db())
    yield dbmod
    asyncio.run(dbmod.close_db())


def _req(uid="u1"):
    return types.SimpleNamespace(state=types.SimpleNamespace(user_id=uid, is_admin=False))


def test_summary_endpoint_reports_folded_messages(own_db):
    async def seed():
        db = await own_db.get_db()
        await db.execute("INSERT INTO sessions (id, name, user_id) VALUES ('s1', 'x', 'u1')")
        ids = []
        for i, txt in enumerate(("a", "b", "c", "d")):
            cur = await db.execute(
                "INSERT INTO conversations (session_id, role, content, user_id) VALUES ('s1', ?, ?, 'u1')",
                ("user" if i % 2 == 0 else "assistant", txt),
            )
            ids.append(cur.lastrowid)
        await db.execute("UPDATE sessions SET summary = 'özet', summarized_until = ? WHERE id = 's1'", (ids[1],))
        await db.commit()
    asyncio.run(seed())
    out = asyncio.run(rc.get_session_summary("s1", _req()))
    assert out["summary"] == "özet"
    assert out["folded_msgs"] == 2
    assert out["summarized_until"] > 0


def test_summary_endpoint_empty_when_no_summary(own_db):
    async def seed():
        db = await own_db.get_db()
        await db.execute("INSERT INTO sessions (id, name, user_id) VALUES ('s2', 'y', 'u1')")
        await db.commit()
    asyncio.run(seed())
    out = asyncio.run(rc.get_session_summary("s2", _req()))
    assert out["summary"] == "" and out["folded_msgs"] == 0


def test_gauge_survives_reload_with_numbers_only():
    js = UI_JS.read_text(encoding="utf-8")
    assert "function _ctxLoad()" in js and "function _ctxSave()" in js
    assert "_ctxInfo = _ctxLoad()" in js
    assert "slice(0, 50)" in js  # bounded
    # Only numeric fields are stored (context tokens when backend provides them).
    assert "used: used, ctx: ctx, reserve: reserve, ts: Date.now()" in js


def test_groq_quota_rows_follow_provider_headers():
    js = UI_JS.read_text(encoding="utf-8")
    assert "data.rate_limits" in js
    assert "ctxp-provider" in js
    assert js.count("ctxGroqReq:") == 2 and js.count("ctxGroqTok:") == 2  # tr + en
    css = UI_CSS.read_text(encoding="utf-8")
    assert ".ctxp-row.ctxp-provider" in css
