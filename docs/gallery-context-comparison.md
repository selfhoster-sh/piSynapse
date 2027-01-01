# AI Edge Gallery vs piSynapse: context handling, tokenizer and tool loop

Source read: `google-ai-edge/gallery` @ 8f9a716 (2026-12-17, Android, Kotlin,
LiteRT-LM 0.21.0 + mcp-kotlin-sdk 0.8.0) and piSynapse at 67ea838. This note
records how each side keeps a long conversation inside the context window and
where the work lives (native engine vs application code).

## 1. Where the work lives

| | AI Edge Gallery | piSynapse |
|---|---|---|
| Runtime | LiteRT-LM Kotlin SDK in-process (`Engine` -> `Conversation`) | HTTP: piServe (LiteRT-LM inside) / Ollama / Groq |
| Tool loop | Native `Conversation.sendMessage` with `automaticToolCalling=true`: engine renders the chat template, parses tool calls, calls `ToolManager`, feeds results back, repeats up to `RECURRING_TOOL_CALL_LIMIT=25` | Application loop in `llm/stream.py`: up to `LLM_MAX_TOOL_ITERATIONS=5` rounds; app sends OpenAI-style `tools`, parses streamed `tool_calls`/leaked text calls, executes, appends results |
| Tool schema | Kotlin `@Tool`/`@ToolParam` annotations on functions (`ToolDefinition : ToolSet`), registered as native `ToolProvider`s; optional constrained decoding (`enableConversationConstrainedDecoding`) | Hand-written JSON schemas (24 tools) sent in each request (`tools_tokens = len(json)//4`); piServe wraps them as `RawSchemaTool` with `automatic_tool_calling=False`, so piSynapse still executes the loop |
| Conversation state | Lives in the `Conversation` object (native KV cache) for the session | Lives in SQLite (`conversations`); each request rebuilds a message list. piServe optionally keeps a per-session native conversation cache (LRU 2, fingerprint-keyed) |
| Recovery nets | Native loop limit + UI "token limit reached" banner; compaction fallbacks (summary -> truncation) | App-level: think-mode retry, leaked tool-call recovery, context-overflow shrink, truncation continuation retry, rate-limit retry, no-tools nudge, post-tool continuation reminder |

piServe sets `automatic_tool_calling=False` and `RawSchemaTool.execute()`
raises, so LiteRT's second tool loop is not used even on the LiteRT backend:
the only loop is piSynapse's. LiteRT's LLGuidance constrained tool-call
decoding (0.21.0 default) is therefore not enabled on this path; the schema
is advisory for piSynapse, whereas Gallery's `ToolProvider` tools can use it.

## 2. Tokenizer / token counting

**Gallery (LiteRT native):**
- `Conversation.getTokenCount()` returns the exact number of tokens in the
  live KV cache (prefill + decode) - the primary trigger for compaction and
  the live metrics bar.
- `countTokens(model, text)` / `countInputTokens(model, input)` exist in the
  helper interface, but the LiteRT implementation returns null; only the
  AICore (Gemini Nano) helper implements them.
- Pre-flight estimates (truncation when the conversation is not prefilled):
  `ceil(chars/4) + 8` per message, `64` tokens per tool, `chars/4` for the
  system instruction.

**piSynapse:**
- piServe counts prompt tokens with the model's own tokenizer:
  `len(engine.tokenize(fragment))` per content fragment + an approximate `+4`
  per message for template/role overhead (`_prompt_tokens`); completion tokens
  are `len(engine.tokenize(text))`. Not the KV-cache count - it counts the
  request message list, which is the right pressure signal even when a cached
  conversation is reused.
- Ollama: `prompt_eval_count` / `eval_count` from the server.
- Groq: `usage.prompt_tokens` / `completion_tokens` from the API; the context
  window comes from `/models` (131k for gpt-oss).
- Pre-flight trimming in `llm/payload.py:trim_messages_for_context` is
  heuristic: `chars/4`, 850 tokens per image/audio, tool schemas `json//4`.
- The per-IP/user token limiter (`main.estimate_tokens`) uses UTF-8 bytes / 3.

## 3. Context compaction

### Gallery: two compactors with a fallback chain

- Toggle: "Automatically compress context" (`Config.isContextCompactEnabled`);
  primary `SummarizationContextCompactor`, fallback `TruncationContextCompactor`.
- Trigger after each turn (`LoopTerminated`): `isTokenLimitReached()` =
  `getTokenCount() > 0.75 * MAX_TOKENS` (per-model `maxTokens`, e.g. 4000/4096,
  fallback default 1024). If auto-compact is off -> token-limit banner with
  "Compress and continue".
- **Summarization** (`>75%`):
  - `tokensLeft = maxTokens - currentTokens`; needs `>= 128` (64 prompt
    overhead + 64 output minimum) or it fails.
  - `availableSummaryTokens = min(tokensLeft - 64, 1350)`;
    `wordLimit = clamp(availableSummaryTokens * 0.75, 50, 1000)`.
  - Sends the summary prompt to the SAME live conversation (uses its KV
    cache), then resets it with a new conversation seeded with
    `user("Here is a summary of our past conversation...")` +
    `model(summaryText)`. No summary is stored in the DB schema separately.
- **Truncation** (primary returns NOT_NEEDED for an un-prefilled session, or
  FAILED -> forced fallback):
  - Threshold `>0.90 * MAX_TOKENS`; target budget `0.50 * MAX_TOKENS` minus
    estimated system + tool overhead.
  - Walks persisted seeded messages from newest to oldest, keeps those that
    fit (chars/4 + 8), drops trailing pending user messages and leading
    non-user messages, then resets the conversation with what remains.
  - The old messages stay in the chat history for display; the divider
    reports `compactedCharCount`.

### piSynapse: rolling summary in the system prompt + per-request trimming

- **Summary** lives in SQLite (`sessions.summary` + `summarized_until`),
  generated out-of-band by `summarize_conversation` (separate non-stream LLM
  call, `SUMMARY_SYSTEM_PROMPT`, previous summary + new messages; 500 output
  tokens on LiteRT/Ollama, 900 on Groq to leave room for gpt-oss low-effort
  reasoning). It is injected into the system prompt (`prompt.py`) inside a
  budget of 40% of the context window.
- Trigger (`_update_summary`, background task after each reply):
  - Normal ladder: every `HISTORY_LIMIT` (12) messages, batch of
    `SUMMARY_BATCH_SIZE` (5), early trigger 6 (so the kept window stays 12).
  - Pressure mode: if the last turn's exact `prompt_tokens >= (ctx - reserve)
    * SUMMARY_TOKEN_TRIGGER_PCT/100` (75%), fold every turn keeping only 6
    messages verbatim (catches "few messages, huge tool output").
- **Trimming** (`trim_messages_for_context`, every request):
  - `fixed = system + tool schemas`; `reserve = min(output_cap, max(128, ctx/4))`.
  - Keeps the system message, the mandatory current turn (from the last user
    message: user + in-flight tool round-trips) and as much of the older
    history as fits; an assistant+tool_calls message is kept only together
    with its immediate tool results (no split triples).
  - History given to this step is already limited to `HISTORY_LIMIT` (12)
    messages; older ones are represented by the summary.
- **In-turn overflow**: on an overflow error piSynapse shrinks tool responses
  (`_shrink_tool_responses`) and retries; a truncated answer is retried with
  the partial answer anchored; LiteRT/Ollama backends also get a
  post-tool continuation reminder.

### Key differences

1. Gallery compacts by resetting the native KV cache (summary or kept
   messages are re-prefilled); piSynapse keeps the DB history and chooses what
   to send each turn (for Groq/Ollama stateless HTTP, and piServe builds or
   reuses a conversation per request).
2. Gallery's summary is monotonous (same model, same conversation, one
   prompt, no previous-summary merge); piSynapse's is incremental and
   persisted, so the UI can show it and the summary survives restarts.
3. Gallery can trust `getTokenCount()` as the KV-cache truth; piSynapse has to
   normalise three providers (piServe tokenizer + template guess, Ollama
   counters, Groq usage). On the LiteRT path piServe's count is per-message
   tokenization with approximated template overhead, not the KV count.
4. Both use the same pre-flight heuristic for trimming (chars/4).
5. Gallery falls back to truncation when summarization cannot run; piSynapse
   keeps the old summary and the trimmer still caps the prompt, plus in-turn
   overflow recovery.
6. Tool loops: Gallery delegates loop, schema constrained decoding and
   execution dispatch to LiteRT native APIs (up to 25 rounds); piSynapse
   implements the loop itself (5 rounds) on top of three HTTP backends and
   adds tool-group selection, confirmation gates and security framing.

## 4. Observation from the side-by-side (fixed 2027-01-01, 67ea838)

Comparing the compaction paths surfaced that piSynapse's
`summarize_conversation` only branched on `litert` vs `else` (Ollama URL +
`options.num_predict`). With `LLM_BACKEND=groq` the summary request went to
the Ollama endpoint with an OpenAI-shaped payload and failed silently,
leaving the rolling summary frozen. It now uses Groq's OpenAI-compatible
endpoint with bearer auth and a 900-token cap; tests cover URL, auth, payload
and failure fallback.
