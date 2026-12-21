#!/usr/bin/env python3
"""Drift check: would site.yml change anything right now?

Runs a playbook in check mode (--check --diff: report what would change,
change nothing), then sorts the result into:

  drift        tasks that would change something -> a node no longer matches
               the repo, or the task isn't idempotent (reports "changed"
               on every run). Either way, worth a look.
  couldn't     tasks that failed in check mode. Usually a task that depends on
  check        an earlier one having really run; sometimes a real problem.
  unreachable  nodes that were off. Not drift, just listed.

Writes a full report (with diffs) to the report directory, prints a short
summary, and posts that summary to Discord if DRIFT_DISCORD_WEBHOOK is set.

Exit status: 0 clean, 1 drift found, 2 no drift but some tasks couldn't be
checked, 3 the playbook didn't run at all.

Usage, from ansible/:
  ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault_pass scripts/drift-check.py
  scripts/drift-check.py site.yml site-k3s.yml --limit babbage

Note: command/shell tasks are skipped in check mode, so they never show up
here. Drift in what they do (k3s version, cargo tools) needs its own check.
"""

from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ANSIBLE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_REPORT_DIR = Path.home() / ".local/state/infra-drift"
DISCORD_LIMIT = 1900  # Discord's hard limit is 2000 characters


def find_ansible_playbook() -> str:
    venv = ANSIBLE_DIR / ".venv/bin/ansible-playbook"
    if venv.exists():
        return str(venv)
    found = shutil.which("ansible-playbook")
    if not found:
        sys.exit("ansible-playbook not found (no ansible/.venv and nothing on PATH)")
    return found


def git_warning() -> str | None:
    """Drift is measured against the checkout. Say so if that isn't main."""
    try:
        branch = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=ANSIBLE_DIR, capture_output=True, text=True, check=True,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=ANSIBLE_DIR, capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    notes = []
    if branch != "main":
        notes.append(f"checked out branch is {branch}, not main")
    if dirty:
        notes.append("working tree has uncommitted changes")
    return "; ".join(notes) or None


def render_diff(diff) -> list[str]:
    """Ansible diffs are a dict or a list of dicts with before/after or prepared."""
    items = diff if isinstance(diff, list) else [diff]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if "prepared" in item:
            lines.extend(str(item["prepared"]).splitlines())
            continue
        before, after = item.get("before", ""), item.get("after", "")
        if isinstance(before, (dict, list)) or isinstance(after, (dict, list)):
            before = json.dumps(before, indent=2, sort_keys=True)
            after = json.dumps(after, indent=2, sort_keys=True)
        lines.extend(
            difflib.unified_diff(
                str(before).splitlines(), str(after).splitlines(),
                fromfile=str(item.get("before_header", "before")),
                tofile=str(item.get("after_header", "after")),
                lineterm="",
            )
        )
    return lines[:60] + (["... (diff cut at 60 lines)"] if len(lines) > 60 else [])


def run_playbook(playbook: str, limit: str | None) -> dict:
    cmd = [find_ansible_playbook(), "-i", "inventory/hosts.ini", playbook, "--check", "--diff"]
    if limit:
        cmd += ["--limit", limit]
    env = dict(os.environ, ANSIBLE_STDOUT_CALLBACK="ansible.posix.json")
    proc = subprocess.run(cmd, cwd=ANSIBLE_DIR, env=env, capture_output=True, text=True)
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        # Ansible stopped before producing JSON: bad syntax, no vault password...
        return {"_error": (proc.stderr or proc.stdout).strip()[-1500:]}


def collect(playbook: str, result: dict, findings: dict) -> None:
    for play in result.get("plays", []):
        play_name = play["play"]["name"]
        for task in play.get("tasks", []):
            task_name = task["task"]["name"]
            for host, res in task.get("hosts", {}).items():
                where = f"{playbook} › {play_name} › {task_name}"
                if res.get("unreachable"):
                    findings["unreachable"].add(host)
                elif res.get("failed"):
                    msg = res.get("msg") or res.get("stderr") or ""
                    findings["failed"].setdefault(host, []).append((where, str(msg)[:300]))
                elif res.get("changed"):
                    diff = render_diff(res["diff"]) if res.get("diff") else []
                    findings["drift"].setdefault(host, []).append((where, diff))
    for host, stats in result.get("stats", {}).items():
        if stats.get("unreachable"):
            findings["unreachable"].add(host)


def summarize(findings: dict, warning: str | None, errors: list[str]) -> str:
    out = []
    if warning:
        out.append(f"⚠️ {warning}")
    for err in errors:
        out.append(f"❌ playbook didn't run: {err}")
    if findings["drift"]:
        out.append("**Drift** (would change):")
        for host, items in sorted(findings["drift"].items()):
            out.append(f"- {host}: " + "; ".join(w.split(" › ")[-1] for w, _ in items))
    if findings["failed"]:
        out.append("**Couldn't check** (failed in check mode):")
        for host, items in sorted(findings["failed"].items()):
            out.append(f"- {host}: " + "; ".join(w.split(" › ")[-1] for w, _ in items))
    if findings["unreachable"]:
        out.append("Unreachable (skipped): " + ", ".join(sorted(findings["unreachable"])))
    if not (findings["drift"] or findings["failed"] or errors):
        out.append("✅ No drift: every reachable node matches the repo.")
    return "\n".join(out)


def full_report(findings: dict, summary: str, playbooks: list[str]) -> str:
    out = [f"# Drift check, {dt.datetime.now():%Y-%m-%d %H:%M}", "",
           f"Playbooks: {', '.join(playbooks)}", "", summary, ""]
    for host, items in sorted(findings["drift"].items()):
        out.append(f"## {host}: drift")
        for where, diff in items:
            out.append(f"### {where}")
            out.extend(["```diff", *diff, "```"] if diff else ["(no diff reported)"])
    for host, items in sorted(findings["failed"].items()):
        out.append(f"## {host}: couldn't check")
        for where, msg in items:
            out += [f"### {where}", msg]
    return "\n".join(out) + "\n"


def post_discord(webhook: str, text: str) -> None:
    if len(text) > DISCORD_LIMIT:
        text = text[: DISCORD_LIMIT - 40] + "\n… (full report on the control machine)"
    body = json.dumps({"username": "drift-check", "content": text}).encode()
    req = urllib.request.Request(
        webhook, data=body, headers={"Content-Type": "application/json"}
    )
    urllib.request.urlopen(req, timeout=15)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("playbooks", nargs="*", default=["site.yml"])
    parser.add_argument("--limit")
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--quiet-if-clean", action="store_true",
                        help="don't post to Discord when nothing drifted")
    args = parser.parse_args()

    findings: dict = {"drift": {}, "failed": {}, "unreachable": set()}
    errors: list[str] = []
    for playbook in args.playbooks:
        result = run_playbook(playbook, args.limit)
        if "_error" in result:
            errors.append(f"{playbook}: {result['_error']}")
        else:
            collect(playbook, result, findings)

    summary = summarize(findings, git_warning(), errors)
    args.report_dir.mkdir(parents=True, exist_ok=True)
    report = args.report_dir / f"drift-{dt.datetime.now():%Y%m%d-%H%M}.md"
    report.write_text(full_report(findings, summary, args.playbooks))
    print(summary)
    print(f"\nFull report: {report}")

    clean = not (findings["drift"] or findings["failed"] or errors)
    webhook = os.environ.get("DRIFT_DISCORD_WEBHOOK")
    if webhook and not (clean and args.quiet_if_clean):
        try:
            post_discord(webhook, summary)
        except OSError as exc:
            print(f"Couldn't post to Discord: {exc}", file=sys.stderr)

    if errors and not (findings["drift"] or findings["failed"]):
        return 3
    if findings["drift"]:
        return 1
    if findings["failed"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
