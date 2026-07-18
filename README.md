# Speculative Decoding Benchmark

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
