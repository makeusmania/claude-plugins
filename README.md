# session-tools

A small Claude Code plugin marketplace with tools for long working sessions.

## Add the marketplace

```bash
claude plugin marketplace add makeusmania/claude-plugins   # from GitHub
claude plugin marketplace add ./path/to/clone              # from a local checkout
```

Then install the plugins you want:

```bash
claude plugin install long-session@session-tools
claude plugin install finish-line@session-tools
```

or use `/plugin` inside Claude Code. Restart the session after installing.

## Plugins

| Plugin | What it does |
| :- | :- |
| [long-session](plugins/long-session/README.md) | Tells Claude to write a handoff when the context passes a token threshold (once per 50k band, and before running a plan approved late), provides the handoff skill, checks CLAUDE.md and skill files against size budgets, and adds a measured git and handoff board at session start. With the relay turned on, a long session is cleared and continues from its handoff by itself. Local, no network. |
| [finish-line](plugins/finish-line/README.md) | Shows when Claude expects to finish the current work, next to the model, effort and usage limits, in one line under the prompt. Finish times are corrected from how long past work really took. /finish-line opens a panel with the details and switches. No commands, no network. |

## Layout

```
.claude-plugin/marketplace.json   marketplace listing
plugins/<name>/                   one folder per plugin
tests/<name>/                     tests for that plugin
```

Check the manifests with `claude plugin validate .` (marketplace) and
`claude plugin validate plugins/<name>` (plugin).

## Support

Questions and bug reports: <https://github.com/makeusmania/claude-plugins/issues>.
Security problems: see [SECURITY.md](SECURITY.md).

License: [MIT](LICENSE).
