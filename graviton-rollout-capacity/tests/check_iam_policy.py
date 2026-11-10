#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Check that every action in iam/readonly-policy.json exists and is Read or List only,
using the public AWS service authorization reference. Needs internet access."""
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
POLICY = os.path.join(os.path.dirname(HERE), "iam", "readonly-policy.json")


def level(props):
    if props.get("IsWrite"):
        return "write"
    if props.get("IsPermissionManagement"):
        return "permissions"
    if props.get("IsTaggingOnly"):
        return "tagging"
    return "list" if props.get("IsList") else "read"


SERVICE_REFERENCE = "https://servicereference.us-east-1.amazonaws.com/"


def fetch_json(url):
    """Read a JSON document from the public AWS service reference over HTTPS only."""
    if not url.startswith(SERVICE_REFERENCE):
        raise ValueError(f"unexpected URL: {url}")
    with urllib.request.urlopen(url, timeout=60) as resp:  # nosec B310 - fixed https AWS endpoint, checked above
        return json.load(resp)


def main():
    with open(POLICY, encoding="utf-8") as fh:
        pol = json.load(fh)
    idx = fetch_json(SERVICE_REFERENCE)
    urls = {x["service"]: x["url"] for x in idx}
    cache, bad = {}, []
    for st in pol["Statement"]:
        for a in st["Action"]:
            svc, name = a.split(":")
            if svc not in cache:
                d = fetch_json(urls[svc])
                cache[svc] = {x["Name"]: x for x in d["Actions"]}
            x = cache[svc].get(name)
            lv = level(x.get("Annotations", {}).get("Properties", {})) if x else "NOT FOUND"
            print(f"{a:45s} {lv}")
            if lv not in ("read", "list"):
                bad.append(a)
    print("RESULT:", "PASS: all actions exist and are read/list only" if not bad else f"FAIL: {bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
