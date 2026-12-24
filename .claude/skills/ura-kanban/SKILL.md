---
name: ura-kanban
description: >
  The single durable board for bursty, multi-thread URA work. Fights chat→plan conceptual
  entropy with a capture-first protocol: every operator push AND every pre-planning idea the
  model generates becomes a card the SAME turn, before acting. Source of truth is
  docs/planning/kanban.data.yaml (structured cards, committed); views (KANBAN.md,
  kanban_board.html, the live Artifact) are regenerated via scripts/kanban_render.py and
  reflect the data to the operator at all times. LOAD THIS SKILL at the start of any working session, whenever the operator pushes
  a new idea/request, whenever the model proposes something mid-turn (a test, a knob, a bug it
  just found), and before writing a planning doc (to harvest cards into the plan). Pairs with
  vibememo — that captures WHY (reasoning-in-motion); this captures WHAT / WHERE / NEXT. They
  compose; neither replaces the other.
user-invocable: true
---

# URA Kanban — capture-first board

CLAUDE.md is canonical policy; this skill is the mechanical protocol for not losing threads
when work happens in bursts with several things in flight. If this skill and CLAUDE.md
disagree, CLAUDE.md wins.

## Why this exists

Chat is linear and lossy. The model compresses as it goes; compaction preserves *decisions*
but strips *texture* — exact phrasings, half-formed asides, and above all the **origin
pointer** (which message an item came from). When a plan is later written from working memory,
anything that scrolled out is reconstructed from the compressed summary, not the source. The
result is conceptual entropy: constraints stated in passing vanish, rejected alternatives
resurface as fresh proposals, verbally-proposed knobs never reach the Numbers-Get-Knobs
ledger, and the model's own mid-turn discoveries (a bug found inside a tool call) are never
promoted because they didn't come from the operator.

Two observed failure modes this system exists to kill:
- **Capture failure** — an operator flag is dropped (e.g. "interior cams in the SecC exterior
  diagnostic — mistake?" fell off for hours).
- **Reconciliation failure** — stale context is carried forward (e.g. nagging the operator to
  "set immune persons" twice after they'd already set it).

## Files

- **Source of truth (DATA):** `docs/planning/kanban.data.yaml` — structured cards. Edit HERE.
  Must stay valid YAML (`python3 -c "import yaml;yaml.safe_load(open(...))"` before commit).
- **Generated views (SHIPPED):** `docs/planning/KANBAN.md` (human view) and
  `docs/planning/kanban_board.html` are RENDERED OUTPUTS of
  `python3 scripts/kanban_render.py` — a pure function of the data file (same input →
  byte-identical output). The Artifact and `urakanban.phalanxmadrone.com` reflect the same
  data. **Never hand-edit a view** — edit the yaml, then re-run the renderer. Exit codes:
  0 = fresh, 1 = error, 2 = stale (rendered anyway, with a STALE banner in both outputs);
  `--check` for exit-code-only, no writes.
- **History:** done cards age out of the data into `docs/planning/kanban.history.yaml`.
- **Live reflection:** the Artifact board (redeploy the SAME file path to keep the URL stable;
  URL in the data `meta.artifact_url` + the `kanban-capture-first` memory).
- **Discoverability:** a one-line pointer in MEMORY.md so the board is found at session start
  even after compaction.

## When to load this skill — invocation points (auto-load + explicit)

This skill is meant to be **loaded at session start automatically** and re-entered at specific
events, not left to memory. Two mechanisms guarantee the session-start load: a `SessionStart` hook
in `.claude/settings.json` injects a load-reminder + disposition/stale check, and a CLAUDE.md
session-start line names it. Load it (via the `Skill` tool) at **every** point below:

| Invocation point | Why |
|---|---|
| **Session start** (auto — hook + CLAUDE.md) | Read the board, apply queued operator dispositions, run `kanban_render.py --check`, reconcile before reporting status. |
| **Every operator push / new request** | Capture the card(s) the same turn, before acting (capture-first). |
| **Any mid-turn discovery** (a bug/knob/constraint surfaced inside a tool result) | Card it before continuing — mid-turn finds are the most fragile. |
| **Before writing a planning doc** | Harvest the relevant cards into the plan (the anti-entropy handoff). |
| **Before dispatching a build** | Board maintenance — move the target card to In-progress, reconcile siblings. |
| **Deploy / commit / README write-back** | Reconcile In-progress → Review → Shipped (release-coupled gate). |
| **Turn end** (state changed) | Move cards, re-render, redeploy the Artifact. |
| **Grooming / lull / overnight** | Sweep, dedupe, link, AND score (`rank:` inputs) — ranking is part of grooming. |
| **Picking "what's next"** | The WSJF-ranked board is the source of the next task — drive from it, don't ask. |

If the skill is already loaded this session, re-entry is cheap — follow it; do not re-ask whether
to load it.

## The one rule: capture-first

Every operator push AND every pre-planning idea the model generates lands in
`kanban.data.yaml` as a card **in the same turn, before acting** — Inbox first, unprocessed. Nothing is allowed to
live only in the transcript. This includes the model's own mid-turn finds (bugs, knobs,
privacy issues surfaced inside a tool call) — those are the most fragile because nothing else
re-raises them.

## The second rule: adjacency sweep before any new card is accepted

**No new card is accepted as its own item before sweeping ALL existing work for adjacency or
duplication.** This does not weaken capture-first — capture into Inbox immediately, then run the
sweep *before the card is promoted out of Inbox*. Board hygiene fails in the mirror-image direction
from capture failure: a board that never merges becomes a list nobody reads, and duplicate cards
**split the evidence for one problem across two places so neither is decisive.**

### Sweep surfaces — the board is NOT the whole prior art

Sweep all four, in this order. Skipping the last two is the observed failure mode (2026-08-09):

1. `kanban.data.yaml` — every card's title + `why`, **not just the thread you assume it belongs
   to**. Adjacency routinely crosses threads.
2. `docs/BACKLOG.md` — dated `B-YYYY-MM-DD-N` items. Newer diagnoses often land here, not on the board.
3. **`docs/planning/PLANNING_*.md` PARKED / deferred deliverables + "Plan Completion Tracking"
   sections.** A parked `Dn` with an evidence trigger *is* a card living in a planning doc. This is
   the surface that gets missed, because it looks like shipped work.
4. `docs/planning/CATALOG_*.md` + `AUDIT_*.md` — the extend-vs-new adjudicators and probe results.

This mirrors CLAUDE.md's **Institutional Context First** protocol, applied to work items rather
than to symbols: cite where you looked, and say DUPLICATE / ADJACENT / NEW with the evidence.

### The three relationships, tested in order

- **Duplicate** — same problem, same fix surface → merge into the existing item; do not create.
- **Adjacent** — different problem, but *same code surface, same decision, or same discriminator*
  → fold in as a sub-finding, or create the card with an explicit `depends_on:` / `sibling_of:`
  link. **Adjacency is the case most often mis-filed as new.**
- **New** — no shared surface or decision → create it, and record what it was swept against.

### Recording and merging

- **Record the ruling on the survivor** (`DEDUPE_<date>:` with what was folded in and why). A
  silent merge is indistinguishable from a dropped card three weeks later; the *reason* it merged
  is the evidence it wasn't lost.
- **Merging is lossy if careless** — carry the new item's Origin, Constraints and evidence across
  verbatim. The survivor inherits the **union**, never the intersection.
- **A parked item whose trigger has since fired is not "done" — it is READY.** When the sweep finds
  one, promote it and say so; do not re-plan it from scratch.
- **Check parked-plan triggers at CYCLE CLOSE, not only at card creation.** Three times (watchdog D6,
  the ledger's criterion 3, DOC-2 fan layer) a cycle fired a parked plan's revival trigger and nobody
  noticed until the operator asked. When closing a cycle, grep `docs/planning/` for parked items whose
  triggers mention the surfaces the cycle touched.

**Worked example (2026-08-09, the miss that produced this rule).** Motion-chatter detection arrived
as a candidate new card. Sweeping the board alone found STUCK-SENSOR-1 (adjacent — same detector,
same exclusion decision, same corroboration discriminator) and it was folded in correctly. But the
sweep stopped there, and the operator had to push twice ("I'm suspicious… look for other work or
plans", "as well as new checks") before surfaces 2–4 were checked — which held the *actual* prior
art: a **PARKED D6 "dead/stuck mmwave in stuck-signal watchdog"** inside
`PLANNING_mmwave_corroboration_tier3.md` with an explicit evidence trigger that had already fired,
plus two dated BACKLOG items (`B-2026-08-04-1` state/class-awareness, `B-2026-08-04-2` fleet rot).
Sweeping only the board would have re-planned parked work as novel.

## The third rule: finish the job — don't leave siblings carded (operator-coined 2026-09-08)

Decomposing one related body of work into pieces (tiers, deliverables, a cluster of
cards in a single arc) is a **commitment to finish the whole set**, not a menu to
pick one or two from. Shipping part of an arc and leaving the sibling pieces sitting
as open cards is the failure mode — the operator looks at the feature and *"doesn't
see the work,"* because the visible half wasn't built.

- **Capture-first still holds** — this rule is NOT "stop carding." Cards are the
  working mechanism. The failure is **carding-instead-of-finishing**: parking
  sibling work of an *active* arc instead of driving it to shipped.
- **Drive the whole decomposed set to done.** If you split a job into D1..Dn, ship
  D1..Dn — not D1 with D2..Dn left on the board.
- **The one legitimate stop:** a *real divergence* — the remaining pieces are
  genuinely a different objective / code area / risk-owner. Then **ask permission**
  to stop and re-sequence; do not silently leave them. A different tier of the SAME
  problem is not a divergence.
- Origin: the integration-arrangement arc shipped only the reload *suppression*
  (#3 of 4 device-rep problems) and left the Rooms-node tree (#1) and menu cleanup
  (#4) drawn-but-unbuilt. Operator: *"We keep making more work and not doing it...
  do all the pieces instead of doing one or two and leaving the rest on the board."*

### Finish-the-arc mechanics — five rules (operator-coined 2026-10-14)

An October arc review found that work was rarely *lost* outright but *piled up*: 69 cards opened
since 10-01 vs 31 closed; 40 parked on the operator; a Tier-2 task-hygiene card `in_progress` since
08-18; a built detector sitting in `review` a month. Operator: *"finish the key parts of an arc and
not spawn too many unfinished tasks."* Five rules, the first one enforced in code:

1. **Arc-close at deploy (HARD — ARC-CLOSE-GATE-1).** `deploy.sh` runs
   `kanban_ship.py arc-check`: if a shipped card's arc siblings (same `batch`, same/pointing
   `links.parent`, or `sibling_of`) are still open, the deploy is refused unless each sibling ships in
   the same `--cards`, is `parked` with a trigger, or is cut with `--arc-cut "ID:reason;ID:reason"`
   (the reason is written onto the card as `arc_cut_v<ver>`). Set `batch:` / `links.parent` when you
   decompose an arc, or the gate cannot see it.
2. **Recommend, don't menu.** A `waiting_operator` card's `next` states the default I will take and
   why (`PICK: A (recommended — …) or B -> …`). For Tier-1, reversible, non-outward-facing cards, if
   the operator has not vetoed by the next session, I take the default and record it. Everything else
   still waits for an explicit answer. Fewer cards should reach the operator as open questions.
3. **WIP cap on built work.** A `review` card older than 7 days gets the first slot at the next
   attended deploy, ahead of new builds. The overnight pass does not start a new build while ≥3
   cards sit in `review`; it drains (validate/merge-prep) instead.
4. **Residuals fold into the parent.** A leftover from an investigation or a ship is an
   `INSTANCE_`/`residual_` block on its parent card unless it has its own problem statement, fix and
   acceptance criteria. "Found in a different cycle" is not a reason for a new card.
5. **Capture covers everything that changes the house**, not only URA code: HA-config actions
   (automations, entity-registry edits), sibling-repo work (Health Monitor, Shipwatch), and
   cross-session hand-offs. October's landscape fix, 82-entity disable and ELK triage had no cards
   because they never touched URA code.

Sister doctrine: **Soak Exit** (CLAUDE.md — `shipped_organic` is not a parking lot)
is the disposition analogue for work that already shipped; this rule is the
build-side analogue for work that was decomposed but only partly built. See memory
`feedback_finish_the_job_all_pieces`.

## Columns

`📥 Inbox` (raw capture) · `🔬 Investigating` (we do not yet know what is true; measuring) ·
`🧭 Pre-planning` (idea being decomposed) · `📝 Planned` (has a
plan / acceptance criteria) · `🔨 In progress` · `🔍 Review` · `🚀 Shipped — organic open` ·
`⏸️ Waiting on operator` · `⏳ Waiting on me (Claude)` · `🅿️ Parked` (deliberate, with a
revisit-trigger).

**`status:` values are a CLOSED SET** — `inbox`, `investigating`, `pre_planning`, `planned`,
`in_progress`, `review`, `shipped_organic`, `waiting_operator`, `waiting_me`, `parked`, `done`.
Inventing a near-synonym is a silent hygiene failure: the renderer cannot lane it, so the card
becomes invisible to every status-based read of the board while still *looking* filed.
Observed 2026-08-21: a session invented `intake` and used it for all seven cards it created that
day — every one of them dropped out of the lane view until caught. If a card does not fit a lane,
that is a signal to discuss the lane, not to coin a status.

**One field owns the lane: `status:`.** The renderer buckets on `status` ONLY
(`kanban_render.py: _column_for(c.get("status"))`); anything it does not recognise falls into an
`other` bucket that no one reads. Do not introduce a parallel field for the same concept.
Observed 2026-08-21: 33 cards — a quarter of the board — carried their lane in a legacy `column:`
field instead. Their values were all perfectly valid (`inbox` 12, `parked` 6, `shipped_organic` 5,
`done` 5, …) and the information was never lost; the renderer simply could not see it, so those
cards were invisible to every lane view while looking complete in the YAML. Migrated to `status:`
and the `column:` field is now retired — if you see it reappear, it is drift, not a variant.

The two failure shapes to watch, because they look different and read identically on the board:
a card in a lane that no longer matches its work (a stale value), and a card whose lane the
renderer cannot see at all (a wrong field or an invented value). The first is a judgement error;
the second is silent and worse.

### 🔬 Investigating — why this lane exists (operator-coined 2026-08-21)

Operator: *"Do we have an investigate step in the flow?"* We did not, and its absence was doing
real damage. `Pre-planning` means *"we know the problem, we are shaping the solution."*
Investigation is the step BEFORE that: **we do not yet know what is true, and we are measuring to
find out.** They are not the same activity and they have different exit conditions.

Without this lane, investigation work has nowhere to live, so it piles up in `Inbox` behind raw
one-line captures — which makes a card carrying hours of measurement, refutations and corrections
look identical to something someone thought of in the shower. Observed 2026-08-20/21: an entire
session of diagnostic work (EVSE drain-precedence, the zone-2 manual episode, the AC-ramp
escalation gap) sat in raw-capture lanes while substantial findings accumulated on the cards.

**Entry:** the card's next action is a MEASUREMENT, not a build or a decomposition.

**Exit is mandatory and binary — an investigation that cannot say which, is not finished:**
- **CONFIRMED / mechanism found** → promote to `pre_planning` or `planned`, carrying the evidence.
- **REFUTED** → the card CLOSES (`done`) with the refutation recorded. A refuted investigation is
  a completed one, not a failed one — and closing it is what stops the next session re-deriving
  the dead mechanism.

Cards must not rot here. An investigation with no measurable next step belongs in `parked` with a
revisit-trigger, or in `waiting_me` if the measurement is a debt I owe.

### When an investigation leads to real work — retire-and-relink, keyed on the problem statement (operator-coined 2026-09-14)

The exit above is binary on the *mechanism*; this is the finer rule for *what happens to the card*
when a measurement surfaces buildable work. **The discriminator is one question: does the surfaced
build have the SAME problem statement as the card's title?**

- **CONFIRMED — the build IS the card's own premise** → **promote the same card in place**
  (`investigating → planned`/`pre_planning`), carrying the evidence. Do NOT spawn a new card; the
  investigation's history, refinement trail, and evidence stay attached to the work they justify.
  (Example 2026-09-14: ROOM-CLASSIFICATION-CONSISTENCY-1 confirmed its own scope → stayed open,
  moved to `waiting_operator` with the audit on it.)
- **REFUTED-but-fertile — the premise was wrong, but a DIFFERENT real problem surfaced** →
  **close the investigation `done`** (refutation + evidence recorded), and **spawn a NEW card** for
  the different work, linked `related` / `superseded_by` with a one-line `context`. The new work has
  its own problem statement and deserves its own acceptance criteria; morphing the refuted card into
  it under the old title leaves the card teaching a dead premise. **If a card for the surfaced work
  already exists, point at it instead of minting a duplicate** (Example 2026-09-14:
  SECURITY-ENTRY-VERDICT-NAME-1 was refuted+misframed, surfaced that the real consumer is the
  already-carded SECURITY-CENSUS-UNKNOWN-WIRE-1 → parked with a revival trigger + pointer, no new card).
- **REFUTED-and-barren — wrong premise, nothing else surfaced** → **close `done`**, refutation
  recorded. A complete result, not a failure.

The failure mode this kills: an investigation that quietly becomes a build under a title that
describes the *disproven* hypothesis, so a later reader can't tell what the card is actually for. A
refuted investigation must always END as a closed record; new work always gets a card whose title is
its own problem statement.

**Two waiting lanes, symmetric.** Track obligations on *both* sides. "Waiting on operator" =
decisions/actions only the operator can take (physical fixes, go/no-go, design choices).
"Waiting on me (Claude)" = things I owe (a promised re-measurement, a verification, a sweep).
Do not file my own debt under the operator's lane — that hides it and reads as if the ball is
in their court when it is in mine.

**The `next` verb must be the OPERATOR's action, not mine (operator-coined 2026-09-11).** A
`waiting_operator` card exists because the ball is in the operator's court, so its `next` must
open with the concrete thing *they* do — **APPROVE** (I've scoped it, need a go/no-go) · **PICK**
(a design/scope choice between named options A/B) · **ANSWER** / **VERIFY** (a fact only they know
— "is Master Bedroom on that duct?") · **DO** (a physical/external act — power-cycle the node,
apply the options-flow edit) · **REVIEW** (read a delivered doc). Write it as
`VERB: <the ask> -> <what I do on your answer>` so the operator sees their decision first and the
downstream work second. A `next` that opens with *my* verb ("Add the OFF path…", "Run the
reviews…", "Ask operator if…") is the drift this rule kills: it reads as a task parked on the
operator when it is really my work waiting on their one input, and it hides what they are actually
being asked for. The most common real action is APPROVE or PICK — if a card can't be reduced to
one of the five verbs, question whether it belongs in this lane at all (it may be mislaned work I
can drive under implied approval). Observed 2026-09-11: the whole lane (20 cards) had `next`
fields describing agent work; normalized to operator-verb-led so the lane reads as a decision
queue.

**Decisions view (operator-approved 2026-11-18).** The renderer also writes
`docs/planning/kanban_decisions.html` and puts the same section at the top of the hosted board
(`#decisions`): ONLY `waiting_operator` cards, oldest first (by `updated`), each showing its full
`next` ask, a free-text answer box (posts `instruct` with the text), the done/deferred/declined
buttons, and — when `next` opens `PICK` with options `A … or B …` / `(A) … (B) …` — one-tap
buttons that post `instruct` with `PICK A` / `PICK B`. Same `api/disposition` endpoint, so answers
land in the pending queue and are applied at session start like any `instruct`. Operator decisions
go HERE, not as chat lists: park the card `waiting_operator` with a verb-led `next` and point at the
queue.

**Due-dated follow-ups (durable timers, operator-approved 2026-11-18).** A follow-up that must
happen at a time ("ship at 10:00", "re-score after the grades land", "re-check after 7 days") is a
`due: 'YYYY-MM-DD HH:MM'` (local, quoted) + optional `due_note` on the card — never an in-session
timer or a "remind me" that dies with the session. `kanban_render.py --check` lists overdue / due
within 24h and exits 4; `--due` prints them (`--hook-json` for hooks), and the SessionStart hook
injects them, so every session starts with them. Clear or re-date `due` (surgical edit) once acted
on; done cards are ignored. The HTML chip turns "due soon" / OVERDUE at view time (render stays a
pure function of the data).

## Architecture — data vs representation (KHOST-1, SHIPPED)

The board is **data**, not prose. The source of truth is `kanban.data.yaml`; every view — the
committed markdown, the HTML board, the Artifact, the homelab page — is **generated** from it
by `scripts/kanban_render.py`, so no view can drift from the data (editing a rendered view is
the drift anti-pattern). **Done cards age out** to `kanban.history.yaml` rather than bloating
the active board — this reuses the existing doctrine that the git history of shipped-work docs
(READMEs / validation ledgers) is the durable record. Workflow: edit the yaml (must stay valid
YAML), run `python3 scripts/kanban_render.py`, commit data + rendered views together.

### Board render design — autonomy visibility + operator agency (operator-coined 2026-09-12)

The render exists to make autonomous work **visible and steerable**, not just to list cards. Three
elements, all pure functions of the data (so they never drift):

1. **Lane order elevates the operator's decision queue.** `COLUMN_META` renders
   `waiting_operator` + `waiting_me` immediately after `review` (ahead of `shipped_organic`), so the
   cards needing a human call are near the top. The agent also grooms `waiting_operator` FIRST each
   session (see Cadence).
2. **`waiting_operator` cards carry a free-form instruction box** (not just buttons). It POSTs
   `{card_id, action:"instruct", text, at}` to the same `api/disposition` endpoint the buttons use;
   the agent applies `instruct` at session start (writes `operator_instruction_<date>` onto the card,
   front of the grooming queue). This is the operator's free-text channel into autonomous work —
   steering without dropping back to chat.
3. **Top-of-board autonomy counter + recent-work feed** (`meta.autonomy_feed`, rendered by
   `autonomy_stats()`):
   - **Counter (large type, above all lanes):** `N / D` where **N = feed entries concluded in the
     last 24h** (ack-agnostic — a conclusion is a historical fact) and **D = open-card count
     (`status != done`)**. D **shrinks as work completes**, so the ratio is recomputed every render
     and naturally re-bases after each push.
   - **Feed:** an expandable list of entries that are NOT `acknowledged` AND younger than 7 days,
     newest first. Each has an **Acknowledge** button (POST `{card_id:<fid>, action:"ack"}`); ack
     retires the entry from the live feed (agent sets `acknowledged:true`), and any entry older than
     7 days is auto-archived (hidden) regardless of ack — so the feed never clutters.
   - **The append discipline is load-bearing:** every time a card is concluded autonomously (built /
     parked-at-gate / moved to waiting_operator / shipped / done), append one `autonomy_feed` entry
     `{fid:"<card-id>@<at>", at, outcome, headline, acknowledged:false}` the same turn. A conclusion
     with no feed entry is invisible to the operator's 24h view — the same capture-failure class the
     board exists to kill, applied to the progress counter.
   - **Prune** acknowledged / >7-day entries from `meta.autonomy_feed` during grooming so the data
     file does not grow unbounded (the rendered feed already hides them; pruning keeps the YAML lean).

### Board-stack BLUEPRINT — the contract every board implements itself (operator-coined 2026-09-12)

There are multiple hosted boards (urakanban, gitbrowse, homelab-kanban), each stamped out by an
agent from this skill. **Do NOT hand-patch each host's server per change** — that coupling is the
thing to avoid. Instead this blueprint IS the contract: any agent maintaining any board reads it and
brings ITS OWN render + server into conformance. The URA `scripts/kanban_render.py` +
homelab `sites/urakanban/server.js` are the **reference implementation**.

**1. Disposition API (the server the board POSTs to).** A tiny static file server + micro-API:
- `POST /api/disposition` — body `{card_id, action, at[, text]}`; append one JSONL line.
  `action` ∈ `done | deferred | declined | approve | investigate | instruct | ack | move:<status>`.
  `text` is OPTIONAL free-form (operator decision/instruction), a string capped (≤2000 chars) —
  **it MUST be preserved**, not stripped. `card_id` ≤128 chars (for `ack`, card_id is the feed
  entry's `fid`; for `instruct`, it is the underlying card id).
- `GET /api/dispositions` — raw JSONL (the puller reads this).
- `POST /api/dispositions/clear` — truncate (puller calls after a successful import).
- The **puller** (e.g. `refresh_urakanban.sh`) imports queue→`kanban.dispositions.pending.jsonl`,
  **carrying `text`** and **including `text` in the dedup key** (so two distinct instructions on one
  card both survive), commits+pushes, then clears.

**2. Serving model → why the shim exists.** Boards are served as a **CACHED STATIC file**
(`kanban_board.html`), re-rendered only when the refresh cron runs (~5 min). So an operator click's
state must survive a reload BEFORE the next render, via TWO layers: (a) the render **reads the
pending queue** and paints the acked/decided state server-side (durable source of truth); (b) a
small **`localStorage` echo + CSS class toggle** re-applies it instantly on reload in the gap. This
is the ONLY client state — no framework. If a board is ever served with per-request rendering, (a)
alone suffices and (b) is optional polish.

**3. Render contract.** Counter `N / D` (N = feed entries concluded in last 24h, D = open-card
count, shrinks as done grows); feed entries show an **Acknowledge** button, and `waiting_operator`
entries ALSO show an **inline decision text box** (posts `instruct` against the card). Acked entries
render **in place** as "acked — pending apply" (never removed optimistically — that was the v1 bug);
queued decisions render a "decision queued: …" chip. `waiting_operator`/`waiting_me` lanes render
just after `review` (elevated).

**4. Groom-time reconciliation (what the agent does when applying the queue).**
- `ack` on a feed entry → set the `autonomy_feed` entry `acknowledged: true` (retires it). **AND if
  the entry's card is in a terminal-ready lane (`review` / `shipped_organic`) and the work is
  complete, MOVE the card to `done`** — an ack is the operator accepting the work, not just dismissing
  a row. A built-and-acked card must not linger in `review`.
- `instruct` on a card → write `operator_decision_<date>: "<text>"` onto the card, treat it as
  authority, and **move the card to the lane the decision implies** (e.g. "go build it" → `planned`/
  `in_progress`; "drop it" → `done`/`parked`). Front of the grooming queue.
- Then prune acked/decided feed entries and re-render. Every disposed ack/decision must end with the
  card in its correct lane and the feed/ack state shown — never a half-applied disposition.

**Self-conform rule:** when you change any part of this contract, update THIS blueprint first, then
each board's agent (or you, per board) brings its render + server into conformance from the spec —
the skill is the single source, the per-host files are conformant implementations of it.

## Card schema — the fields ARE the decay vectors

Fill Origin, Why, and Next even when terse. Each field maps to a thing that otherwise leaks:

| Field | Kills this leak |
|---|---|
| **Status / Thread** | which workstream — prevents cross-thread confusion |
| **Created / Updated** (date + time) | staleness and churn — a card untouched for weeks, or thrashing daily, is visible at a glance |
| **Refinement status** (initial-intact vs refined) | whether the plan is as-first-written or has been reworked — so a reader knows if they're looking at a raw idea or a hardened one |
| **Problem / Solution** (plain language — mandatory) | the core — what is wrong and what fixes it, in words anyone can read. See "Problem/Solution framing" below |
| **Origin** (chat date + the originating push) | the origin pointer — so full intent is reconstructable later |
| **Why** | rationale — so a settled decision isn't re-litigated |
| **Constraints** | musts stated in passing ("voice must NOT inherit immunity") |
| **Parked-alts** (+ why) | rejected options resurfacing as fresh proposals |
| **Refinement** (challenge → sharpened form) | the *dialectic* that improved the surviving idea — see below |
| **Knobs** | verbally-proposed configurables reaching the Numbers-Get-Knobs ledger |
| **Next** | the single next action — so a card is never inert |
| **Refs** | planning doc / review record / commit / memory |

### The Refinement trail (append-only)

A card records its *final* shape but loses how it got there. The operator challenges ideas and
the design sharpens through that push-back — and that trail is load-bearing: it is what stops a
later session **backsliding to the naive version** ("just mirror the automation," "test the
alert"). Capture it as an append-only list of `challenge → sharpened form` beats, newest last.

Distinct from Parked-alts: Parked-alts are options we *rejected*; Refinement is the sequence of
challenges that *improved the option we kept*. It is card-level WHY — the compact shape of the
pivot — and points at the fuller **vibememo** entry for the depth. Board shows the shape;
vibememo holds the reasoning.

**Hook-based capture (not remembered).** Like update hygiene, refinement is bound to an event,
not to noticing. The trigger fires whenever an idea *already on the board* is challenged or
sharpened. Detection signals:

- Operator **pushes back / redirects / corrects**: "why not X", "I'm more interested in Y",
  "that's not it", "mirror AND improve", a reframe of the goal, or a correction of one of my
  claims ("we already have X — find it").
- Operator **adds a constraint or a new angle** to a carded idea ("does it clean up?", "which
  one when there are multiple?").
- **I self-correct**: I asserted X, then evidence or the operator showed Y.

On any of these: append one `challenge → sharpened form` line to that card's Refinement trail
**the same turn, before acting on the new direction** — the append comes first, then the work.
This is the same discipline as capture-first, scoped to the dialectic. A challenge that changes
the design but leaves no trail line is a hygiene miss, logged like any other.

Card template (the real schema, as it appears in `kanban.data.yaml`):

```yaml
- id: CARD-1
  title: One-line plain-language problem → solution statement
  thread: area            # workstream
  status: inbox           # one of meta.columns: inbox / pre_planning / planned /
                          # in_progress / review / shipped_organic / waiting_operator /
                          # waiting_me / parked (+ done in history)
  created: '2026-01-01 14:30'   # date + time the card was born. Set once, never changed.
  updated: '2026-01-02 09:15'   # date + time of the last material change. Bump on EVERY edit
                                # (rides the update-hygiene hooks). created == updated on a new card.
  refinement_status: initial    # 'initial' (as first written) or 'refined' (reworked since).
                                # Flip to 'refined' the first time the card's plan/scope changes;
                                # the count of `refinement` beats shows HOW MUCH it was reworked.
  problem_solution:       # MANDATORY, plain language (see "Problem/Solution framing" below).
  - 'Problem: <what is wrong, in plain words a non-expert reads once and gets>.
     Solution: <what we will do about it, same plain words>.'
  approval: unreviewed    # unreviewed / implied / explicit / blocked
  approved_by: 'operator <date> ("quoted go") — scope notes'   # when explicit
  tags: [tier-2db, no-fabrication-verify]   # quality-practice tags
  origin:
    date: '2026-01-01'
    gist: one-line gist of the originating push
  why: rationale — so a settled decision is not re-litigated
  constraints: []         # musts stated in passing
  parked_alts: []         # rejected options (+ why)
  refinement:             # append-only challenge → sharpened-form beats
  - <challenge> → <how the idea sharpened>
  knobs: []               # NAME (rung, one-line why)
  parsimony: {problem: one falsifiable sentence, verdict: BUILD}  # or SIMPLIFY/PARK/DROP
  next: single next action
  refs: []                # planning doc / review record / commit / memory
  # optional: depends_on / blocks / sibling_of / batch / seq / autonomy
  # shipped cards gain: shipped_version (written by deploy.sh --cards)
```

Free-form extra keys on a card (e.g. `my_miss`, `gaps`, `fix`) are allowed — the renderer
shows unknown keys as forensic detail rather than dropping them.

## Problem/Solution framing — plain language, mandatory (operator-coined 2026-08-17)

Every card carries a `problem_solution` written so **a person who was not in the room** — the
operator weeks later, a teammate, a future agent with no context — reads it once and understands
both what is wrong and what we intend to do. This is not optional decoration; it is the card's
core. Two rules:

1. **Problem then Solution, explicitly.** State the problem as its own sentence (what is broken
   or missing, and why it matters), then the solution as its own sentence (what we will do).
   Not one blurred clause.
2. **Plain, non-jargon language.** Write it for a smart reader who does NOT carry the codebase in
   their head. Acronyms, file:line refs, internal symbol names, and shorthand are a *memory
   burden* — they force the reader to reconstruct context the card should have supplied. Put the
   dense detail where it belongs (a `refs:` pointer, a `forensic_*` key, the vibememo entry), and
   keep the problem/solution readable on its own.

This does **not** mean dumbing down or hiding the engineering — it means the entry cannot be
legible *only* to the person who wrote it that night. If the sentence needs a symbol name to be
true, name it once and say in words what it does.

**Worked example — the same card, wrong then right:**

> **Too much jargon (memory burden):**
> "P8 exterior census is STRANDED + naive: `census_counts()` built/live publishing
> `exterior_unidentified_persons` with ZERO consumers; `_calculate_property_census` sums one
> `person_binary_sensor` bit/cam (no dedup) → retire per-cam sum for the adjacency-deduped
> track count."

> **Plain language (anyone reads it once):**
> "**Problem:** two separate systems count the people outside the house and they disagree — one
> counts the same person once for every camera that sees them (so one visitor can read as three),
> and the accurate one that counts each person once isn't shown anywhere. **Solution:** show the
> accurate count as the headline, and keep the rough over-count as a backup because it never
> misses a body — useful for security. (Details + file references in `refs`.)"

The second version is longer in words but far cheaper to *read* — no decoding required. That is
the trade the operator wants: optimize for the reader's effort, not the writer's.

**Retro-fix as you touch.** Do not mass-rewrite the whole board. When you next update ANY card,
if its problem/solution is jargon-dense, rewrite that one into plain language in the same edit
(and bump `updated`). The board converges to plain language through the update-hygiene hooks, not
a big-bang pass.

## Timestamps and refinement status — hooks, not memory (operator-coined 2026-08-17)

- `created` is set once when the card is born and never changed.
- `updated` is bumped to the current date+time on **every material edit** — it rides the same
  update-hygiene event hooks that already govern the board (a push, a ship, a review write-back,
  a refinement beat). A card whose body changed but whose `updated` did not is a hygiene miss,
  logged like any other drift.
- `refinement_status` starts at `initial`. The **first** time the card's plan or scope is
  reworked (not merely a status column move), flip it to `refined`. The `refinement` trail's
  length then tells the reader *how much* it was reworked. Together these answer the operator's
  question at a glance: *is this the raw first idea, or has it been through the wringer?*

The renderer surfaces `created` / `updated` / `refinement_status` on each card in both KANBAN.md
and the Artifact board so staleness and maturity are visible without opening the YAML.

**Every timestamp comes from the real clock — run `date`, never estimate (coined 2026-10-14).** This
covers `created` / `updated` / `autonomy_feed.at` / any "measured at HH:MM" note, all in CDT. An agent
has no reliable sense of wall-clock time — worst in a long unattended run. Observed 2026-10-14: the
02:00 overnight pass stamped feed entries 02:20–03:05 while `date` read 02:10, and wrote "measured
~07:46 CDT" on the Sonoff card five hours early. Invented times corrupt the 24h counter, staleness
ordering, and the anti-starvation tiebreak, and they read as evidence.

**An attended session that starts while the overnight pass is running holds its own repo writes**
(check `ps aux | grep "claude -p"` / `launchctl list | grep ura-overnight-pass`) until the pass exits,
so two writers never edit `kanban.data.yaml` at once.

## Understanding changes → the card changes, SAME TURN (operator-coined 2026-08-21)

Operator: *"Update the card anyway so a new season doesn't make mistakes."* Said in a case where
the FIX was being folded into another cycle — and the instinct is the point: **where the work
happens has nothing to do with whether the card is still telling the truth.** A card is not a
task ticket, it is the durable record of what we currently believe. A belief that has been
superseded and not written down is a trap set for the next session.

Whenever any of these happen, the card is edited in the SAME turn, not "later":

- **A root cause is refuted or replaced.** Do not simply add the new story underneath — mark the
  old one WRONG and say why, with the evidence that killed it. A card carrying two mechanisms and
  no verdict is worse than one carrying a wrong mechanism, because the reader cannot tell which
  survived. Observed 2026-08-21: `HVAC-ANOMALY-BLIND-1` carried a restart-reset root cause that
  measured restart cadence had refuted; had the fix simply been done elsewhere, the card would
  have kept teaching the wrong mechanism indefinitely.
- **A claim I made turns out to be false** — including a claim made to the operator in chat.
  Retract it ON THE CARD, not just in conversation. Chat scrolls away; the card is what the next
  session reads. Say "I claimed X; that is wrong; here is what refuted it."
- **Scope changes** (something folded in, dropped, or handed to another card) — record the
  decision AND its reason, so a future reader sees a choice rather than an omission.
- **An estimate becomes a measurement.** Replace the guess with the number and cite how it was
  obtained. Leaving "~probably a few hours" next to a measured 5.55h median invites re-litigation.

**Test for whether an edit is required:** would a fresh session, reading only this card, act on
something we now know to be untrue? If yes, edit it now. Folding the work into another cycle,
being mid-flight, or "the fix will make it moot" are NOT reasons to defer — a fix in flight can
be abandoned, and then only the card remains.

## Card linking — cards are a graph, not a list (operator-coined 2026-08-21)

**Operator: "card linking is a good thing to add to the skill."** A board of 149 unlinked cards
loses the most valuable information it has: which findings are the *same* finding, which one blocks
another, and which parent will actually fix a symptom. Linking is what stops the board decaying into
a pile.

### The prior question: is this a NEW card, or an INSTANCE of an existing one?

**Ask this BEFORE writing any card.** It is the adjacency sweep applied to your own new finding.
A concrete, newly-measured occurrence of a defect that is already carded is an **instance**, not a
card. Append it to the existing card as a dated `INSTANCE_<date>_<context>` block and link it. You
get the evidence AND the accumulated history in one place, and the board does not grow a near-duplicate.

Worked example (2026-08-21): a Tier-3 review measured a specific test-collection-order failure. The
board already carried `SUITE-ORDER-POLLUTION-1`. The finding was appended there as an instance with
links to the parent re-architecture card, rather than spawning a second order-pollution card.

Spawn a NEW card only when the finding has its own distinct problem statement, its own fix, and its
own acceptance criteria. "It was found in a different cycle" is NOT a reason for a new card.

### The `links:` block

```yaml
links:
  parent: TEST-STRATEGY-REARCH-1        # the card whose fix subsumes this one
  blocks: [CARD-A, CARD-B]              # cards that cannot proceed until this lands
  blocked_by: [CARD-C]                  # what this is waiting on — mirrors the other card's `blocks`
  related: [CARD-D, CARD-E]             # same family, no dependency
  superseded_by: CARD-F                 # this card's premise was replaced
  context: 'ONE SENTENCE PER LINK saying WHY it is linked.'
```

**`context` is mandatory and is the whole point.** A bare id tells a future reader two cards touch,
not what the relationship buys them. "TEST-STRATEGY-REARCH-1 is the parent re-architecture — the
durable fix removes the import-time surgery entirely" is a link worth having. `related: [TEST-1]`
alone is noise.

In prose bodies, reference other cards as `[[CARD-ID]]` — same convention as memory files. A
`[[CARD-ID]]` that does not exist yet is fine; it marks work worth carding, not an error.

### Rules

1. **Link at creation, not at cleanup.** A link added during a later tidy-up has already failed to
   route the reader who needed it.
2. **`blocks` / `blocked_by` are mirrored.** If A blocks B, both cards say so. A one-sided
   dependency is invisible from the side that needs it most.
3. **Gating is a link, not a note.** When a group of cards waits on one input — e.g. eight identity
   consumers gated behind an egress-coverage re-measure — express it as `blocked_by` on each, so
   ranking cannot pick up a card whose input is not ready.
4. **When you refute or supersede, LINK — do not delete.** Set `superseded_by` and leave the
   original with its reasoning. The refuted card is the record of why the current answer is the
   current answer, and deleting it invites re-derivation. (Same discipline as `dead != delete`.)
5. **Contradictions get linked too.** If two cards make incompatible claims, link them and say so in
   `context`. An unlinked contradiction gets discovered by a builder mid-cycle.

### Why this earns its keep

Three of the highest-value findings on this board were only visible as *relationships*: the census
consumer cluster all sitting on one partly-dead producer; `HVAC-PRESET-RESTORE-MISS-1` and
`HVAC-MANUAL-PRESET-CONTRACT-1` being one bug carded twice; `HVAC-PRESET-FLAP-1` and the manual-
lockout card being two faces of one precedence defect. None of those is visible from a card read in
isolation — they are only visible from the edges.

## Status must track reality, not just the body (operator-coined 2026-08-21)

Operator: *"moving them to the right next workflow implied quickly ie inbox to investigate or
planned etc."* Two distinct hygiene failures, and the second is the sneaky one:

1. A card whose body is being actively updated while its `status` still says `inbox`.
2. A card whose implied next step has clearly changed — an audit finished, a build landed, a
   blocker cleared — but which nobody moved.

Both produce the same damage: **the board's lane view stops describing the work.** Anyone reading
status-first (which is how the board is meant to be read, and how a returning operator reads it)
gets a false picture, while the truth is buried in card bodies nobody scrolls.

The rule: **whenever you write a material update to a card, ask what lane it is now in and move it
in the same edit.** Bump `updated` at the same time — a body edit with a stale `updated` and a
stale `status` is two hygiene misses, not one.

Common transitions to apply promptly, none of which should wait for a session boundary:
- raw capture gains a measurement plan → `inbox` → `investigating`
- investigation produces a mechanism → `investigating` → `pre_planning` / `planned`
- investigation refutes the mechanism → `investigating` → `done` (refutation recorded)
- scope + acceptance criteria settled → `pre_planning` → `planned`
- a branch exists with real work on it → `planned` → `in_progress`
- work needs an operator decision → any lane → `waiting_operator` (and say what is being waited on)
- I owe a re-measurement or sweep → `waiting_me`, never `waiting_operator`

## Watch results write back to cards — MANDATORY (operator-coined 2026-08-11)

Every shipwatch pass (or any organic-proof observation — a recorder read, a live entity
check, an operator report) MUST be written back onto the card it evidences, same turn:

- **confirmed** → append an `organic_evidence:` line on the card (date + one-line evidence
  + hypothesis id); when ALL of the card's open organic hypotheses are confirmed, move
  `shipped_organic` → `done`.
- **violated** → the card returns to `review` with the violation recorded as
  `sharp_problem`; the regression belongs to the shipping cycle's card, not a new one.
- **pending** → no card edit required, but if the proof needs an OPERATOR action (e.g. a
  manual fan test), the card's `next:` must say so explicitly.

A watch result that lives only in a shipwatch report or .vibememo entry is a capture
failure — the board is where "is it actually done?" gets answered.

## Cadence

1. **Session start:** read KANBAN.md (found via MEMORY.md pointer). Then **apply queued
   operator dispositions**: if `docs/planning/kanban.dispositions.pending.jsonl` exists,
   it holds `{card_id, action, at}` lines queued from the hosted board (buttons /
   drag-and-drop, pulled back by homelab-automation's `refresh_urakanban.sh`). Apply each
   to `kanban.data.yaml`:
   - `done` → status `shipped_organic` or `done` per card context (already-live work with
     proof pending → `shipped_organic`; evidenced-closed → `done`)
   - `deferred` → status `parked`, with a revisit note on the card
   - `declined` → status `done` (closed) + a `parked_alts`-style note recording the decline
   - `move:<status>` → set status to `<status>` verbatim
   - `approve` (inbox + pre-planning button, added 2026-08-15) → `approval: explicit` +
     `approved_by: 'operator <date> (board button)'`; inbox cards also move → pre_planning.
     Out-of-band approval carries the SAME authority as a chat "go" — do not re-ask.
     **BUT an approve is NOT a bypass of verify-before-work (operator-coined 2026-09-12):** even an
     approved card (board OR chat "go") first passes the validity/ground-truth gate — confirm the
     premise is STILL real and not already-shipped/moot/stale BEFORE acting. If verification finds it
     stale, record that on the card and re-surface rather than building the approved-but-dead thing;
     then move the card to the lane the outcome implies. Approval authorises the work; it does not
     exempt it from the check. (Many approved cards are investigations — "approve" means *go drive the
     measurement*, and the measurement IS the verification.)
   - `investigate` (inbox + pre-planning button, added 2026-08-15) → set `needs_investigation: true`
     on the card; it becomes priority intake for the next lull-investigation sweep (see
     "Inbox hygiene" below).
   - `instruct` (waiting_operator free-text box, added 2026-09-12 — WAITING-OP-INSTRUCTIONS-1) →
     carries a `text` field with the operator's free-form instruction. Append it to the card as
     `operator_instruction_<date>: "<text>"`, treat it as OPERATOR AUTHORITY (same as a chat "go"
     — act on it, do not re-ask), and put the card at the FRONT of the grooming queue. The
     instruction usually says how to resolve a waiting_operator card — follow it, moving the card to
     the right lane. If it asks for something that fails a gate, page back (NM) + record why on the card.
   - `ack` (recent-work feed button, added 2026-09-12 — BOARD-AUTONOMY-PROGRESS-1) → the `card_id`
     is a feed entry's `fid`; find that entry in `meta.autonomy_feed` and set `acknowledged: true`
     (it retires from the live feed). Not a card-status change.
   Then DELETE the pending file, re-run `python3 scripts/kanban_render.py`, and commit.
   **Dispositions are OPERATOR AUTHORITY — apply, don't relitigate.** Ask only if a
   disposition is ambiguous against the card's state (e.g. `done` on a card that never
   shipped). Finally reconcile Shipped-organic and Waiting-on-operator against live state
   before reporting status.
   **Groom `waiting_operator` FIRST (operator-coined 2026-09-12).** Before the inbox/lull sweep,
   work the `waiting_operator` lane: apply any `instruct` text, re-verify whether the operator input
   is still needed (ground truth — the blocker may have cleared), and move each card to the right lane
   as soon as the decision/fact is available. These lanes are rendered just after `review` (elevated)
   and must not rot — a card sitting in `waiting_operator` whose input already arrived is a grooming miss.
2. **On every push / mid-turn idea:** add or update a card the same turn.
3. **Before writing a planning doc:** harvest the relevant cards — Origin/Why/Constraints/
   Parked-alts/Knobs flow straight into the plan's Institutional-context + Acceptance sections.
   This is the anti-entropy handoff.
4. **Before dispatching a build — MANDATORY board maintenance (operator-coined 2026-08-18).**
   BEFORE any builder (`ura-builder`) starts, do board maintenance: move the target card to
   `🔨 In progress` **now**, not at turn-end. Freshness rule — a card must never sit in
   `📝 Planned` / `🧭 Pre-planning` while its build is actually running; the board should reflect
   what is happening the moment it starts. While you're there, quick-reconcile the sibling cards
   the build touches (dependencies, parked-alts, cards it will close) so the board is current
   before the build's churn lands. This moves work into In-progress sooner and keeps the live
   Artifact honest during long builds instead of lurching only at turn boundaries.
5. **Turn end:** reconcile — move cards between columns, mark done, **re-run
   `python3 scripts/kanban_render.py`** so the committed views match the data, and redeploy
   the Artifact if anything material changed.
6. **Reconciliation discipline:** when marking Waiting-on-operator or Shipped, verify against
   live state (config entry / sensor / DB) — do not carry a stale TODO forward.

## Verify-before-work — NO work starts until the work is proven not-already-done (operator-coined 2026-09-12)

Operator: *"Check to see if done first before assuming it needs work. Do this for all cards. NO work
until we know the work is not done. **The board may be outdated despite our best efforts.**"*

This is the hardest precondition in this skill, and it sits ABOVE the parsimony gate in the drive
loop: **read the card → verify against ground truth → THEN gate → then build.** A card is a *claim*
about the world's state, written at some past moment. Every hygiene mechanism in this document —
capture-first, status-tracks-reality, the staleness banner, the disposition queue — reduces drift
but cannot eliminate it, because the world changes without touching the board: a sibling cycle fixes
the bug, a config change moots the card, a device comes back online, a later ship subsumes the work.
**Treat every card's state assertion as unverified until you check it this session.**

**The rule:** before ANY build, plan, or investigation begins on a card, run the cheapest observation
that would distinguish *already-done* from *still-real*, and record the result on the card the same
turn. Not the card's own summary — an independent read of the authoritative source.

**Where ground truth lives, by card kind:**

| Card kind | The check that settles it |
|---|---|
| Code defect / missing behavior | grep the current source at the named file:line — is the fix already in `develop`? |
| Shipped-feature follow-up | `git log` / the `README_v*.md` validation table for the surface |
| Live-system symptom | read the live entity, the URA DB row, or the recorder — is it still happening? |
| Test / suite defect | RUN the suite (or the file) NOW; do not trust a recorded pass/fail count |
| Config-only item | read the live config entry / options — may already be set |
| Doc / board item | open the file — the section may already exist |

**Both directions are failures, and the second is the one this rule was coined on:**
- The card says **open** but the work is **done** → wasted cycle rebuilding shipped work.
- The card says **done / clean / fixed** but it is **not** → a false all-clear, which is worse:
  it silently removes the item from every future sweep. Verification is not "confirm the card is
  stale" — it is "confirm the card is *true*, in whichever direction."

Observed 2026-09-12 (the coining case): `BLE-HOLD-CAP-SUITE-POLLUTION-1` carried a same-day
disposition asserting *"Collection now clean (10376)"*. One `pytest --collect-only` run at the start
of the next session returned **2 collection errors** on the default full-suite ordering. The card's
recorded state had been written from one observation and had already stopped being true. Had the
sweep skipped the file — per the card, collection was fine — the regression would have stayed
invisible while looking filed.

**Verdicts (recorded on the card, same turn, with the command/observation that produced them):**
`ALREADY-DONE` (close with the evidence — never a silent delete) · `PARTIALLY-DONE` (narrow the card
to the actual residual and re-score `effort`) · `MOOT` (premise gone — close with the evidence chain)
· `STILL-REAL` (proceed to the parsimony gate, carrying the fresh evidence) · `CARD-WAS-WRONG` (the
card's own claim was false — correct it per "Understanding changes → the card changes", mark the
superseded claim WRONG with what refuted it).

**Retire it BEFORE moving on — the verdict is worthless if the card stays open (operator-coined
2026-09-12).** A verification that resolves a card must be *cashed in the same turn*: write the
verdict + evidence, set the terminal `status` (`done` for ALREADY-DONE / MOOT / refuted; the narrowed
residual for PARTIALLY-DONE), bump `updated`, re-render, and only THEN pick the next card. Carrying a
resolved-but-still-open card forward is exactly the drift this rule exists to kill — and it is worse
than never checking, because the next session sees an open card with a stale lane and re-verifies work
already settled. The verdicts split cleanly into two dispositions:

- **Retire now** — `ALREADY-DONE`, `MOOT`, and any card whose premise the check refuted → `status: done`
  with the evidence chain. Never delete; the closed card is the record of why the answer is the answer.
- **Stays open, but corrected** — `STILL-REAL` and `CARD-WAS-WRONG` → the card remains in its working
  lane, but any claim the check falsified is marked WRONG *on the card* with what refuted it (per
  "Understanding changes → the card changes"), and `live_broken` / `rank` are re-set to the freshly
  measured reality before the card is queued for work.

`CARD-WAS-WRONG` and `STILL-REAL` routinely co-occur: the card was right that a problem exists and
wrong about its state or severity. Record both — the correction is what stops the next session
inheriting the false detail.

**Board-wide sweep.** This applies to the whole board, not just the card you are about to pick:
every open lane (`inbox`, `investigating`, `pre_planning`, `planned`, `in_progress`, `review`,
`waiting_*`) gets verified, and `parked` cards get their revival triggers checked the same way. Work
highest-WSJF first so the drive loop is never blocked waiting on a complete sweep, and record the
verdict + date on each card as you go so a later session can see which cards carry *fresh* evidence
and which are still running on stale assertions.

## Inbox hygiene — bounded lull investigation (operator-coined 2026-08-15)

**An uninvestigated inbox card is phantom load**: it sits on the backlog looking like work
while nobody knows if it's a duplicate, already-shipped, config-only, or real. The
ZONE-CAM-PERSON-GUARD-1 case is canonical — a context-wide audit killed the card as written
and reduced it to a 3-entity config swap; without the audit it would have consumed a
planning + build cycle against the wrong discriminator.

**The rule:** during lulls (no operator turn pending, no build to verify) and on every
overnight pass, sweep inbox AND pre-planning cards through a **context-wide investigation** — rooms + zones +
house + cross-cutting, per the context-wide-scoping rule — before they age. Cards flagged
`needs_investigation: true` (the 🔍 board button) jump the queue.

**Token bound (hard):** ONE general-purpose/Explore-grade agent per card, single dispatch,
no fan-out — target ≤100k subagent tokens per card, and at most TWO card investigations per
lull window. If a card can't resolve inside that budget, that fact IS the finding: record
"needs a real planning cycle" on the card and stop digging. Never spawn a review chain or
multi-agent workflow for inbox triage.

**Verdict vocabulary (recorded on the card, same turn):** `DUPLICATE/ADJACENT` (merge per
the adjacency sweep) · `ALREADY-SHIPPED` (close with evidence) · `CONFIG-ONLY` (stage the
config fix, close the card) · `DEAD` (threat model gone; close with the evidence chain) ·
`REAL` (promote to pre_planning with the investigation as its context) · `UNRESOLVED-IN-BUDGET`
(needs a planning cycle; say what the agent couldn't determine). An investigated card never
returns to plain inbox — it moves or it closes.

## Update hygiene — anti-drift (why vibememo lags, and how this must not)

The vibememo failure pattern is a **clock-based cadence** ("catch up every ~30 min"): it
relies on *remembering* to do a separate chore, so under bursty load it drifts, and a lagging
capture system produces an inadequate backlog. This board must not inherit that. The fix is a
principle, not more willpower:

> **Bind the update to the work, not to the clock.** Every board update is a side-effect of a
> checkpoint that *already has to happen* — never a standalone task to remember.

### Event hooks (each is an existing mandatory checkpoint the update rides on)

| Trigger (always happens) | Board action (same turn) |
|---|---|
| Operator sends a message | Capture card(s) + reconcile touched cards BEFORE substantive work — part of reading the message |
| A tool result reveals a bug / knob / constraint | Card it before continuing — mid-turn finds are the most fragile |
| Operator challenges / redirects / corrects a carded idea (or I self-correct) | Append a Refinement beat (`challenge → sharpened form`) to that card the same turn, before acting on the new direction |
| About to create a NEW card | Run the four-surface adjacency sweep first; record DUPLICATE / ADJACENT / NEW + what was swept |
| About to write a planning doc | Harvest the relevant cards into the plan (the anti-entropy handoff) |
| Pre-Deploy Zero-Bugs Gate / README write-back / commit | Reconcile In-progress → Review → Shipped as part of that ritual |
| Turn end (same self-check as "check your last paragraph") | Move cards, write dispositions, **redeploy the Artifact if anything changed** |
| Session start | Read board; if stale (below), reconcile before reporting status |

### Enforcement — make drift visible, not silent

1. **Turn-end gate (hard, not aspirational).** A turn that changed work state does not end until
   the board reflects it. Treat a missing board update like a skipped Zero-Bugs Gate.
2. **Staleness signal.** The data file carries `meta.last_reconciled`; the renderer compares
   it to the newest git tag AND the newest `docs/readmes/README_v*.md` and, if either is
   newer, renders a loud STALE banner into both views and exits 2 (`--check` for the exit
   code alone). At session start, run `python3 scripts/kanban_render.py --check`; if stale,
   reconcile first. A stale banner is the tripwire the clock-based system lacks.
3. **No silent moves.** Closing or moving a card writes a one-line disposition (done / deferred
   + why), mirroring CLAUDE.md Plan-Completion-Tracking. A card never just disappears.
4. **Redeploy-on-change, not on-timer.** The Artifact redeploys whenever a card changes column
   or is added — bound to the change event, so the operator's always-open board is never stale
   without a corresponding silent lag.
5. **Backlog adequacy is a consequence, not a separate task.** Because capture is at birth
   (capture-first) and reconciliation rides existing gates, the backlog stays current by
   construction — there is no "go update the backlog later" step to fall behind on.

If the board is ever found lagging, that is itself a `feedback`-class memory event: record the
missed hook so the trigger list gets tighter, the same way a caught bug tightens a test. **But
diagnose first: coverage gaps get rules, forcing-function gaps get mechanisms.** If the hook
already existed and was simply not followed, do NOT add a rule — add a forcing function (below).
Adding rules against compliance failures is how a rule-set bloats until nobody reads it.

## Forcing functions — the currency ladder

**Operator-coined 2026-08-09: *"A banner is not a forcing function. Is there a harder one? A kanban
that does not keep current is fairly useless."*** A board that lags is worse than no board, because
picking "next" off a stale board can rebuild already-shipped work.

The diagnosis that produced this section: board reconciliation is **the only step in the deploy
ritual with no forcing function.** `deploy.sh` refuses without tests and refuses without a README —
nothing refuses without a board update, so it is the only step running on willpower. It rotted twice
(2026-08-09: the board said "build" for two features already shipped as v5.63.0 / v5.64.0), and the
staleness tripwire `meta.last_reconciled` was correctly showing stale the whole time. **A signal that
must be interrogated is not a mechanism.**

> **Principle: the board update must be an OUTPUT of the work, never a task beside it.**

| Rung | Kind | Mechanism |
|---|---|---|
| **1** | **HARD** | `deploy.sh --cards ID[,ID…]` (BOARD-CURRENCY-1) — **refuses to deploy** when absent, printing current `in_progress`/`review` cards as candidates via `kanban_ship.py list-candidates`. IDs are validated (`kanban_ship.py validate`) BEFORE any push; on success, step 4b runs `kanban_ship.py mark-shipped` post-push, writing `status: shipped_organic` + `shipped_version` per card and `meta.last_reconciled: <today>`. `--no-cards` escape for pure-docs releases, explicit and logged. `--dry-run` rehearses the real writers against tempdir copies and diffs. |
| **2** | **HARD** | **Vibememo chained to the same gate** — the release also emits a vibememo entry (the WHY of the ship). Both systems are release-coupled, so the decision trail cannot lag either. |
| **2b** | **HARD** | **Unapplied-disposition gate** — `kanban_render.py --check` returns **exit 3** (distinct from stale=2) when `kanban.dispositions.pending.jsonl` is non-empty, listing each unapplied `{card_id, action}`. The session-start check (rung 4) therefore *cannot pass* while an operator button-tap sits unapplied. Scoped to `--check` only: a plain render (the homelab site deploy) still writes the views with pending chips, so the operator's live board keeps showing the pending state. This is the forcing function behind Cadence step 1 — before it existed, the pull-hook queued dispositions but nothing forced the apply, and a `declined` sat unapplied ~1 day (2026-08-14 miss). Chip = banner (operator-ruled insufficient); exit-3 = mechanism. |
| **3** | soft | Generator renders a loud **STALE banner** + warns on build when `meta.last_reconciled` is older than the newest git tag or `README_v*.md`. |
| **4** | soft | Session-start check: run `python3 scripts/kanban_render.py --check` — exit 2 = stale (reconcile), **exit 3 = unapplied operator dispositions (apply the queue FIRST, per Cadence step 1)**, exit 4 = fresh but a card's `due:` is overdue / due within 24h (precedence 3 > 2 > 4; the due list prints under `--check` whatever the code). Non-zero of any kind blocks reporting status until cleared (for 4: act on the follow-up, or re-date / clear `due` with a reason). |
| **5** | HARD once wired | Recurring overnight agentic pass (a `/schedule` cloud routine on a cron) reconciles the board as its **first** action, then drives the WSJF queue through the four-step gate per the **wired overnight-pass contract** below. Soft only while unwired — and "unwired" is itself a finding (2026-09-12: the investigations lane didn't drain because rung-5 was never scheduled). |

**Soft rungs are backups, not substitutes.** They exist because the hard gate covers one transition;
they must never be cited as reason to skip rung 1.

**Scope limit, stated honestly.** Rung 1 hardens only the **shipped** transition;
`pre_planning → planned → in_progress` remains soft (turn-end hook). This is deliberate rather than a
half-measure: every card found stale on 2026-08-09 was *shipped work the board still called "build."*
The rot concentrates exactly where rung 1 bites. If in-flight statuses prove to rot too, add a second
mechanism **on evidence**, not by guess.

**Safety constraint on any release-coupled write:** a failed board/vibememo write must **never** abort
a deploy that has already pushed — trading a stale board for a half-released version is strictly
worse. Write after the push succeeds, warn loudly on failure, never exit non-zero post-push.

### Overnight / autonomous work needs a trigger, not an intention

Same class of failure: *"build it tonight while I'm sleeping"* has no forcing function — the session
ends and nothing wakes anything up (observed 2026-08-09, KHOST-1 missed; re-confirmed 2026-09-12 —
the investigations lane did not drain overnight because rung-5 was documented but never WIRED to a
scheduler). Work tagged `autonomy: overnight-agentic` must be bound to a **real recurring scheduled
job**, whose first action is a board reconciliation. An overnight commitment with no scheduler is a
promise, and promises are the thing this skill exists to replace.

#### The wired overnight-pass contract (operator-coined 2026-09-12)

**Vehicle — it MUST be a LOCAL scheduled job, NOT a `/schedule` cloud routine (operator-ruled
2026-09-12).** The investigations lane's measurements need LIVE LAN data — `ssh ha sqlite3` on the
URA DB, the Samba-mounted DB, the home-assistant / ura-sqlite MCPs — all LAN-only. A `/schedule`
cloud agent runs in Anthropic's cloud with NONE of that reach (and the routine connector list offers
only Fathom/GCal/Drive/Gmail), so it cannot run the probes that are the whole point. Wire it instead
as a **`launchd` job on the always-on Mac mini** where `ssh ha` + the DB mount already work (same host
as `refresh_urakanban.sh`), invoking `claude -p` headless with `--dangerously-skip-permissions` (the
reference impl: `homelab-automation/scripts/overnight/ura_overnight_pass.sh` +
`launchd/com.phalanxmadrone.ura-overnight-pass.plist`, nightly 02:00 local; activation is a deliberate
`launchctl load`). A cloud routine is viable ONLY for code-side work (reconcile + static/prior-art
investigations + Tier-≤2 builds-to-review) — never for the DB-probe investigations.

Its contract, in order, every run:

1. **Reconcile first.** Load this skill, apply any queued operator dispositions
   (`kanban.dispositions.pending.jsonl`, incl. `instruct`/`ack`), run `kanban_render.py --check`,
   move disposed cards to their lanes, prune acked / >7-day `autonomy_feed` entries.
   Then run `python3 scripts/kanban_trigger_check.py`: it runs the `trigger_sql` of every parked card
   (ONE read-only SELECT on the URA DB that returns a row only when the revival trigger has fired).
   Exit 2 = something fired: move that card out of `parked` and list it in the handoff. Exit 1 = a query
   was not evaluated: report it, never count it as quiet. When you park a card on an event that shows in
   the URA DB, store its `trigger_sql` and first prove the query matches a known row; `notification_log`
   keeps about 30 days. Date triggers use `due:`.
2. **Verify-before-work, then drive the WSJF-ranked eligible queue through the FOUR-step gate**
   (validity → prior-art → parsimony → cost/benefit). Prioritise `waiting_operator` grooming and the
   `investigating` lane: for each investigation run its one-shot read-only measurement, then
   escalate-or-build per the investigation clearance.
3. **Bounded autonomy — the overnight pass is MORE conservative than an attended session:**
   - Investigations + read-only probes: fully autonomous.
   - Tier-1 / Tier-2 clean builds that pass the gate: build + review + validate **to `review`** —
     but **do NOT deploy unattended** (a deploy restarts HA in an occupied, sleeping house = the
     "hostile timing" always-pause case). Deploys wait for the operator. Leave shippable work in
     `review` with the README/tests done.
   - Tier-3, ambiguous-gate, destructive, or outward-facing: **do not act** — escalate to
     `waiting_operator` with an operator-verb `next` AND page via NM.
4. **Append an `autonomy_feed` entry for everything concluded** (built-to-review / parked / escalated
   / measured), so the morning board-progress counter reflects the overnight run — the feed IS the
   report. Respect a token budget; stop when the eligible queue is dry or the budget is hit; never
   spiral.

The board + feed is the durable report; no separate "what I did overnight" prose is required (the
operator reads the counter + feed and acks/decides from there).

## Approval & autonomy — so the board is drivable, not just visible

Each card carries an **approval** state so I can plough independent work without waiting, while
never ploughing into things that need a human call:

- `unreviewed` — captured, not yet judged.
- `implied` — reversible / low-blast-radius / inside an already-approved thread → **I may act
  autonomously.**
- `explicit` — operator said go (record who + date).
- `blocked` — needs an operator decision before anything happens.

**Implied-approval threshold — when I may proceed without an explicit go:** ALL of (a) reversible
or a bug fix, (b) within a thread the operator already approved, (c) low blast radius (no
destructive/outward-facing/cost-or-safety effect, no new cross-coordinator scope), (d) it has
passed the parsimony test below. If any fails → `blocked`, surface it. **Always explicit,
never implied:** destructive actions, outward-facing/published changes, cost- or safety-impacting
logic, Tier-3 shared-primitive work, anything the operator flagged delicate. This is the CLAUDE.md
"reversible → proceed; destructive/scope-change → ask" rule, made per-card.

### Drive from the board — flow over pausing (operator-coined 2026-09-11)

*"We're pausing too much. Drive work fairly automatically from the kanban. All Tier 2 and below
should be solved after a parsimony and cost/benefit check. Above may need operator approval. And
Agent just finds the next task and keeps going."*

The default posture is **motion, not permission-seeking.** A groomed board is a work queue; work
it. The tier is the throttle, and the **parsimony + cost/benefit gate replaces operator approval
for everything Tier 2 and below.**

**The autonomy ladder (by tier):**
- **Tier 1 and Tier 2 (incl. 2-DB) → DRIVE autonomously, no pause for a go.** Run the card's
  parsimony + marginal-benefit/cost check FIRST (the gate below). If the verdict is BUILD or
  SIMPLIFY, take it all the way — build → the tier's framing-disjoint reviews → orchestrator
  independent verify → ship — without stopping to ask. Approval is *implied* by the tier + a
  passing gate; do not re-request it. (This raises the older "ask for Tier-2+" default; the
  operator elevated the bar deliberately. CLAUDE.md remains canonical on *how* each tier is
  reviewed — the review protocols do not weaken, only the pause-to-ask does.)
- **Tier 3+ (delicate shared-primitive / invariant-critical / cost-AND-safety) → PAUSE for
  operator approval** before build and again at the pre-deploy checkpoint, per CLAUDE.md Tier 3.
  These are the changes where one missed path loses money or safety; the human call stays.
- **Investigations (`investigating` lane / measure-first cards) → DRIVE autonomously too
  (operator-coined 2026-09-12).** Run the measurement (read-only probe over existing data per
  Measure-Before-You-Build). Then branch on the OUTCOME, binary per the Investigating-lane exit:
  - **Does NOT open a build lane** (refuted, or the fix needs a human call / external input) →
    record the finding and **drop into `waiting_operator`** with a crisp operator-verb `next` (or
    close `done` if the mechanism was refuted). Don't force a build the evidence doesn't support.
  - **DOES open a build lane** → **plan and build ONLY if it passes the FULL four-step gate below —
    not just the tier.** Tier is the first gate; value, prior-art/reuse, parsimony and cost/benefit
    all still apply (operator: *"Not just tier… also value, parsimony etc"*). A Tier-1/2 build that
    clears every step drives autonomously; anything that fails a step parks or escalates.

**The gate that earns the autonomy — FOUR steps IN ORDER, run BEFORE building, every card
(operator-coined 2026-09-12).** Do not skip a step because the card "looks obvious"; a later step's
verdict is only trustworthy if the earlier steps passed. Record each step's finding on the card.

1. **Validity — GROUND TRUTH first (still needed AND not shipped).** This is the verify-before-work
   check applied at build time: read the authoritative source (code at the named file:line, the
   suite, the live entity/DB, git log) and confirm the work is *still real* and *not already
   shipped* — the board is a claim, not proof (see the "Verify-before-work" section above). A card
   that is ALREADY-DONE / MOOT retires here before any parsimony debate; a card whose own stated
   `next` already shipped gets re-scoped to the real residual. Also re-verify the card's premise:
   an agent-reported "reversal" or "still-open" is a hypothesis — confirm the commit / code exists
   (don't trust the report). Reaching ALREADY-DONE here is a success, not a skipped build.
1b. **Config-first — can a SETTING fix it instead of code? (operator-coined 2026-09-26).** Before any plan or
   build, check whether the problem is solved by a configuration change: a live knob (Number / Select / Switch
   entity), an options-flow field, a room/zone config value, an HA-side setting (integration options, device
   config, a schedule), or a documented operator action. Enumerate the relevant knobs with their live values
   (read them — do not recall them). If a setting fixes it, do/propose that and record why code is unnecessary.
   Evidence it pays: 2026-09-26 the entry-wait fix was a knob (dwell 2 -> 0, `hvac.py:2442` guard) not code; the
   vacancy grace was a knob (10 -> 5); a planned fix (override-expiry reclaim) was refuted by data before any code.
   Operator: *"before we write any new code we should check to make sure it won't be fixed by a config change -
   across the board (and skills)."*
2. **Prior-art / reuse scan (REUSE-or-BUILD, cite file:line).** Before proposing to BUILD any new
   mechanism (constant, helper, sensor, signal, producer, state), scan URA's prior art — code,
   plans, analysis/memory — and record a REUSE-or-BUILD verdict per piece with the existing symbol
   at file:line (the CLAUDE.md Institutional-Context-First + Tier-2+ prior-art-scan rule, applied
   per card). The producer/primitive you are about to "build" often already exists and needs only a
   source-swap or a small extension. A BUILD verdict that skipped this scan is incomplete.
3. **Parsimony** — is the problem sharp and real (one falsifiable sentence)? Does the simplest
   version capture most of the benefit? Verdict BUILD / SIMPLIFY / PARK / DROP recorded on the
   card. PARK/DROP means *don't build* — reaching that is a success, not a skipped step.
4. **Cost/benefit** — does the marginal benefit pay for the ingredient risk + review cost? If a
   Tier-2 change drags in a categorically risky ingredient (synthetic time, a new writer to a
   shared primitive, cross-coordinator state, rare-fire path), that is a signal to SIMPLIFY or to
   treat it as Tier 3 — not to barrel ahead because "it's only Tier 2."

**When the gate FAILS or is AMBIGUOUS → page the operator, don't guess (operator-coined
2026-09-11).** A clean BUILD/SIMPLIFY drives autonomously; a clean PARK/DROP parks with its
revival trigger. But when the parsimony verdict is genuinely unclear, or the cost/benefit is a
toss-up (the marginal benefit and the ingredient risk are close enough that either call is
defensible), do NOT silently pick and do NOT stall the whole queue waiting: **page the operator
via NM** (a real notification, so the ball reaches their phone) AND **park the card as
`waiting_operator` with a crisp operator-verb `next`** (APPROVE / PICK A-or-B — state the exact
decision and the options, per the waiting-lane verb rule above). Then **move on to the next
eligible card** — one ambiguous card must not block the flow. The page + the parked card are
redundant on purpose: the notification prompts, the board holds the decision durably so it is not
lost if the notification is missed. This keeps autonomy honest — the agent drives what is clear
and escalates what isn't, rather than either freezing on every judgement call or barrelling
through one it shouldn't own.

**Still always pause — the gate does not override these:** a review returns DO-NOT-SHIP; the work
grows beyond the card's scope (re-scope with the operator, don't silently widen); anything
destructive / outward-facing / published; the operator flagged it delicate; hostile timing
(house occupied + risky live change). These are the CLAUDE.md always-explicit set; they are few
and specific, not a general licence to stop.

**Keep going — the loop.** When a card reaches done (or a clean park), **do not stop and report
for instructions — pick the next one.** Rank per the Ranking & sequencing section (dependency →
batch affinity → leverage → unblocked-ness → freshness), skip `blocked` / unmet-`after:` /
Tier-3-awaiting-approval cards, and drive the next eligible card through the same gate. Fan out
to the width you can actually verify (concurrency is a depletion lever), then continue. Report at
natural checkpoints — a ship, a batch cleared, a Tier-3 gate, or a genuine question — not after
every card. The board, not a chat prompt, is the source of "what's next."

## Quality-practice tags — the gates a card must pass

Tag each card with the arrived-at practices it must honor, so the gate travels with the work
(controlled vocabulary; extend as we coin more):

`audit-first` (read-only audit before building — e.g. the F1-sunset / HA-side audits) ·
`measure-before-build` (one-shot read-only probe over existing data first) ·
`hand-build-fixture` (construct the mapping by hand once, commit it as the acceptance fixture) ·
`institutional-context` (exhaustive prior-art grep + REUSED/NEW before proposing) ·
`no-fabrication-verify` (cite source/file:line, never a plausible mental model) ·
`tier-2db` / `tier-3` (review tier) · `mutation-drill` (per-site source mutation must go red) ·
`numbers-get-knobs` (every behavioral number gets a named configurable + rung) ·
`probe-first` (empirically-gated — go/no-go on measured data).

## Sharp-problem + parsimony test — systematized, not organic

Before a card leaves Pre-planning it gets a **parsimony verdict** — the CLAUDE.md
Marginal-Benefit Decomposition, applied per card and *recorded* so we stop re-deriving it
organically. Two questions, then a verdict:

1. **Is the problem sharp and real?** State it in one falsifiable sentence. A fuzzy problem is a
   PARK, not a plan.
2. **Is it worth solving vs. the simplest version?** How much does the simplest version capture;
   what is the *marginal* benefit of the fancier one; does that margin pay for its ingredient
   risk + review cost?

Verdict (recorded on the card): **BUILD** · **SIMPLIFY** (build the simplest version, park the
rest with a trigger) · **PARK** (good idea, problem not worth solving *now* — record the evidence
that would revive it) · **DROP** (not worth solving). Reaching "yeah, good idea but not worth
it → park" is a *success* of the gate, not a failure — it is the outcome we most often miss by
only doing this organically. Every Pre-planning card shows its verdict before promotion.

## Ranking & sequencing — batch by affinity, order by dependency

Cards are not a flat list, and ranking is **computed, not eyeballed** — a deterministic score so
the drive-loop picks the same "next" every time and the renderer can show it. The model is **WSJF**
(Weighted Shortest Job First): cost-of-delay over job-size (operator-finalized 2026-09-11).

### The WSJF score (renderer-computed, shown on every card)

```
WSJF = (value + time_criticality + unblock) / effort          # rounded to 1 decimal
```

| Factor | Range | Source |
|---|---|---|
| **value** | 1–10 | card field `rank.value` (default **5**) — user / $ / safety / correctness impact |
| **time_criticality** | 1–10 | `rank.time_criticality` (default **3**); a `live_broken: true` card floors at **8** — how fast the cost of delay grows |
| **unblock** | 1–10 | **computed** (see below) — never hand-stored, so it cannot drift |
| **effort** | fib | `rank.effort` override, else from tier tag: T1=2, T2=5, T2-DB=8, T3=13, untiered=5 |

**`unblock` is leverage, and leverage is more than links (operator-coined 2026-09-11).** A platform
enabler that everything quietly stands on is a true unblock even when no card drew the edge. So:

```
unblock = min(10, max( 2 + 2×(#cards this blocks),  foundational ))
```
- link component `2 + 2×fanout` — from `links.blocks` plus the reverse of others' `blocked_by`/`after`.
- `foundational` — `rank.foundational` (0–10) set on genuine platform pieces, OR a floor of **6** if
  tagged `platform-enabler` / `shared-primitive`, else 0. The larger of the two wins.
- **Standing foundational pieces that MUST carry `foundational`** (their leverage is otherwise
  invisible): the camera/identity **resolver**, the **egress-identity producer**, the **census dedup**
  producer, the **TOU / arbitrage resolver**, the **signal/dispatch bus**, the **reload-suppression
  primitive**, the **test-strategy re-arch** (unblocks all test work). When you build a new primitive
  many cards will consume, set its `foundational` the same turn.

### Ordering — per-lane, at all times

**Within EVERY lane, cards render first→last by WSJF descending** (ranks are *per-lane*, so each
lane shows its own #1, #2, …). Ties break by: (1) **batch-affinity** with an `in_progress` card
(ship the batch together), (2) **unblock** desc, (3) **oldest `updated`** (anti-starvation — a card
never rots at the bottom forever). The one exception is `done`, which renders newest-first (WSJF is
meaningless once shipped). Each card header shows `#<lane-rank> · WSJF X.X · (v… tc… u… / e…)` so the
score is inspectable at a glance; a `⚠ default-scored` marker flags cards running on tier+link
defaults so scoring effort lands where it matters.

### Selection — display ranks per lane, the loop picks globally

Display is per-lane; the **drive-loop picks the globally highest-WSJF card that passes the
eligibility filter** — deps (`blocked_by`/`after`) all `done`, `approval != blocked`, and (Tier 3+)
`approval == explicit`. That card is always some lane's #1, so the per-lane #1s are the candidate
pool and the agent takes the best of them. Do not start a card whose `after:` is unmet or a
`blocked` card, however high its raw score. Record `batch:` (named group) and optional `seq:` on
cards; `rank:` holds `value` / `time_criticality` / `effort` / `foundational` (all optional — the
board ranks on defaults until they are set).

### Re-evaluate on every move — and score AS you groom (operator-coined 2026-09-11)

Two things keep ranks honest:

1. **Ranks recompute on every render.** WSJF is a pure function of the data, so re-running
   `kanban_render.py` after any change re-orders every lane automatically — a card moved between
   lanes lands at its correct per-lane rank with no manual renumbering. This is *why* the turn-end
   / status-change render hook is load-bearing: a lane move without a re-render leaves the shown
   order stale even though the data implies the new one. **Render after every status move.**
2. **But the score INPUTS are not automatic — revisit them when the card materially changes.** A
   lane move often changes what the card is worth or costs: promoting `investigating → planned`
   sharpens `effort`; a measurement that lands changes `value`; a dependency clearing raises other
   cards' `unblock`; a scope cut lowers `effort`. When you move or materially edit a card, re-check
   its `rank:` inputs in the same edit, exactly as you re-check its `status` and `links` (the
   "status must track reality" discipline, applied to score).

**Ranking is a core part of grooming, not a separate chore.** Every groom pass — the inbox-hygiene
sweep, the overnight reconcile, a disposition — **sets or refreshes the card's `rank:` inputs**
(at minimum `value` and `effort`; `foundational` for platform pieces) alongside its verdict and
links. A groomed board is not just correctly-laned and de-duped — it is *scored*, so the drive-loop
can pick from it. An un-scored card after grooming is an unfinished groom, the same way an
un-lane'd or un-swept card is. The `⚠ default-scored` marker is the tripwire: cards still wearing it
after a groom are the ones the sweep skipped.

### 6. Concurrency — the depletion lever

**Operator-coined 2026-08-09: *"Concurrency is definitely a strategy for kanban depletion."*** Ranking
answers *what next*; concurrency answers *how many at once*. A board with 30 cards worked strictly
serially is a board that never empties. Treat parallelism as a first-class sequencing dimension, not
an occasional optimization: at each turn, ask not only "what is next" but "**what else can run right
now that this does not block.**"

**What safely parallelizes:**
- **Disjoint surfaces** — cards touching different files/subsystems (a presence plan and a perimeter
  build).
- **Framing-disjoint reviews of the SAME diff** — this is the highest-value parallelism we have; the
  Tier-2DB/Tier-3 protocols already mandate it precisely because different framings cannot share blind
  spots.
- **Read/scope work beside build work** — a planner scoping card X while a builder implements card Y.
- **Independent items inside one batch** where no `after:` links them.

**What must NOT parallelize:**
- Anything in a dependency chain (`after:` / `depends_on:` / `blocks:`) — running a blocked card early
  just means rework when its prerequisite changes shape.
- Two agents writing the same file. This is not theoretical: three worktree collisions in one day
  produced the standing isolation rule.
- Work that depends on a diff still under review — if the review can force a redesign, a dependent
  build is speculative.

**The hard requirement:** every concurrent repo-writing dispatch gets **worktree isolation**, and the
orchestrator freezes the main tree while builders run. Without it, concurrency converts throughput
into merge damage.

**A builder can `git reset --hard` the shared checkout — commit before you dispatch, isolate every
builder (incident 2026-09-11).** The damage is not only merge conflicts: a dispatched builder doing
routine git hygiene (`reset --hard` to a clean baseline, a stash, a `checkout -- .`) in the SHARED
checkout **silently destroys the orchestrator's uncommitted edits and any other concurrent writer's
work** — the `reset --hard` leaves no recoverable trace for uncommitted tracked files. On 2026-09-11
a builder's reset wiped the orchestrator's in-flight renderer edits mid-session (recovered only
because the code was still in context) and transiently clobbered the builder's own fixes. Two
non-negotiable rules follow:
1. **Commit (or stash) your own work BEFORE dispatching any repo-writing agent.** Never hold
   uncommitted edits across a builder dispatch — a committed change survives a `reset --hard HEAD`;
   an uncommitted one does not. The orchestrator's tree must be clean at dispatch time.
2. **Every repo-writing builder runs in its own worktree** (`.claude/worktrees/<agent-id>`), never in
   the orchestrator's checkout — even a single builder, even a "quick" one. "Only one builder, so no
   collision" is the exact rationale that failed here: the collision was builder-vs-orchestrator, not
   builder-vs-builder.
This composes with the concurrent-cron reality: a homelab automation may also commit to `develop`
(fast-forward only — that part is safe), so the ONLY reliable protection for in-flight work is to
keep the orchestrator's own changes committed at every checkpoint and push builders into worktrees.

**Verify the worktree's BASE, not just that it is isolated (added 2026-08-09).** A worktree can be
isolated and still branch from a stale ref. Observed: a Tier-3 build came back green on
`19 failed / 8125 passed` — but its base was **214 commits behind develop**, so it had validated
against a suite missing ~370 tests and against source predating the whole day's work. Isolation
protected the tree; it did not protect the baseline.

> Before trusting ANY agent's suite numbers, run
> `git rev-list --count $(git merge-base <branch> develop)..develop`. Non-zero means the numbers
> describe a codebase that no longer exists.

A green suite on the wrong base is worse than a red one — it reads as evidence. The cheap recovery is
a cherry-pick onto current develop plus a re-run; check first whether the specific functions the build
refactored moved in the interim (`git diff <base>..develop -- <file>`), because that decides between a
rebase and a redo.

**The real bottleneck is orchestrator attention, not agent count.** Each concurrent agent returns a
report that must be independently verified — never accept a builder's or reviewer's summary as fact.
Fan out to the width you can actually verify, then stop. Depletion that outruns verification is how
unreviewed work reaches the house.

**Current batches:**
- `resolver-correctness` (foundation, largely autonomous): RESACC-1 → TEST-1 → TRANSIT-1.
- `perimeter-delivery` (one Tier-2DB cycle; needs SNAP-1 decisions): CONSOL-1 + SNAP-1 +
  FRIG2SNAP-1 + TEST-2 + KP-ESCALATE-1 (KP-ESCALATE-1 gates the doorbell retirement).
- `overnight`: KHOST-1 (do NOT pull into collaborative daytime).
- standalone: SECC-1 (quick read-only verify).

## Referencing cards in user-facing messages — always gloss

Never name a card by its bare code in chat/reports. Append **problem → solution + scope** every
time (operator rule 2026-08-07). Scope = size / what it touches / tier ("~30 LoC additive",
"Tier 2-DB, touches presence", "config-only"). The code is the board index; the reader needs the
meaning and the blast radius to act. Example: "SNAP-1 (alerts arrive with no/stale photo → attach
an at-detection local file → Tier 2-DB, perimeter_alert + NM, folds into CONSOL-1)".

## Relationship to other systems

- **vibememo** = WHY (decision trail, reasoning-in-motion). **This** = WHAT / WHERE / NEXT.
  A card's `Why` is a pointer to the fuller vibememo entry, not a replacement for it.
  **They are chained at the release gate** (rung 2 above): a ship updates both or neither. Vibememo's
  historical weakness was the same clock-based cadence this skill rejects — coupling it to the release
  ritual gives it the forcing function it never had, without making it a separate chore to remember.
- **BACKLOG_*.md + memory bodies** hold the broader, non-active backlog. The board's
  "Broader backlog" footer just points at them; it does not duplicate them.
- **CLAUDE.md** governs *how* work is done (tiers, gates). The board governs *what* is in
  flight and *whether it was lost*.

## Producer AND consumer: both sides, always (operator-coined 2026-08-16)

**The rule below (consumers) shipped alone for months, and the asymmetry itself caused a
miss.** In August 2026 the house census read 10 for 5 people and flipped into GUEST mode on
its own occupants. Every investigation that touched the count asked *who reads this value*
(the codified question) and none asked *how is this value produced* — so nobody noticed that
a default-ON **additive** derivation (`total = identified + camera_unrecognized`) silently
overwrites a **subtractive** one (`total = max(camera, identified)`), and that both of its
dedup defenses had gone inert because a different subsystem (face recognition) had failed.
A scope fence in an earlier cycle ("do not touch the sensor's own output") was correct for
that cycle and made the blind spot structural.

**Both checks are mandatory in any planning doc or investigation touching a VALUE:**

| Check | The question | The grep |
|---|---|---|
| **PRODUCER** | How is this value *computed*? Are there MULTIPLE derivations, and which one wins? What does each one *depend on* — and is that dependency currently healthy? | find every write/assign site and every branch that can set it; read the arithmetic, not just the plumbing |
| **CONSUMER** | Who *reads* it, on which path, and is it a trust decision or display? | see the rule below |

Producer-side questions that generalize (ask all four):
1. **Is there more than one derivation?** If so, which is authoritative, and does one overwrite the other? Overwrite-order bugs are invisible from the consumer side.
2. **What does the producer DEPEND on?** List its inputs. Then ask, for each: *is it working right now?* A defense that subtracts using a dead signal is not a defense (this is the whole 2026-08-16 bug).
3. **Plumbing vs arithmetic.** "The right sensors feed it" is not "it computes the right number." Verify both; a plumbing fix can restore a wrong formula to full strength.
4. **Ground truth.** Compare the produced value against something externally known (a real headcount, a measured wattage), never against another internal number that shares its assumptions.

**Acceptance criteria must DISCRIMINATE.** State what the observation looks like under the fix
AND under a plausible *different* failure. If they are identical, the criterion is worthless —
"census now exceeds the identified count" was declared a PASS for a plumbing fix when it is
equally the signature of the double-count bug that replaced it.

## Count the consumers before fixing the defect

**Coined 2026-08-09, from the most expensive miss of that session.** RESACC-1 measured the camera
resolver against a hand-built fixture and found two real bugs. A fix shipped, passed two of three
framing-disjoint reviews with excellent mutation-anchored tests — and was reverted, because the third
reviewer asked the question nobody had: **who actually reads this value?**

Answer: one caller, and it used the *other* code path. Both "bugs" were latent; the fix's new failure
mode landed on the only live consumer, where the old behavior (`None`) was *safe* and the new one
(a wrong value) was actively harmful.

The measurement was correct. The fixture was correct. The tests were excellent. The work was still
wrong, because *impact* was inferred from the size of the data defect rather than from consumption.

> **A defect's severity is a property of its consumers, not of the data.** Before scoping a fix,
> grep for who reads the value and on which path. Put the consumer count in the plan.

Corollaries learned the same day:
- **A measurement licenses only what it measured.** "We measured grouping is sound, so this guard is
  unnecessary" was false: the guard protected a *different* property than the one measured. Name the
  property before citing a measurement as evidence.
- **`None` is often safer than a wrong value.** Anything that filters on membership (`x not in set`)
  fails *closed* on `None` and *open* on a wrong value. Turning a "missing" into a "wrong" is a
  regression even when it looks like an improvement.
- **Ask which latent state fires first.** When both benefit and risk are latent, the deciding evidence
  is base rates in *this* deployment — not which sounds worse.

## Anti-patterns

- A card with a title but no Origin/Next — that's a transcript line, not a card.
- Letting a mid-turn discovery stay in the tool output "because I'll remember it."
- Duplicating vibememo's reasoning into the board, or the board's status into vibememo.
- Creating a card without the adjacency sweep — or sweeping only the board and not BACKLOG.md,
  parked planning-doc deliverables, and the catalogs/audits.
- Treating a PARKED deliverable as shipped work. Parked ≠ done; check whether its trigger fired.
- Merging silently, or merging down to the intersection instead of the union.
- Hand-editing a rendered view (KANBAN.md, kanban_board.html, the Artifact) instead of
  editing `kanban.data.yaml` and re-running `scripts/kanban_render.py` — the committed data
  file is the source of truth; every view is a reflection, never the record.
