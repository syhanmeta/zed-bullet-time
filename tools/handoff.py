#!/usr/bin/env python
"""Handoff helper: lets any AI (or person) pick this repo up and hand it back.

    python tools/handoff.py check                  run every test, show git state + the latest HANDOFF entry
    python tools/handoff.py entry --agent NAME     print a HANDOFF.md session-log entry (changed files filled in)
    python tools/handoff.py bundle [--out FILE]    pack docs + source into ONE Markdown file for chat AIs
                                                   that cannot open the folder (they answer with a git diff)

Standard library only; Python 3.8+.
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
HANDOFF = ROOT / "HANDOFF.md"
DOCS_FIRST = ["README.md", "AGENTS.md", "DESIGN.md", "HANDOFF.md", "requirements.txt"]
BUNDLE_EXT = {".py": "python", ".js": "javascript", ".mjs": "javascript", ".html": "html",
              ".css": "css", ".json": "json", ".md": "markdown", ".txt": "text", ".ini": "ini"}
SKIP_DIRS = {".git", ".deps", "captures", "__pycache__", ".pytest_cache", ".venv", ".claude", "node_modules"}
MAX_FILE_BYTES = 200_000


# ------------------------------------------------------------------ helpers
def _run(cmd: List[str], env=None, timeout: int = 900) -> Tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except FileNotFoundError:
        return 127, "%s: not found" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "%s: timed out after %ds" % (" ".join(cmd), timeout)


def _git(*args: str) -> Optional[str]:
    code, out = _run(["git"] + list(args), timeout=60)
    return out.strip() if code == 0 else None


def _py_env() -> dict:
    env = dict(os.environ)
    deps = ROOT / ".deps"
    if deps.is_dir():  # this machine installs deps with `pip install --target .deps`
        env["PYTHONPATH"] = str(deps) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _tail(text: str, n: int) -> str:
    lines = [l for l in text.rstrip().splitlines() if l.strip()]
    return "\n".join(lines[-n:])


def latest_entry(max_lines: int = 40) -> str:
    if not HANDOFF.exists():
        return "(HANDOFF.md not found)"
    text = HANDOFF.read_text(encoding="utf-8")
    m = re.search(r"(?m)^## .*세션 로그.*$", text)
    body = text[m.end():] if m else text
    parts = re.split(r"(?m)^### ", body)
    if len(parts) < 2:
        return "(no session entries yet)"
    lines = ("### " + parts[1].strip()).splitlines()
    return "\n".join(lines[:max_lines]) + ("\n..." if len(lines) > max_lines else "")


def git_summary() -> List[str]:
    if _git("rev-parse", "--is-inside-work-tree") != "true":
        return ["git: not a repository (run `git init` to enable handoff by branch/diff)"]
    branch = _git("rev-parse", "--abbrev-ref", "HEAD") or "?"
    head = _git("log", "-1", "--format=%h %s") or "(no commits yet)"
    dirty = _git("status", "--short") or ""
    out = ["branch : %s" % branch, "HEAD   : %s" % head,
           "local changes: %s" % ("%d file(s) not committed" % len(dirty.splitlines()) if dirty else "none")]
    if branch not in ("main", "HEAD") and _git("rev-parse", "--verify", "--quiet", "main"):
        counts = _git("rev-list", "--left-right", "--count", "main...HEAD")
        if counts:
            behind, ahead = counts.split()
            out.append("vs main: %s commit(s) ahead, %s behind" % (ahead, behind))
    return out


def run_tests(verbose: bool = True) -> Tuple[bool, str]:
    results = []
    ok = True
    code, out = _run([sys.executable, "-m", "pytest"], env=_py_env())  # -q comes from pytest.ini
    py_ok = code == 0
    ok &= py_ok
    results.append("pytest : %s  (%s)" % ("PASS" if py_ok else "FAIL", _tail(out, 1)))
    if verbose and not py_ok:
        results.append(_tail(out, 30))
    js_files = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests" / "js").glob("*.mjs")) \
        if (ROOT / "tests" / "js").is_dir() else []
    if js_files and shutil.which("node"):
        code, out = _run(["node", "--test"] + js_files)
        js_ok = code == 0
        ok &= js_ok
        summary = " ".join(m.group(0) for m in (re.search(r"\b(?:pass|fail) \d+\s*$", l) for l in out.splitlines()) if m)
        results.append("node   : %s  (%s)" % ("PASS" if js_ok else "FAIL", summary or _tail(out, 1)))
        if verbose and not js_ok:
            results.append(_tail(out, 30))
    elif js_files:
        results.append("node   : SKIPPED (node not installed; viewer math tests not run)")
    return ok, "\n".join(results)


# ----------------------------------------------------------------- commands
def cmd_check(args) -> int:
    print("== git ==")
    print("\n".join(git_summary()))
    print("\n== tests ==", flush=True)
    ok, report = run_tests()
    print(report)
    print("\n== latest HANDOFF entry ==")
    print(latest_entry())
    print("\nRESULT: %s" % ("ALL GREEN - safe to hand off / continue" if ok else
                            "FAILING - record this in HANDOFF.md before changing anything"))
    return 0 if ok else 1


def cmd_entry(args) -> int:
    today = datetime.date.today().isoformat()
    branch = _git("rev-parse", "--abbrev-ref", "HEAD") or "?"
    head = _git("rev-parse", "--short", "HEAD") or "uncommitted"
    base = _git("merge-base", args.base, "HEAD") if branch != args.base else None
    stat = _git("diff", "--stat", "%s..HEAD" % base) if base else None
    dirty = _git("status", "--short") or ""
    if args.no_tests:
        tests = "(not run)"
    else:
        ok, report = run_tests(verbose=False)
        tests = report.replace("\n", " / ")
    changed = []
    if stat:
        changed += ["    " + l for l in stat.splitlines()]
    if dirty:
        changed += ["    (not committed) " + l for l in dirty.splitlines()]
    print("### %s · %s · branch `%s` @ %s" % (today, args.agent, branch, head))
    print("- **요약**: <무엇을, 왜>")
    print("- **변경 파일**:")
    print("\n".join(changed) if changed else "    (none)")
    print("- **테스트**: %s" % tests)
    print("- **규약 변경**: 없음 | <DESIGN.md의 어떤 부분을 왜>")
    print("- **검증 안 됨 / 주의**: <실제 하드웨어·서버·에디터에서 안 돌려본 것>")
    print("- **다음 작업자에게**: <바로 이어서 할 일, 막힌 곳>")
    return 0


def _bundle_files() -> List[Path]:
    files: List[Path] = []
    tracked = _git("ls-files")
    if tracked:
        cands = [ROOT / p for p in tracked.splitlines()]
    else:
        cands = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            cands += [Path(dirpath) / f for f in sorted(filenames)]
    first = [ROOT / n for n in DOCS_FIRST if (ROOT / n).exists()]
    for p in first + cands:
        if p in files or not p.is_file() or p.suffix.lower() not in BUNDLE_EXT:
            continue
        if any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts) or p.name == "handoff_bundle.md":
            continue
        if p.stat().st_size > MAX_FILE_BYTES:
            continue
        files.append(p)
    return files


def cmd_bundle(args) -> int:
    out = Path(args.out) if args.out else ROOT / "handoff_bundle.md"
    head = _git("rev-parse", "HEAD") or "(no git commit)"
    dirty = bool(_git("status", "--short"))
    files = _bundle_files()
    parts = [
        "# zed-bullet-time — handoff bundle",
        "",
        "Generated %s from commit `%s`%s." % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), head,
                                              " **with uncommitted changes**" if dirty else ""),
        "",
        "## Instructions for the AI reading this",
        "1. Read AGENTS.md, HANDOFF.md, DESIGN.md below first, then the source.",
        "2. Answer with your changes as a **unified diff (`git diff` format) against commit `%s`**," % head,
        "   paths relative to the repo root (`a/bt/x.py` / `b/bt/x.py`; new files from `/dev/null`).",
        "3. Include an update to HANDOFF.md in the same diff (new entry at the top of the session log).",
        "4. Do not change the coordinate conventions in DESIGN.md unless you say so explicitly.",
        "",
        "Files (%d): %s" % (len(files), ", ".join(str(p.relative_to(ROOT)).replace(os.sep, "/") for p in files)),
        "",
    ]
    for p in files:
        rel = str(p.relative_to(ROOT)).replace(os.sep, "/")
        text = p.read_text(encoding="utf-8", errors="replace")
        fence = "````" if "```" in text else "```"
        parts += ["---", "## `%s`" % rel, "", fence + BUNDLE_EXT[p.suffix.lower()], text.rstrip("\n"), fence, ""]
    out.write_text("\n".join(parts) + "\n", encoding="utf-8")
    size = out.stat().st_size
    print("wrote %s (%d files, %.0f KB) from commit %s%s" % (out, len(files), size / 1024.0, head[:10],
                                                         " + uncommitted changes" if dirty else ""))
    if size > 1_500_000:
        print("warning: bundle is large; consider attaching only the relevant files")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("check", help="run all tests, show git state and the latest HANDOFF entry").set_defaults(func=cmd_check)
    p = sub.add_parser("entry", help="print a HANDOFF.md session-log entry template")
    p.add_argument("--agent", required=True, help='who worked, e.g. "Codex (GPT-5)" or "Claude (Claude Code)"')
    p.add_argument("--base", default="main", help="base branch for the changed-file list")
    p.add_argument("--no-tests", action="store_true", help="do not run the tests")
    p.set_defaults(func=cmd_entry)
    p = sub.add_parser("bundle", help="pack docs + source into one Markdown file for chat AIs")
    p.add_argument("--out", help="output file (default handoff_bundle.md, git-ignored)")
    p.set_defaults(func=cmd_bundle)
    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 1
    return int(args.func(args) or 0)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
