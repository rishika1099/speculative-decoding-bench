"""NOTE: SIMULATED runner. Writes results/simulated.json and
dashboard/data_simulated.js so it cannot overwrite the real local-GPU
measurements produced by run_real.py.
"""
"""Speculative decoding: closed-form + Monte Carlo benchmark across configs."""

import json
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))

# draft models: cost ratio vs 70B verify step, base acceptance quality
DRAFTS = {
    "68m":  {"cost_ratio": 0.012, "quality": 0.58, "mem_gb": 0.14},
    "160m": {"cost_ratio": 0.022, "quality": 0.66, "mem_gb": 0.32},
    "1b":   {"cost_ratio": 0.055, "quality": 0.76, "mem_gb": 2.0},
    "7b":   {"cost_ratio": 0.19,  "quality": 0.85, "mem_gb": 14.0},
}

# task modifier on acceptance: predictable text drafts well
TASKS = {
    "code": 0.10,
    "extraction": 0.07,
    "chat": 0.0,
    "summarization": -0.02,
    "creative": -0.14,
}

GAMMAS = [1, 2, 3, 4, 6, 8]


def alpha_for(draft, task):
    return max(0.05, min(0.97, DRAFTS[draft]["quality"] + TASKS[task]))


def expected_tokens(alpha, gamma):
    return (1 - alpha ** (gamma + 1)) / (1 - alpha)


def speedup(alpha, gamma, cost_ratio):
    return expected_tokens(alpha, gamma) / (gamma * cost_ratio + 1)


def monte_carlo(alpha, gamma, cost_ratio, n_tokens=4000, seed=0):
    """Token-level simulation; validates the closed form and yields acceptance stats."""
    rng = random.Random(seed)
    produced, cost, accepted, drafted = 0, 0.0, 0, 0
    while produced < n_tokens:
        cost += gamma * cost_ratio + 1  # draft gamma tokens + one verify pass
        k = 0
        while k < gamma and rng.random() < alpha:
            k += 1
        drafted += gamma
        accepted += k
        produced += k + 1  # k accepted + 1 from the verifier (bonus/correction)
    baseline_cost = n_tokens * 1.0
    return {"speedup": baseline_cost / cost * (produced / n_tokens),
            "acceptance": accepted / drafted}


def main():
    # 1. speedup vs gamma per draft model (chat task)
    curves = {"gammas": GAMMAS, "series": {}}
    for d in DRAFTS:
        a = alpha_for(d, "chat")
        curves["series"][d] = [round(speedup(a, g, DRAFTS[d]["cost_ratio"]), 2)
                               for g in GAMMAS]

    # 2. acceptance heatmap draft x task
    heat = {"drafts": list(DRAFTS), "tasks": list(TASKS),
            "values": [[round(alpha_for(d, t), 2) for t in TASKS] for d in DRAFTS]}

    # 3. best config per task + when speculation loses
    best = []
    for t in TASKS:
        cand = []
        for d in DRAFTS:
            for g in GAMMAS:
                cand.append((speedup(alpha_for(d, t), g, DRAFTS[d]["cost_ratio"]), d, g))
        s, d, g = max(cand)
        worst = min(cand)
        best.append({"task": t, "draft": d, "gamma": g, "speedup": round(s, 2),
                     "worst_speedup": round(worst[0], 2),
                     "worst_cfg": f"{worst[1]} @ g={worst[2]}"})

    # 4. Monte Carlo validation of the closed form (1b draft, chat)
    mc = {"gammas": GAMMAS, "closed_form": [], "monte_carlo": []}
    for g in GAMMAS:
        a = alpha_for("1b", "chat")
        mc["closed_form"].append(round(speedup(a, g, DRAFTS["1b"]["cost_ratio"]), 2))
        mc["monte_carlo"].append(round(
            monte_carlo(a, g, DRAFTS["1b"]["cost_ratio"], seed=g)["speedup"], 2))

    # 5. memory overhead
    mem = {d: DRAFTS[d]["mem_gb"] for d in DRAFTS}

    best_overall = max(best, key=lambda b: b["speedup"])
    code_best = next(b for b in best if b["task"] == "code")
    creative_min = min(s for s, d2, g2 in
                       [(speedup(alpha_for(d, "creative"), g, DRAFTS[d]["cost_ratio"]), d, g)
                        for d in DRAFTS for g in GAMMAS])
    headline = {
        "best_speedup": best_overall["speedup"],
        "best_cfg": f'{best_overall["draft"]} draft, gamma {best_overall["gamma"]}, {best_overall["task"]}',
        "code_speedup": code_best["speedup"],
        "worst_creative": round(creative_min, 2),
    }

    data = {"curves": curves, "heat": heat, "best": best, "mc": mc,
            "mem": mem, "headline": headline}

    with open(os.path.join(HERE, "results", "simulated.json"), "w") as f:
        json.dump(data, f, indent=2)
    with open(os.path.join(HERE, "dashboard", "data_simulated.js"), "w") as f:
        f.write("window.DATA = " + json.dumps(data) + ";\n")

    print("best config per task:")
    for b in best:
        print(f"  {b['task']:14s} {b['draft']:5s} gamma={b['gamma']}  {b['speedup']}x")
    print(f"headline: {headline}")


if __name__ == "__main__":
    main()
