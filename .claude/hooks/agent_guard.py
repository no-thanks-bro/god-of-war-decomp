#!/usr/bin/env python3
"""Keeps two rules of process/agent_brief.md for agents, so that nobody has to remember them (.claude/settings.json).

After a tool call: the size of the agent's context. From WARN tokens on it is told to finish, from STOP on it can no longer
start a new comparison or read another function: only landing, saving and the report are left.
Before a shell command: a waiting loop or a long sleep is refused; background results arrive by themselves.
The main session is never touched. Whatever goes wrong in here, the call goes through.
"""
import json
import os
import re
import sys

WARN, STOP = 240000, 300000
WORK = re.compile(r"tools/(try|permute|variants|sisters|card|funcasm|similar|classes|lreg|gcse|loops|refs)\.py")
SLEEP = re.compile(r"(?<![\w./-])sleep\s+(\d+(?:\.\d+)?)([smh]?)")


def context(data):
    """Tokens of the agent's last model call, 0 when unknown."""
    main = data.get("transcript_path") or ""
    path = data.get("agent_transcript_path") or os.path.join(os.path.splitext(main)[0], "subagents", "agent-%s.jsonl" % data["agent_id"])
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 400000))
        lines = f.read().decode("utf-8", "replace").split("\n")
    for line in reversed(lines):
        if '"usage"' not in line:
            continue
        try:
            u = json.loads(line)["message"]["usage"]
        except (ValueError, KeyError, TypeError):
            continue
        return sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return 0


def say(event, **what):
    print(json.dumps({"hookSpecificOutput": dict(hookEventName=event, **what)}))


def main():
    data = json.load(sys.stdin)
    if not data.get("agent_id"):
        return
    event = data.get("hook_event_name")
    command = str((data.get("tool_input") or {}).get("command", ""))
    if event == "PreToolUse":
        for n, unit in SLEEP.findall(command):
            if float(n) * {"": 1, "s": 1, "m": 60, "h": 3600}[unit] >= 10 or re.search(r"\b(while|until|for)\b", command):
                return say(event, permissionDecision="deny", permissionDecisionReason=(
                    "No waiting (process/agent_brief.md): run the long command itself in the background and go on with the next function; "
                    "its result comes to you. If nothing else is left, end your turn: you are woken by it."))
        if WORK.search(command) and "land.sh" not in command:
            n = context(data)
            if n >= STOP:
                return say(event, permissionDecision="deny", permissionDecisionReason=(
                    "Your context has %d tokens; every further call costs all of it again. Start nothing new: land what matches, save the "
                    "rest (process/parked, process/leads), write the report and end. A fresh agent goes on." % n))
    elif event == "PostToolUse":
        n = context(data)
        if n >= WARN:
            say(event, additionalContext="Context: %d tokens. Finish the function you are at, land, save what is open and report; "
                "at %d comparisons are refused." % (n, STOP))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - never in the way of the work
        pass
