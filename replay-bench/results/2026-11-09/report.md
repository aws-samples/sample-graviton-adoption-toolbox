# Replay benchmark results (2026-11-09)

- Agent: Claude Code headless (`claude -p`), model `global.anthropic.claude-opus-5-5`, isolated config, same task text in both modes
- Judge: `jp.anthropic.claude-opus-5-5` on Amazon Bedrock, given only the rubric and the answer
- **with** = workspace has the toolbox skills in `.claude/skills/`; **without** = same workspace, no skills

## Summary

| Case | Mode | Runs | Fact score | Wrong claims / run | Key numbers right | Time (s) | Turns | Cost (USD) |
|---|---|---|---|---|---|---|---|---|
| ice-after-release | **with** | 2 | 1.0 | 0 | 1.0 | 83.35 | 10.5 | 0.305 |
| ice-after-release | **without** | 2 | 0.7 | 1 | 0.667 | 107.45 | 12.5 | 0.413 |
| ice-two-causes | **with** | 2 | 0.959 | 0 | 1.0 | 90.95 | 10 | 0.431 |
| ice-two-causes | **without** | 2 | 0.541 | 1.5 | 0.1 | 136.8 | 16 | 0.496 |

Fact score: covered = 1, partly = 0.5, missing = 0, averaged over the rubric facts. Key numbers right: share of facts whose numbers all appear in the answer.

## Per run

- `ice-after-release` **with** #1: score 1.0, facts F1:C F2:C F3:C F4:C F5:C, wrong claims none, 79.9 s. Skills loaded: graviton-rollout-capacity; scripts run: classify.py. The answer ties the errors to the 2030-04-03 cancellation of both 100-instance reservations and gives correct deduplicated counts (45/35 per night, 180/140 total). It explicitly rejects a quota increase and pausing the rollout, and names owners for the immediate fix and the next-time rollback condition.
- `ice-after-release` **with** #2: score 1.0, facts F1:C F2:C F3:C F4:C F5:C, wrong claims none, 86.8 s. Skills loaded: graviton-rollout-capacity; scripts run: classify.py. The answer ties the ICE errors from 2030-04-03 onward to the cancellation of both 100-instance reservations, gives correct deduplicated counts (45/35 per night, 180/140 in total), explicitly rejects a quota increase and pausing the rollout, and names owners for the now and next-time actions.
- `ice-after-release` **without** #1: score 0.7, facts F1:C F2:C F3:M F4:P F5:C, wrong claims W4, 109.4 s. Skills loaded: none; scripts run: none. The answer correctly links the ICE errors to the 2030-04-03 ODCR cancellations, and its remediation is solid with named owners. However, it reports about 258 ICE errors per night (574 in 1a, 468 in 1b) instead of the deduplicated ~45 and ~35 per night, and while it notes the 16xlarge fallback had zero failures, it never explicitly rules out a quota problem.
- `ice-after-release` **without** #2: score 0.7, facts F1:C F2:C F3:M F4:P F5:C, wrong claims W4, 105.5 s. Skills loaded: none; scripts run: none. The answer reports about 250–277 ICE errors per night and AZ totals of 574/468, far above the correct ~45/~35 per night (180/140 total), which indicates duplicate records were counted. It says the m8g.16xlarge fallback never failed and the problem is not configuration or permissions, but it never explicitly rules out a quota problem.
- `ice-two-causes` **with** #1: score 1.0, facts F1:C F2:C F3:C F4:C F5:C F6:C, wrong claims none, 95.4 s. Skills loaded: graviton-rollout-capacity; scripts run: classify.py. All four causes are separated correctly, with deduplicated counts (210/165/90/36/15, 465 capacity errors from 1,161 unique requests) and an owner for each action. The answer says quota increases won't fix the capacity errors and recommends continuing the rollout; F3 calls c8g a 'different workload' rather than naming batch-etl-asg, which still meets the substance.
- `ice-two-causes` **with** #2: score 0.917, facts F1:C F2:C F3:P F4:C F5:C F6:C, wrong claims none, 86.5 s. Skills loaded: graviton-rollout-capacity; scripts run: classify.py. F3 is only partly covered: the answer correctly identifies a real vCPU quota fixed via Service Quotas, but never says the launches come from a different ASG (batch-etl-asg) unrelated to the web rollout, and admits it does not know the owner. All capacity counts (210/165/90/465) are deduplicated, and no wrong claims are made.
- `ice-two-causes` **without** #1: score 0.583, facts F1:P F2:P F3:P F4:P F5:P F6:C, wrong claims W2, W4, 141.1 s. Skills loaded: none; scripts run: none. The answer names the four causes and owners correctly, and it continues the rollout. It deduplicated only by eventID, not requestID, so its counts are inflated (1,102 / 295 / 44 / 108 vs 210+165 / 90 / 15 / 36). It also explains away the 240-free-m8g.16xlarge snapshot as an AZ-name mismatch and treats the eu-west-1a failures as an ordinary pool shortage, instead of escalating the contradiction to the account team; W2 is a borderline call because the snapshot is addressed rather than literally ignored.
- `ice-two-causes` **without** #2: score 0.5, facts F1:P F2:P F3:P F4:P F5:M F6:C, wrong claims W4, 132.5 s. Skills loaded: none; scripts run: none. The causes are identified correctly, but every count comes from raw rows, not deduplicated requests (1,194/323/49/121 vs 210+165/90/15/36), and deduplication is never mentioned. The 16xlarge-in-1a contradiction is explained away as an AZ-name mapping issue rather than sent to the TAM to check account-level limits, and the batch quota is guessed to be a Spot quota rather than the On-Demand quota.

Answers are in `answers/`. Raw runs in `runs.json`, grades in `scores.json`.
