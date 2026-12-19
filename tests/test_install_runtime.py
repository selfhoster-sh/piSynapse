"""Installer runtime bookkeeping: timestamped log + resumable state.

Pure-function coverage only -- no real installation is driven. The clock is
always passed explicitly (`now=` a time.struct_time), so the tests are
deterministic (project determinism rule).
"""

import os
import stat
import time

import install as inst

NOW = time.strptime("2026-12-19 10:11:12", "%Y-%m-%d %H:%M:%S")


# ── install log ──────────────────────────────────────────────────────────────

def test_install_log_path_is_timestamped(tmp_path):
    path = inst._install_log_path(str(tmp_path), now=NOW)
    assert path == os.path.join(str(tmp_path), "install-20261219-101112.log")


def test_open_install_log_owner_only_and_ansi_stripped(tmp_path):
    path = tmp_path / "logs" / "install.log"
    inst._open_install_log(str(path))
    try:
        inst._log_line("\033[0;32m  ok hello\033[0m")
    finally:
        inst._close_install_log()

    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    data = path.read_text(encoding="utf-8")
    assert "ok hello" in data
    assert "\033[" not in data


def test_log_line_is_noop_when_logging_is_off():
    inst._close_install_log()
    inst._log_line("must not raise")  # no handle -> silent no-op


def test_raw_print_never_reaches_the_log(tmp_path, capsys):
    """The one-time owner API key is printed directly: it must not be logged."""
    path = tmp_path / "install.log"
    inst._open_install_log(str(path))
    try:
        print("OWNER API KEY -- super-secret")
        inst.info("step finished")
    finally:
        inst._close_install_log()
    data = path.read_text(encoding="utf-8")
    assert "super-secret" not in data
    assert "step finished" in data


def test_plain_strips_colour_codes():
    assert inst._plain("\033[1;33mwarn\033[0m x") == "warn x"


# ── resumable state ─────────────────────────────────────────────────────────

def test_state_roundtrip_is_owner_only(tmp_path):
    path = tmp_path / "state.json"
    state = {}
    inst._record_step(state, "venv", "done", now=NOW)
    inst._save_install_state(state, str(path))

    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert not (tmp_path / "state.json.tmp").exists()
    loaded = inst._load_install_state(str(path))
    assert loaded["version"] == inst._STATE_VERSION
    assert loaded["steps"]["venv"] == {"status": "done", "at": "2026-12-19T10:11:12"}


def test_load_state_missing_corrupt_or_old_version_is_empty(tmp_path):
    assert inst._load_install_state(str(tmp_path / "missing.json")) == {}

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert inst._load_install_state(str(bad)) == {}

    old = tmp_path / "old.json"
    old.write_text('{"version": 0, "steps": {"x": {}}}', encoding="utf-8")
    assert inst._load_install_state(str(old)) == {}

    wrong_shape = tmp_path / "shape.json"
    wrong_shape.write_text(
        f'{{"version": {inst._STATE_VERSION}, "steps": []}}', encoding="utf-8"
    )
    assert inst._load_install_state(str(wrong_shape))["steps"] == {}


def test_clear_state_is_idempotent(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{}", encoding="utf-8")
    inst._clear_install_state(str(path))
    inst._clear_install_state(str(path))
    assert not path.exists()


def test_has_unfinished_treats_done_and_skipped_as_finished():
    assert inst._has_unfinished({}) is False
    state = {}
    inst._record_step(state, "a", "done", now=NOW)
    inst._record_step(state, "b", "skipped", now=NOW)
    assert inst._has_unfinished(state) is False
    inst._record_step(state, "c", "failed", "exit 1", now=NOW)
    assert inst._has_unfinished(state) is True
    inst._record_step(state, "d", "interrupted", now=NOW)
    assert inst._has_unfinished(state) is True


def test_step_action_uses_explicit_resume_policy():
    state = {}
    inst._record_step(state, "venv", "done", now=NOW)   # policy: skip
    inst._record_step(state, "llm", "done", now=NOW)    # policy: rerun
    assert inst._step_action(state, "venv") == "skip"
    assert inst._STEP_RESUME_POLICY["llm"] == "rerun"  # declared, but re-runs
    assert inst._step_action(state, "llm") == "run"
    assert inst._step_action(state, "missing") == "run"

    inst._record_step(state, "env", "failed", now=NOW)  # failure always re-runs
    assert inst._step_action(state, "env") == "run"

    # Every step key has an explicit policy -- no silent default.
    assert set(inst._STEP_RESUME_POLICY) == {key for key, _ in inst._STEPS}


def test_resume_decision_precedence(monkeypatch):
    assert inst._resume_decision({}) is False

    done = {}
    inst._record_step(done, "a", "done", now=NOW)
    assert inst._resume_decision(done) is False  # nothing to resume

    failed = {}
    inst._record_step(failed, "a", "failed", now=NOW)
    assert inst._resume_decision(failed, requested=False) is False
    assert inst._resume_decision(failed, requested=True) is True

    monkeypatch.setattr(inst, "BATCH_MODE", True)
    assert inst._resume_decision(failed) is True  # batch auto-resumes

    monkeypatch.setattr(inst, "BATCH_MODE", False)
    asked = []
    monkeypatch.setattr(
        inst, "ask_yesno",
        lambda prompt, default=True: asked.append(prompt) or False,
    )
    assert inst._resume_decision(failed) is False
    assert asked and "resume" in asked[0].lower()
