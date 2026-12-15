# Aşama 2 — Tasks (non-stream parity + think-effort)

Status legend: `[ ]` todo, `[~]` in progress, `[x]` done, `[!]` blocked/needs decision.

> **Local recreation note (2026-12-15):** originally committed on the Pi (`12d2dee`, not pushed; Pi offline). Recreated locally from session records; step statuses preserved.

## Completed

- [x] **Step 1 — Research & documentation** (Pi commit `184eba1`; recreated locally 2026-12-15)
  - Research per item (current behavior, Gemma 4/LiteRT-piServe, industry practice, proposed direction).
  - Deliverables: `docs/asama2-parity-research.md`, `NOTES.md` entry (2026-11-19).
  - No product code changed.

## Aşama 2 parity items (1 madde = 1 commit + py_compile + tam pytest + behavior test + docs)

- [x] **Madde 3 — Think-mode retry (leak recovery), non-stream parity/rule check** — DONE 2026-12-15 (local commit; live-stack smoke pending Pi return)
  - Scope: `llm/chat.py` vs `llm/stream.py` (non-stream guarded by `iteration == 0`; stream round-conditioned). `llm/utils.py` leak detection as needed.
  - Decision: dropped the `iteration == 0` guard — round-conditioned parity with stream (finalize-round leaks previously reached the user as raw leak text; parity rule 2026-10-11). Bounded: each firing needs a fresh round, capped by `LLM_MAX_TOOL_ITERATIONS`; failed retry falls through unchanged.
  - Test: `test_think_retry_fires_on_later_round_leak` (litert+ollama) pins the exact call sequence; existing iteration-0/no-leak pins unchanged.
  - Validation: py_compile + ruff clean, full suite **1028 passed** (base 1026). Real-stack note (2026-12-15, laptop e4b/piServe): a full email tool turn produced structured tool_calls every round — no leak on e4b (leak-prone behavior is an e2b trait; unit tests pin the retry mechanics, e2b observation deferred to the Pi).

- [x] **Madde 2 — Truncation detection & recovery (final reply)** — DONE 2026-12-15 (local commit; e2b forced-length observation pending)
  - Decision: continuation-aware single retry in BOTH loops — partial answer anchored (assistant msg) + user-role `TRUNCATION_RETRY_NOTE`; still-truncated second round delivers partial+fragment. Detection unchanged (`length` primary, dangling-list heuristic secondary).
  - Stream redesign: old shape (note on last tool msg, partial discarded → duplicate regenerate) replaced; pure-chat truncation now recoverable (old guard required tool msgs).
  - Non-stream parity: was log-only; now same anchor+continue, reply accumulates partial+continuation.
  - Shared helpers moved to `llm/utils.py` (`TRUNCATION_RETRY_NOTE`, `_looks_truncated`).
  - Validation: py_compile + ruff clean; suite **1039 passed** (base 1033); 6 new tests (stream anchor/pure-chat/second-cut, chat parity/accumulate/no-retry). **Real-stack validation (2026-12-15, e4b + piServe):** forced 60-token cut → length detected (after the piServe cap-counting fix — litert exposed no stop reason, see NOTES) → anchor+continue fired → the model RESUMED the list correctly, no restart/duplication; seam shows a brief model apology (cosmetic, acceptable); second cut delivers what we have. e2b parity check deferred to the Pi.

- [x] **Madde 1 — Context overflow recovery (shrink + retry)** — DONE 2026-12-15 (local commit; real-stack validated on e4b)
  - Decision: information-preserving compaction in shared `llm/utils.py` — head(400)+tail(200) with an explicit elision marker; JSON-shaped results cut at element/key boundaries (first 8 + skip count), size-bounded; same 600-char trigger; parse-failure guard preserved.
  - Two REAL engine-side blockers found & fixed during validation: (1) litert overflow text lives in the HTTP 500 BODY — stream + non-stream now extract it so `_is_context_overflow` actually classifies; (2) an engine failure PERMANENTLY poisons piServe's cached conversation (later requests: INTERNAL "Task failed with state: 7") — piServe now evicts the session's conversation on engine failure so the retry rebuilds fresh.
  - Non-stream parity: overflow err → one shrink+retry; empty-after-tool → one shrink+retry; second empty → localized fallback.
  - Validation: py_compile + ruff clean; suite **1056 passed** (9 new tests, real httpx error shapes). Real-stack (e4b, 40k-char tool result → 10.7k tokens): overflow → shrink+evict → fresh conv → model read the compacted results and filled the send_email confirm card with the actual bill fields.
  - Open: e2b parity check at Pi reconciliation; proactive context-pressure warning is the backlog usage/gauge item.

## Related / new request — LiteRT think-effort UI

- [ ] **Backlog: token usage + context gauge (user, 2026-12-15)**
  - **Design READY (2026-12-15):** `docs/ui-usage-gauge-tasarim.md` — external research (SillyTavern/OpenWebUI/LM Studio/Dartmouth pattern) validated against code: USABLE=6144 (reserve is min(4096, ctx/4)=2048, not the research's 1024 assumption); CRITICAL FINDING — our summarizer triggers by MESSAGE COUNT (HISTORY_LIMIT 12 / batch 5), not token pressure, so the auto-summarize tier is v2 (token-aware trigger proposed as a separate backend improvement); exact counts available on BOTH backends (piServe Engine.tokenize / ollama prompt_eval_count — no estimates needed at turn end).
  - Implementation = SSE `context`/`summary` events + `GET /sessions/{id}/summary` (new endpoint, product change) + frontend JS → runs AFTER the frozen-JS redesign window (or explicitly coordinated).
  - UI ideas folded in: per-answer token count, context chip/ring, thinking-budget usage (bundle with think-effort picker restore), **rolling-summary visibility** (folded count + before/after tokens + sheet detail, privacy-safe: numbers never content), "tool result shortened" chip (Madde 1 compaction's UI face).
  - **User note:** also show what happens during ROLLING SUMMARY stages — what the summary kept/dropped and how much it changed (old vs new summary size/diff), so summarization is visible instead of silent.

- [ ] **Planned (user, 2026-12-15): experimental design variants — Apple-style + GNOME-style**
  - After the Material 3 Expressive redesign (branch `ui-material`, in progress), two more design-language skins will be tried on separate experimental branches — same semantic token architecture, different VALUES (shape/motion/color roles).
  - Goal: try all three, pick the favorite as the DEFAULT, keep the others user-selectable.
  - Glass note (user): glass mode is liked aesthetically, but the current default look is not the target — no action requested for now; its fate is a separate discussion.

- [ ] **Proposed (user idea, 2026-12-15): Liquid Glass skin for glass mode**
  - Direction: evolve the EXISTING glass-mode into a Liquid Glass skin (Apple-style specular edge highlights, layered translucency gradients, saturation-boosted backdrop blur, press morphing) instead of adding a new mode — the `ps_glass` toggle + body class stay exactly as-is (JS frozen), only the `body.glass-mode` CSS layer changes.
  - Feasibility: CSS-only approximation is possible today (backdrop-filter + layered gradients + inset specular shadows + transform/opacity press animations); true refraction (SVG feDisplacementMap) is rejected — too costly on Pi-class hardware.
  - Risks: backdrop-filter cost on low-end GPUs/CPU rendering (already true of current glass) — mitigate with small blur radii, `effects-lite` opt-out, `prefers-reduced-motion` static speculars, and a Pi-measured perf check before making it default-adjacent.
  - Sequence: after the M3 vs Apple/GNOME variant pick; as its own commit series on `ui-material` (or a `ui-liquid-glass` branch off it). Kept separate from the default tonal look by design.

- [ ] **Investigate & restore think-effort selection (if supported)**
  - Context: effort picker UI was disabled earlier (`static/ui.js`: `THINK_EFFORT_PICKER = false`, comment: litert 0.15 mapped enabled levels to same token budget, bug ref b/514760339; "backend chain already works" but split/caret markup + lv fill classes need restoring in `#think-wrap`).
  - Runtime evidence (2026-11-19, Pi): piServe uses litert-lm **0.19.2** and already maps per-level budgets via `ThinkingConfig(thinking_token_budget=...)` (minimal 256..xhigh 4096). `/v1/chat/completions` accepts `reasoning_effort`; live probes (`minimal`/`high`) returned thinking content successfully.
  - **Laptop evidence (2026-12-15, litert-lm 0.20.1 + e4b):** per-level budgets CONFIRMED enforced — hard-prompt staircase: reasoning 1286/2433/4717/6635 chars for low/medium/high/xhigh (≈ exact 512/1024/2048/4096-token caps, forced close mid-sentence at cap, then answer). The 0.15 "all same budget" bug is fixed upstream. Decision (user): the Pi will be UPGRADED to litert-lm >= 0.20 — the piServe tool-result fix (see NOTES 2026-12-15) is a pre-upgrade requirement.
  - Remaining before UI restore: Pi upgrade + quick e2b staircase confirm; then enable `THINK_EFFORT_PICKER` + restore split/caret markup.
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
