"""Shared helpers for the long-session plugin: configuration, git, globbing, output.

Standard library only. Every function here is defensive: bad input yields a
default value rather than an exception, because hooks must never break a session.
"""
import copy
import json
import os
import re
import subprocess
import sys
import time

CONFIG_NAME = "long-session.json"

DEFAULTS = {
    "enabled": True,
    "context": {
        "enabled": True,
        "long_threshold": 150000,
        "plan_threshold": 100000,
        "band_size": 50000,
        "repeat": "band",
        "max_scan_bytes": 4000000,
    },
    "relay": {
        "enabled": False,
        "threshold": 150000,
        "band_size": 50000,
        "max_sessions": 10,
        "countdown_seconds": 10,
    },
    "heavy_tools": {
        "enabled": False,
        "threshold": 60000,
        "whole_word": True,
        "keywords": [
            "browser",
            "chrome",
            "web page",
            "dashboard",
            "screenshot",
            "log in to",
            "sign in to",
            "click on",
        ],
    },
    "handoff": {
        "dir": "docs/handoffs",
        "extra_globs": [],
        "heading": "## Handoff",
    },
    "budget": {
        "exclude": [
            ".git/**",
            "**/node_modules/**",
            "**/.venv/**",
            "**/venv/**",
            "**/vendor/**",
            "**/dist/**",
            "**/build/**",
        ],
        "max_files": 20000,
        "rules": {
            "claude-md": {
                "enabled": True,
                "paths": ["CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md", "**/CLAUDE.md"],
                "max_lines": 200,
                "max_tokens": 5000,
            },
            "claude-rules": {
                "enabled": True,
                "paths": [".claude/rules/**/*.md"],
                "max_lines": 200,
            },
            "skills": {
                "enabled": True,
                "paths": ["**/SKILL.md"],
                "max_lines": 500,
            },
        },
    },
    "board": {
        "enabled": True,
        "quiet": True,
        "sources": ["startup", "resume", "clear", "compact"],
        "max_lines": 20,
        "git_timeout_seconds": 2.0,
        "max_handoffs": 3,
        "max_budget_lines": 5,
        "show_to_user": False,
        "sections": {"git": True, "handoffs": True, "budget": True, "commands": True},
        "commands": [],
    },
}

# Keys that may only come from the user-level file, never from a project file,
# because they make the plugin run programs or let work go on without the user.
USER_ONLY_KEYS = (("board", "commands"), ("relay",))

# Paths that a project file may only set to a location inside the project:
# relative, with no ".." segment. Anything else is dropped from the project layer,
# so a cloned repository cannot point the plugin at folders outside itself.
PROJECT_RELATIVE_KEYS = (("handoff", "dir"),)


# ---------------------------------------------------------------- config

def deep_merge(base, override):
    """Return base updated by override. Dicts merge recursively; anything else replaces."""
    out = copy.deepcopy(base)
    if not isinstance(override, dict):
        return out
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def read_json(path):
    """Parsed JSON object from path, or {} when missing, unreadable or not an object."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def user_config_path():
    explicit = os.environ.get("LONG_SESSION_USER_CONFIG")
    if explicit:
        return explicit
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, CONFIG_NAME)


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except (OSError, TypeError, ValueError):
        return False


def find_project_config(start, home=None):
    """Walk up from start to the nearest .claude/long-session.json.

    Stops after the first directory that holds a .git entry (the repository root)
    or at the filesystem root. The home directory is never searched, and the user
    config file is never returned: ~/.claude/long-session.json is the user layer,
    not a project file.
    """
    if not start:
        return None
    try:
        cur = os.path.abspath(start)
    except (TypeError, ValueError):
        return None
    home = os.path.realpath(home or os.path.expanduser("~"))
    user_file = user_config_path()
    while True:
        if os.path.realpath(cur) == home:
            return None
        candidate = os.path.join(cur, ".claude", CONFIG_NAME)
        if os.path.isfile(candidate) and not _same_file(candidate, user_file):
            return candidate
        if os.path.exists(os.path.join(cur, ".git")):
            return None
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def is_contained_relpath(value):
    """True for a relative path that does not climb out of its base with '..'."""
    if not isinstance(value, str):
        return False
    p = value.replace("\\", "/")
    if os.path.isabs(value) or p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        return False
    return ".." not in p.split("/")


def is_inside(path, root):
    """True when path, with symlinks resolved, is root or lies under it."""
    try:
        p = os.path.realpath(path)
        r = os.path.realpath(root)
        return p == r or os.path.commonpath([p, r]) == r
    except (OSError, TypeError, ValueError):
        return False


def repo_root(start, home=None):
    """Walk up from start to the first directory that holds a .git entry (folder or file).

    Returns None when there is none, or when the walk reaches the home directory:
    home is never treated as a project, as in find_project_config. Does not run git,
    so it adds no process to hooks that run on every prompt.
    """
    if not start:
        return None
    try:
        cur = os.path.abspath(start)
    except (TypeError, ValueError):
        return None
    home = os.path.realpath(home or os.path.expanduser("~"))
    while True:
        if os.path.realpath(cur) == home:
            return None
        if os.path.exists(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def project_root(cwd=None, home=None):
    """Directory to treat as the project.

    Starts from CLAUDE_PROJECT_DIR, else the hook cwd, else os.getcwd(), and returns
    the repository root that holds it, so a session started in a subfolder still
    uses the project root. Outside git, the start folder itself.
    """
    start = None
    for cand in (os.environ.get("CLAUDE_PROJECT_DIR"), cwd):
        if cand and isinstance(cand, str) and os.path.isdir(cand):
            start = os.path.abspath(cand)
            break
    if start is None:
        start = os.getcwd()
    return repo_root(start, home) or start


def cli_root(root=None, project_dir=None):
    """Project root for a script run by hand or by a skill.

    --root DIR is used as given. --project-dir DIR (the folder a session runs in)
    is raised to its repository root. Without either: the git top level of the
    current directory, else the current directory.
    """
    if root:
        return os.path.abspath(root)
    if project_dir:
        start = os.path.abspath(project_dir)
        return (repo_root(start) if os.path.isdir(start) else None) or start
    cwd = os.getcwd()
    return os.path.abspath(git_toplevel(cwd) or cwd)


def load_config(project_dir=None, user_path=None, extra_path=None):
    """Built-in defaults < user file < project file < extra file (CLI --config)."""
    user = read_json(user_path if user_path is not None else user_config_path())
    cfg = deep_merge(DEFAULTS, user)
    proj_path = find_project_config(project_dir) if project_dir else None
    layers = [(read_json(proj_path), True)] if proj_path else []
    if extra_path:
        layers.append((read_json(extra_path), False))
    for layer, from_project in layers:
        layer = copy.deepcopy(layer)
        for keys in USER_ONLY_KEYS:
            node = _parent_node(layer, keys)
            if node is not None:
                node.pop(keys[-1], None)
        if from_project:
            for keys in PROJECT_RELATIVE_KEYS:
                node = _parent_node(layer, keys)
                if node is None:
                    continue
                value = node.get(keys[-1])
                if isinstance(value, str) and not is_contained_relpath(value):
                    node.pop(keys[-1], None)
        cfg = deep_merge(cfg, layer)
    return cfg


def _parent_node(layer, keys):
    """The dict that holds keys[-1] in a config layer, or None."""
    node = layer
    for k in keys[:-1]:
        node = node.get(k) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else None


def section(cfg, name):
    value = cfg.get(name) if isinstance(cfg, dict) else None
    default = DEFAULTS.get(name, {})
    return value if isinstance(value, dict) else copy.deepcopy(default)


def get_num(d, key, default):
    value = d.get(key, default) if isinstance(d, dict) else default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return value


def get_bool(d, key, default):
    value = d.get(key, default) if isinstance(d, dict) else default
    return value if isinstance(value, bool) else default


def get_str(d, key, default):
    value = d.get(key, default) if isinstance(d, dict) else default
    return value if isinstance(value, str) else default


def get_list(d, key, default):
    value = d.get(key, default) if isinstance(d, dict) else default
    if not isinstance(value, list):
        return list(default)
    return value


# ---------------------------------------------------------------- git

def git(args, cwd, timeout=2.0):
    """Run git and return stdout, or None on any failure or timeout.

    --no-optional-locks keeps read-only calls such as `git status` from taking
    the index lock, so they cannot collide with a commit running in another
    session on the same repository.
    """
    try:
        res = subprocess.run(
            ["git", "--no-optional-locks"] + list(args),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if res.returncode != 0:
        return None
    return res.stdout.decode("utf-8", "replace")


def git_toplevel(cwd, timeout=2.0):
    out = git(["rev-parse", "--show-toplevel"], cwd, timeout)
    return out.strip() if out else None


# ---------------------------------------------------------------- globbing

_GLOB_CACHE = {}


def glob_to_regex(pattern):
    """Compile a slash-separated glob. `**/` spans zero or more directories,
    `*` and `?` stay inside one path segment. Patterns are relative to the root."""
    if pattern in _GLOB_CACHE:
        return _GLOB_CACHE[pattern]
    pat = pattern.replace("\\", "/")
    while pat.startswith("./"):
        pat = pat[2:]
    i, out = 0, []
    while i < len(pat):
        if pat.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pat.startswith("**", i):
            out.append(".*")
            i += 2
        elif pat[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pat[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pat[i]))
            i += 1
    rx = re.compile("^" + "".join(out) + "$")
    _GLOB_CACHE[pattern] = rx
    return rx


def matches_any(relpath, patterns):
    for p in patterns:
        if isinstance(p, str) and glob_to_regex(p).match(relpath):
            return True
    return False


SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", "target"}


def list_files_capped(root, timeout=2.0, max_files=20000):
    """(files, truncated): relative paths (forward slashes) of files under root.

    In a git work tree: tracked plus untracked-but-not-ignored files.
    Elsewhere: a bounded directory walk that skips common dependency folders.
    At most max_files paths are returned; truncated is True when more existed.
    """
    max_files = max(0, int(max_files))
    out = git(["ls-files", "-co", "--exclude-standard", "-z"], root, timeout)
    if out is not None:
        files = [p for p in out.split("\0") if p]
        return files[:max_files], len(files) > max_files
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel_dir = os.path.relpath(dirpath, root)
        for name in sorted(filenames):
            if len(files) >= max_files:
                return files, True
            rel = name if rel_dir == "." else os.path.join(rel_dir, name)
            files.append(rel.replace(os.sep, "/"))
    return files, False


def list_files(root, timeout=2.0, max_files=20000):
    """The paths from list_files_capped, without the truncated flag."""
    return list_files_capped(root, timeout, max_files)[0]


# ---------------------------------------------------------------- formatting

def fmt_tokens(n):
    if n >= 1000:
        return "{}k".format(int(round(n / 1000.0)))
    return str(int(n))


def fmt_age(seconds):
    seconds = max(0, int(seconds))
    if seconds < 3600:
        return "{}m ago".format(seconds // 60)
    if seconds < 86400:
        return "{}h ago".format(seconds // 3600)
    return "{}d ago".format(seconds // 86400)


def age_of(path, now=None):
    try:
        return fmt_age((now or time.time()) - os.path.getmtime(path))
    except OSError:
        return "?"


def first_heading(path, max_bytes=4096):
    """Text of the first Markdown heading in the first few KB of a file, or ''."""
    try:
        with open(path, "rb") as f:
            head = f.read(max_bytes).decode("utf-8", "replace")
    except OSError:
        return ""
    for line in head.splitlines():
        s = line.strip()
        if s.startswith("#"):
            return s.lstrip("#").strip()[:80]
    return ""


def emit(event, context, system_message=None):
    """Print the hook JSON that adds context for Claude (and optionally a note for the user)."""
    payload = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}
    if system_message:
        payload["systemMessage"] = system_message
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")


def read_hook_input():
    """Parsed hook JSON from stdin, or None."""
    try:
        data = json.loads(sys.stdin.read() or "null")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None
