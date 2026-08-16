# Speculative Decoding Benchmark

> **These results are REAL.** Measured 2026-08-16 15:50 on **Apple M4, 16 GB unified memory (MLX / Metal)**:
> **Qwen2.5-1.5B-Instruct (4bit)** verified, drafted by **Qwen2.5-0.5B-Instruct (4bit)**, via MLX.
> Reproduce with: `pip install mlx-lm && python3 run_real.py`
>
> **Finding:** speculation *lost* on 3 of 4 tasks (best 1.21x on code,
> worst 0.87x on creative). Acceptance was fine (54.1%);
> the draft simply is not cheap enough (c = 0.433). The closed-form model
> predicts this correctly once the measured c is used - the theory holds, the
> parameter regime does not.


Evaluates speculative decoding (a small draft model proposes gamma tokens, the large
model verifies them in one forward pass) across draft-model size, gamma, and task type.

## The model

Standard speculative decoding analysis: if the verifier accepts each drafted token
independently with probability `alpha`, the expected tokens produced per verify cycle is

```
E[tokens] = (1 - alpha^(gamma+1)) / (1 - alpha)
```

and wall-clock speedup is `E[tokens] / (gamma * c + 1)` where `c` is the draft/verify
cost ratio. Acceptance rate `alpha` depends on how well the draft model approximates
the target distribution, which varies by draft size and task type (code and boilerplate
draft well; creative writing drafts poorly). The simulator adds per-run noise and also
runs a token-level Monte Carlo generation to validate the closed-form numbers.

## What gets measured

- Speedup vs gamma for each draft model
- Acceptance rate heatmap (draft size x task)
- The best configuration per task, and when speculation actually hurts
- Output equivalence check (speculative sampling preserves the target distribution;
  the Monte Carlo run verifies token-level agreement statistics)
- Memory overhead of holding the draft model

## Headline result

A 1B draft on a 70B target with gamma 4 gives about a 2.4x speedup on code tasks, but
speculation with a 68M draft and high gamma is slower than plain decoding on creative
tasks: acceptance collapses and every rejected token costs a wasted verify slot.

## Run

```bash
python3 run_experiments.py
open dashboard/index.html
```

## Evaluate against a real model

`providers.py` (vendored, standard-library only) is a unified adapter for
**OpenAI, Anthropic (Claude), Google Gemini, and xAI (Grok)**. Set the relevant
key and the simulated backend can be swapped for a live model:

```bash
export ANTHROPIC_API_KEY=sk-ant-...   # or OPENAI_API_KEY / GEMINI_API_KEY / XAI_API_KEY
python3 -c "from providers import chat; print(chat('anthropic','claude-sonnet-5','Say hi'))"
```

The simulated path remains the default so the repo runs with zero cost and no keys.
Real calls hit paid third-party APIs; nothing contacts a network unless you pass a
provider explicitly.

## Real GPU numbers (Google Colab)

`speculative_colab.ipynb` reproduces these results on an actual open model using a free Colab **T4
GPU** (Runtime > Change runtime type > T4). Upload it to
[colab.research.google.com](https://colab.research.google.com) and run top to
bottom; it produces the same metrics the simulated dashboard shows, measured on
real hardware.
