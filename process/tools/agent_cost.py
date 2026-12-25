#!/usr/bin/env python3
"""Where an agent's tokens went.

    python process/tools/agent_cost.py <directory with the session's agent-*.jsonl transcripts>

Per agent transcript: the number of turns (model calls), the API usage sums (fresh input,
cache write, cache read, output), the context size at the first turn, its mean and its
maximum, and what each kind of tool call returned (chars / 1.9 ~ tokens). A batch's cost is
mostly cache read = turns x mean context: fewer turns and a smaller context both pay.
Reads the transcripts only; prints numbers, no transcript text. Run it on the host (the
transcripts are in Claude Code's own folder for the project, not in the repo)."""
import collections
import glob
import json
import os
import sys

d = sys.argv[1]
for f in sorted(glob.glob(os.path.join(d, "agent-*.jsonl")), key=os.path.getsize):
    use = collections.Counter()
    calls = {}
    res = collections.Counter()
    ncall = collections.Counter()
    turns = 0
    ctx = []
    first = last = None
    task = ""
    seen = set()
    with open(f, encoding="utf-8", errors="replace") as h:
        for line in h:
            try:
                o = json.loads(line)
            except Exception:
                continue
            ts = o.get("timestamp")
            if ts:
                first = first or ts
                last = ts
            m = o.get("message") or {}
            c = m.get("content")
            if o.get("type") == "user" and isinstance(c, str) and not task:
                task = c[:70].replace("\n", " ")
            if o.get("type") == "assistant":
                mid = m.get("id")
                u = m.get("usage") or {}
                if mid not in seen:
                    seen.add(mid)
                    turns += 1
                    ctx.append((u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                               + (u.get("cache_read_input_tokens") or 0))
                    for k in ("input_tokens", "cache_creation_input_tokens",
                              "cache_read_input_tokens", "output_tokens"):
                        use[k] += u.get(k) or 0
                for b in c if isinstance(c, list) else []:
                    if b.get("type") == "tool_use":
                        i = b.get("input") or {}
                        n = b.get("name")
                        key = n
                        if n == "Read":
                            p = (i.get("file_path") or "").replace("\\", "/")
                            base = p.rsplit("/", 1)[-1]
                            if "process/guide" in base or "idioms" in p:
                                key = "Read guide"
                            elif "/notes/" in p:
                                key = "Read notes"
                            elif "/asm/" in p:
                                key = "Read asm"
                            elif base in ("agent_brief.md", "queue.md", "STATE.md"):
                                key = "Read " + base
                            elif "/src/" in p or "/staging/" in p or "/include/" in p or "nonmatching" in p:
                                key = "Read C"
                            else:
                                key = "Read other"
                        elif n == "Bash":
                            cmd = i.get("command") or ""
                            if "try.py" in cmd or "variants.py" in cmd or "bakeoff" in cmd:
                                key = "Bash harness"
                            elif "land.sh" in cmd or "verify.sh" in cmd or "ninja" in cmd or "configure" in cmd:
                                key = "Bash build/commit"
                            elif "funcasm" in cmd or "image.py" in cmd or "objdump" in cmd:
                                key = "Bash asm"
                            elif "process/guide" in cmd or "idioms" in cmd:
                                key = "Bash guide"
                            else:
                                key = "Bash other"
                        calls[b.get("id")] = key
                        ncall[key] += 1
                        if n in ("Write", "Edit"):
                            res[key + " (input)"] += len(json.dumps(i))
            if o.get("type") == "user" and isinstance(c, list):
                for b in c:
                    if b.get("type") == "tool_result":
                        cc = b.get("content")
                        s = cc if isinstance(cc, str) else json.dumps(cc)
                        res[calls.get(b.get("tool_use_id"), "?")] += len(s)
    print("==", os.path.basename(f)[6:14], "|", task)
    print("   turns %d, %s .. %s" % (turns, (first or "")[11:16], (last or "")[11:16]))
    print("   usage: fresh in %dk, cache write %dk, cache read %dk, out %dk" % (
        use["input_tokens"] // 1000, use["cache_creation_input_tokens"] // 1000,
        use["cache_read_input_tokens"] // 1000, use["output_tokens"] // 1000))
    if ctx:
        print("   context: first turn %dk, mean %dk, max %dk" % (
            ctx[0] // 1000, sum(ctx) // len(ctx) // 1000, max(ctx) // 1000))
    tot = sum(res.values()) or 1
    for k, v in res.most_common(12):
        print("   %-22s %4d calls  ~%4dk tok  %3d%%" % (k, ncall.get(k, 0), v // 1900, 100 * v // tot))
