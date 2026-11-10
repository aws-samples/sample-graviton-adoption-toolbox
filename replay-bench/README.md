# replay-bench

Replay benchmark. Cases so far: `ice-two-causes`, `ice-after-release` (synthetic data, regenerate with `python3 tools/gen_cases.py`).

```bash
python3 run.py --aws-profile replay-bench --repeats 2   # Claude Code (claude -p) on Amazon Bedrock
AWS_PROFILE=replay-bench python3 grade.py results/<date>   # judge model on Amazon Bedrock (needs boto3)
```

**Run it in a non-production (sandbox) account**, with a profile that has only [`iam/bedrock-invoke-policy.json`](iam/bedrock-invoke-policy.json): `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` on the two inference profiles the benchmark uses (`global.anthropic.claude-opus-5-5` for the agent, `jp.anthropic.claude-opus-5-5` for the judge, source Region `ap-northeast-1`) and their foundation models. Change the ARNs if you use other models or Regions.

How the agent is contained:
- `run.py` does not bypass Claude Code permission checks. Each run gets only file tools and a short list of shell commands (`python3`, `ls`, `head`, `wc`, `zcat`, `gunzip -c`), in its own temporary directory.
- `run.py` passes the agent only the credentials of `--aws-profile`. They are short-lived only when that profile is an IAM role or IAM Identity Center (SSO) profile; static IAM user access keys are passed as they are, so use a role or SSO profile. It drops every other `AWS_*` variable and points the AWS config and credentials files to an empty file, so the SDK and CLI cannot fall back to your other profiles.
- Residual risk: `python3` and `Write` together let the agent run any Python code, so this is not a sandbox. Such code could make AWS calls with the benchmark credentials (bounded by the Bedrock-only policy) or read files your user can read. The inputs are synthetic cases from this repo. For stronger isolation, run the benchmark in a container or a separate OS user with no other AWS credentials. From 2026-11-09, `runs.json` records the model each run actually used (`models_used`); local paths and CLI log lines are removed before results are committed.

Results are committed under `results/<date>/`: `runs.json`, `scores.json`, `report.md`, `report.html`, `answers/`.

```
cases/<case>/
  input/       material given to the agent (synthetic logs and data from tools/gen_cases.py)
  task.md      the question and what the agent is allowed to do
  answer.json  rubric: facts that must be covered, wrong claims to watch for
run.py        runs each case headless (claude -p / kiro-cli), with and without the toolbox
grade.py      checks key facts with scripts, then scores with a model against a rubric
report.html   per case: correct or not, time taken, wrong claims made
```

Each case has fixed inputs, an explicit allowed scope, and is replayed in a clean environment.
