#!/usr/bin/env python3
"""cost-report.py — what Claude Code spent today (and the previous days), from the LOCAL usage records only.

Reads the token counts Claude Code saves in ~/.claude/projects/**/*.jsonl (never prints any conversation text),
de-duplicates requests globally (a resumed session copies the old history into a new file) and prices them at
LIST price. It is an ESTIMATE: sessions run with `claude -p --no-session-persistence` leave no record, and the
organization's own meter (`/usage`, "Spend limit") is the authority.

  cost-report.py [--days N] [--all-projects]

Flags worth acting on: a session whose context is huge (every request re-reads it) and "cold rewrites" (the
first message after a pause longer than the cache lifetime re-writes the whole context).
"""
import argparse
import glob
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# per 1M tokens: input, output, cache read, cache write 5m, cache write 1h  (list prices, 2026-12)
PRICES = {
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5, 4.0), "claude-sonnet-5": (2.0, 10.0, 0.10, 2.5, 4.0),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0, 8.0), "claude-haiku-4-5": (1.0, 5.0, 0.10, 1.25, 2.0),
}
BIG_CONTEXT = 300_000
COLD_WRITE = 30_000


def price(model):
    key = re.sub(r"-\d{8}$", "", model or "")
    return PRICES.get(key, PRICES["claude-sonnet-5-5"])


def request_cost(model, u):
    p = price(model)
    cc = u.get("cache_creation") or {}
    w5 = cc.get("ephemeral_5m_input_tokens")
    w1 = cc.get("ephemeral_1h_input_tokens", 0) or 0
    if w5 is None:
        w5, w1 = u.get("cache_creation_input_tokens", 0) or 0, 0
    return ((u.get("input_tokens", 0) or 0) * p[0] + (u.get("output_tokens", 0) or 0) * p[1]
            + (u.get("cache_read_input_tokens", 0) or 0) * p[2] + w5 * p[3] + w1 * p[4]) / 1e6, w5, w1


def ctx_size(u):
    return (u.get("input_tokens", 0) or 0) + (u.get("cache_read_input_tokens", 0) or 0) + (u.get("cache_creation_input_tokens", 0) or 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--all-projects", action="store_true")
    a = ap.parse_args()
    here = re.sub(r"[^A-Za-z0-9]", "-", str(ROOT))
    base = Path.home() / ".claude" / "projects"
    files = glob.glob(str(base / "*" / "*.jsonl")) + glob.glob(str(base / "*" / "*" / "subagents" / "*.jsonl"))
    if not a.all_projects:
        files = [f for f in files if f"/{here}/" in f or f"/{here}-" in f]
    seen, titles = {}, {}
    for f in sorted(files, key=os.path.getmtime):
        sess = Path(f).name.replace(".jsonl", "")
        main_sess = Path(f).parents[1].name if "/subagents/" in f else sess
        for line in open(f, errors="replace"):
            if '"customTitle"' in line:
                try:
                    titles[sess] = json.loads(line).get("customTitle")
                except Exception:
                    pass
            if '"usage"' not in line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            m = r.get("message") or {}
            if r.get("type") != "assistant" or not m.get("usage") or not m.get("id") or not str(m.get("model", "")).startswith("claude"):
                continue
            if m["id"] not in seen:
                t = datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")).astimezone()
                seen[m["id"]] = (main_sess, t, m["model"], m["usage"], "/subagents/" in f)

    today = datetime.now().astimezone().date()
    days = [today - timedelta(days=i) for i in range(a.days)]
    per_day = defaultdict(float)
    rows = defaultdict(list)
    for sess, t, model, u, sub in seen.values():
        c, w5, w1 = request_cost(model, u)
        per_day[t.date()] += c
        if t.date() == today:
            rows[sess].append((t, model, u, sub, c, w5, w1))

    print("Claude Code spend (local estimate at list price; the org meter in /usage is the authority)")
    for d in days:
        print(f"  {d}{' (today)' if d == today else '':<8} ${per_day.get(d, 0):7.2f}")
    if not rows:
        print("\nNo recorded usage today.")
        return
    print(f"\nToday by session (title · requests · span · biggest context · cost):")
    flags, cold_total, cold_n = [], 0.0, 0
    for sess, lst in sorted(rows.items(), key=lambda kv: -sum(x[4] for x in kv[1])):
        lst.sort(key=lambda x: x[0])
        main_reqs = [x for x in lst if not x[3]]
        cost = sum(x[4] for x in lst)
        span = (lst[-1][0] - lst[0][0]).total_seconds() / 3600
        biggest = max((ctx_size(x[2]) for x in main_reqs), default=0)
        last_ctx = ctx_size(main_reqs[-1][2]) if main_reqs else 0
        prev, cold = None, 0.0
        for x in main_reqs:
            gap = (x[0] - prev).total_seconds() if prev else 0
            if prev and x[5] + x[6] > COLD_WRITE and gap > 300:
                cold += x[4]; cold_n += 1
            prev = x[0]
        cold_total += cold
        name = titles.get(sess) or sess[:8]
        print(f"  {name:<22} {len(lst):4} req · {span:4.1f}h · ctx {biggest // 1000:>4}k · ${cost:6.2f}"
              + (f"  (cold rewrites ≈ ${cold:.2f})" if cold > 0.5 else ""))
        if last_ctx > BIG_CONTEXT:
            flags.append(f"'{name}' is at ~{last_ctx // 1000}k tokens of context: every message re-reads all of it. "
                         "Compact it, or finish and reopen the ticket with `aix` (the state is in the DB).")
    settings = {}
    try:
        settings = json.load(open(ROOT / ".claude" / "settings.json"))
    except Exception:
        pass
    print("\nSavings configuration: auto-compact window = %s · prompt cache TTL = %s"
          % (settings.get("autoCompactWindow", "not set (model default)"), settings.get("promptCacheTtl", "not set (5m)")))
    if cold_n:
        print(f"Cold rewrites today: {cold_n} requests re-wrote >{COLD_WRITE // 1000}k tokens after a pause, ≈ ${cold_total:.2f}")
    for f_ in flags:
        print("WARNING:", f_)


if __name__ == "__main__":
    main()
