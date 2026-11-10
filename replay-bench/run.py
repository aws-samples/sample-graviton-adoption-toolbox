#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Run each replay case with and without the toolbox, using Claude Code in headless mode.

Both modes use the same model, the same task text and an empty, isolated Claude Code
config directory, so user-level CLAUDE.md files, hooks and skills do not leak in.
The only difference: in "with" mode the workspace has the toolbox skills in .claude/skills/.

Usage: python3 run.py --aws-profile replay-bench [--cases a,b] [--repeats 2] [--model ID] [--out results/<date>]
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SKILLS = ["graviton-playbook", "graviton-rollout-capacity"]
MODEL_ID = re.compile(r"^[A-Za-z0-9._:/-]{1,200}$")


def make_workspace(case, mode, base):
    ws = tempfile.mkdtemp(prefix=f"{case}-{mode}-", dir=base)
    shutil.copytree(os.path.join(HERE, "cases", case, "input"), os.path.join(ws, "input"))
    if mode == "with":
        for s in SKILLS:
            shutil.copytree(os.path.join(ROOT, s), os.path.join(ws, ".claude", "skills", s),
                            ignore=shutil.ignore_patterns("tests", "__pycache__", "README.md"))
    return ws


def scoped_env(profile, region, base):
    """Environment for the agent: only the benchmark profile's short-lived credentials.

    Every inherited AWS_* variable is dropped and the AWS config and credentials files point
    to empty files, so the agent cannot fall back to other profiles through the SDK or CLI.
    Use a profile that has only iam/bedrock-invoke-policy.json (see README).
    """
    import boto3  # only needed here; the skill scripts stay standard library only
    creds = boto3.Session(profile_name=profile).get_credentials()
    if creds is None:
        raise SystemExit(f"no credentials for profile {profile!r}")
    c = creds.get_frozen_credentials()
    empty = os.path.join(base, "empty-aws-config")
    open(empty, "w", encoding="utf-8").close()
    env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}
    env.update(AWS_ACCESS_KEY_ID=c.access_key, AWS_SECRET_ACCESS_KEY=c.secret_key,
               AWS_REGION=region, AWS_CONFIG_FILE=empty, AWS_SHARED_CREDENTIALS_FILE=empty,
               CLAUDE_CODE_USE_BEDROCK="1")
    if c.token:
        env["AWS_SESSION_TOKEN"] = c.token
    return env


def run_one(case, mode, rep, model, base, timeout, aws_env):
    ws = make_workspace(case, mode, base)
    cfg = tempfile.mkdtemp(prefix="cc-config-", dir=base)
    with open(os.path.join(HERE, "cases", case, "task.md"), encoding="utf-8") as fh:
        task = fh.read()
    env = dict(aws_env, CLAUDE_CONFIG_DIR=cfg, ANTHROPIC_MODEL=model)
    t0 = time.time()
    try:
        # The agent runs headless, so it cannot ask for approval. Instead of bypassing
        # permission checks, allow only file tools and the read-only shell commands the cases
        # need; anything else (aws CLI, network tools, rm, ...) is denied. The command is a
        # fixed list of literals: the task text goes in on stdin and the model ID (validated
        # in main) in ANTHROPIC_MODEL, so nothing variable reaches the argument list.
        p = subprocess.run(["claude", "-p", "--output-format", "json", "--max-turns", "60",
                            "--permission-mode", "acceptEdits",
                            "--allowedTools", "Read", "Write", "Edit", "Glob", "Grep",
                            "Bash(python3 *)", "Bash(ls *)", "Bash(head *)", "Bash(wc *)",
                            "Bash(zcat *)", "Bash(gunzip -c *)"],
                           input=task, cwd=ws, env=env, capture_output=True, text=True,
                           timeout=timeout)  # nosec B603 B607 - fixed literal command, no shell
        out, err, rc = p.stdout, p.stderr, p.returncode
    except subprocess.TimeoutExpired:
        out, err, rc = "", "timeout", -1
    wall = time.time() - t0
    meta = {}
    try:
        meta = json.loads(out)
    except json.JSONDecodeError:
        pass
    answer_path = os.path.join(ws, "answer.md")
    answer = open(answer_path, encoding="utf-8").read() if os.path.exists(answer_path) else (meta.get("result") or "")
    used_skill = os.path.exists(os.path.join(ws, "summary.json")) or "classify.py" in json.dumps(meta)
    return {"case": case, "mode": mode, "rep": rep, "returncode": rc, "wall_seconds": round(wall, 1),
            "duration_ms": meta.get("duration_ms"), "num_turns": meta.get("num_turns"),
            "cost_usd": meta.get("total_cost_usd"), "models_used": sorted((meta.get("modelUsage") or {}).keys()),
            "answer": answer, "stderr_tail": err[-500:],
            "workspace": ws, "config_dir": cfg, "files_written": sorted(os.listdir(ws))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="ice-two-causes,ice-after-release")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--model", default="global.anthropic.claude-opus-5-5")
    ap.add_argument("--timeout", type=int, default=1500)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--aws-profile", default=os.environ.get("REPLAY_AWS_PROFILE"),
                    help="profile with only iam/bedrock-invoke-policy.json (or set REPLAY_AWS_PROFILE)")
    ap.add_argument("--region", default="ap-northeast-1")
    ap.add_argument("--out", default=os.path.join(HERE, "results", dt.date.today().isoformat()))
    a = ap.parse_args()
    if not MODEL_ID.match(a.model):
        ap.error(f"invalid model ID: {a.model!r}")
    if not shutil.which("claude"):
        ap.error("claude CLI not found on PATH")
    if not a.aws_profile:
        ap.error("--aws-profile (or REPLAY_AWS_PROFILE) is required: use a profile with only iam/bedrock-invoke-policy.json")
    base = tempfile.mkdtemp(prefix="replay-")
    aws_env = scoped_env(a.aws_profile, a.region, base)
    jobs = [(c, m, r) for c in a.cases.split(",") for m in ("without", "with") for r in range(1, a.repeats + 1)]
    with cf.ThreadPoolExecutor(a.workers) as ex:
        runs = list(ex.map(lambda j: run_one(*j, a.model, base, a.timeout, aws_env), jobs))
    os.makedirs(os.path.join(a.out, "answers"), exist_ok=True)
    for r in runs:
        with open(os.path.join(a.out, "answers", f"{r['case']}__{r['mode']}__{r['rep']}.md"), "w", encoding="utf-8") as fh:
            fh.write(r["answer"])
    with open(os.path.join(a.out, "runs.json"), "w", encoding="utf-8") as fh:
        json.dump({"model": a.model, "date": dt.datetime.utcnow().isoformat() + "Z", "runs": runs}, fh, indent=1, ensure_ascii=False)
    for r in runs:
        print(r["case"], r["mode"], r["rep"], "rc", r["returncode"], "s", r["wall_seconds"], "turns", r["num_turns"], "files", r["files_written"])
    print("next: python3 tools/evidence.py", a.out, "&& python3 grade.py", a.out)


if __name__ == "__main__":
    main()
