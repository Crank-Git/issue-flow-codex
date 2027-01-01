#!/usr/bin/env python3
"""PreToolUse guard: limit unattended merges to confirmed integration branches."""

import json
import importlib.util
import os
import re
import subprocess
import sys

TRACKER_GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard-tracker-read.py")
spec = importlib.util.spec_from_file_location("guard_tracker_read", TRACKER_GUARD)
shell = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shell)

PULLS = {"gh": (("pr",),), "tea": (("pr",), ("pulls",), ("pull",))}
MERGES = {"gh": (("merge",),), "tea": (("merge",), ("m",))}
TARGETS = {"gh": {"-R", "--repo"},
           "tea": {"-r", "--repo", "-l", "--login", "-R", "--remote"}}
VALUES = {"gh": {"--subject", "--body", "--match-head-commit"},
          "tea": {"--style", "--title", "--message"}}
SWITCHES = {"gh": {"--squash", "--merge", "--delete-branch"}, "tea": set()}
FIND = {"gh": {"-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--subject",
               "-A", "--author-email", "--match-head-commit"},
        "tea": shell.TEA_VALUES | {"-s", "--style", "-t", "--title", "-m", "--message"}}


def unattended():
    """Return whether the scheduler enabled the merge guard."""
    setting = os.environ.get("ISSUE_FLOW_UNATTENDED", "")
    return bool(setting and setting != "0")


def api_merge(forge, args):
    """Return whether an API call can merge a pull request."""
    method = None
    body_flags = {"-f", "-F"} | ({"--raw-field", "--field", "--input"} if forge == "gh"
                                else {"--field", "--Field", "--data", "-d"})
    has_body = False
    index = 0
    while index < len(args):
        arg = args[index]
        name, equals, value = arg.partition("=")
        if name in {"-X", "--method"}:
            method = value if equals else args[index + 1] if index + 1 < len(args) else ""
            index += 1 if equals else 2
            continue
        if name in body_flags:
            has_body = True
        index += 1
    method = (method or ("POST" if has_body else "GET")).upper()
    if method == "GET":
        return False
    if any(re.fullmatch(r"(https?://[^/]+)?/?(api/)?graphql/?", arg) for arg in args):
        return bool(re.search(r"mergePullRequest|enqueuePullRequest|enablePullRequestAutoMerge|mergeBranch",
                              " ".join(args)))
    return any(re.fullmatch(r"[^=\s]*(pulls?/[^/\s]+/merge|/merges)/?(\?\S*)?", arg)
               for arg in args)


def merge_call(forge, args):
    """Return a merge number and repository flags, or an invalid merge result."""
    positionals, flags = shell.split_flags(args, FIND[forge])
    if positionals[:1] == ["api"]:
        return ("api", []) if api_merge(forge, args) else None
    form = tuple(positionals[:1]) in PULLS[forge] and tuple(positionals[1:2]) in MERGES[forge]
    if forge == "tea" and positionals[:1] == ["m"]:
        form = True
        number_at = 1
        prefix_at = 1
    else:
        number_at = 2
        prefix_at = 2
    if not form:
        return None
    tail = args[prefix_at:]
    at = 0
    while at < len(tail):
        arg = tail[at]
        flag, equals, _ = arg.partition("=")
        if arg in {"--help", "-h", "--disable-auto"}:
            return None
        at += 1 if equals or flag not in TARGETS[forge] | VALUES[forge] else 2
    number = positionals[number_at:number_at + 1]
    if not number or not re.fullmatch(r"[1-9]\d*", number[0]):
        return ("invalid", [])
    if len(positionals) != number_at + 1:
        return ("invalid", [])
    accepted = TARGETS[forge] | VALUES[forge] | SWITCHES[forge]
    if flags.keys() - accepted:
        return ("invalid", [])
    if any(value is True for name in TARGETS[forge] | VALUES[forge] for value in flags.get(name, [])):
        return ("invalid", [])
    if any(value is not True for name in SWITCHES[forge] for value in flags.get(name, [])):
        return ("invalid", [])
    target = [part for name, values in flags.items() if name in TARGETS[forge]
              for value in values for part in (name, value)]
    return number[0], target


def lookup_base(forge, number, cwd, target=()):
    """Return the pull request base and whether the forge confirmed it."""
    if forge == "gh":
        command = ["gh", "pr", "view", number, "--json", "baseRefName", "--jq", ".baseRefName"]
    else:
        command = ["tea", "api", f"/repos/{{owner}}/{{repo}}/pulls/{number}"]
    try:
        result = subprocess.run(command + list(target), cwd=cwd, capture_output=True, text=True, timeout=8)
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
    for words, _ in shell.simple_commands(command):
        while words[:1] in (["-p"], ["builtin"]):
            words = shell.program_words(words[1:])
        forge = os.path.basename(words[0]) if words else ""
        if forge not in ("gh", "tea"):
            continue
        call = merge_call(forge, words[1:])
        if call is None:
            continue
        number, target = call
        if number == "api":
            return "Direct API merge calls are not permitted during an unattended run."
        if number == "invalid":
            return "Use a numbered pull-request merge command during an unattended run."
        base, confirmed = lookup_base(forge, number, cwd, target)
        if not confirmed:
            return "The forge could not confirm the pull-request base; leave the PR open."
        if re.search(r"\bGH_(REPO|HOST)=", command):
            return "GH_REPO or GH_HOST can move the merge to a repository that the guard did not check."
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
