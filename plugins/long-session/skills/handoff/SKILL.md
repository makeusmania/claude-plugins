---
name: handoff
description: Write or update a handoff document so a fresh Claude Code session can continue the current work without this conversation. Use when the long-session hook says context is large, before executing a plan approved late in a long session, when the user asks to hand off, wrap up, or continue in a new session, or at the end of a large multi-step task that is not finished.
---

# Write a handoff

A handoff lets the next session start from a file instead of from this conversation.
It must stand on its own: the next session has none of this context.

## 1. Measure, don't remember

Run this first and use its output for paths, branch, commit hashes and dates:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/handoff_info.py" --project-dir "${CLAUDE_PROJECT_DIR}"
```

Run that command on its own, exactly as written: do not join other commands to it
with `;`, `&&` or a pipe. Claude Code may ask the user to approve it, and a single
plain command is easy to read and to allow.

It prints the configured handoff directory, existing handoff files, git status and
recent commits. The script only reads. If it is refused or fails, gather the same
facts with `git status` and `git log` and carry on.

## 2. Pick the file

- **Same topic already has a handoff** (listed by the script, or a plan/design doc
  for this work that has a `## Handoff` section): update that file in place.
  Replace stale content; do not append a second copy. Never create a duplicate.
- **The work already has a plan or design document** the next session will read
  anyway: you may put the handoff as a `## Handoff` section at the end of it.
- **Otherwise**: create `<handoff dir>/YYYY-MM-DD-<topic-slug>.md`, using today's
  date and a short kebab-case slug for the topic.
- If the repository has its own rule for where handoffs go (in CLAUDE.md or
  similar), follow that rule instead.

## 3. Contents

Use these sections, in this order. Be concrete; prefer lists; link files instead of
pasting them. Aim for under ~80 lines.

```markdown
# Handoff: <topic>

Updated <YYYY-MM-DD HH:MM> · branch `<branch>` · last commit `<hash>`

## Start here
Paste into a new session:
`Read <path of this file> and continue from "Remaining work", step 1.`

## Goal
One or two sentences: what "done" means.

## Done
- <what was finished> — commit `<hash>` (pushed / not pushed)
- Uncommitted changes, if any, and why they are uncommitted

## Remaining work (in order)
1. <next concrete step, with file paths>
2. ...

## Decisions already made
- <decision> — <why>. (So the next session does not re-ask or re-litigate.)
- Assumptions made without the user's confirmation, marked as such

## Open questions for the user
- Only things the next session cannot decide alone. "None" is fine.

## How to verify
- Exact commands (tests, build, lint) and what passing looks like

## Gotchas learned
- Traps found the hard way: flaky steps, misleading names, commands that must not run
```

Rules:
- Write in the language the user writes in, section headings and the paste-ready
  line included. The paste-ready line names the translated section heading. Keep
  paths, commands and commit hashes as they are.
- Exception: when the handoff is a section inside another document, keep its
  heading exactly as configured (`handoff.heading`, default `## Handoff`). The
  session board finds the section by that heading.
- Facts must be measured (from the script or git), not recalled. Every commit
  listed must exist in `git log`.
- Never put secrets, tokens or credentials in a handoff.
- Do not commit or push unless the repository's own instructions say handoffs are
  committed; follow those instructions if they exist.

## 4. Hand over

**If the long-session relay is on** (its message told you to call the `relay` tool), call
that tool with status `continue` and the path of this file, then end your turn. A fresh
session starts by itself, so do not give the user a line to paste. Skip the rest of this
section.

Otherwise tell the user.

End your reply, in the same language as the handoff, with the paste-ready line from
"Start here", on its own line, for example:

`Read docs/handoffs/2025-01-31-auth-refactor.md and continue from "Remaining work", step 1.`

Then:
- If the hook said a plan was just approved, continue executing the plan in this
  session after writing the handoff.
- Otherwise, if the user's current request is a short follow-up, do it; if it is a
  new large task, recommend starting it in a new session with the line above.

## 5. When the work is finished

Delete the handoff file (git history keeps it), or remove the `## Handoff` section,
so the session board stops listing finished work.
