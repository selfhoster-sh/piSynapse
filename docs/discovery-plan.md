# piSynapse discovery plan (2 weeks)

> Goal: decide with evidence whether to invest more in piSynapse as a public
> project or keep it as a personal tool and portfolio piece. Companion to
> `docs/positioning-2026-12.md`. Time cost: the maintainer's time only; no money.

## 1. The question

Not "can we add more features?" but: **is there a stranger who would install
piSynapse, keep it running for a week, and miss it if it disappeared?**

Working hypothesis (from the positioning note):

> People who already self-host calendar/notes/tasks (Nextcloud, Radicale,
> Baïkal users) want an assistant that already knows their data, syncs with
> their phone, and runs on hardware they own.

## 2. Evidence ranking (strongest first)

1. A stranger installs it and keeps using it after a week.
2. A stranger opens an issue or asks for a specific missing feature.
3. A stranger writes "I would use this if ..." with a concrete reason.
4. Stars, upvotes, or encouraging comments.

Only 1-3 count as signal. Stars are attention, not use.

## 3. Week 1 - talk to people (target: 8-12 conversations)

Where to find them, by likelihood:

- r/selfhosted, r/Nextcloud, r/homelab, r/LocalLLaMA (English).
- Turkish self-host / Linux communities (forums, Telegram/Discord groups).
- GitHub issue threads of Open WebUI, Nextcloud AIO and Radicale where people
  ask for assistant or sync features.
- Hacker News: "Show HN" after the demo exists (week 2).

Interview script (keep it to 15 minutes, ask about their past, not our idea):

1. What do you self-host today, and for whom?
2. How do calendar, notes and tasks reach your phone?
3. Have you tried an AI assistant on your own box? What made you stop?
4. What would you never send to a cloud model?
5. If an assistant already knew your notes/tasks/calendar, what would you ask it?
6. What would make you install a new project this week - a Docker line, a demo
   video, screenshots, a friend's recommendation?

Record answers as one-liners; do not pitch during the interview.

## 4. Week 2 - ship the smallest testable artifact

Order matters - each item only if the previous is done:

1. **Docker image + compose file** (the number-one adoption barrier).
2. **60-second demo video or GIF** with a real conversation (web search,
   note + task + calendar in one turn).
3. **README rewrite**: one promise, one screenshot, one install line, a
   "what it is not" section.
4. **Public demo instance** with demo data (no real user data), if hosting
   allows - otherwise a recorded demo.
5. Post it: Show HN, r/selfhosted, one Turkish community.

Measure for 7 days: installs (downloads of the image / clones), stars,
issues, and most importantly whether anyone returns to ask or report.

## 5. Go / no-go criteria (decide on day 14)

**GO** if at least two of:

- 3+ strangers installed it and 1+ still uses it after a week.
- 2+ concrete feature requests from real users (not stars).
- Someone other than the maintainer opens an issue with a log or reproduction.

**PIVOT** (keep the code, change the audience) if people love the
calendar-sync part but ignore the chat, or the reverse.

**PARK** if none of the above: keep piSynapse as the maintainer's own assistant
and portfolio piece, stop adding features, and let the VDS deployment run it.

Parking is not failure: the code, the release and the skills stay.

## 6. What NOT to do during the two weeks

- No new big features (no mobile app, no team features, no new backends).
- No chasing Open WebUI parity - the gap is distribution, not features.
- No pricing or hosting plans before someone asks to pay or host it.
- No deleting the project in a low-motivation moment; the decision waits for
  day 14.
