# Aşama 2 — Tasks (non-stream parity + think-effort)

Status legend: `[ ]` todo, `[~]` in progress, `[x]` done, `[!]` blocked/needs decision.

> **Local recreation note (2026-12-15):** originally committed on the Pi (`12d2dee`, not pushed; Pi offline). Recreated locally from session records; step statuses preserved.

## Completed

- [x] **Step 1 — Research & documentation** (Pi commit `184eba1`; recreated locally 2026-12-15)
  - Research per item (current behavior, Gemma 4/LiteRT-piServe, industry practice, proposed direction).
  - Deliverables: `docs/asama2-parity-research.md`, `NOTES.md` entry (2026-11-19).
  - No product code changed.

## Aşama 2 parity items (1 madde = 1 commit + py_compile + tam pytest + behavior test + docs)

- [ ] **Madde 3 — Think-mode retry (leak recovery), non-stream parity/rule check**
  - Scope: `llm/chat.py` vs `llm/stream.py` (non-stream guarded by `iteration == 0`; stream round-conditioned). `llm/utils.py` leak detection as needed.
  - Actions:
    - [ ] Verify current behavior with targeted tests (leak on iteration 0 and, if reproducible, later iteration) against real stack assumptions/mocks.
    - [ ] Check Gemma 4 official docs + LiteRT/piServe thinking behavior; confirm whether iteration-scope difference is intentional/harmless.
    - [ ] Decide: minimal safe parity fix **or** document as intentional (no behavior change) with evidence.
    - [ ] If code changes: implement smallest safe fix, keep retry bounded/single-attempt, preserve `reasoning_effort`/cache-key semantics.
    - [ ] Run `py_compile` (touched modules) + full `pytest`; record observed model/runtime behavior.
    - [ ] Update docs/NOTES with outcome; commit separately.

- [ ] **Madde 2 — Truncation detection & recovery (final reply)**
  - Scope: `llm/stream.py`, `llm/chat.py` (and shared helpers if extracted), `litert_serve` finish_reason semantics as reference.
  - Known issues: stream retry appends note to last tool msg without anchoring partial assistant text (can re-truncate); detection narrow (`length` or dangling `N.`); non-stream only logs `length`.
  - Actions:
    - [ ] Design bounded, continuation-aware strategy (prefer `finish_reason/done_reason=="length"`; avoid noisy heuristics; distinguish final-text vs tool-call truncation).
    - [ ] Add/align non-stream handling (parity or safe fallback) without breaking tool-loop invariants.
    - [ ] Evaluate continuation anchoring / budget-context pressure; avoid "retry same thing" loops.
    - [ ] Targeted behavior tests (forced/real truncation cases) + `py_compile` + full `pytest`.
    - [ ] Document observed model behavior and limits; commit separately.

- [ ] **Madde 1 — Context overflow recovery (shrink + retry)**
  - Scope: `llm/stream.py` (`_is_context_overflow`, `_shrink_tool_responses`, overflow/empty-after-tool paths), `llm/chat.py` parity, proactive trim in `llm/payload.py`.
  - Known issues: uniform 600-char head cut loses signal; "same request + less evidence" risk; non-stream lacks runtime overflow/empty recovery.
  - Actions:
    - [ ] Design information-preserving compaction (e.g. head+tail/targeted reduction/prioritize recent relevant tool results) with bounded retry.
    - [ ] Preserve guard: parse/grammar failures must NOT be treated as overflow.
    - [ ] Add/align non-stream runtime handling with clear fallback on repeated failure.
    - [ ] Targeted behavior tests (overflow/empty-after-tool scenarios) + `py_compile` + full `pytest`.
    - [ ] Document observed model behavior; commit separately.

## Related / new request — LiteRT think-effort UI

- [ ] **Investigate & restore think-effort selection (if supported)**
  - Context: effort picker UI was disabled earlier (`static/ui.js`: `THINK_EFFORT_PICKER = false`, comment: litert 0.15 mapped enabled levels to same token budget, bug ref b/514760339; "backend chain already works" but split/caret markup + lv fill classes need restoring in `#think-wrap`).
  - Runtime evidence (2026-11-19, Pi): piServe uses litert-lm **0.19.2** and already maps per-level budgets via `ThinkingConfig(thinking_token_budget=...)` (minimal 256..xhigh 4096). `/v1/chat/completions` accepts `reasoning_effort`; live probes (`minimal`/`high`) returned thinking content successfully.
  - Actions:
    - [ ] Confirm practical per-level differentiation on current Gemma 4 E2B bundle (smoke test in running stack; note any model/bundle limits). **Blocked until the Pi/piServe is reachable again.**
    - [ ] Restore effort picker UI (split/caret in `static/web.html` and `static/app.html`, JS wiring/state, CSS lv classes) and enable `THINK_EFFORT_PICKER` if verified.
    - [ ] Verify settings/config alignment (`LLM_REASONING_EFFORT`, request payload path) and UX (slider/popover, persisted effort, think on/off behavior).
    - [ ] Test in web + app views as applicable; commit separately with notes on verification.

## Cross-cutting rules

- No architectural changes without explicit approval.
- 1 item = 1 commit; each includes rationale, behavior verification, and docs.
- Preserve bounded retries/caps, tool allowlists, mutation/confirmation safety, cache-key/epoch behavior.
- Do not conflate parse errors, truncation, and overflow.
- **Pi offline note (2026-12-15):** the Pi checkout is ahead of GitHub (`879de37..12d2dee` unpushed: backend stability pass, e2e closure, Aşama 2 docs). Local work proceeds on `879de37`; when the Pi is back, reconcile (merge or rebase) before continuing there, and never force-push over either side.
