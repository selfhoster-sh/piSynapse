# Aşama 2 — Non-stream parity research (2026-11-19)

Research-first notes for the three non-stream parity gaps. No product code changed in this document; it records current behavior, model/runtime constraints, external references, and candidate approaches to validate before implementation.

> **Local recreation note (2026-12-15):** originally written against the Pi checkout (`~/piSynapse/main @ 26a5251`, commit `184eba1`, not pushed). The Pi is offline, so this file was recreated locally from session records. The parity-relevant code (`llm/chat.py` think-mode retry guard at `iteration == 0`; `llm/stream.py` overflow/truncation safety nets) was verified byte-equivalent in purpose at the local/GitHub base `879de37`.

## Scope and baseline

- Research baseline: Pi checkout `~/piSynapse/main @ 26a5251` (e2e debt closed, 40/40; settings 9/9; pytest 1052).
- Runtime stack: Gemma 4 E2B (`LLM_MODEL=gemma4-e2b`, `LLM_BACKEND=litert`) served by piServe (`litert_serve/server.py`, OpenAI-compatible, LiteRT-LM engine). `LLM_NUM_CTX` defaults to 8192; piServe advertises/uses `max_num_tokens` up to 8192 in shipped config.
- Relevant modules: `llm/stream.py` (SSE/tool loop, recovery nets), `llm/chat.py` (non-stream tool loop), `llm/payload.py` (payload build, trimming, cache key), `llm/utils.py` (leak detection/cleanup, helpers), `litert_serve/server.py` (finish_reason normalization, thinking config, conversation cache).

---

## Madde 3 — Think-mode retry (leaked tool-call recovery)

### Current behavior (code)

**Non-stream (`llm/chat.py`, tool loop):**
- After each LLM response, if there are no `tool_calls`, the code may do a unified think-mode retry when **all** hold: `not think`, `use_tools`, `iteration == 0`, and `_check_tool_leak(raw_content)` is true.
- Retry rebuilds full messages, calls the model once with `use_think=True` and the original `reasoning_effort`, preserves `session_cache_key`. If recovered tool calls appear, it swaps in `tc2/msg2/resp2` and continues normal execution.
- Guard is **iteration 0 only**. Later iterations with a leaked tool-call pattern do not get this retry.

**Stream (`llm/stream.py`):**
- During streaming it suppresses output on leak/hatch signals; after the round, if no `tool_calls_acc`, `not think`, `use_tools`, and `_check_tool_leak(full_text)`, it performs a non-stream think-mode retry POST (once inline) with `think=True` and preserved `reasoning_effort`.
- There is **no explicit `iteration == 0` guard** on this recovery; it can run in any iteration where the condition is met. If not recovered, it falls through to leaked-call parsing/recovery (when `use_tools`) or terminal truncation/emit logic.
- Stream also has additional mid-stream hatch/escalation behavior for pure-chat/tool-needing cases that non-stream mirrors only partially; parity scope here is the leaked-tool-call think-mode recovery rule.

**Observation:** parity is not identical. Non-stream restricts think-mode recovery to the first iteration; stream ties it to "leak detected this round" regardless of iteration index (with other round-local guards). Both are bounded (single retry attempt per trigger) rather than looping.

### Model/runtime facts (Gemma 4 + LiteRT/piServe)

- Gemma 4 thinking is exposed via a control token / template behavior (e.g. `<|think|>` / `enable_thinking` in Transformers chat templates). Thinking can improve reasoning but is extra compute/tokens; multi-turn guidance recommends stripping prior thoughts from history to avoid context bloat (Gemma docs: thinking/reasoning capability).
- Gemma 4 E2B/E4B are post-trained for tool calling; in practice small models may emit tool-call-like text in the content channel instead of structured tool calls (the codebase already treats this as "tool leak" and has text-level recovery/parsing such as `parse_leaked_tool_call`).
- piServe maps request `reasoning_effort` (and `think`) to LiteRT-LM `ThinkingConfig(enable_thinking=..., thinking_token_budget=...)` with effort-to-budget mapping (`REASONING_BUDGET`). So think-mode retry means "re-ask with thinking enabled and a budget", not merely a prompt change.
- Leaked/malformed native tool-call syntax is a known failure mode in this stack (see NOTES Known Limitations: doubled-brace/malformed parse failures, server-side parse errors). A stronger reasoning pass can help the model emit valid structured calls, but it is not guaranteed.

### Industry / common practice

- **Bounded recovery:** format/structure failures (invalid JSON, leaked tool syntax, missing required tool call) are commonly handled with 1 retry, often with a stronger hint/mode (e.g. "respond with a tool call", JSON/schema mode, or higher-reasoning pass). Unbounded retries risk loops and latency/cost.
- **Escalate only when needed:** enabling chain-of-thought/thinking by default increases latency and token use; escalating on detected failure is a typical cost/quality tradeoff. First-token/first-turn failures are common, but malformed outputs can also appear after tool results in multi-turn loops.
- **Deterministic parsing before re-asking:** when the "call" is fully present in text, parsing/executing it (as stream/non-stream already attempt in places) is cheaper than a model re-generation; think-mode retry is appropriate when parsing cannot recover a valid structured call.

### Assessment and recommendation (Madde 3)

> **Outcome (2026-12-15, local base `879de37`):** option (a) implemented — the `iteration == 0` guard was dropped from `llm/chat.py`, making both paths round-conditioned. Driving evidence: a finalize-round leak previously returned RAW leak text to the user (non-stream has no leak stripping on the yield path), and the standing LLM backend parity rule (2026-10-11) requires non-stream not to lag stream recovery. Boundedness preserved (fresh-round requirement + LLM_MAX_TOOL_ITERATIONS cap). Validated by a new parametrized sequence-pinning test; full suite green. Live-stack smoke deferred (Pi offline).

- **Keep bounded:** any think-mode retry must remain single-attempt per trigger (no loops). Preserve `reasoning_effort`/budget semantics as today.
- **Parity/rule to clarify:** non-stream `iteration == 0` means leaks in later iterations (e.g. after a tool result) are not retried with thinking, unlike stream. This is a plausible intentional guard (avoid extra cost mid-loop) but it is a real behavior difference. Proposed direction: *make the guard explicit and consistent by policy* — either (a) allow a single think-mode recovery attempt on any iteration when `not think && use_tools && leak` but ensure it cannot repeat infinitely (e.g. per-iteration/one-shot marker), or (b) keep iteration-0-only but document it as intentional if tests show later-iteration leaks are rare/unhelpful. **Do not change blindly:** verify with targeted behavior tests on the actual model/backend before committing code.
- **User note reflected:** "madde 3 gerçekten işe yarıyor" — prefer minimal/no-op change unless parity fix is clearly beneficial and tested. Research supports that the current pattern (detect leak → one thinking retry) is reasonable; the open question is iteration scope parity.

---

## Madde 2 — Truncation detection and recovery (final reply)

### Current behavior (code)

**Stream (`llm/stream.py`):**
- Tracks `done_reason` from the stream (`"length"` normalized by piServe when generation hits token/length limits).
- `_looks_truncated(text)` returns true only when the last non-empty line matches a dangling ordered-list marker: `^\d+\.\s*$` (e.g. reply ends with `4.`). Very narrow heuristic.
- In the terminal (no tool calls) path: `truncated = done_reason == "length" or _looks_truncated(full_text or buf)`. If truncated, not yet retried, and `current_msgs` non-empty, it appends `TRUNCATION_RETRY_NOTE` to the **last tool message** in `current_msgs`, sets `truncation_retried=True`, and `continue`s to regenerate a new round. It also disables tools for subsequent rounds once retried (`if truncation_retried or final_nudge_used: use_tools=False`).
- **Important:** the partially generated assistant text (`full_text`/`buf`) is not appended to conversation state before retry. The retry is a fresh generation with the same context plus an instruction note on a tool result — i.e. "answer again, but complete it", not a deterministic continuation of the exact cut suffix. If there is no tool message to attach the note to, the note is effectively not injected.
- Truncation handling is in the final-answer branch; tool-call-producing rounds that hit length are not handled by this "continue the answer" path.

**Non-stream (`llm/chat.py`):**
- Logs a warning when `resp_json.get("done_reason") == "length"` but does **not** retry, does **not** apply `_looks_truncated`, and returns the (possibly cut) content as-is.

**Observation:** detection and recovery are asymmetric and incomplete. Stream has a one-shot best-effort recovery; non-stream has none.

### Why "retry again" can keep truncating

- `finish_reason == "length"` means the model hit an output/token limit (or equivalent stop). Regenerating with the same effective budget/context often hits the same limit again.
- Without feeding back the partial assistant output as a continuation anchor, the model may restart or re-enumerate and still run out of budget.
- Context pressure matters: long tool outputs/history leave less room; trimming/shrinking helps, but blind retry does not change `max_tokens`/`num_predict` or the content size.
- Heuristic-only detection misses common truncation shapes (mid-sentence, mid-code-block, mid-table, unbalanced fences/quotes), while `length` can be a strong signal even when text "looks" complete.

### Model/runtime facts

- piServe normalizes engine stop reasons to OpenAI-style `finish_reason` and maps length-like reasons (`length`, `max_tokens`, `token_limit`, `truncated`) to `"length"` (`_TRUNCATION_REASONS` / `_finish_reason`). So `done_reason/finish_reason == "length"` is the primary server signal.
- Output budgets are constrained by request/config (`max_tokens`/`max_completion_tokens` on litert, `num_predict` on ollama) and model/server limits (`max_num_tokens` context ceiling 8192). Simply retrying without adjusting budget/context/continuation strategy may not converge.

### Industry / common practice

- **Treat `length` as incomplete:** providers document that `finish_reason=length` (or equivalent) means generation was cut off; callers should detect and handle it.
- **Continuation strategies:** (a) append the partial assistant message and ask the model to continue (provider-specific support varies), (b) increase max output tokens if possible, (c) ask for a shorter or chunked response, (d) stream-continue protocols where supported. A plain "retry the same request" is often insufficient.
- **Separate failure classes:** truncated *final text* vs truncated *tool call / structured output* require different handling. Tool-call truncation usually needs repair/retry of the call, not "continue the prose".
- **Detection:** prefer explicit stop/finish reason; heuristics can supplement but should be conservative and tested (avoid false positives on legitimately short endings).

### Assessment and recommendation (Madde 2)

> **Outcome (2026-12-15, local base + Aşama 2 item 2 commit):** implemented the continuation-aware design. Both loops now anchor the PARTIAL answer into the conversation (assistant message) + a user-role continuation note, replacing the stream's blind regenerate (which re-cut at the same point and streamed a duplicate answer) and giving non-stream its first truncation handling beyond logging. Single retry, tools off on the continuation round, still-truncated second round delivers partial+fragment (never loops). Detection stays conservative (`length` + dangling-list heuristic). 6 new tests; suite 1039. Pending: forced-length observation on real e2b (Ollama pull in progress) to confirm Gemma 4 E2B resumes rather than restarts.

- **Detection should be strengthened but careful:** rely on `finish_reason/done_reason == "length"` as the primary signal. Broaden text heuristics only with high-precision checks (e.g. obvious incompleteness) to avoid needless retries; current dangling-list-only heuristic is too narrow but adding noisy heuristics risks regressions.
- **Single blind retry is weak:** current stream retry does not anchor on partial text and may repeat truncation. Candidate improvements to evaluate: include partial assistant content in a continuation-aware follow-up (if backend semantics allow), reduce pressure (tighter prompt/tool output), and/or cap retries (1) with a clear user-facing fallback when still truncated.
- **Non-stream parity:** add explicit handling for `length` (at least parity with stream's bounded recovery policy, or a safe fallback message) instead of only logging — but design must be validated because non-stream control flow differs.
- **Proposed direction:** implement a bounded, continuation-aware strategy (not "retry same thing") behind clear conditions; measure on real truncation cases. This is the riskiest of the three to "just enable" because behavior depends on model/budget.

---

## Madde 1 — Context overflow recovery (shrink + retry)

### Current behavior (code)

**Stream (`llm/stream.py`):**
- `_is_context_overflow(err)` matches error strings like "too long", "context length", "context window", "exceeding the maximum", "token ids are" but explicitly excludes `"failed to parse tool calls"` (to avoid mis-treating parse/grammar failures as overflow).
- On overflow exception during streaming (and once per turn): sets `overflow_retried`, calls `_shrink_tool_responses(current_msgs)` which truncates **every** tool message longer than 600 chars to `content[:600] + "\n[content truncated]"`, emits `gen_retry` reason `overflow`, and retries.
- On empty generation after a tool call (no text/reasoning/tool_calls) with `current_msgs` present: same shrink+retry once with reason `empty`; if it happens again, returns a user-facing context-too-long error.
- Shrink is coarse (uniform head cut, fixed 600 chars, all large tool results) and single-shot.

**Non-stream (`llm/chat.py`):**
- Proactively trims history via `trim_messages_for_context(...)` each iteration (like stream request building), but has **no** exception-path overflow classification, no `_shrink_tool_responses`, and no retry on overflow/empty-after-tool. Request failures generally surface as an LLM error reply.

**Observation:** stream has a pragmatic safety net; non-stream lacks the runtime overflow/empty-after-tool recovery net.

### Why shrink+retry is questionable

- **Information loss:** tool results often contain the decisive fields near the middle/end; a blind 600-char head cut can remove the answer, causing a second response that is ungrounded or incomplete even if it fits.
- **Same request, less evidence:** the user intent is unchanged but the model sees degraded observations; this can increase hallucination risk or force refusal.
- **May not resolve overflow:** if the overflow is driven by system prompt/tools/history rather than tool outputs, shrinking tool messages may be insufficient; conversely, aggressive shrink may be unnecessary.
- **Detection ambiguity:** string-matching errors is backend/version sensitive; empty generations can have causes other than overflow (addressed partially by one retry heuristic).

### Proactive vs reactive context control already present

- `trim_messages_for_context` drops oldest history first while preserving system + current turn and keeping tool-call/result triples atomic. This is the right first line of defense but cannot see server-side tokenization/KV realities perfectly and runs before the next request, not as a reaction to a specific overflow error payload.

### Industry / common practice

- **Tiered strategies:** (1) reduce prompt/history (drop oldest, sliding window), (2) reduce/compact tool outputs (select fields, head+tail, summarize), (3) reduce generation budget, (4) fall back with a clear error. Prefer preserving salient information over uniform truncation.
- **Tool-output management:** large observations are a primary driver of overflow in agent loops; keeping a short summary + reference, or structured extraction, is often more reliable than hard character cuts.
- **Graceful degradation:** if recovery cannot guarantee correctness, return an explicit "context too large / please narrow request" style outcome rather than guessing from truncated evidence.

### Assessment and recommendation (Madde 1)

> **Outcome (2026-12-15, Aşama 2 item 1 commit):** implemented the information-preserving design. Compaction is now shared in `llm/utils.py` (head+tail with an explicit elision marker; JSON results cut at element/key boundaries; parse-failure guard intact; 600-char trigger unchanged). Validation on the real stack exposed TWO engine-side blockers that had kept the whole net dead on litert — the overflow text lives in the HTTP body (now extracted in both paths) and an engine failure permanently poisons piServe's cached conversation (piServe now evicts it). Non-stream gained full parity (overflow retry, empty-after-tool, fallback). Real-model proof: the model read the compacted results and filled the confirm card with the actual bill fields.

- **Keep a safety net, but improve fidelity:** shrinking is a reasonable last-resort lever, but the policy should aim to retain useful signal (e.g. head+tail, prioritize most recent/relevant tool results, or smaller targeted reductions) rather than uniform 600-char head truncation of all tool messages. Any change must be measured against real overflow cases.
- **Bound retries:** single retry is fine to avoid loops; on repeated failure prefer a clear, user-safe error/fallback over repeated degradation.
- **Non-stream parity:** consider adding equivalent bounded overflow/empty-after-tool handling, aligned with stream semantics and error classification, but validate carefully (non-stream surfaces errors differently today).
- **Proposed direction:** treat this as "budget recovery with minimal information loss" — evaluate smarter compaction and only then adjust retry policy. Do not assume "shrink and resend same request" is sufficient.

---

## Cross-cutting notes for implementation phase

- **One item = one commit**, each with research-backed rationale, targeted behavior tests, full `py_compile` + full `pytest` (and e2e/settings as relevant), and documentation of observed model behavior.
- **Do not conflate error classes:** LiteRT parse/grammar failures are not context overflow (existing guard in stream must be preserved). Tool-call truncation/corruption is different from final-answer truncation.
- **Preserve invariants:** bounded retries/caps, tool allowlists, mutation/confirmation safety, and session cache-key/epoch behavior.
- **Validate on the real stack:** Gemma 4 E2B via piServe/LiteRT has specific quirks (thinking budgets, tool-call formatting/leaks, finish reasons); synthetic expectations should be confirmed against actual responses.

## Suggested execution order (reaffirmed)

1. **Madde 3** — clarify parity rule (iteration scope) against official behavior and current stream logic; prefer minimal change if behavior is already correct, otherwise smallest safe fix + tests + docs.
2. **Madde 2** — design continuation-aware, bounded truncation handling (detection + recovery) and add non-stream parity; validate on forced/real truncation cases.
3. **Madde 1** — improve overflow compaction/retry policy (information-preserving) and add non-stream parity; validate on real overflow scenarios.

## Primary sources consulted

- Repository code: `llm/stream.py`, `llm/chat.py`, `llm/payload.py`, `llm/utils.py`, `litert_serve/server.py`, `config.py`, `NOTES.md`.
- Gemma docs (Google): Gemma 4 reasoning/thinking capability, function/tool calling capability pages on `ai.google.dev` / `gemma.ai` (thinking control tokens/`enable_thinking`, thought stripping in multi-turn, tool calling post-training and tool-call flow). Model overview referenced for Gemma 4 E2B/E4B.
- LiteLLM/OpenAI-compatible conventions (general reference): `finish_reason="length"` indicates token/length limit reached and content may be cut off.
- General agent practice (synthesis): bounded retry on format failure, continuation strategies for length-limited outputs, and tiered context management (trim/summarize/compact tool outputs) to mitigate overflow without unbounded loops.

(External web pages were consulted for documentation patterns; exact behavior in piSynapse must be validated against the local Gemma 4 E2B + piServe runtime.)
