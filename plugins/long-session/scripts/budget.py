#!/usr/bin/env python3
"""Size budgets for files Claude loads every session or reads often.

    budget.py [--root DIR | --project-dir DIR] [--config FILE] [--no-user-config] [--all] [--json]

Checks each enabled rule in `budget.rules` (globs relative to the project root)
against `max_bytes`, `max_lines` and `max_tokens` (a rough estimate: about four
ASCII characters per token, one token per other character).

Exit codes: 0 = everything within budget, 1 = at least one file over budget,
2 = usage or internal error, or the check is incomplete because the project has
more files than `budget.max_files`. Suitable for CI and pre-commit hooks.
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True  # add no __pycache__ to the plugin folder
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lscommon as C  # noqa: E402

LIMITS = (("max_bytes", "bytes"), ("max_lines", "lines"), ("max_tokens", "tokens"))
READ_CAP = 32 * 1024 * 1024  # don't read files bigger than this; report bytes only


def measure(path, need_text):
    """{'bytes', 'lines', 'tokens'} for a file; lines/tokens only when need_text."""
    size = os.path.getsize(path)
    out = {"bytes": size}
    if not need_text or size > READ_CAP:
        return out
    with open(path, "rb") as f:
        raw = f.read()
    lines = raw.count(b"\n")
    if raw and not raw.endswith(b"\n"):
        lines += 1
    text = raw.decode("utf-8", "replace")
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    other = len(text) - ascii_chars
    out["lines"] = lines
    out["tokens"] = int(round(ascii_chars / 4.0 + other))
    return out


def active_rules(cfg):
    rules = C.section(cfg, "budget").get("rules")
    if not isinstance(rules, dict):
        return []
    out = []
    for name in sorted(rules):
        rule = rules[name]
        if not isinstance(rule, dict) or not C.get_bool(rule, "enabled", True):
            continue
        paths = [p for p in C.get_list(rule, "paths", []) if isinstance(p, str)]
        limits = {}
        for key, _ in LIMITS:
            v = rule.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                limits[key] = v
        if paths and limits:
            out.append({
                "name": name,
                "paths": paths,
                "exclude": [p for p in C.get_list(rule, "exclude", []) if isinstance(p, str)],
                "limits": limits,
            })
    return out


def max_files(cfg):
    return max(0, int(C.get_num(C.section(cfg, "budget"), "max_files", 20000)))


def check(root, cfg, timeout=2.0):
    """Return (results, files_checked, truncated). One result per (file, matching rule):
    dict(path, rule, measures, over=[(unit, value, limit), ...]).

    truncated is True when the project has more files than `budget.max_files`:
    the files past the cap were not looked at, so "nothing over" is not proven."""
    bcfg = C.section(cfg, "budget")
    rules = active_rules(cfg)
    if not rules:
        return [], 0, False
    exclude = [p for p in C.get_list(bcfg, "exclude", []) if isinstance(p, str)]
    files, truncated = C.list_files_capped(root, timeout, max_files(cfg))
    results, checked = [], 0
    for rel in files:
        if C.matches_any(rel, exclude):
            continue
        hits = [r for r in rules if C.matches_any(rel, r["paths"]) and not C.matches_any(rel, r["exclude"])]
        if not hits:
            continue
        full = os.path.join(root, rel)
        if not os.path.isfile(full):
            continue
        need_text = any("max_lines" in r["limits"] or "max_tokens" in r["limits"] for r in hits)
        try:
            m = measure(full, need_text)
        except OSError:
            continue
        checked += 1
        for rule in hits:  # every matching rule applies
            over = []
            for key, unit in LIMITS:
                limit = rule["limits"].get(key)
                if limit is not None and unit in m and m[unit] > limit:
                    over.append((unit, m[unit], limit))
            results.append({"path": rel, "rule": rule["name"], "measures": m, "over": over})
    return results, checked, truncated


def truncated_note(cfg):
    return ("file list cut at {} files (budget.max_files); the check is incomplete, "
            "raise budget.max_files").format(max_files(cfg))


def describe(result):
    parts = ["{} {} > {}".format(unit, value, int(limit)) for unit, value, limit in result["over"]]
    return "{}: {} (rule {})".format(result["path"], ", ".join(parts), result["rule"])


def summary_lines(results):
    return [describe(r) for r in results if r["over"]]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check file size budgets (exit 1 when over).")
    ap.add_argument("--root", help="project root, used as given (default: git top level of the current directory)")
    ap.add_argument("--project-dir", help="folder the session runs in; its git repository root is checked")
    ap.add_argument("--config", help="extra config file, applied last")
    ap.add_argument("--no-user-config", action="store_true", help="ignore the user-level config file")
    ap.add_argument("--all", action="store_true", help="list every checked file, not just failures")
    ap.add_argument("--json", action="store_true", help="print results as JSON")
    args = ap.parse_args(argv)

    root = C.cli_root(args.root, args.project_dir)
    if not os.path.isdir(root):
        sys.stderr.write("budget: not a directory: {}\n".format(root))
        return 2
    cfg = C.load_config(root, user_path="" if args.no_user_config else None, extra_path=args.config)
    results, checked, truncated = check(root, cfg, timeout=10.0)
    over = sorted({r["path"] for r in results if r["over"]})

    if args.json:
        print(json.dumps({"root": root, "checked": checked, "over": len(over),
                          "truncated": truncated, "max_files": max_files(cfg), "results": [
            {"path": r["path"], "rule": r["rule"], "measures": r["measures"],
             "over": [{"unit": u, "value": v, "limit": lim} for u, v, lim in r["over"]]}
            for r in results if args.all or r["over"]
        ]}, indent=2))
    else:
        if args.all:
            for r in results:
                m = r["measures"]
                flag = "OVER" if r["over"] else "ok  "
                print("{} {:<50} {:>8} bytes {:>6} lines {:>7} tokens  ({})".format(
                    flag, r["path"], m.get("bytes", "-"), m.get("lines", "-"), m.get("tokens", "-"), r["rule"]))
        else:
            for line in summary_lines(results):
                print("OVER " + line)
        print("budget: {} file(s) checked, {} over budget{}".format(
            checked, len(over), " (incomplete)" if truncated else ""))
    if truncated:
        sys.stderr.write("budget: " + truncated_note(cfg) + "\n")
    if over:
        return 1
    return 2 if truncated else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:  # CLI: fail loudly so CI notices
        sys.stderr.write("budget: error: {}\n".format(exc))
        sys.exit(2)
