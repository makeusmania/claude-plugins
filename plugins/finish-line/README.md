# finish-line

See when Claude expects to finish, without asking.

```
Opus 5.6 high · 5h 26% (17:30) · 7d 56% (Fri 10:00) · done ~16:35 (23m)
```

One line under the prompt, in the terminal:

| Part | What it shows |
| :- | :- |
| Finish time | The time of day the current work should end, and the minutes left. Claude estimates it for work over 5 minutes. |
| Model and effort | The model and effort level of the last request. |
| Usage limits | How much of the 5-hour and weekly limits is used, and when each resets. |

`/finish-line` opens a panel with the details and a switch for each part.

What makes the finish time worth looking at:

- **It is corrected.** Claude's own estimates tend to be far too long. The plugin keeps
  how long past work really took and scales new estimates by it.
- **Your time is left out.** While Claude waits for you at a permission prompt or a
  question, the finish time moves back by the length of the wait.
- **It is a time of day**, so you can look once and leave.

Requirements: Claude Code 2.1.333 or later. The usage part needs a Claude
subscription (Pro, Max or similar).

## Install

```bash
claude plugin marketplace add makeusmania/claude-plugins
claude plugin install finish-line@session-tools
```

To try it without installing, start Claude Code with
`claude --plugin-dir path/to/plugins/finish-line`.

If you already have a status line, it stays. This line goes to its right end when there is
room, and below it when there is not or when yours has more than one row.

## Examples

**1. You ask for something long.**

```
Move the upload API to the new storage client and get the tests green.
```

Claude calls the plugin's `eta` tool with its first step, and `done ~16:35 (23m)` appears.
You go for coffee. A permission prompt you answer 10 minutes later moves the time to
`done ~16:45`. When Claude finishes, the time disappears.

**2. You want the details.**

```
/finish-line
```

The panel shows the finish time and what it is for, the last five estimates beside what
they took, the model, a bar for each usage limit, and the switches. Tab moves between
the switches, Enter presses one, Esc closes the panel.

**3. You only want the finish time.** Press `Model` and `Usage` in the panel, or set
`usage_from` to `70` to see a limit only once 70% of it is used.

## How it behaves

### Finish time

- The description of the `eta` tool asks Claude to estimate at the start of work that will
  take more than 5 minutes, before its other tool calls, and again when the time left
  changes a lot.
- The plugin adds plain facts for Claude to read, never an instruction: that a turn has
  passed 5 minutes and shows no finish time, that a plan was approved and shows none, or
  that the shown time has passed. Each at most once.
- When the shown time has passed, it turns yellow: `~16:35 passed`. After an hour it is
  hidden.
- When Claude ends its turn, the time clears and the estimate is kept beside the actual
  minutes. If a background command is still running, the time stays until the next turn
  ends. Work you stop, or that ends in an error, is not kept.
- Work that moves to a fresh session is not kept either: when another plugin clears the
  conversation to go on in a new one (as long-session's relay does), what was kept since
  your last message is taken back. Your own `/clear` takes nothing back.
- If you send another message while a time is shown, that time is added for Claude to
  read. Your message is not changed.

### Correction

After 3 finished pieces of work, each new estimate is multiplied by the middle value of
actual ÷ estimated over the last 5. The panel shows the number. Claude is not told, so
that it does not correct a second time. A new estimate made after the shown time passed
is used as it is. All your projects share the record.

On the author's own record of 28 pieces of work, the typical error went from 4.3 times
to 1.6 times. That is one person's work; yours will differ. Turn it off with
`auto_correct`.

### Usage limits

Yellow from 70%, red from 90%. Percentages are cut, not rounded, so 99.9% is not shown
as 100%. The numbers are the ones Claude Code received with its last reply.

### Narrow terminals

When the line does not fit, the reset times and the minutes left go first, then the
model, then everything but the finish time.

## Configuration

Use the panel, `/config`, or the prompts when you install.

| Setting | Default | What it does |
| :- | :- | :- |
| `show_finish_time` | on | Ask Claude for estimates and show the finish time. Off: Claude is not asked. |
| `show_model` | on | Show the model and effort. |
| `show_usage` | on | Show the usage limits. |
| `usage_from` | `0` | Keep a limit out of the line until this percentage of it is used. The panel always shows both. |
| `auto_correct` | on | Correct estimates from past work. |

A switch applies to every open session.

## Limits

- An estimate is still an estimate. The first three pieces of work are not corrected.
- The line is drawn in the terminal only. The panel is written for the desktop app, the
  VS Code extension and mobile too, but has been tried only in a terminal, on macOS.
- Usage per model (such as a separate weekly limit for one model) is not shown: Claude
  Code does not give it to plugins.
- Usage limits appear after the first reply, and only with a subscription.
- The `eta` tool and these facts add a small amount of text to Claude's context.
  With finish times off, a new session adds none.
- Before Claude Code 2.1.333 the plugin does not load and says so. Claude Code itself
  starts as usual (tried with 2.1.332 and 2.1.322).

## What runs on your machine

One hooks module, `hooks/finish-line.tsx`, with its rules in `hooks/core.ts`. It runs
inside Claude Code. The plugin starts no commands, reads and writes no project files, and
makes no network calls.

| When | What it does |
| :- | :- |
| A session starts | Registers the `/finish-line` command and, in a terminal, the `eta` tool. Reads the model and the usage limits from Claude Code. |
| Claude makes a request (`turn.step`) | Notes the model and the effort level. The request and Claude's reply pass through unchanged; no tool call is added or changed. |
| Claude calls `eta` | Sets or clears the finish time. This is the plugin's own tool, and the only one it answers. |
| Another tool finishes | May add one of three facts for Claude to read: "This work has run for more than 5 minutes. The user sees no finish time for it.", "The user has approved a plan and sees no finish time for it." or "The finish time the user sees has passed." Never blocks or changes a tool call or its result. |
| You send a message while a time is shown | Adds one fact for Claude to read: the shown time and the words naming the work. Your text is not changed. |
| Claude waits for you, or ends its turn | Moves the time, or clears it and keeps the two numbers. |
| The conversation is swapped or cleared (`session.load`, `session.end`) | Clears the finish time. When another plugin did it, takes back the numbers kept since your last message. Never stops or changes the swap. |
| Claude Code runs its Stop hooks (`classic.Stop`) | Reads whether a background command is still running. Changes nothing. |
| You run `/finish-line` | Opens the panel. |
| You press a switch | Changes one of this plugin's own settings in your Claude Code user settings: `show_finish_time`, `show_model`, `show_usage` or `auto_correct`. It never changes permissions, any other setting or an environment variable. |

## Privacy

- **Stored:** the estimated and actual minutes of the last 20 pieces of work, in Claude
  Code's plugin storage on your computer (`~/.claude/plugins/store/`). No names, text,
  paths or dates.
- **Kept only for the session:** the finish time, a few words from Claude naming the
  work, the model, the effort and the usage limits.
- **Sent:** nothing. The plugin has no network access, no telemetry and does not read
  your login. What it tells Claude is part of your conversation, like any tool result.

## Troubleshooting

| What you see | Why |
| :- | :- |
| No line at all | Check `claude --version` (2.1.333 or later) and that the plugin is on in `/plugin`. A status line that fills every row leaves little room; make the window wider. |
| No finish time | The work is short, or finish times are off in `/finish-line`. |
| No usage limits | They need a subscription and a first reply. `usage_from` may be hiding them. |
| The end of the line is cut | Your `statusLine` setting has a `padding` of 3 or more, which a plugin cannot see. Use 2 or less. |
| Times are far off | The correction needs 3 finished pieces of work. After a change in the kind of work, it takes a few more to follow. |

To remove it: `claude plugin uninstall finish-line@session-tools`.

## Support and security

Questions and bug reports: <https://github.com/makeusmania/claude-plugins/issues>.
Security problems: see [SECURITY.md](../../SECURITY.md).

## Development

```bash
claude plugin validate plugins/finish-line --strict
python3 -m unittest discover -s tests/finish-line
```

The module's own tests are in `tests/finish-line/finish-line.test.tsx`. The Python test
copies the plugin to a temporary folder, adds them and runs `claude plugin test`.

License: [MIT](LICENSE).
