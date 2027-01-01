#!/usr/bin/env python3
"""PreToolUse guard: limit unattended merges to confirmed integration branches."""

import json
import os
import re
import shlex
import subprocess
import sys

MERGE_FORMS = {
    "gh": (("pr", "merge"),),
    "tea": (("pr", "merge"), ("pulls", "merge"), ("pull", "merge"), ("m",)),
}
VALUE_FLAGS = {
    "gh": {"--subject", "--body", "--match-head-commit", "--repo"},
    "tea": {"--style", "-s", "--title", "-t", "--message", "-m", "--repo", "-r",
            "--remote", "-R"},
}
BOOLEAN_FLAGS = {
    "gh": {"--squash", "--merge", "--rebase", "--admin", "--auto", "--disable-auto",
            "--delete-branch"},
    "tea": set(),
}


def unattended():
    """Return whether the scheduler enabled the merge guard."""
    setting = os.environ.get("ISSUE_FLOW_UNATTENDED", "")
    return bool(setting and setting != "0")


def api_merge(words, forge):
    """Return whether an API command names a pull-request merge endpoint."""
    if forge not in {"gh", "tea"}:
        return False
    api_at = next((index for index, word in enumerate(words[1:], start=1) if word == "api"), None)
    if api_at is None:
        return False
    endpoint = next((word for word in words[api_at + 1:] if "/" in word and
                     not word.startswith("-")), "")
    endpoint = endpoint.split("?", 1)[0].strip("/")
    endpoint = re.sub(r"^https?://[^/]+/", "", endpoint)
    endpoint = re.sub(r"^api/v\d+/", "", endpoint)
    return bool(re.search(r"(?:^|/)pulls?/\d+/merge$", endpoint))


def command_kind(words):
    """Return the forge and PR number for a supported merge command."""
    if words and os.path.basename(words[0]) == "rtk":
        words = words[1:]
    if not words:
        return None
    forge = os.path.basename(words[0])
    if api_merge(words, forge):
        return (forge, "api", None)
    for prefix in MERGE_FORMS.get(forge, ()):
        if tuple(words[1:1 + len(prefix)]) != prefix:
            continue
        args = words[1 + len(prefix):]
        if not args or not re.fullmatch(r"[1-9]\d*", args[0]):
            return (forge, "invalid", None)
        at = 1
        while at < len(args):
            flag = args[at]
            if flag in BOOLEAN_FLAGS[forge]:
                at += 1
                continue
            if flag in VALUE_FLAGS[forge] and at + 1 < len(args):
                at += 2
                continue
            return (forge, "invalid", None)
        return (forge, "merge", args[0])
    return None


def lookup_base(forge, number, cwd):
    """Return the pull request base and whether the forge confirmed it."""
    if forge == "gh":
        command = ["gh", "pr", "view", number, "--json", "baseRefName", "--jq", ".baseRefName"]
    else:
        command = ["tea", "api", f"/repos/{{owner}}/{{repo}}/pulls/{number}"]
    try:
        result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return None, False
    if result.returncode:
        return None, False
    if forge == "gh":
        base = result.stdout.strip()
        return (base, bool(base))
    try:
        base = json.loads(result.stdout).get("base", {}).get("ref")
    except (AttributeError, json.JSONDecodeError):
        return None, False
    return (base, isinstance(base, str) and bool(base))


def reason(command, cwd):
    """Return a denial reason for a recognized unsafe merge command."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    kind = command_kind(words)
    if not kind:
        return None
    forge, action, number = kind
    if action == "api":
        return "Direct API merge calls are not permitted during an unattended run."
    if action != "merge":
        return "Use a numbered pull-request merge command during an unattended run."
    base, confirmed = lookup_base(forge, number, cwd)
    if not confirmed:
        return "The forge could not confirm the pull-request base; leave the PR open."
    if not isinstance(base, str) or not (base.startswith("epic/") or base.startswith("batch/")):
        return "The pull-request base is not a permitted integration branch."
    return None


def decide(payload):
    """Return a denial reason, or allow an unattended call that is not a merge."""
    if not unattended() or not isinstance(payload, dict):
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    command = tool_input.get("command")
    if not isinstance(command, str):
        return None
    return reason(command, payload.get("cwd") or os.getcwd())


def main():
    try:
        payload = json.load(sys.stdin)
        denial = decide(payload)
    except Exception:
        return
    if denial:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "permissionDecision": "deny",
                                          "permissionDecisionReason": denial}}, sys.stdout)


if __name__ == "__main__":
    main()
