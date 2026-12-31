#!/usr/bin/env python3
"""Context-size hook for long Claude Code sessions.

    UserPromptSubmit:         context_guard.py prompt
    PostToolUse(ExitPlanMode): context_guard.py plan

Reads the session transcript tail, takes the context size of the latest
main-conversation model call (input + cache write + cache read tokens), and when
it is over a configured threshold adds a short instruction for Claude through
`additionalContext`:

* prompt, over `context.long_threshold`: at a task boundary, write a handoff with
  the handoff skill and give the user a one-line prompt for a new session.
  By default this fires once per band (`context.band_size`) so it does not repeat
  on every prompt.
* plan, over `context.plan_threshold`: a plan was just approved; write the
  handoff before executing it, then carry on in this session.
* prompt, over `heavy_tools.threshold` and the prompt matches a keyword
  (off by default): delegate browser-type work to a subagent.

Does nothing inside a subagent. Any error exits 0 with no output.
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import time

sys.dont_write_bytecode = True  # add no __pycache__ to the plugin folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lscommon as C  # noqa: E402

SKILL = "long-session:handoff"


# ---------------------------------------------------------------- measuring

def _usage_ctx(usage):
    total = 0
    for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        v = usage.get(key, 0)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            total += int(v)
    return total


def ctx_from_lines(lines):
    """Context size of the latest main-conversation call in transcript lines (oldest first).

    Returns (tokens, found). A compaction boundary newer than every usage record
    means the old numbers no longer apply: its postTokens is used when present.
    """
    for line in reversed(lines):
        if '"usage"' not in line and "compact_boundary" not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("isSidechain"):
            continue
        if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
            meta = d.get("compactMetadata") or {}
            post = meta.get("postTokens") if isinstance(meta, dict) else None
            if isinstance(post, int) and not isinstance(post, bool) and post > 0:
                return post, True
            return 0, True
        if d.get("type") != "assistant":
            continue
        msg = d.get("message")
        usage = msg.get("usage") if isinstance(msg, dict) else None
        if not isinstance(usage, dict):
            continue
        ctx = _usage_ctx(usage)
        if ctx:
            return ctx, True
    return 0, False


def last_ctx(path, max_scan_bytes=4000000):
    """Context tokens of the latest main-conversation call in the transcript at path, or 0."""
    if not path:
        return 0
    try:
        size = os.path.getsize(path)
    except OSError:
        return 0
    window = 512 * 1024
    while True:
        window = min(window, size, max_scan_bytes)
        try:
            with open(path, "rb") as f:
                f.seek(size - window)
                raw = f.read(window)
        except OSError:
            return 0
        lines = raw.decode("utf-8", "replace").splitlines()
        if window < size:
            lines = lines[1:]  # first line is probably cut in half
        ctx, found = ctx_from_lines(lines)
        if found or window >= size or window >= max_scan_bytes:
            return ctx
        window *= 4


# ---------------------------------------------------------------- nag state

def state_dir():
    for cand in (os.environ.get("LONG_SESSION_STATE_DIR"), os.environ.get("CLAUDE_PLUGIN_DATA")):
        if cand:
            return cand
    try:
        uid = str(os.getuid())
    except AttributeError:
        uid = "user"
    return os.path.join(tempfile.gettempdir(), "long-session-" + uid)


def _state_file(session_key):
    digest = hashlib.sha1(session_key.encode("utf-8", "replace")).hexdigest()[:16]
    return os.path.join(state_dir(), "band-" + digest + ".json")


def read_band(session_key):
    data = C.read_json(_state_file(session_key))
    band = data.get("band", -1)
    return band if isinstance(band, int) and not isinstance(band, bool) else -1


def write_band(session_key, band):
    d = state_dir()
    try:
        os.makedirs(d, exist_ok=True)
        path = _state_file(session_key)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"band": band, "t": int(time.time())}, f)
        os.replace(tmp, path)
        _prune(d)
    except OSError:
        pass


def _relay_file(session_key):
    return _state_file(session_key).replace("band-", "band-relay-")


def read_relay(session_key):
    """'armed' (carrying work), 'ready' (will arm when a plan is approved) or 'off'."""
    state = C.read_json(_relay_file(session_key)).get("relay") if session_key else None
    return state if state in ("armed", "ready") else "off"


def write_relay(session_key, state):
    """Note what the relay module does in this session."""
    if not session_key:
        return
    path = _relay_file(session_key)
    try:
        if state in ("armed", "ready"):
            os.makedirs(state_dir(), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"relay": state, "t": int(time.time())}, f)
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def _prune(d, max_age=7 * 86400):
    now = time.time()
    try:
        for name in os.listdir(d):
            if name.startswith("band-"):
                p = os.path.join(d, name)
                if now - os.path.getmtime(p) > max_age:
                    os.remove(p)
    except OSError:
        pass


def should_nag(ctx, long_threshold, band_size, repeat, session_key):
    """Banding: nag the first time ctx enters a band at or above long_threshold.

    Band 0 = [long, long+band), band 1 = [long+band, long+2*band), ...
    Dropping back under the threshold (e.g. after compaction) resets the state.
    repeat == "every" nags on every prompt over the threshold.
    """
    if ctx < long_threshold:
        if session_key and read_band(session_key) >= 0:
            write_band(session_key, -1)
        return False
    if repeat == "every" or not session_key:
        return True
    band = int((ctx - long_threshold) // max(1, band_size))
    if band > read_band(session_key):
        write_band(session_key, band)
        return True
    return False


# ---------------------------------------------------------------- messages

def msg_long(ctx):
    return (
        "[long-session: context ~{} tokens] This conversation is long. If this request starts a new "
        "large task, or a large task has just finished, write a handoff now with the `{}` skill "
        "(do not ask first) and give the user the one-line prompt to paste into a new session. "
        "If this is a short follow-up on the current task, just do it."
    ).format(C.fmt_tokens(ctx), SKILL)


def msg_plan(ctx):
    return (
        "[long-session: context ~{} tokens] A plan was just approved in an already long conversation. "
        "Unless the plan is only a few small edits, first write a handoff with the `{}` skill "
        "(plan file path, what is done, remaining steps in order, decisions already made) and give the "
        "user the one-line prompt for a new session, then continue executing the plan here. "
        "Do not ask the user first."
    ).format(C.fmt_tokens(ctx), SKILL)


def msg_heavy(ctx):
    return (
        "[long-session: context ~{} tokens] If this needs browser automation or another large tool set "
        "that is not loaded in this session yet, delegate that part to a subagent (Agent tool) and take "
        "back only a summary. Loading new tools mid-session re-sends the whole conversation."
    ).format(C.fmt_tokens(ctx))


def keyword_hit(prompt, keywords, whole_word=True):
    if not prompt:
        return False
    for kw in keywords:
        if not isinstance(kw, str) or not kw.strip():
            continue
        body = re.escape(kw.strip())
        rx = r"(?<!\w)" + body + r"(?!\w)" if whole_word else body
        if re.search(rx, prompt, re.IGNORECASE):
            return True
    return False


# ---------------------------------------------------------------- main

def build_messages(mode, data, cfg):
    if not C.get_bool(cfg, "enabled", True):
        return []
    if data.get("agent_id"):
        return []
    ctx_cfg = C.section(cfg, "context")
    heavy_cfg = C.section(cfg, "heavy_tools")
    if mode == "plan" and data.get("tool_name") not in (None, "ExitPlanMode"):
        return []
    ctx = last_ctx(data.get("transcript_path") or "", int(C.get_num(ctx_cfg, "max_scan_bytes", 4000000)))
    if not ctx:
        return []
    session_key = str(data.get("session_id") or data.get("transcript_path") or "")
    msgs = []
    # The relay module gives its own instructions, which end in a fresh session that
    # starts by itself. An approved plan arms it, so "ready" is enough there.
    is_relayed = read_relay(session_key) in (("armed", "ready") if mode == "plan" else ("armed",))
    if C.get_bool(ctx_cfg, "enabled", True) and not is_relayed:
        if mode == "plan":
            if ctx >= C.get_num(ctx_cfg, "plan_threshold", 100000):
                msgs.append(msg_plan(ctx))
        elif mode == "prompt":
            if should_nag(
                ctx,
                C.get_num(ctx_cfg, "long_threshold", 150000),
                C.get_num(ctx_cfg, "band_size", 50000),
                C.get_str(ctx_cfg, "repeat", "band"),
                session_key,
            ):
                msgs.append(msg_long(ctx))
    if (
        mode == "prompt"
        and C.get_bool(heavy_cfg, "enabled", False)
        and ctx >= C.get_num(heavy_cfg, "threshold", 60000)
        and keyword_hit(
            data.get("prompt") if isinstance(data.get("prompt"), str) else "",
            C.get_list(heavy_cfg, "keywords", []),
            C.get_bool(heavy_cfg, "whole_word", True),
        )
    ):
        msgs.append(msg_heavy(ctx))
    return msgs


def main(argv):
    mode = argv[1] if len(argv) > 1 else "prompt"
    if mode not in ("prompt", "plan"):
        return
    data = C.read_hook_input()
    if not data:
        return
    cfg = C.load_config(C.project_root(data.get("cwd")))
    msgs = build_messages(mode, data, cfg)
    if msgs:
        C.emit("PostToolUse" if mode == "plan" else "UserPromptSubmit", "\n".join(msgs))


if __name__ == "__main__":
    try:
        main(sys.argv)
    except Exception:
        pass
    sys.exit(0)
