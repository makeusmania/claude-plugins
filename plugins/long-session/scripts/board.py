#!/usr/bin/env python3
"""Session-start board: a short status measured when the session starts.

    SessionStart hook:  board.py            (reads hook JSON on stdin)
    By hand:            board.py --print [--root DIR]

Sections (each can be turned off in `board.sections`):
  git       branch, upstream ahead/behind, staged/modified/untracked counts,
            unpushed commits, last commit
  handoffs  newest handoff documents in `handoff.dir` (and `handoff.extra_globs`)
  budget    files over their size budget
  commands  output of user-defined status commands (user config only)

Nothing here is hand-written status: every line is measured now. Output is
capped at `board.max_lines`. With `board.quiet` (the default) the hook prints
nothing when there is nothing to report; --print always shows the full board.
Any error exits 0 with no output.
"""
import os
import subprocess
import sys
import time

sys.dont_write_bytecode = True  # add no __pycache__ to the plugin folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lscommon as C  # noqa: E402


# ---------------------------------------------------------------- git

def parse_status_v2(text):
    """Parse `git status --porcelain=v2 --branch` into a dict."""
    info = {"branch": None, "upstream": None, "ahead": 0, "behind": 0,
            "staged": 0, "modified": 0, "untracked": 0, "conflicts": 0}
    for line in text.splitlines():
        if line.startswith("# branch.head "):
            info["branch"] = line[len("# branch.head "):].strip()
        elif line.startswith("# branch.upstream "):
            info["upstream"] = line[len("# branch.upstream "):].strip()
        elif line.startswith("# branch.ab "):
            for tok in line.split()[2:]:
                try:
                    if tok.startswith("+"):
                        info["ahead"] = int(tok[1:])
                    elif tok.startswith("-"):
                        info["behind"] = int(tok[1:])
                except ValueError:
                    pass
        elif line.startswith(("1 ", "2 ")):
            xy = line[2:4]
            if xy[:1] not in (".", ""):
                info["staged"] += 1
            if xy[1:2] not in (".", ""):
                info["modified"] += 1
        elif line.startswith("u "):
            info["conflicts"] += 1
        elif line.startswith("? "):
            info["untracked"] += 1
    return info


def git_lines(root, timeout):
    """The git section's lines (see git_report)."""
    return git_report(root, timeout)[0]


def git_report(root, timeout):
    """(lines, notable) for the git section.

    notable is True when the branch has no upstream or is ahead of it: there are
    commits that may not be pushed. Outside git: ([], False).
    """
    status = C.git(["status", "--porcelain=v2", "--branch"], root, timeout)
    if status is None:
        return [], False
    s = parse_status_v2(status)
    notable = not s["upstream"] or s["ahead"] > 0
    branch = s["branch"] or "?"
    if branch == "(detached)":
        branch = "detached HEAD"
    head = "git: " + branch
    if s["upstream"]:
        head += " -> {} (ahead {}, behind {})".format(s["upstream"], s["ahead"], s["behind"])
    else:
        unpushed = C.git(["rev-list", "--count", "HEAD", "--not", "--remotes"], root, timeout)
        if unpushed and unpushed.strip().isdigit():
            head += " (no upstream; {} commit(s) not on any remote)".format(unpushed.strip())
        else:
            head += " (no upstream)"
    counts = "staged {}, modified {}, untracked {}".format(s["staged"], s["modified"], s["untracked"])
    if s["conflicts"]:
        counts += ", conflicts {}".format(s["conflicts"])
    lines = [head + " | " + counts]
    last = C.git(["log", "-1", "--format=%h%x09%ct%x09%s"], root, timeout)
    if last and last.count("\t") >= 2:
        h, ts, subject = last.rstrip("\n").split("\t", 2)
        try:
            age = C.fmt_age(time.time() - int(ts))
        except ValueError:
            age = "?"
        if len(subject) > 72:
            subject = subject[:69] + "..."
        lines.append("last commit: {} {} {}".format(h, age, subject))
    return lines, notable


# ---------------------------------------------------------------- handoffs

def find_handoffs(root, cfg, limit=None, timeout=2.0):
    """Handoff files, newest first: (relpath, mtime, title)."""
    hcfg = C.section(cfg, "handoff")
    found = {}
    hdir = C.get_str(hcfg, "dir", "docs/handoffs")
    if hdir:
        # An absolute dir can only come from the user's own config (a project file
        # may not set one). A relative dir, and every file in it, must really be
        # inside the project: no "..", no symlink that leads out of it.
        trusted = os.path.isabs(hdir)
        full_dir = hdir if trusted else os.path.join(root, hdir)
        names = []
        if trusted or C.is_inside(full_dir, root):
            try:
                names = os.listdir(full_dir)
            except OSError:
                names = []
        for name in names:
            p = os.path.join(full_dir, name)
            if (name.endswith(".md") and not name.startswith(".") and os.path.isfile(p)
                    and (trusted or C.is_inside(p, root))):
                found[p] = None
    extra = [g for g in C.get_list(hcfg, "extra_globs", []) if isinstance(g, str)]
    heading = C.get_str(hcfg, "heading", "## Handoff").strip()
    if extra:
        scanned = 0
        for rel in C.list_files(root, timeout, 20000):
            if not C.matches_any(rel, extra):
                continue
            scanned += 1
            if scanned > 200:
                break
            p = os.path.join(root, rel)
            if C.is_inside(p, root) and _has_heading(p, heading):
                found[p] = None
    rows = []
    for p in found:
        try:
            mtime = os.path.getmtime(p)
        except OSError:
            continue
        rel = os.path.relpath(p, root).replace(os.sep, "/")
        rows.append((rel, mtime, C.first_heading(p)))
    rows.sort(key=lambda r: r[1], reverse=True)
    return rows[:limit] if limit else rows


def _has_heading(path, heading, max_bytes=512 * 1024):
    if not heading:
        return False
    try:
        with open(path, "rb") as f:
            text = f.read(max_bytes).decode("utf-8", "replace")
    except OSError:
        return False
    low = heading.lower()
    return any(line.strip().lower().startswith(low) for line in text.splitlines())


def handoff_lines(root, cfg, limit, timeout):
    rows = find_handoffs(root, cfg, None, timeout)
    if not rows:
        return []
    now = time.time()
    out = ["handoffs ({} found, newest first):".format(len(rows))]
    for rel, mtime, title in rows[:limit]:
        line = "  - {} ({})".format(rel, C.fmt_age(now - mtime))
        if title:
            line += " " + title
        out.append(line)
    return out


# ---------------------------------------------------------------- budget

def budget_lines(root, cfg, limit, timeout):
    import budget  # local import keeps hook start-up small when the section is off
    results, _, truncated = budget.check(root, cfg, timeout)
    over = budget.summary_lines(results)
    out = []
    if over:
        out.append("over size budget ({}):".format(len(over)))
        out += ["  - " + line for line in over[:limit]]
        if len(over) > limit:
            out.append("  - ... run the budget check for the full list")
    if truncated:
        out.append("size budget: " + budget.truncated_note(cfg))
    return out


# ---------------------------------------------------------------- commands

def command_lines(root, cfg):
    """User-defined status commands: [{"label": str, "argv": [..], "timeout": s, "max_lines": n}]."""
    out = []
    for item in C.get_list(C.section(cfg, "board"), "commands", []):
        if not isinstance(item, dict):
            continue
        argv = item.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            continue
        label = C.get_str(item, "label", argv[0])
        timeout = C.get_num(item, "timeout", 2.0)
        max_lines = int(C.get_num(item, "max_lines", 3))
        try:
            res = subprocess.run(argv, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, timeout=timeout)
            text = res.stdout.decode("utf-8", "replace").strip()
            if res.returncode != 0 and not text:
                text = "(exit {})".format(res.returncode)
        except subprocess.TimeoutExpired:
            text = "(timed out)"
        except (OSError, subprocess.SubprocessError, ValueError):
            text = "(could not run)"
        lines = text.splitlines()[:max_lines] or ["(no output)"]
        if len(lines) == 1:
            out.append("{}: {}".format(label, lines[0]))
        else:
            out.append(label + ":")
            out += ["  " + ln for ln in lines]
    return out


# ---------------------------------------------------------------- assemble

def build_board(root, cfg, quiet=None):
    """Board lines, or [] when there is nothing to show.

    With quiet (default: `board.quiet`), the board is empty unless git is notable
    (no upstream, or ahead of it) or another section has a line. When anything is
    there, the whole board is shown, git lines included.
    """
    bcfg = C.section(cfg, "board")
    if quiet is None:
        quiet = C.get_bool(bcfg, "quiet", True)
    sections = bcfg.get("sections") if isinstance(bcfg.get("sections"), dict) else {}
    timeout = float(C.get_num(bcfg, "git_timeout_seconds", 2.0))
    max_lines = max(2, int(C.get_num(bcfg, "max_lines", 20)))
    git_body, notable = [], False
    if C.get_bool(sections, "git", True):
        git_body, notable = git_report(root, timeout)
    rest = []
    if C.get_bool(sections, "handoffs", True):
        rest += handoff_lines(root, cfg, max(1, int(C.get_num(bcfg, "max_handoffs", 3))), timeout)
    if C.get_bool(sections, "budget", True):
        rest += budget_lines(root, cfg, max(1, int(C.get_num(bcfg, "max_budget_lines", 5))), timeout)
    if C.get_bool(sections, "commands", True):
        rest += command_lines(root, cfg)
    if quiet and not notable and not rest:
        return []
    body = git_body + rest
    if not body:
        return []
    lines = ["[long-session] Session board, measured at session start:"] + body
    if len(lines) > max_lines:
        cut = len(lines) - (max_lines - 1)
        lines = lines[:max_lines - 1] + ["... ({} more line(s) cut; raise board.max_lines to see them)".format(cut)]
    return lines


def main(argv):
    if "--print" in argv:
        root = None
        if "--root" in argv:
            i = argv.index("--root")
            root = argv[i + 1] if i + 1 < len(argv) else None
        root = C.cli_root(root)
        cfg = C.load_config(root)
        print("\n".join(build_board(root, cfg, quiet=False)) or "(board is empty)")
        return
    data = C.read_hook_input()
    if not data or data.get("agent_id"):
        return
    root = C.project_root(data.get("cwd"))
    cfg = C.load_config(root)
    bcfg = C.section(cfg, "board")
    if not C.get_bool(cfg, "enabled", True) or not C.get_bool(bcfg, "enabled", True):
        return
    sources = C.get_list(bcfg, "sources", [])
    if data.get("source") and data.get("source") not in sources:
        return
    lines = build_board(root, cfg)
    if not lines:
        return
    text = "\n".join(lines)
    C.emit("SessionStart", text, text if C.get_bool(bcfg, "show_to_user", False) else None)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception:
        pass
    sys.exit(0)
