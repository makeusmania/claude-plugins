#!/usr/bin/env python3
"""Facts the handoff skill needs, measured now.

    handoff_info.py [--root DIR | --project-dir DIR]

--root DIR is used as given; --project-dir DIR (the folder the session runs in)
is raised to its git repository root.

Prints: where handoffs go (from config), existing handoff documents, git branch
and status, recent commits, and the current local time. Always exits 0.
"""
import os
import sys
import time

sys.dont_write_bytecode = True  # add no __pycache__ to the plugin folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lscommon as C  # noqa: E402
import board  # noqa: E402


def info_lines(root, cfg, timeout=3.0):
    hcfg = C.section(cfg, "handoff")
    hdir = C.get_str(hcfg, "dir", "docs/handoffs")
    out = [
        "project root: " + root,
        "now: " + time.strftime("%Y-%m-%d %H:%M %Z"),
        "handoff dir (config handoff.dir): " + (hdir or "(not set)"),
    ]
    extra = C.get_list(hcfg, "extra_globs", [])
    if extra:
        out.append("handoff sections are also searched in: " + ", ".join(str(g) for g in extra)
                   + " (heading '" + C.get_str(hcfg, "heading", "## Handoff") + "')")
    rows = board.find_handoffs(root, cfg, 20, timeout)
    if rows:
        out.append("existing handoffs (newest first; update the one for the same topic):")
        now = time.time()
        for rel, mtime, title in rows:
            out.append("  - {} ({}) {}".format(rel, C.fmt_age(now - mtime), title).rstrip())
    else:
        out.append("existing handoffs: none")
    git = board.git_lines(root, timeout)
    if git:
        out += git
        log = C.git(["log", "-8", "--format=%h %s"], root, timeout)
        if log:
            out.append("recent commits:")
            out += ["  " + ln[:100] for ln in log.splitlines()]
    else:
        out.append("git: not a repository (or git unavailable)")
    return out


def _arg(argv, name):
    if name not in argv:
        return None
    i = argv.index(name)
    return argv[i + 1] if i + 1 < len(argv) else None


def main(argv):
    root = C.cli_root(_arg(argv, "--root"), _arg(argv, "--project-dir"))
    cfg = C.load_config(root)
    print("\n".join(info_lines(root, cfg)))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:
        print("handoff_info: could not collect everything ({}); gather the facts by hand.".format(exc))
    sys.exit(0)
