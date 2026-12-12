# session-tools

A small Claude Code plugin marketplace with tools for long working sessions.

## Add the marketplace

```bash
claude plugin marketplace add makeusmania/claude-plugins   # from GitHub
claude plugin marketplace add ./path/to/clone              # from a local checkout
```

Then install a plugin:

```bash
claude plugin install long-session@session-tools
```

or use `/plugin` inside Claude Code. Restart the session after installing.

## Plugins

| Plugin | What it does |
| :- | :- |
| [long-session](plugins/long-session/README.md) | Tells Claude to write a handoff and suggest a fresh session when the context gets large, provides the handoff skill, checks size budgets for CLAUDE.md-type files, and prints a measured status board at session start. |

## Layout

```
.claude-plugin/marketplace.json   marketplace listing
plugins/<name>/                   one folder per plugin
```

Check the manifests with `claude plugin validate .` (marketplace) and
`claude plugin validate plugins/<name>` (plugin).
