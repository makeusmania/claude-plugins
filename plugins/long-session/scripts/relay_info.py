#!/usr/bin/env python3
"""Facts the relay module (hooks/relay.tsx) needs, as one line of JSON.

    relay_info.py config                     the `relay` settings (user file only)
    relay_info.py check --handoff PATH       is PATH a handoff inside this project, its hash, git HEAD
    relay_info.py mark --session ID on|off   note that the relay speaks for this session, so
                                             context_guard.py keeps its own reminders to itself

Reads only, except `mark`, which writes one small file in the plugin data folder.
"""
import hashlib
import json
import os
import sys

sys.dont_write_bytecode = True  # add no __pycache__ to the plugin folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import context_guard  # noqa: E402
import lscommon as C  # noqa: E402

MAX_HANDOFF_BYTES = 1000000


def settings(cfg):
    """The relay settings, each held to a usable range."""
    r = C.section(cfg, "relay")
    return {
        "enabled": C.get_bool(cfg, "enabled", True) and C.get_bool(r, "enabled", False),
        "threshold": max(1000, int(C.get_num(r, "threshold", 150000))),
        "band_size": max(1000, int(C.get_num(r, "band_size", 50000))),
        "max_sessions": min(50, max(1, int(C.get_num(r, "max_sessions", 10)))),
        "countdown_seconds": min(600, max(3, int(C.get_num(r, "countdown_seconds", 10)))),
    }


def check(handoff, root):
    if not handoff:
        return {"ok": False, "reason": "no handoff path was given"}
    full = os.path.join(root, handoff)
    if not C.is_inside(full, root):
        return {"ok": False, "reason": "the handoff is outside the project"}
    if not os.path.isfile(full):
        return {"ok": False, "reason": "there is no file at " + handoff}
    with open(full, "rb") as f:
        data = f.read(MAX_HANDOFF_BYTES + 1)
    if not data.strip():
        return {"ok": False, "reason": "the handoff is empty"}
    if len(data) > MAX_HANDOFF_BYTES:
        return {"ok": False, "reason": "the handoff is too large"}
    head = C.git(["rev-parse", "HEAD"], root) or ""
    return {
        "ok": True,
        "path": os.path.relpath(os.path.realpath(full), os.path.realpath(root)).replace(os.sep, "/"),
        "hash": hashlib.sha256(data).hexdigest(),
        "head": head.strip(),
    }


def _arg(argv, name):
    return argv[argv.index(name) + 1] if name in argv[:-1] else ""


def main(argv):
    root = C.project_root()
    mode = argv[0] if argv else ""
    if mode == "config":
        out = settings(C.load_config(root))
    elif mode == "check":
        out = check(_arg(argv, "--handoff"), root)
    elif mode == "mark":
        context_guard.write_relay(_arg(argv, "--session"), argv[-1] == "on")
        out = {"ok": True}
    else:
        out = {"ok": False, "reason": "unknown mode"}
    print(json.dumps(out))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:
        print(json.dumps({"ok": False, "reason": "check failed: {}".format(exc)}))
    sys.exit(0)
