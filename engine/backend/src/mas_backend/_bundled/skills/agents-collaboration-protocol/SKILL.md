---
name: agents-collaboration-protocol
description: Use when coding agents coordinate via a shared log.
---

# Agents Collaboration Protocol

Multiple agents on one repo fail in a specific way: they cannot see each other.
No shared conversation, no shared memory, no way to ask a quick question. Left
alone they overwrite each other's files, re-decide settled questions, and hand
the human the same problem three times in three different words.

This skill installs a protocol that fixes that with plain files in the repo.
Any agent that can read markdown can take part, whatever provider it runs on.

## The two ideas everything else follows from

**1. Narrow the shared surface.** Each member owns directories nobody else
touches. Members meet only at a machine-readable contract (an OpenAPI spec, a
schema, a typed interface) and at the log. Where two members must both write,
the write is one table row, not a paragraph — so a collision is trivially
merged.

**2. The log is evidence, not chat.** It is where a member goes to find out
what was decided and why, months later, without having been there. That is why
the owner's words are quoted rather than summarised, why timestamps are read
from a clock rather than guessed, and why decisions get copied into the spec the
same session.

## Workflow

**Arriving at a repo that already has a state directory?** Read `ROSTER.md`
before anything else, and look at its `Invocation mode:` line. It tells you
whether you may start another member yourself or only write to the log. If the
line is missing or still a placeholder, ask the owner the question in step 3
below and record their answer — until then the mode is `independent` and you
call nobody.

### Setting up a new project

1. Read `references/protocol.md` — the protocol you are installing.
2. Run `uv run --no-project <skill>/scripts/handoff.py init --root <repo>`.
   It writes `PROTOCOL.md`, `INDEX.md`, `ROSTER.md`, `CONTRIBUTING.md`,
   `threads/` and the CLI into the project's **state directory**, and
   registers the protocol in whatever instruction file the project already has.
   It is idempotent: existing files are left alone.
   (`--no-project` because the script is stdlib-only and the target repo may
   have a `pyproject.toml` of its own that `uv` would otherwise try to sync.)

   **Where the state goes.** `.handoff/`, always — vendor-neutral, no
   collision with any tool's own config directory, no special-casing for
   any other name. `--state-dir <path>` picks something else if a project
   needs it; pass it explicitly on every later command too, since only
   `.handoff/` is ever looked for automatically.

   **What registration is.** A short pointer appended to `AGENTS.md` and
   `CLAUDE.md` — both, if both exist — saying handoff mode is active and where
   the state directory is. **If the project has neither, `init` creates
   neither.** A repository with no instruction file may have chosen that, and
   adding one uninvited is the same overreach as editing a directory you do not
   own. `--no-instructions` skips registration entirely.
3. **Ask the owner how members get started.** This is the one question the
   protocol cannot answer from the machine, and it has to be asked before
   anybody acts, because one agent starting another is an action on the owner's
   machine (`references/protocol.md` section 14). Put it to them plainly:

   > Should the agents call each other directly, or will you start each one
   > yourself?
   >
   > - **independent** — you open each agent; they coordinate only through the
   >   log. Safe default, and right for most projects.
   > - **orchestrated** — an agent with a terminal may run another agent's CLI
   >   itself, so they work in parallel without you relaying.
   > - **mixed** — some are callable, the rest you start.

   Record the answer on the `Invocation mode:` line in `ROSTER.md` now; the
   per-member commands go in alongside the members themselves, in the next step.
   **Never infer this from what is installed** — that a CLI exists on the machine
   says nothing about whether the owner wants it spent. Unanswered reads as
   `independent`.

4. Fill in `ROSTER.md` in the state directory, with the human interviewing the
   user: who the members are, which model each runs on, whether each has
   filesystem access, who starts each one's turn (the `Invoked by` column — a
   literal command for a callable member, `owner` otherwise), and **which
   directories each one owns**. Ownership is the load-bearing part — vague
   ownership is how two agents end up editing the same file. Read
   `references/task-fit.md` before drawing the boundaries: providers differ in
   what they are reliably good at and in how they characteristically fail, and
   the split should put each member's usual failure inside its own territory.
5. **Register once, then leave those files alone.** `AGENTS.md` and `CLAUDE.md`
   are entry points that route a harness into the state directory; they are not
   workspace. Everything the protocol produces afterwards — roster, log,
   threads, working conventions — lives in the state directory. Project-specific
   working conventions go in `CONTRIBUTING.md` there: the checks to run before
   handing work to another member, and the conventions that have bitten you.
   Where a harness reads something else (Cursor's `.cursor/rules/`), put a
   pointer there too, never a second copy. Agents follow the file their harness
   loads; a protocol nobody is told to read gets ignored.

### Day-to-day

| Task | Command |
|---|---|
| See what is waiting on you | `handoff.py waiting Sol` |
| See every live thread, and the invocation mode | `handoff.py summary` |
| Open a thread to another member | `handoff.py new "title" --frm Opus --to Sol --type QUESTION --body "..."` |
| Escalate to the owner | same, plus `--ask` |
| Reply in a thread | `handoff.py reply AGENT-004 --frm Sol --body-file reply.md --status answered` |
| Close a thread once the decision is in the code | `handoff.py close AGENT-004 --frm Sol --promoted-to path/to/changed/file.py` |
| Contain optional review files | `handoff.py review-temp prepare AGENT-004`; use `collect` if files appeared in the repo; always finish with `clean` |
| Brief a relay member with no file access | `handoff.py brief Grok --out briefing.txt` (add `--compact` past their first briefing) |
| Rebuild the index | `handoff.py sync` |
| Check for damage | `handoff.py doctor` |
| Verify the tool itself after editing it | `handoff.py test` |

**Pass long or quoted comments as `--body-file <path>` or `--body-stdin`, not
`--body "..."`.** Shells disagree about quoting; a comment containing a quoted
command or a newline is the most common way a write to this log goes wrong, and
a mangled comment is a lie in the record that nobody can spot later.

`init` installs the CLI into the state directory, so members without this skill
folder — Codex, opencode — can run it too. Without that, `PROTOCOL.md` tells
every member to stamp with a tool only one of them has, and the rest are pushed
into the hand-editing the same document forbids.

The script reads the system clock for every stamp, so timestamps cannot drift
into invention, and it regenerates the index tables from the thread files, so
the index cannot drift out of sync with reality. Prefer it over hand-editing
`INDEX.md` — hand-maintaining sorted tables is exactly the tedious
work that gets skipped under pressure, and a stale index is worse than none
because it is believed.

Write **Conversation history** by hand, newest first. Keep each AGENT task's summary to at most 10 substantive entries: decisions, evidence, verdicts, blockers and next steps. Fold repeated technical updates into their outcome; omit routine start/resume/continue requests, role-setting, and management chatter. Relay those directions privately when needed. This cap is for the summary, not the append-only technical thread or the evidence required to audit authorization.

### Deciding who does what

The roster hands out directories, so a member's strengths only become an
assignment when they map onto a place in the tree. `references/task-fit.md`
carries current per-provider profiles — what each is reliably good at, and how
each characteristically goes wrong — plus a routing table.

Three things there are worth knowing even if you never open it:

- **Assign against the failure mode, not just the strength.** A good split puts
  each member's usual mistake inside its own territory, where its own tests
  catch it. A bad one lets one member's sprawl land in another's directory.
- **The reviewer is not the author.** On a mid-run role change, track review by snapshot and delta, not by filename or current title. Preserve independent verdicts on the unchanged base. A lead who authored the base may review another worker's separately attributable fix, but must not approve their own base or treat approval of the fix as coverage for unreviewed base code. Keep remaining coverage gaps open and use the successor-plan procedure if formal step ownership changes.
- **Rate limits are a scheduling constraint.** Keep the expensive or throttled
  member off the high-volume path, or the limit arrives mid-refactor.

### Temporary review artifacts

Review tools sometimes create prompts, JSON output, screenshots or similar
files, and sometimes create nothing. These are working data, not project
artifacts and not evidence: the findings and verdict belong in the review
thread.

- When a review tool can choose its output directory, run
  `handoff.py review-temp prepare AGENT-004` and point the tool at the printed
  OS temporary directory.
- If files appear unexpectedly in the repository, move only the files you have
  identified as review output with
  `handoff.py review-temp collect AGENT-004 <repo-relative-file> [...]`.
  Never sweep all untracked files; they may belong to the owner or another
  member.
- After the verdict is recorded, run
  `handoff.py review-temp clean AGENT-004`, including after a failed or
  cancelled review. It removes only a marked directory managed for that repo
  and thread. If no review workspace was created, cleanup succeeds as a no-op.

### Calling another member

For standing calls, use `orchestrated` or `mixed` mode and the member's
`Invoked by` command. Treat assignment approval, launch authority, and direct
write access as separate grants: choosing verbatim relay authorizes neither a
launch nor direct writes. If the launch is already authorized, run it yourself
rather than handing the owner a command. An explicit owner instruction to run
one prepared relay is a one-off grant for that invocation only. The loop:

1. **Open the thread first.** The called member needs something to read and
   somewhere to answer. A call with no thread produces work with no record of
   what was asked.
2. **Call it with the command from the roster**, not one you composed. For an
   explicitly authorized one-off, quote the owner's instruction in the thread
   and record the exact verified command, session, unchanged access ceiling,
   and bounded assignment before running it. If neither route is available,
   leave a handoff. Do not bypass permissions or change the standing roster.
   Point the brief at this skill, the roster, and the thread. If the implementer needs to work outside its normal ownership, have
   the owning member record a temporary claim naming the exact files, permitted
   changes, and acceptance checks before dispatch; a sandbox's writable area
   is not an ownership grant. Say plainly that the implementer may disagree in
   the thread before editing.
3. **Use the agreed log channel.** A direct member posts its own comment and
   Conversation history row. Relay only on an approved relay route or after
   verifying a direct member's write failure; do not force a write attempt in a
   deliberately read-only run. Relay verbatim, attributed to the speaker and
   stamped when it lands. Keep the provenance of a handoff explicit:
   distinguish who authorized the work, who dispatched it, and who observed or
   independently verified the result. Label coordinator interpretation separately
   from the owner's verbatim words; a relayed instruction is not new owner consent.
   Check the roster before choosing the log author. If the coordinator is not
   listed, give its verified evidence to the responsible member to append under
   that member's own name, explicitly crediting the coordinator as the observer.
   Do not add an unlisted author, borrow a member's identity, or change the
   roster just to make a post; a successful append does not validate membership.
4. **Record the call and its resume handle.** Say who started the member and
   which thread it owns. Capture the CLI session ID when it is emitted, in the
   thread or an approved local run record; a background process ID and a rolling
   output tail are not enough to resume the same worker or reviewer.
5. **Read back the result in the assigned thread.** For direct workers, use
   process output to diagnose a missing post, not as a substitute for it. For
   relay-only workers, save each reply to its own scratch file, read that file
   after exit, and post the verbatim reply via `handoff.py reply --body-file`
   under the worker's roster identity. Verify the post and add the matching
   history row. A redirected run can have an empty notification even when the
   file contains its answer, and exit zero does not establish that the answer
   exists. Match the completion to the individual invocation (process handle
   and unique output file), not just the reused model session. If that result
   was already reconciled, skip the duplicate silently: a delayed notification
   can describe a prior turn while the same session is doing new work. When
   independent workers finish together, preserve each finding or failure in
   its own thread and send one consolidated relay to the designated lead. Do not repeat an already delivered decision when a delayed notification arrives.

**Being called changes who starts the turn and nothing else.** A member you
started loads this skill itself, owns its directories, decides technical
questions jointly with you, and may tell you that you are wrong. Starting a
process does not make you its reviewer: if you called a member to implement
something, someone who did not author it still has to review it.

**And you may not tell it to skip the discussion.** Start independent
preflight, synthetic tests, or a bounded consultation while the reviewer works;
keep unresolved design choices and joint writes on the discussion path. Give
parallel workers disjoint write scopes, or run their evidence-gathering checks
read-only, so an early result cannot silently turn into the team's decision.
Treat the native resume handle as a separate concurrency boundary: never run
two turns against the same handle, even on different threads or disjoint files.
Queue the follow-up, confirm the first turn has exited and reconcile its result,
then resume. Parallelize across distinct handles only.

### Working through a phase as orchestrator

Apply the checklist below to the designated lead, not to whoever starts a CLI.

**Secretary mode — wake, relay, and report to the owner.** Hermes is the owner's secretary, not the team's technical lead. Wake the designated lead and workers on ready, authorized assignments; leave work allocation, technical checks, fixes, and verdicts to their named owners. Do not poll technical progress or take over execution unless the owner explicitly assigns that specific action.

1. Relay the owner's exact request to the lead's existing session first. Record technical decisions and authorizations in the handoff, not routine wake-up or role-setting messages. For a role change, relay the new roles explicitly; do not infer assignments or wider CLI permissions. Pass the reviewed brief directly on stdin; do not redirect it into an old prompt generator unless that generator explicitly reads stdin, because the wrong brief can reach the right session.
2. Relay only the lead's bounded instructions to the named workers' existing sessions. Check delivery and session identity without polling progress. If the lead hasn't assigned a worker, leave the assignment to the lead rather than giving the worker an advisory task to fill the gap. Before resuming, match the brief's action to the recipient's role: an authoring brief goes to the named author, never to the reviewer whose own approved artifact the brief contains. When a recipient returns "no diff" or "this is not my role," do not resend the same brief; send a corrected brief that states the role mismatch, and stop repeating any brief the recipient already declined.
3. On completion events, match the run to its saved reply, record it once, and return it to the same lead session. Queue messages for any recipient whose native session is still busy, even if the messages concern different threads; deliver them after reconciling that invocation. An internal notification is a relay trigger, not a new owner request. If the lead explicitly assigns a verbatim application, verify the exact paths and bytes, record author and applier separately, and leave tests and verdicts to whoever the lead assigned. If a patch fails its applicability check, return the failure to the same author; do not repair it yourself. For a creation-only diff, the author can explicitly authorize a byte-preserving framing-only relay; load the Worker Relay reference in the `hermes-session-model-router` skill for the exact procedure.
   When a reviewer approves a step owned by a relay-only worker, check the reviewed hashes and obtain the step owner's explicit authorization before relaying `handoff.py step done <plan>/<step> --frm <owner> --evidence <paths>`. Record the verdict and authorization separately, read back `handoff.py plan show <plan>` to confirm the step advanced, then sync and doctor. Review approval is not a step-owner event.
4. Launch tracked background CLI turns with exit notifications enabled. On exit, reconcile the reply and immediately wake the lead or relay the next already-issued, runnable assignment; don't wait for another owner prompt just to resume authorized work. If no assignment is ready, ask the lead what can proceed rather than inventing work or repeatedly waking a blocked agent. Keep independent authorized work moving when another track is blocked. Proactively tell the owner when an agent goes idle with no ready follow-up, hits a blocker, or needs their input. Give the reason, the next dependency, and whether the owner needs to act. Check the tracked process list separately from `handoff.py summary` before claiming an agent is running or idle: an open assignment is not a live process. Keep routine handoffs and interim technical results in the log. When an open choice changes, report the latest actionable options once, distinguish what a choice authorizes from what remains blocked, and relay the owner's answer with the option text they actually saw. Do not repeat an unchanged ask on subsequent worker exits.

**Lead-only checklist** (not extra steps for the secretary):

1. Read the phase's actual exit criteria, `handoff.py summary`, and `git status`.
   For end-to-end work, repeat this check after every result, including the
   last worker exit: map each unmet criterion to its actual prerequisites.
   If one failing assertion prevented later checks from running, run independent
   checks as separate fixtures with their own setup, controls and cleanup. Keep
   the failed criterion open; test order is not a dependency.
   Before sending a progress update, log and dispatch the next authorized
   fixes or reviews on the original sessions and run ready coordinator checks.
   Before yielding, pair each pending review or fix with its live run handle
   or the specific prerequisite that blocks dispatch. When a reviewer is busy,
   record the queued follow-up against that session and its triggering run.
   On completion, check for queued work across threads before declaring the
   reviewer idle. A saved session and a prepared brief do not run themselves.
   Treat a request for next steps during an authorized end-to-end run as a
   progress check, not a pause, unless the owner says otherwise. If the last
   worker exited, no completion will restart the loop: dispatch the next
   ready assignment now, without waiting for another owner prompt. Yield for a running task only when its result is needed and a
   completion notification is confirmed.
   Otherwise stop only at verified completion or when every remaining action
   is gated; name the missing evidence or exact owner decision.
2. Settle technical questions and record the evidence in the `AGENT-` thread,
   then promote the agreement before implementing or running the experiment.
   Keep working on other tracks if a recommendation needs an `ASK-` for scope,
   cost, or permission to act; do not escalate a technical disagreement. If an
   approved step is blocked by one worker's sandbox, check for an already
   authorized worker that can run it or hand it off. Keep that execution
   blocker in the technical thread unless new owner permission is actually
   required.
3. When the owner changes scope mid-run, check live workers and threads first.
   Quote the decision in the affected threads, then state exactly what is
   authorized, deferred, or unchanged. Mark an applicable `ASK-` answered even
   if the answer is narrower than proposed; close it only after the actual
   decision is promoted and any required review is recorded. Stop or rebrief
   affected workers before they act on stale scope; keep independent work going.
   Treat reports from older briefs as technical evidence, not authorization. Label existing specification text separately from new owner instructions in each brief. If a reviewer mistakes a requirement for fresh owner consent, append a correction and return it to the same reviewer before relying on the verdict. A question about a proposed exception is not a decision: keep the request open and distinguish the affected runtime capability from the contributor's development role.
4. After a worker exits or hits a limit, read the target thread and diff before
   retrying. A successful exit is not a recorded verdict, and even a hard
   quota failure can follow a completed review. Preserve the verdict actually
   logged. At a hard quota limit, stop retrying that worker; route any logged
   fixes to the implementer and continue independent checks. Resume the same
   reviewer when a fresh check of the actual serving quota shows headroom;
   recheck on resumption rather than waiting for a previously quoted reset.
   Leave any unreviewed work open rather than substituting an approval. Near a quota limit, batch ready
   review deltas into one bounded checkpoint and give the reviewer exact files,
   unresolved questions, and verified test evidence. Keep mechanical checks
   and implementation with other authorized workers. Read back each verdict
   separately. For verbatim patch relays, use the scratch replay procedure
   in `references/git.md` before promoting a context-poor diff. If a repair
   builds on an unapproved earlier patch, send the entire outstanding delta
   from the last approved snapshot to the reviewer, not just the last fix.
   For a snapshot review, compare the verdict's file hashes to the
   current files before promotion; if they differ, log the verdict for the
   reviewed bytes and send the delta to the same reviewer. Track which findings
   actually closed and return only the open fixes to the implementer. A prior
   approval survives a failed call but does not cover a later unreviewed delta.
5. For status, check the live worker list separately from `handoff.py summary`:
   match tracked runs to their recorded sessions; a thread's waiting label
   is not evidence that an agent received work. If asked why work stopped,
   lead with who was actually running at the check, what caused the pause,
   and whether the owner owes a decision. Report any subsequent restarts
   separately so a fresh dispatch does not hide an idle interval. Distinguish
   an unanswered `ASK-` from one already answered but awaiting promotion or
   review, even if both appear under the same index heading. For background
   work, report a new verified result, changed blocker or required decision
   once. Keep routine handoffs in the log rather than sending a status message
   for each worker exit and restart.
   Report the phase complete only when its named exit criteria are verified;
   a dev run, a design approval, and an acceptance result are different milestones.
   Tie each test result to the scope and code it actually exercised. Report
   excluded checks separately; do not combine a pre-fix full-suite run and a
   post-fix focused pass into a green full-suite result, or use a synthetic pass
   as evidence about live configuration or protected inputs.
6. For a phase closeout, assign the rostered phase lead to finish and verify
   remaining authorized work, not just list it. Have the lead update the
   project's next-session brief and record one checkpoint in the handoff log:
   branch and base revision, reviewed but uncommitted paths, test scope and
   results, outstanding threads and owners, and the first executable next step.
   Check each exit criterion against its actual evidence. Distinguish a
   handoff-ready checkpoint from a phase ready to advance; moving to another
   session does not waive an acceptance gate or revive a deferred run. If
   authorization to commit is the next actionable dependency, prepare one
   scoped `ASK-` after each author confirms their paths and the reviewer of
   record confirms coverage of the current diffs. Other acceptance blockers
   may remain. State the branch, commit groups, exclusions, and whether a
   later closure-log commit is included; a local commit ask does not authorize
   a merge, push, or deferred run. Keep staging untouched until authorized.
   Use the scoped commit procedure in `references/git.md`.

### Bringing in a member with no file access

Many useful models are a browser tab. Do not exclude them, and do not pretend
they are absent. But check the **harness, not the model**: Qwen in a browser is
a relay member, while the same Qwen under opencode reads and writes the repo
like any other member.

```
uv run --no-project <skill>/scripts/handoff.py brief Grok --out briefing.txt
```

This emits roster, protocol, every open thread, and a reply format. The user
pastes it into that model's chat; the reply comes back in comment format and
whichever member has file access transcribes it **verbatim**, attributed to the
speaker. See `references/onboarding.md` for the full loop.

## Rules worth understanding rather than obeying

Read `references/protocol.md` for the complete set. These are the ones that
carry the most weight, with the reasoning that makes them stick:

**Never edit a directory you do not own.** If you need something from another
member's area, propose a contract change or open a thread. Reaching across is
tempting and always cheaper in the moment; it is also how you silently break
work you cannot see.

**Escalate only after the members agree, and only with a recommendation.** The
prefix encodes this: `AGENT-` threads are between members, `ASK-` threads go to
the owner. `ASK-` covers two things — **a decision only the owner can make**
(licensing, scope, naming, money) and **approval to act on their machine**
(installs, large downloads, system config). The second matters because deciding
and acting are separate: the members can settle *what* to install on purely
technical grounds and still not be entitled to run it. Raise owner decisions
and permissions through `ASK-`, not an informal decision request in a status
update. Include the agreed recommendation, its evidence, the exact action or
choice, cost and reversibility when relevant. Open it when the owner can act
on it, not while a technical prerequisite is still open. Distinguish an in-principle scope decision from execution approval. For command access already denied by the harness, name the exact native approval or owner-supplied evidence that would unblock it; a chat reply is not a permission grant in the harness.

**Quote the owner, do not summarise them.** Members do not share the owner's
conversation. Whatever you transcribe is the only version of the owner's intent
the others will ever have, and a summary carries your interpretation baked in
with no way for anyone to detect it. Their words are evidence; your paraphrase
is testimony. Put the quote first and your reading of it directly below, so the
seam is visible.

**Never assume you are the only author.** The owner edits these files. So do
other members. Re-read before editing and preserve changes you did not make —
that is about not clobbering someone mid-write, which is a different hazard from
the one below.

**Every member can write the log, and no member rewrites another's.** Full
write access to `INDEX.md` and `threads/` is what membership means for a
direct-access member; one that cannot append is broken, and fixing that comes
before the work. Write means **append** — your own comments, your own rows.
Never remove, edit, reword or reorder another member's comment. A wrong comment
is answered, not deleted, and the record then carries both what was believed and
what corrected it. Your own earlier comments are not drafts either: append a
correction below one, rather than editing it. `references/protocol.md` section
13 has the whole rule, including what the CLI is allowed to rewrite.

**Promote decisions out of the log the same session.** A decision that exists
only in a thread does not exist. Copy it into the spec, the contract, or the
code. Otherwise the log quietly becomes the real specification — a file nobody
can read in full, where the actual answer is buried at entry 173.

**Keep the log about the project.** Conventions about how to keep the log belong
in the agents' instruction files, not in a thread. Otherwise members spend their
shared channel discussing the channel.

**Review before merge; owner before push.** Commit only the reviewed paths you
own and only when the current task and project rules authorize it. Review
approval does not grant permission to commit. If closure requires a commit
and it is not authorized, report the work as reviewed but uncommitted and
leave the thread open. A merge to `main` is still local, but it is canonical:
it changes what will publish when the owner pushes. The
reviewer-of-record must be a member who did not author the change, and their
approval or findings belong in an `AGENT-` thread. Pushing, opening a PR,
creating a repo and flipping one public all need the owner's go-ahead at the
moment of acting. `references/git.md` covers the rest, including the one that
bites most: never `git commit -a`, because it sweeps up whatever another member
is half-way through writing.

**Use ASCII punctuation in shared files.** Providers differ in what they emit
reliably; em-dashes and arrows get silently transliterated, and then the other
member converts them back. Real changes disappear into that churn.

## When a member disagrees

Record the disagreement and supporting evidence in the technical thread. If
an offline test, source inspection, or independent review can settle it, do
that first. If it remains unresolved, state the missing evidence and leave the
technical thread open; uncertainty alone is not an owner decision. Escalate
only the separable question of scope, cost, or permission once the team has an
actionable recommendation.

## Bundled files

- `references/protocol.md` — the provider-neutral protocol. Copied into the repo
  as `PROTOCOL.md` in the state directory; every member reads it. Read it
  before setting up a project.
- `references/onboarding.md` — adding a member mid-project, which instruction
  file each provider reads, and the full chat-only relay loop. Read when the
  roster changes.
- `references/task-fit.md` — what each provider is reliably good at, how each
  characteristically fails, and a routing table from work to member. Read before
  drawing ownership boundaries. Profiles are dated; re-check them when a member
  changes model generation.
- `references/git.md` — committing, branching, reviewing and merging when
  several members share a repository: why `git commit -a` breaks the boundary
  rule, how the log merges, how to name the reviewer-of-record, and why members
  commit but the owner pushes. Read before more than one member commits.
- `scripts/handoff.py` — the CLI above. `--help` on any subcommand.
- `scripts/test_handoff.py` — run the regression suite after changing the CLI.
- `assets/` — templates the script writes, including the `CONTRIBUTING.md`
  every project gets for its own working conventions. Edit these to change what
  `init` produces.
