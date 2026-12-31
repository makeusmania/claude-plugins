# Security

## Reporting a problem

Please do not open a public issue for a security problem. Use **Report a
vulnerability** on this repository's Security tab
(<https://github.com/makeusmania/claude-plugins/security/advisories/new>). You
will get a reply there. Reports are looked at as soon as possible, normally within
a week.

For anything else, open an issue:
<https://github.com/makeusmania/claude-plugins/issues>.

## What the plugins can do

Each plugin's README has a "What runs on your machine" section that lists every
command it runs and every file it reads or writes. The plugins in this repository
make no network calls and install no packages. long-session's relay, which is off by
default and can be turned on only by the user, clears the conversation and submits
prompts. It does not change permissions or approve tool calls.
finish-line runs no commands at all: it is a module inside Claude Code that draws one
line and a panel, offers Claude one tool, and stores estimated and actual minutes.

## Supported versions

Only the latest version on the `main` branch is supported.
