---
name: budget
description: Check CLAUDE.md, rules, skills and other configured files against their size budgets and suggest how to trim the ones that are over.
disable-model-invocation: true
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/budget.py" *), Bash(python3 ${CLAUDE_PLUGIN_ROOT}/scripts/budget.py *)
---

# Size budget check

Run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/budget.py" --root "${CLAUDE_PROJECT_DIR}" --all
```

Run that command on its own, exactly as written: do not join other commands to it
(no `; echo $?`, `&&` or pipes). The command is pre-approved only in this form, and
the tool result already shows the exit code.

Exit code 1 means at least one file is over budget; that is expected output, not a
failure of the check. Exit code 2 with a "file list cut" message means the project
has more files than `budget.max_files`, so some files were not checked: say so, and
suggest raising `budget.max_files` in the config.

Report the files that are over budget, by how much, and which rule they hit. For each,
propose a concrete way to shrink it without losing information, for example:

- Move detail that matters only for part of the codebase into a path-scoped rule
  (`.claude/rules/`) or a linked document that is read on demand.
- Replace pasted reference material with a link to the file that holds it.
- Merge duplicate or stale instructions; keep one line per rule.

Do not edit any file unless the user asks you to. Budgets are set in
`.claude/long-session.json` under `budget.rules` (see the plugin README).
