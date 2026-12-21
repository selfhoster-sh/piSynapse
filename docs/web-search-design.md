# Web search for piSynapse agents — design note

Status: implemented on `feat/web-search` (2026-12-20). This note records the research,
the measurements taken on the deployment host, the decisions and their reasons.

## 1. What the big agents do (survey)

| Product | Backend | What the model sees | Limits / controls |
|---|---|---|---|
| OpenAI (Responses `web_search`) | Hosted search index + page opening | `web_search_call` items (query, sources) + a message with inline `url_citation` annotations | `search_context_size` low/medium/high, `max_tool_calls`, domain allow/block lists (up to 100), `user_location`, `return_token_budget`, `external_web_access` |
| Anthropic Claude (`web_search`) | Hosted search | `server_tool_use` + `web_search_tool_result` blocks (url, title, page_age) + cited text with citations | `max_uses` per turn, `allowed_domains`/`blocked_domains`, `user_location`, error codes inside a 200 response (`max_uses_exceeded`, `too_many_requests`, ...) |
| Perplexity Search API | Hosted search | Ranked pages: title, URL, extracted snippet, dates | `max_results` 1-50, up to 5 queries per call, domain filter, language/country, recency |
| Gemini (grounding) | Google Search | Text with `url_citation` annotations + `google_search_call`/`google_search_result` steps | Billed per executed query, 1,500 RPD default paid tier |

Common shape: **the backend searches, the model never invents URLs, results are ranked pages
(title + URL + snippet), and the answer cites them**. Controls that recur everywhere: a per-turn
cap, a domain allow/block list, token-budget control over returned content, and errors carried
as data instead of crashing the turn.

### Follow-up handling (how the providers keep search context across turns)

- **OpenAI** replays conversation state: the `web_search_call` items and messages from a
  response are passed back as input (manually, with `previous_response_id`, or through the
  Conversations API), which is why a follow-up can still see what was searched.
- **Anthropic** returns search results with `encrypted_content` and requires the assistant
  blocks to be sent back unchanged in later turns - the API decrypts them to restore the
  results in the model's context.
- **Perplexity** is stateless by default (send the full conversation) or chains responses
  with `previous_response_id` / a `thread_id`; its Search API also accepts up to five query
  variants per call and recommends deduplicating by URL.
- **Gemini** keeps the grounding steps in the interaction history and replays function
  responses into the next turn.

The pattern: **previous tool output is replayed into the next turn, and the model rewrites
the query for any new search**. piSynapse's SQLite history stores only user/assistant text,
so the tool result is gone after the turn. The closest faithful emulation without a schema
change: route the follow-up back to the web group, re-run the last audited web query (a cache
hit within the TTL), select the parts relevant to the new question, inject them as an
explicitly untrusted block, and let the model issue a refined search on top. That is exactly
what `previous_web_context` does.

piSynapse is a small-model, self-hosted app with no hosted search account, so the useful
subset is: one `web_search` tool, capped results, capped total length, untrusted framing,
and a provider chain that works without any key.

## 2. Backend measurements on this host (2026-12-20, from the deployment server)

`curl` with a desktop UA, 10 s timeout, English and Turkish queries.

| Candidate | Key needed | Result | Latency | Turkish query | Verdict |
|---|---|---|---|---|---|
| DuckDuckGo HTML (`html.duckduckgo.com/html/`) | no | **HTTP 202 anti-bot challenge**, no result markup | 0.21-0.35 s | same challenge | primary keyless provider, but blocked from datacenter IPs (this host) |
| DuckDuckGo Lite (`lite.duckduckgo.com`) | no | same 202 challenge | 0.34 s | — | same engine, same verdict |
| Brave Search API | yes (`BRAVE_API_KEY`) | not tested — no key on this host | — | docs: `country`, `search_lang` | optional upgrade path |
| SearXNG public instances | no | `searx.be` 200 with "Too Many Requests" body; `priv.au` 429; `searxng.site` timeout; `search.bus-hit.me` DNS failure | 0.3-10 s | untested | public instances are unreliable; support a user-run instance |
| Tavily | yes | not tested — no key | — | — | documented, not implemented |
| Wikipedia / MediaWiki API | no | **HTTP 200, real results** | 0.34-0.45 s | `tr.wikipedia.org` works | reliable keyless fallback (encyclopedic only) |
| Bing HTML (extra probe) | no | HTTP 200, 10 results parsed | 0.23 s | mixed quality, 1 of 3 queries 0 results | **not** in the default chain: from this IP it served unrelated cached results ("who won euro 2024" → Outlook/YouTube); opt-in via `WEB_SEARCH_BACKEND=bing` |

Environment note: this server runs on a datacenter IP, which is exactly where DuckDuckGo's
anti-bot challenge fires. On a home LAN the same request normally returns real results,
so the keyless default still starts with DuckDuckGo and falls back automatically.

Measured follow-up (2026-12-21): Wikimedia's edge answered **HTTP/1.1 requests from this
host with 429** (`retry-after: 10`) while the **same URL over HTTP/2 returned 200** -
curl `--http1.1` vs `--http2` reproduces it, cookies do not change it. httpx speaks
HTTP/2 only with the `h2` package; that small pure-Python dependency was approved by the
user and added, so the web search client now negotiates h2 (`http2=True`) and the
fallback is no longer throttled by the HTTP version. Wikipedia's fuzzy full-text
ranking is also weak for mixed queries ("person of interest dizi hakkında bilgi"
returned unrelated TV shows), which is why the provider retries with a title prefix
and drops irrelevant hits instead of returning them confidently.

## 3. Decisions

1. **One tool, `web_search(query, max_results=5)`.** `max_results` is clamped to 1-8;
   the tool caps total output at ~4000 characters (about 1000 tokens) so a search can never
   eat the small model's context.
2. **Provider chain, keyless first.** `WEB_SEARCH_BACKEND=auto` (default) tries
   Brave (only when `BRAVE_API_KEY` is set) → SearXNG (only when `WEB_SEARCH_SEARXNG_URL`
   is set) → DuckDuckGo → Wikipedia. An explicit backend is tried first, then the
   chain continues, so a failing primary always degrades instead of erroring. Every
   attempt and downgrade is logged (provider, outcome, result count, ms).
3. **No new dependency.** The app already depends on `httpx`; DNS/IP checks use stdlib
   `socket`, `ipaddress`, `urllib.parse`. `install.py` stays stdlib-only (it only writes
   the new env keys into the template).
4. **Results are untrusted data.** The tool output is wrapped in an explicit
   `WEB RESULTS (UNTRUSTED...)` frame with a closing marker, HTML is stripped,
   invisible/format characters are removed, instruction-like patterns are neutralized,
   and spoofed frame markers inside content are rewritten. The model reads the results
   first; nothing is auto-fed back into the tool-call chain.
5. **Only backend-produced URLs are ever fetched.** Page enrichment (off by default via
   `WEB_SEARCH_FETCH_PAGES=0`) opens only URLs returned by the search provider, never a
   URL the model wrote.
6. **SSRF guard on every hop.** http/https only, hostname resolved and every address
   checked against loopback/private/link-local/reserved/metadata ranges, redirects
   followed manually (max 5) with the same check per hop, response size and content-type
   capped.
7. **Cache + rate limit.** In-memory TTL cache (default 300 s, 128 entries) and a per-user
   sliding-window limit (default 6 searches/minute). Both bounded.
8. **Audit.** The existing tool audit row records user, query, success and duration; the
   tool additionally logs a masked query preview, backend, result count and error. Queries
   are masked before logging, and a query that looks like it carries a secret is refused
   before any network call.
9. **Follow-ups keep the web context.** A looser follow-up ("hakkında daha detaylı bilgi")
   is routed to the web group only through deterministic session evidence (last executed
   tool group / history markers), and the previous web result is re-materialized and
   selected for the new question (see the follow-up section above). No new history schema.

## 4. Latency budget

- Whole tool call: 10 s (`WEB_SEARCH_TIMEOUT`, applied per provider request and as an
  overall cap).
- One provider request: ≤ 6 s; enrichment page fetch: ≤ 4 s each, concurrent, at most 3.
- Measured provider latency here: Wikipedia 0.34-0.45 s, Bing 0.23 s, DDG challenge 0.2-0.35 s.

## 5. Model tool-selection measurements (2026-12-20, Ollama, real tool schemas)

Method: the app's real `TOOLS` list (all 24 schemas) sent to `/api/chat` with
temperature 0, think off, 256-token output cap. 34 prompts: 19 web-search
requests (EN + TR) and 15 control prompts (weather, notes, tasks, calendar,
memory, email, datetime, plain chat). Scored on whether `web_search` was
called for a web request / not called for a control, plus the query text.

| Model | Correct | Avg latency | Notes |
|---|---|---|---|
| gemma4:e2b | 34/34 | 4.0 s | queries were faithful to the prompt; Turkish prompts produced Turkish queries |
| gemma4:e4b | 34/34 | 4.5 s warm (22 s incl. cold load) | same; cold load ~100-130 s per first call |

Observed (not web-related, pre-existing): "send an email to ali@example.com
saying hi" produced no tool call on both models, and one e2b run of a
calendar-create prompt answered without a tool. No control prompt produced a
spurious `web_search` call.

End-to-end through the running app (SSE, 11 prompts, e2b): 10/11 scenarios
passed after the prompt fix - every web prompt called `web_search`, and the
one miss ("saat kaç") answered the correct time from the prompt context
without `get_datetime`.

## 6. Sources

- OpenAI web search guide: https://platform.openai.com/docs/guides/tools-web-search
- Anthropic web search tool: https://docs.anthropic.com/en/docs/agents-and-tools/tool-use/web-search-tool
- Perplexity Search API: https://docs.perplexity.ai/api-reference/search-post
- Gemini grounding with Google Search: https://ai.google.dev/gemini-api/docs/grounding
- Brave Web Search API: https://api-dashboard.search.brave.com/app/documentation/web-search/get-started
- Tavily Search API: https://docs.tavily.com/documentation/api-reference/endpoint/search
- SearXNG Search API: https://docs.searxng.org/dev/search_api.html
- OWASP Top 10 for LLM Applications 2025 (LLM01 prompt injection, LLM02 sensitive
  information disclosure, LLM05 improper output handling, LLM06 excessive agency,
  LLM10 unbounded consumption): https://genai.owasp.org/llm-top-10/
- Simon Willison, "The lethal trifecta for AI agents": https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/
- MediaWiki API (`action=query&list=search`): https://www.mediawiki.org/wiki/API:Search
