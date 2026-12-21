# piSynapse positioning analysis (2026-12)

> Purpose: decide, on evidence rather than mood, whether piSynapse has a user base
> worth pursuing. Part 1 of 2; the discovery plan is in `docs/discovery-plan.md`.
> Every number below was read on 2026-12-21 from the sources named inline.

## 1. How people actually use tools like Open WebUI

Summaries of public accounts (GILD Intelligence's survey of 42 sources, Oct 2026)
and vendor docs agree on three clusters:

- **Individuals with local models.** Ollama or llama.cpp behind a
  ChatGPT-like interface: accounts, history, model switching, document chat
  (RAG), web search through SearXNG. The motive is privacy plus "one UI for all
  my models".
- **Homelab and family setups.** One always-on box serving phones and laptops,
  e.g. a family of four on a Mac mini with a tutor preset, or Qwen on a gaming
  PC reached from an iPhone over Tailscale.
- **Small companies and teams.** Internal chat on their own hardware, with
  SSO/RBAC and audit logs, because regulated or confidential data cannot leave.

The same survey found the work is not always joyful: of 74 public accounts,
15 were positive, 11 mixed and 48 negative. Complaints are about upgrade
regressions, memory growth during multi-step tool calling, and the license -
not about the core idea.

## 2. Market map (2026-12)

| Tier | Players | Scale (2026-12) | What they win on |
|---|---|---|---|
| Chat platforms | Open WebUI, Dify, LobeHub, AnythingLLM, LibreChat, Jan, Cherry Studio, Chatbox, big-AGI, Onyx, RAGFlow | Open WebUI ~161k stars, Dify ~163k, LobeHub ~87k, AnythingLLM ~69k | ecosystem, RAG breadth, team features, MCP, plugins |
| Agent runtimes | OpenClaw and its products (Micelclaw), Hermes | OpenClaw is the traffic leader of the category | autonomy, integrations, brand |
| Personal assistants (piSynapse's real niche) | ERI, Janus, Meru, Fungo, ryoaa, AIfred, Khoj | mostly 100s-10k stars | memory + mail/calendar connectors + approval gating + phone apps |

Traffic is concentrated: the five most visited self-hosted agent sites take
91.7% of visits (RankDude, Oct 2026), and even Open WebUI's Google traffic is
down ~49% YoY while its name searches are up 195% - fame and traffic are
different things.

## 3. What every serious player in the niche already has

Comparing READMEs (2026-12): Docker Compose first, screenshots and a live demo,
connectors to Google/IMAP/CalDAV, MCP support, a mobile app or installable PWA,
an approval model for risky tools ("ask before send/write"), and a memory
browser. These are table stakes now, not differentiators.

## 4. Where piSynapse actually differs

Honest strengths (verified in this repo):

- **Embedded CalDAV server** (Radicale child process) with phone sync, plus
  VJOURNAL notes - most competitors *consume* CalDAV; piSynapse *is* the server.
- **Local-first stores** (notes, tasks, calendar) with REST + live SSE, not a
  chat UI bolted onto an external knowledge base.
- **Runs on CPU-only, low-RAM hardware** (validated on a Pi 5 and an 8 vCPU /
  16 GB VDS) - most rivals assume a GPU for anything pleasant.
- **One Python installer** with no cloud account, no telemetry, GPL-3.0.
- **Turkish and English** UI from day one.

Honest weaknesses:

- Distribution: 3 stars, 0 forks, no Docker image, no demo, no community.
  The install is an interactive CLI; the README has no working screenshots
  (the capture tooling in the dev environment is broken).
- No MCP ecosystem, no team features, no mobile app (PWA only), and answer
  quality is capped by small CPU-served models (~6-10 tok/s).
- The web-search implementation still depends on scraping providers that can
  rate-limit a datacenter IP.

## 5. Three possible positionings

| Option | Pitch | Pros | Cons |
|---|---|---|---|
| A. Low-resource assistant | "A real personal AI assistant on a Pi 5 or a 10 EUR VDS" | unique, provable, matches piSynapse's history | tiny audience, performance is still slow |
| B. Calendar-first assistant | "Your calendar, notes and tasks with an AI that already knows them - and your phone syncs to it" | embedded CalDAV is a real moat, clear job | competes with Nextcloud AIO + Open WebUI combos |
| C. Turkish-first | "Self-hosted AI assistant in Turkish, from UI to docs" | little competition, real need | small market, local models are weak in Turkish |

My read: **B is the wedge, A is the proof, C is the accent.** A generic chat
frontend is hopeless (section 2); but "the assistant that is also your
calendar/notes server, on cheap hardware" is a specific promise few make.

## 6. The real bottleneck

Across every source read for this note, adoption fails on friction, not
features: setup research, terminal-only installs, maintenance becoming a second
job, and "unpaid sysadmin" fatigue. piSynapse's bottleneck is therefore not
another tool - it is a five-minute first-run experience (Docker image, demo,
screenshots) plus a reason to trust the project. That is what the discovery
plan tests.
