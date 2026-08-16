"""Speculative Decoding Benchmark - REAL measurements on Apple Silicon via MLX.

A small draft model proposes tokens; the larger target model verifies them in a
single pass. Accepted drafts are free throughput; rejected ones are wasted work.
Everything below is measured on the machine it runs on:

  * wall-clock speedup vs plain decoding      (same prompts, same target model)
  * real acceptance rate                      (MLX reports `from_draft` per token)
  * sweep over gamma (num_draft_tokens)       (the tokens drafted per cycle)
  * per-task-type behaviour                   (predictable text drafts better)

The simulated counterpart models acceptance with a closed form. Here acceptance
is counted from the tokens the verifier actually kept.

    python3 run_real.py                 # full sweep
    python3 run_real.py --quick         # fewer gammas / shorter generations
"""

import argparse
import gc
import json
import os
import time

import mlx.core as mx
from mlx_lm import load, stream_generate

HERE = os.path.dirname(os.path.abspath(__file__))

TARGET_REPO = "mlx-community/Qwen2.5-1.5B-Instruct-4bit"
DRAFT_REPO = "mlx-community/Qwen2.5-0.5B-Instruct-4bit"
TARGET_NAME = "Qwen2.5-1.5B-Instruct (4bit)"
DRAFT_NAME = "Qwen2.5-0.5B-Instruct (4bit)"

# Task types differ in how predictable their token stream is, which is the
# whole story of speculative decoding.
TASKS = {
    "code": "Write a Python function that reverses a linked list. Code only.",
    "boilerplate": "List the days of the week, one per line.",
    "factual": "Explain in three sentences what a hash table is.",
    "creative": "Write an unusual, surprising opening line for a novel.",
}


def run_once(target, tok, prompt, max_tokens, draft=None, gamma=None):
    """One generation. Returns wall-clock stats and real draft-acceptance."""
    kwargs = {}
    if draft is not None:
        kwargs["draft_model"] = draft
        if gamma is not None:
            kwargs["num_draft_tokens"] = gamma
    t0 = time.perf_counter()
    n = 0
    from_draft = 0
    last = None
    for r in stream_generate(target, tok, prompt, max_tokens=max_tokens, **kwargs):
        n += 1
        if getattr(r, "from_draft", False):
            from_draft += 1
        last = r
    dt = time.perf_counter() - t0
    return {
        "tokens": n,
        "wall_s": round(dt, 3),
        "tok_per_s": round(n / dt, 1) if dt > 0 else None,
        "accepted_from_draft": from_draft,
        "acceptance_pct": round(from_draft / n * 100, 1) if n else 0.0,
        "gen_tps_reported": round(last.generation_tps, 1) if last else None,
    }


def chat(tok, text):
    p = tok.apply_chat_template([{"role": "user", "content": text}],
                                add_generation_prompt=True)
    return p if isinstance(p, str) else tok.decode(p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=96)
    args = ap.parse_args()

    gammas = [2, 4, 6] if args.quick else [1, 2, 3, 4, 6, 8]
    mt = args.max_tokens

    print(f"target: {TARGET_REPO}\ndraft : {DRAFT_REPO}\n")
    target, tok = load(TARGET_REPO)
    draft, _ = load(DRAFT_REPO)

    # warm both models so the first timed run is not paying load costs
    run_once(target, tok, chat(tok, "hi"), 4)
    run_once(target, tok, chat(tok, "hi"), 4, draft=draft, gamma=4)

    # ---- 1. baseline (no speculation) per task -------------------------
    baseline = {}
    for name, prompt in TASKS.items():
        baseline[name] = run_once(target, tok, chat(tok, prompt), mt)
        print(f"  baseline {name:12s} {baseline[name]['tok_per_s']:6.1f} tok/s")

    # ---- 2. gamma sweep on a mid-predictability task -------------------
    sweep_task = "factual"
    gamma_sweep = {"gammas": gammas, "tok_per_s": [], "acceptance_pct": [],
                   "speedup_x": []}
    base_tps = baseline[sweep_task]["tok_per_s"]
    print(f"\n  gamma sweep on '{sweep_task}' (baseline {base_tps} tok/s)")
    for g in gammas:
        r = run_once(target, tok, chat(tok, TASKS[sweep_task]), mt, draft=draft, gamma=g)
        gamma_sweep["tok_per_s"].append(r["tok_per_s"])
        gamma_sweep["acceptance_pct"].append(r["acceptance_pct"])
        gamma_sweep["speedup_x"].append(round(r["tok_per_s"] / base_tps, 2))
        print(f"    gamma={g}: {r['tok_per_s']:6.1f} tok/s  "
              f"accept {r['acceptance_pct']:5.1f}%  "
              f"speedup {gamma_sweep['speedup_x'][-1]}x")

    # ---- 3. per-task at the best gamma ---------------------------------
    best_g = gammas[gamma_sweep["speedup_x"].index(max(gamma_sweep["speedup_x"]))]
    per_task = {}
    print(f"\n  per-task at gamma={best_g}")
    for name, prompt in TASKS.items():
        r = run_once(target, tok, chat(tok, prompt), mt, draft=draft, gamma=best_g)
        r["baseline_tok_per_s"] = baseline[name]["tok_per_s"]
        r["speedup_x"] = round(r["tok_per_s"] / baseline[name]["tok_per_s"], 2)
        per_task[name] = r
        print(f"    {name:12s} {r['tok_per_s']:6.1f} tok/s  "
              f"accept {r['acceptance_pct']:5.1f}%  speedup {r['speedup_x']}x")

    wins = {k: v for k, v in per_task.items() if v["speedup_x"] > 1.0}
    losses = {k: v for k, v in per_task.items() if v["speedup_x"] <= 1.0}
    headline = {
        "best_gamma": best_g,
        "best_speedup_x": max(v["speedup_x"] for v in per_task.values()),
        "best_task": max(per_task, key=lambda k: per_task[k]["speedup_x"]),
        "worst_speedup_x": min(v["speedup_x"] for v in per_task.values()),
        "worst_task": min(per_task, key=lambda k: per_task[k]["speedup_x"]),
        "mean_acceptance_pct": round(
            sum(v["acceptance_pct"] for v in per_task.values()) / len(per_task), 1),
        "tasks_where_speculation_loses": list(losses),
    }

    data = {
        "data_source": "real local GPU measurements",
        "hardware": "Apple M4, 16 GB unified memory (MLX / Metal)",
        "target_model": TARGET_NAME, "draft_model": DRAFT_NAME,
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "max_tokens": mt, "tasks": list(TASKS),
        "baseline": baseline, "gamma_sweep": gamma_sweep, "per_task": per_task,
        "headline": headline,
    }
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "results.json"), "w") as f:
        json.dump(data, f, indent=2)
    with open(os.path.join(HERE, "dashboard", "data.js"), "w") as f:
        f.write("window.DATA = " + json.dumps(data) + ";\n")

    del target, draft
    gc.collect(); mx.clear_cache()
    print(f"\nheadline: {headline}")
    print("wrote results/results.json and dashboard/data.js")


if __name__ == "__main__":
    main()
