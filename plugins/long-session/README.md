# long-session

Keep long Claude Code sessions cheap and recoverable.

Every model call in a session re-sends the whole conversation. Past a certain size,
each call costs more, and loading new tools mid-session re-sends everything again.
The cheap fix is to stop at a task boundary, write down where things stand, and
continue in a fresh session. This plugin makes that routine:

| Part | Kind | What it does |
| :- | :- | :- |
| Context guard | `UserPromptSubmit` and `PostToolUse` (`ExitPlanMode`) hooks | Measures the context size from the session transcript. Over a threshold, tells Claude to write a handoff at the next task boundary and give you a one-line prompt for a new session. Right after you approve a plan in an already long session, tells Claude to write the handoff before executing. |
| Relay (off by default) | Hooks module and the `/relay` command | Carries approved work to the end without you: when the context is large, Claude writes the handoff, the conversation is cleared, and a fresh session starts from the file by itself. You turn it on. See [Relay](#relay). |
| `handoff` | Skill (`/long-session:handoff`) | Tells Claude what a handoff contains and where it goes, and to update an existing handoff for the same topic instead of creating a duplicate. |
| Size budgets | Script and skill (`/long-session:budget`) | Checks CLAUDE.md, `.claude/rules/`, `SKILL.md` and any files you configure against byte, line and approximate-token budgets. Exits 1 when something is over, so it also works in CI and pre-commit. |
| Session board | `SessionStart` hook | Adds a short status to Claude's context at session start: git branch, upstream and dirty counts, unpushed commits, the last commit, current handoff documents, and files over budget. Every line is measured when the session starts, not copied from a status file someone forgot to update. When there is nothing to report, it adds nothing. |

What it does that a plain handoff command does not:

- **It measures the context.** The reminder is based on the token count of the
  latest model call in the session transcript, not on a message count or a guess.
- **It speaks once per band.** One reminder at 150k tokens, the next at 200k, then
  250k. A short follow-up question in between is answered without any handoff talk.
- **It uses the plan boundary.** When you approve a plan in a session that is
  already long, Claude writes the handoff before it starts executing.
- **It keeps always-loaded files small.** A budget check for CLAUDE.md, rule files
  and `SKILL.md` files, which are re-sent on every call.
- **The session board is measured, not maintained.** Git state, live handoffs and
  over-budget files are read when the session starts.
- **It stays on your machine.** Python standard library only, no network calls, no
  telemetry, no account.

Requirements: `python3` (3.8 or later) on `PATH`, and `git` for the git parts. The relay
also needs Claude Code 2.1.333 or later, in a terminal.

## Install

```bash
claude plugin marketplace add makeusmania/claude-plugins
claude plugin install long-session@session-tools
```

Restart Claude Code after installing: hooks and skills are loaded when a session
starts.

To try it without installing, start Claude Code with
`claude --plugin-dir path/to/plugins/long-session`.

### Using it with your own context reminders

If you already have a hook that reminds Claude about context size or handoffs, both
it and this plugin will fire, and Claude gets the instruction twice. Keep one: turn
off your hook, or set `"context": {"enabled": false}` in `~/.claude/long-session.json`
and keep the board, the skills and the budget check.

The same goes for instructions in CLAUDE.md. If your CLAUDE.md says where handoffs
go or when to write them, that rule wins over the plugin's defaults.

## Examples

**1. A long session reaches a task boundary.** The context is at 160k tokens and
you type:

```
Now add rate limiting to the upload API.
```

The hook tells Claude the context is large. Because this starts a new large task,
Claude first writes `docs/handoffs/<date>-<topic>.md` (what is done, with commit
hashes, and what is left) and gives you one line to paste into a new session. If
you had asked a short follow-up instead, Claude would just answer it.

**2. You decide to stop for the day.**

```
/long-session:handoff
```

or "hand this off, I'll continue tomorrow". Claude runs the helper script for
paths, dates and recent commits, then writes the handoff, or updates the existing
one for the same topic.

**3. You want to know which instruction files have grown too large.**

```
/long-session:budget
```

Claude runs the budget check and reports, for example, `CLAUDE.md: lines 236 > 200`,
and suggests what could move out of the always-loaded file.

**4. You want a long plan finished while you are away.** With the relay on, approve the
plan and leave. A plan that would fill one conversation runs as several short sessions
in the same terminal, each starting from the handoff the last one wrote.

## Relay

Without the relay, a long job stops partway: Claude writes a handoff, and nothing
happens until you notice, open a new session and paste the line. The relay does that
part.

**Turn it on** in your own `~/.claude/long-session.json`, then restart Claude Code:

```json
{ "relay": { "enabled": true } }
```

From then on it starts whenever you approve a plan. For work without a plan, type
`/relay`, which also works for one session when the setting is off. `/relay off` ends it
and `/relay status` tells you where it is.

**What happens**

1. After each tool call the plugin reads the context size. Past `relay.threshold`, Claude
   is told to finish the current step, check it, write the handoff and call the `relay`
   tool.
2. When that turn has ended, a line above the prompt counts down
   (`relay.countdown_seconds`).
3. The conversation is cleared, as `/clear` does. The old one stays in `/resume`.
4. A prompt is submitted that names the handoff, and the next session continues.
5. When the work is finished, Claude reports it and the relay ends with a notification.

**What stops it**

- Esc while Claude is working, the Stop button, or `/relay off`. Claude cannot turn it
  back on. You can, with `/relay`.
- Text in the prompt box during the countdown. Your draft is left alone.
- Claude reports that only you can unblock the work, or ends a turn without reporting
  after being asked once.
- `relay.max_sessions` sessions, or two in a row that changed neither a commit nor the
  handoff.
- A handoff that is missing, empty, outside the project, or changed after the relay call.
- An API error. If a usage limit caused it, the relay waits for the reset and tries once
  more, as long as Claude Code is still running.

**What it does not do.** It never changes the permission mode and approves nothing: a
permission prompt waits for you as usual. That includes the first call of the `relay`
tool in a permission mode that asks, so approve it once with "don't ask again". The prompts it submits are marked as sent by
the plugin, not typed by you. It does not run in `claude -p`, the desktop app or the VS
Code extension's own panel; there the plugin works as it does without the relay.

**Before you leave it alone**, know that it uses your plan's usage without you watching,
and that a new session knows only what the handoff and the repository say. Start with
work that commits as it goes, so each step can be reviewed or reverted.

## How it behaves

### Context guard

The hook reads the end of the session transcript and takes the latest
main-conversation model call's `input_tokens + cache_creation_input_tokens +
cache_read_input_tokens`. That is the size of the context that call was sent: the
conversation up to that point. Claude's reply to it and whatever came after (tool
results, your new prompt) are not counted, so the next call will be somewhat larger
than the number shown. Calls made by subagents (`isSidechain`) are ignored. If a
compaction happened after that call, the compacted size is used instead.

It adds instructions only through `additionalContext`, which Claude sees and you
don't. It never blocks a prompt or a tool. While the relay is carrying work, it
gives its own instructions and these reminders stay quiet.

- **Prompt over `context.long_threshold`** (default 150,000 tokens): Claude is told
  that if the request starts a new large task, or a large task just finished, it
  should write a handoff without asking and give you the one-line prompt. If the
  request is a short follow-up, Claude just does it.
- **Plan approved over `context.plan_threshold`** (default 100,000): Claude writes
  the handoff first, gives you the one-line prompt, then continues executing the
  plan in the current session. This fires on every approval, because each approval
  is a natural boundary.
- **Heavy-tool nudge** (off by default): when the prompt mentions one of
  `heavy_tools.keywords` and context is over `heavy_tools.threshold`, Claude is told
  to hand browser-type work to a subagent instead of loading those tools mid-session.

**No nagging.** By default (`context.repeat: "band"`) the long-context reminder
fires once when the context enters a band, and stays quiet for the rest of that
band. With the default thresholds it fires at 150k, then at 200k, 250k, and so on.
If the context falls back below the threshold (for example after `/compact`), the
state resets, so crossing it again fires again. Set `repeat` to `"every"` to be
reminded on every prompt over the threshold. The band state is a few bytes per
session in the plugin data directory (`CLAUDE_PLUGIN_DATA`), or in the system temp
directory when that is not set. Files older than seven days are removed.

Inside a subagent (the hook input has `agent_id`), the hooks do nothing.

### Handoff skill

A handoff document has: what is done (with commit hashes), the remaining steps in
order, decisions already made and assumptions, open questions for you, how to
verify, gotchas learned, and a paste-ready line such as:

```
Read docs/handoffs/2025-01-31-auth-refactor.md and continue from "Remaining work", step 1.
```

The skill runs `scripts/handoff_info.py --project-dir "${CLAUDE_PROJECT_DIR}"` first
so paths, hashes and dates come from git rather than from memory. `--project-dir`
uses the git repository root that holds that folder, so a session started in a
subfolder still finds the project's handoffs. Handoffs go in `handoff.dir` (default `docs/handoffs/`),
or as a `## Handoff` section in an existing plan document for the same work. When
the work is finished, Claude deletes the handoff (git keeps the history) so the
board only lists live work. If your repository's CLAUDE.md says where handoffs go,
that rule wins.

**Permissions.** The hook tells Claude to write the handoff without asking you
first, and Claude can start the skill on its own. The skill pre-approves nothing:
when it runs its helper script, Claude Code asks you to approve that one command
like any other, unless your settings already allow it. Choose "don't ask again" in
that prompt to approve it once per project. If the command is refused, for example
in a non-interactive run (`claude -p`), Claude gathers the same facts with
`git status` and `git log`. Writing the handoff file follows your normal edit
permissions.

### Size budgets

```bash
python3 scripts/budget.py                       # failures only; exit 1 if any
python3 scripts/budget.py --all                 # every checked file
python3 scripts/budget.py --json                # machine-readable
python3 scripts/budget.py --root DIR --config ci.json --no-user-config
python3 scripts/budget.py --project-dir DIR     # the repository root that holds DIR
```

`--root DIR` checks DIR as given. `--project-dir DIR` checks the git repository root
that holds DIR. The `/long-session:budget` skill uses it, so a session started in a
subfolder checks the whole project. With neither, the script checks the git top
level of the current directory.

Exit codes: `0` within budget, `1` something over budget, `2` usage or internal
error, or an incomplete check (see below).
In a git repository it checks tracked files and untracked files that are not
ignored; elsewhere it walks the tree, skipping `node_modules`, `.venv`, `dist` and
similar folders. Every rule whose `paths` match a file applies to it.

The check looks at no more than `budget.max_files` files (default 20,000). If the
project has more, the files past that number are not checked. The script then
prints `file list cut at N files` on stderr, marks the summary `(incomplete)`, sets
`"truncated": true` in the JSON output, and exits `2` instead of `0`, so a CI job
cannot pass on a partial check. Raise `budget.max_files` to cover the project. The
session board shows the same warning.

Tokens are a rough estimate: one token per four ASCII characters, plus one per other
character. It is meant for trends and budgets, not billing.

The defaults follow the Claude Code documentation's guidance: under 200 lines per
CLAUDE.md file, under 500 lines per `SKILL.md`.

To use it as a pre-commit or CI check, copy `scripts/budget.py` and
`scripts/lscommon.py` into your repository (or point at the installed plugin) and run
`python3 path/to/budget.py --no-user-config`.

### Session board

At session start (and after `/clear`, `/compact` and resume, configurable) the hook
adds something like this to Claude's context:

```
[long-session] Session board, measured at session start:
git: main -> origin/main (ahead 2, behind 0) | staged 0, modified 3, untracked 1
last commit: 3f9c2a1 2h ago Add retry to the upload client
handoffs (1 found, newest first):
  - docs/handoffs/2025-01-31-auth-refactor.md (1d ago) Handoff: auth refactor
over size budget (1):
  - CLAUDE.md: lines 236 > 200 (rule claude-md)
```

By default (`board.quiet: true`) the board stays out of the way when there is
nothing to report: the branch has an upstream and is not ahead of it, there are no
handoffs and no files over budget, and you have set no `board.commands`. Then
nothing is added. When any of these is there, the whole board is added, git lines
included. Set `board.quiet` to `false` to add it at every session start.

The board uses the git repository root, even when Claude Code starts in a subfolder.
The output never exceeds `board.max_lines`. Each git call has a timeout
(`board.git_timeout_seconds`). Set `board.show_to_user` to also show the board to you
as a message. Run `python3 scripts/board.py --print` to see it in a terminal. It
always prints the full board.

You can add your own measured lines, such as "is the dev server running?", with
`board.commands`. For safety, commands are read **only from the user-level config
file**, never from a project file, so cloning a repository can't make the plugin run
programs.

## Configuration

Settings come from three layers. Later layers override earlier ones:

1. Built-in defaults (below)
2. User file: `~/.claude/long-session.json` (or `$CLAUDE_CONFIG_DIR/long-session.json`)
3. Project file: `.claude/long-session.json`. The hooks and the skills use the git
   repository root as the project directory, even when Claude Code starts in a
   subfolder (outside git, the folder itself), so they read the project file at the
   repository root. A file in a subfolder is read only when you run a script with
   `--root` pointing at that subfolder: the script looks there and walks up to the
   repository root. The plugin never looks in your home directory:
   `~/.claude/long-session.json` is always the user file, even when the project is a
   folder under home that is not a git repository.

A project file comes with the repository, so it is trusted less than your user
file. Three settings are restricted in it:

- `relay` is ignored, so a cloned repository cannot make Claude work on without you.
- `board.commands` is ignored (see "Session board").
- `handoff.dir` must be a relative path inside the project. An absolute path or one
  with `..` is ignored, and the user-file or default value is used instead. To keep
  handoffs outside the project, set an absolute `handoff.dir` in the user file.

The board also skips a handoff folder or file that is a symlink leading out of the
project.

Objects merge key by key, and any other value, lists included, replaces the
previous one. Budget rules are a named object, so a project can change one limit or
turn off one rule without restating the others. A missing or invalid file is
ignored, and a value of the wrong type falls back to its default. See
`config.example.json` for a complete example.

| Key | Default | Meaning |
| :- | :- | :- |
| `enabled` | `true` | Master switch for the hooks. |
| `context.enabled` | `true` | Long-context and plan-approval reminders. |
| `context.long_threshold` | `150000` | Tokens at which the handoff reminder starts. |
| `context.plan_threshold` | `100000` | Tokens at which an approved plan triggers a handoff before executing. |
| `context.band_size` | `50000` | Width of a reminder band above `long_threshold`. |
| `context.repeat` | `"band"` | `"band"`: once per band. `"every"`: every prompt over the threshold. |
| `context.max_scan_bytes` | `4000000` | Most bytes of transcript tail to scan for the latest usage record. |
| `relay.enabled` | `false` | User file only, like every `relay` key. Turns the relay on (see "Relay"). |
| `relay.threshold` | `150000` | Tokens at which Claude is told to hand over. |
| `relay.band_size` | `50000` | It is told again each time the context grows by this much. |
| `relay.max_sessions` | `10` | Most sessions one relay may use (at most 50). |
| `relay.countdown_seconds` | `10` | Time to stop it before the conversation is cleared (at least 3). |
| `heavy_tools.enabled` | `false` | Heavy-tool nudge. |
| `heavy_tools.threshold` | `60000` | Tokens at which the nudge can fire. |
| `heavy_tools.keywords` | `["browser", "chrome", "web page", "dashboard", "screenshot", "log in to", "sign in to", "click on"]` | Case-insensitive phrases matched against the prompt. Replace the list for other languages or tools. |
| `heavy_tools.whole_word` | `true` | Match keywords only as whole words. Set `false` for languages written without spaces. |
| `handoff.dir` | `"docs/handoffs"` | Where handoff files go, relative to the project root. The board and the skill list `*.md` files here. In a project file it must stay inside the project. |
| `handoff.extra_globs` | `[]` | More files that may hold a handoff section, such as `["docs/plans/*.md"]`. |
| `handoff.heading` | `"## Handoff"` | Heading that marks a handoff section in `extra_globs` files. |
| `budget.exclude` | `[".git/**", "**/node_modules/**", "**/.venv/**", "**/venv/**", "**/vendor/**", "**/dist/**", "**/build/**"]` | Globs never checked. |
| `budget.max_files` | `20000` | Most files looked at per check. A project with more files gets an incomplete check: a warning, and exit code `2` instead of `0`. |
| `budget.rules.<name>.enabled` | `true` | Turn a rule off. |
| `budget.rules.<name>.paths` | | Globs relative to the project root. `**/` spans directories, and `*` stays within one directory. |
| `budget.rules.<name>.exclude` | `[]` | Globs this rule skips. |
| `budget.rules.<name>.max_bytes` / `max_lines` / `max_tokens` | | Limits. Omit any you don't need. A rule with no limits is ignored. |
| `budget.rules.claude-md` | paths `CLAUDE.md`, `CLAUDE.local.md`, `.claude/CLAUDE.md`, `**/CLAUDE.md`; `max_lines` 200, `max_tokens` 5000 | Always-loaded instructions. |
| `budget.rules.claude-rules` | paths `.claude/rules/**/*.md`; `max_lines` 200 | Rule files. |
| `budget.rules.skills` | paths `**/SKILL.md`; `max_lines` 500 | Skill bodies. |
| `board.enabled` | `true` | Session board. |
| `board.quiet` | `true` | Add nothing at session start when there is nothing to report (see "Session board"). `false`: add the board every time. |
| `board.sources` | `["startup", "resume", "clear", "compact"]` | `SessionStart` sources that show the board. |
| `board.max_lines` | `20` | Hard cap on board lines. |
| `board.git_timeout_seconds` | `2.0` | Timeout for each git call. |
| `board.max_handoffs` | `3` | Handoffs listed. |
| `board.max_budget_lines` | `5` | Over-budget files listed. |
| `board.show_to_user` | `false` | Also show the board to you, as a `systemMessage`. |
| `board.sections.git` / `handoffs` / `budget` / `commands` | all `true` | Turn sections off one by one. |
| `board.commands` | `[]` | User file only. Each item is `{"label": "...", "argv": ["cmd", "arg"], "timeout": 2, "max_lines": 3}`. Runs without a shell, in the project root. |

Environment variables: `LONG_SESSION_USER_CONFIG` points at a different user file,
and `LONG_SESSION_STATE_DIR` sets where the band state is kept. Both are mainly for
tests.

## Limits and assumptions

- The transcript JSONL format (`type`, `isSidechain`, `message.usage`, the
  `compact_boundary` record) is not a documented interface. If it changes, the guard
  finds no usage and stays silent. It does not misfire.
- The hooks call `python3` through `sh`, so they need `python3` on `PATH`. On
  Windows, Claude Code runs shell-form hooks in Git Bash. This setup has not been
  tested on Windows.
- Before Claude Code 2.1.333 the relay's module does not load, and the debug log says so.
  The hooks and skills work as usual (tried on 2.1.250 and 2.1.332).
- The relay relies on `$.session.load` and `$.prompt.submit`, which the plugin API types
  describe. If a release changes them, the relay stops and leaves the handoff in place.
- Thresholds are in tokens of context, not money. Tune them for your model and plan.
- Git is called with `--no-optional-locks`, so the board's `git status` does not
  take the index lock and cannot collide with a commit running in another session.

## What runs on your machine

Everything is in `hooks/hooks.json`, `skills/` and `scripts/`, as plain Python
source. The scripts write no bytecode (`__pycache__`), so running them adds nothing
to the plugin folder. The plugin has three hooks, one hooks module and two skills:

| When | Command | What it does |
| :- | :- | :- |
| Every prompt you send | `python3 scripts/context_guard.py prompt` | Reads the hook input, the end of this session's transcript file (at most `context.max_scan_bytes`), the config files and the band state file. May write the band state file. Prints nothing, or a short instruction for Claude. |
| Right after you approve a plan | `python3 scripts/context_guard.py plan` | The same reads. Prints nothing, or the handoff-before-executing instruction. |
| Session start | `python3 scripts/board.py` | Runs `git status`, `git rev-list`, `git log`, `git rev-parse` and `git ls-files` (none of them changes the repository), reads the first lines of handoff files for their titles, and reads the files matched by budget rules to measure them. Runs your `board.commands`, if you set any in the user file. |
| Session start, in the module | `python3 scripts/relay_info.py config` and `mark` | Reads the config files. When the relay is on, `mark` writes a small file in the plugin data directory so that the context guard stays quiet. |
| Relay on: after each tool call, and when a turn ends | `hooks/relay.tsx` | Reads the context size and usage limits from Claude Code. Adds an instruction for Claude, clears the conversation and submits prompts, as described in "Relay". |
| Relay on: the `relay` tool | `python3 scripts/relay_info.py check` | Reads the handoff file to hash it, and runs `git rev-parse HEAD`. |
| `/long-session:handoff` | `python3 scripts/handoff_info.py` | Reads the branch, status and recent commits with the same read-only git commands, and lists handoff files. Claude then writes or edits one Markdown file in your project, under your normal edit permissions. |
| `/long-session:budget` | `python3 scripts/budget.py` | Lists files with `git ls-files` and measures the ones matched by budget rules. |

The skills pre-approve nothing (they declare no `allowed-tools`), so Claude Code
asks you before a skill runs its script, as for any other command. The plugin does
not change Claude Code settings or permissions, does not install
packages, does not download anything and does not open network connections. The
hooks only add text to Claude's context. They never block a prompt or a tool call.
With the relay off, which is the default, the module adds only the `/relay` command.
With it on, the module also clears the conversation and submits prompts. Every
instruction is readable in `scripts/context_guard.py` and `hooks/relay-core.ts`.

## Privacy

- **Nothing leaves your machine.** There are no network calls, no telemetry and no
  accounts.
- **Transcript.** The context guard reads the session transcript only to find the
  token-usage numbers of the latest model call. It does not store, log or pass on
  any message text.
- **Your prompt.** With the heavy-tool nudge turned on (off by default), the prompt
  text is matched against your keyword list in memory. It is not stored.
- **What is stored.** One file per session in the plugin data directory, holding a
  band number and a timestamp: `{"band": 0, "t": 1767225600}`. The file name is a
  hash of the session id. The relay adds one more such file per session while it is on,
  holding `{"relay": "ready"}` or `"armed"` and a timestamp. Files older than seven days are deleted.
- **Handoff documents.** Claude writes them into your project, where you can read,
  edit and delete them. They are ordinary project files. The plugin never copies
  them anywhere else.

## Troubleshooting

| Symptom | Check |
| :- | :- |
| No reminder in a long session | The reminder is added to Claude's context, not shown to you. It fires once per band. Run `python3 --version`: the hooks need `python3` on `PATH`. |
| No board at session start | By default the board is added only when there is something to report: a branch with no upstream, unpushed commits, handoffs, files over budget or `board.commands` you have set. Set `board.quiet` to `false` to add it every time. The board also goes to Claude's context. Set `board.show_to_user` to `true` to see it, or run `python3 scripts/board.py --print` in the project. |
| Claude Code asks to approve `python3 .../handoff_info.py` or `budget.py` | Expected: the skills pre-approve nothing. The scripts only read. Choose "don't ask again" to approve one for the project. |
| The budget check exits with `2` | The project has more files than `budget.max_files`, or the arguments are wrong. The message on stderr says which. |
| A project setting is ignored | `relay`, `board.commands` and an absolute `handoff.dir` are accepted only in the user file. |
| `/relay` is not listed | It needs Claude Code 2.1.333 or later in a terminal. |
| The relay stopped | The notification says why. Type `/relay` and tell Claude to continue from the handoff. |

To turn everything off without uninstalling, set `"enabled": false` in
`~/.claude/long-session.json`. To remove the plugin:
`claude plugin uninstall long-session@session-tools`.

## Support and security

Questions and bug reports: <https://github.com/makeusmania/claude-plugins/issues>.
For a security problem, use "Report a vulnerability" on the repository's Security
tab instead of a public issue. See `SECURITY.md` in the repository root.

## Development

The tests live outside the plugin folder, in the repository's `tests/long-session/`,
so an installed plugin holds only what it runs. From the repository root:

```bash
python3 -m unittest discover -s tests/long-session
claude plugin validate plugins/long-session --profile directory
```
