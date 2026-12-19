# install.py analysis (2026-12-19)

Scope: `install.py` (1857 lines, stdlib-only by rule), `tests/test_install*.py`,
`example.env`, `config.py`, and the runtime pieces the installer must set up
(`caldav_embed.py`, the `main.lifespan` startup, the systemd units rendered by
the installer).

## 1. How it is structured today

One flat module, top to bottom:

1. **Globals and flags** (`BATCH_MODE`, `SKIP_LLM`, `SKIP_TTS`, `SKIP_SYSTEMD`,
   `STATE`) parsed by `_parse_args` from `sys.argv` (no `argparse`).
2. **Distro detection** (`_Distro`, `_detect_distro`) and package helpers
   (`_pkg_install`, `_pkg_build_essential`, `_pkg_python_venv`, `_sudo_prefix`).
3. **Terminal helpers** (`ask`, `ask_secret`, `ask_yesno`, `menu`, colour
   functions) that branch on `BATCH_MODE`.
4. **Seven steps**, each a `step_*()` function that both decides and performs:
   `step_python`, `step_system_deps`, `step_venv`, `step_llm_backend`,
   `step_tts_voices`, `step_env`, `step_owner`, `step_systemd`.
5. **LLM sub-system** inside step 4: model registry, uv/litert install,
   HuggingFace import, piServe config rendering, server start, health polling.
6. **`.env` generation**: a 130-line `_ENV_TEMPLATE` string, `_read_current_env`,
   `_fill_template`, `_merge_env_extras`, and `preserved_keys` in `step_env`.
7. **systemd rendering**: `_render_piserve_unit` and `_render_pisynapse_unit`
   (pure, covered by tests), then `sudo tee` + `systemctl` calls.
8. **Summary** (`print_summary`) and `main()`, a straight-line call sequence.

Interactive behaviour is global mutable state plus `input()`; batch mode is the
same code with `input()` short-circuited to defaults. The pure helpers (template
filling, unit rendering, retry logic, download atomicity) are what the tests
cover; everything that touches the machine is untested by design.

## 2. Pain points and risks

### Process / UX
- **No progress log and no resume.** A failure at step 4 (a 20-minute model
  download) means re-running from step 1 and re-answering every question. The
  terminal scrollback is the only record.
- **Fail-fast via `sys.exit(1)` inside steps.** Some failures abort (venv, LLM
  binary), others only warn (pip issues, TTS, missing ffmpeg). The policy is
  inconsistent and a caller cannot tell "degraded" from "failed".
- **Interactive prompts over SSH.** Long questions, menus and `getpass` are hard
  to drive from a laptop; a dropped SSH session kills the install half-way.
- **No `--help` for combinations**, no dry-run, no way to re-run one step.
- **Turkish comments leak into English code** (`# --skip-llm ile gelindiyse ...`),
  a minor maintenance smell.

### Privilege / sudo
- **sudo is woven through the flow** (package installs, systemd unit writes,
  service start). In batch mode it becomes `sudo -n`, which fails fast with a
  warning but the install continues degraded. There is no single "privileged
  phase" boundary and no check that `sudo` exists at all on non-root runs.
- `SUDO_USER` is used to choose the service user; if the installer is run as
  root without `SUDO_USER` the service runs as `root` (or `pi` fallback),
  silently wrong ownership for `.env`, the DB and `caldav_data/`.

### Idempotency / state
- Mostly **accidentally idempotent** (venv existence check, model-imported
  check, `.env` merge, users-table check), but nothing is declared idempotent
  and nothing records what already succeeded.
- `step_venv` always re-runs `pip install -r requirements.txt` (slow but safe).
- `step_env` re-asks STT/TTS/TRUSTED_HOSTS on every run and regenerates the
  whole file; `preserved_keys` is a hand-maintained list that drifts from the
  template (e.g. the embedded-CalDAV keys were missing entirely until now).
- Re-running can **re-ask for secrets** (owner password) only when the users
  table is empty, which is correct, but the owner API key is printed once and
  lost if the terminal scrolls.

### Backend branch tangle
- `step_llm_backend` is ~130 lines mixing: backend/model menus, uv bootstrap,
  litert-lm install (uv → pip → shim), HF import with retries, server start
  (systemd vs background), health polling, Ollama install (download script),
  model pull, server start, and ML pre-downloads. Each backend has a different
  notion of "ready".
- Hard-coded ports (`LITERT_PORT = 9379`, Ollama 11434, app 8765, CalDAV 5232)
  are spread across install.py, config.py, docs and units.
- `_write_piserve_config` duplicates `config.DEFAULT_LLM_NUM_CTX` as a literal
  (guarded by a test, but still duplication).

### `.env` template duplication
- `_ENV_TEMPLATE` re-states every default that already lives in `config.py` and
  `example.env`. Three copies must be edited together; only a few keys have
  single-source tests. New keys (embedded CalDAV: `CALDAV_EMBEDDED`,
  `CALDAV_HOST`, `CALDAV_PORT`) were simply absent from both templates.
- `preserved_keys` must be updated by hand for every new key, otherwise a
  re-run silently resets an operator's value to the template default.

### Runtime dirs / permissions
- `_ensure_data_dirs` creates `models`, `corpus_data`, `audit_exports`,
  `backups` with 0700 but **not `caldav_data/`**, even though `caldav_embed`
  creates and uses it (config, htpasswd, collections, child log) on first
  startup. The app fixes its own perms in the lifespan, but the installer's
  "no lazy permission surprises" promise is incomplete.
- systemd unit has `UMask=0077` and `WorkingDirectory=<repo>`, but nothing
  documents/tests that the embedded CalDAV runtime dir under the working
  directory stays writable (no `ReadOnlyPaths`/`ProtectSystem` today, so it
  works by luck of omission).

### Testing gaps
- Tested: pure decisions (template fill, env merge, unit rendering, retry,
  sudo prefix, piper atomic download, preserved-key contracts).
- Untested: `step_*` orchestration, resume/state, log writing, `.env` template
  vs `example.env` for most keys, `main()` sequencing, failure recovery.
- The suite is hermetic (no real installs), which is correct, but it means
  regressions in the orchestration are only found on a real machine.

## 3. UX options

### A. Hardened CLI with a default quick path
Keep the current prompt-based CLI, but: a one-screen summary with a single
"Install with defaults" quick path, `--resume`/state file, a timestamped log,
consistent degraded-vs-fatal policy, `argparse`, and better recovery hints.

- Pros: small diff, stdlib-only, works over SSH, keeps `--yes` for automation,
  all existing behaviour and tests survive.
- Cons: still terminal-bound; long prompts; no rich progress; a dropped SSH
  session still needs `--resume` (though that is now cheap).

### B. TUI (curses)
A full-screen wizard with panes per step, live progress and a log pane.

- Pros: nice on a local terminal, can show progress and log side by side.
- Cons: `curses` is awkward over dumb SSH/CI, untestable without a pty, a large
  amount of code for a once-per-install tool, and it does not help the
  laptop-driving-a-headless-server case at all.

### C. Local web wizard (`install.py --web`)
Serve a small wizard page from the stdlib `http.server` (installer stays
stdlib-only) bound to localhost, optionally reachable over an SSH tunnel from a
laptop. The page drives the *same* pure decision functions: choose backend,
model, voice, fill `.env`, run steps, stream the log, resume after failure.

- Pros: matches piSynapse's web-first nature; usable from a laptop against a
  headless Pi; forms are better than prompts for URLs/credentials; live log and
  resume are natural; the decision core is shared with A, so no fork in logic.
- Cons: needs a browser and a second process; must be secured (bind
  `127.0.0.1` by default, one-time token, no secrets in URLs/logs); more code
  than A; `http.server` is single-threaded unless a threaded server is used;
  still needs sudo interaction (must be explicit and visible).

### Recommendation

**A now, with C as the next layer.** A is the prerequisite either way: the web
wizard is only pleasant if the steps are resumable, logged, and expose a clean
decision/perform split. A also fixes the real pain (lost progress, no log,
inconsistent failure policy) with a small, reviewable, stdlib-only diff.
Once A is in place, C becomes a thin HTTP front-end over the same functions and
is the right long-term UX for headless installs. B is not recommended: high
cost, poor fit for SSH/automation, and no benefit over C for laptop-driven
installs.

## 4. What this change set does

Implemented on `feat/installer-v2` (the A direction, safely):

- Embedded-CalDAV keys (`CALDAV_EMBEDDED`, `CALDAV_HOST`, `CALDAV_PORT`) in the
  installer template, `example.env`, `preserved_keys`, and `caldav_data/` in
  `_ensure_data_dirs` (0700).
- A timestamped, 0600 install log under `install-logs/` (ANSI stripped; only
  helper output is teed, never raw `print`, so the one-time owner API key is
  not logged).
- A `.install-state.json` (0600, atomic) recording per-step status, with
  explicit resume policies per step, `--resume`/`--no-resume`, automatic resume
  in `--yes` mode, and recovery hints on failure.
- Hermetic tests for all of the above.

Not done here: the web wizard (C), argparse migration, and a redesign of the
LLM backend step.
