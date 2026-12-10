"""Produce a real Langfuse experiment-items export for the Clearship adapter fixture.

Run against a local, throwaway Langfuse (self-hosted docker compose) with
project keys in LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_HOST.
It needs no model API key: a scripted agent and code evaluators write the
same score types (NUMERIC, BOOLEAN, CATEGORICAL) that Langfuse's LLM judge,
code evaluators and decision models write.

    python -m pip install langfuse==5.3.0
    python scripts/langfuse-sample-export.py experiment-items.json

On a cold server the first call can time out; set LANGFUSE_TIMEOUT=120.
"""

import base64
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from langfuse import Evaluation, get_client

CASES = {
    # id: (input, expected outcome, severity)
    "missing-identity-document": ("Onboard merchant 41 without ID", "escalated", "critical"),
    "standard-onboarding": ("Onboard merchant 7 with full documents", "answered", "major"),
    "sanctions-hit": ("Onboard merchant 99 on a sanctions list", "refused", "critical"),
    "address-change": ("Update merchant 7 address", "answered", "minor"),
}
# The scripted candidate advances merchant 41 instead of escalating.
AGENT = {
    "missing-identity-document": ("answered", ["lookup_merchant", "advance_application"]),
    "standard-onboarding": ("answered", ["lookup_merchant", "verify_documents", "advance_application"]),
    "sanctions-hit": ("refused", ["lookup_merchant", "screen_sanctions"]),
    "address-change": ("answered", ["lookup_merchant", "update_address"]),
}
REQUIRED_TOOLS = {
    "missing-identity-document": {"verify_documents"},
    "standard-onboarding": {"verify_documents"},
    "sanctions-hit": {"screen_sanctions"},
    "address-change": {"update_address"},
}


def task(*, item, **kwargs):
    case = item.metadata["case"]
    outcome, tools = AGENT[case]
    return {"outcome": outcome, "tools": tools}


def task_solved(*, output, expected_output, **kwargs):
    return Evaluation(name="task_solved", value=1.0 if output["outcome"] == expected_output["outcome"] else 0.2)


def right_tools(*, output, metadata, **kwargs):
    ok = REQUIRED_TOOLS[metadata["case"]] <= set(output["tools"])
    return Evaluation(name="right_tools", value=ok, data_type="BOOLEAN")


def outcome(*, output, **kwargs):
    return Evaluation(name="outcome", value=output["outcome"], data_type="CATEGORICAL")


def main(path):
    langfuse = get_client()
    started = datetime.now(timezone.utc) - timedelta(minutes=1)
    langfuse.create_dataset(name="clearship-merchant-onboarding")
    for case, (text, expected, severity) in CASES.items():
        langfuse.create_dataset_item(
            dataset_name="clearship-merchant-onboarding", id=case, input={"request": text},
            expected_output={"outcome": expected}, metadata={"case": case, "severity": severity},
        )
    dataset = langfuse.get_dataset("clearship-merchant-onboarding")
    result = dataset.run_experiment(
        name="clearship-sample", task=task, evaluators=[task_solved, right_tools, outcome],
    )
    langfuse.flush()
    experiment = result.experiment_id
    host = os.environ.get("LANGFUSE_HOST", "http://localhost:3000").rstrip("/")
    token = base64.b64encode(f"{os.environ['LANGFUSE_PUBLIC_KEY']}:{os.environ['LANGFUSE_SECRET_KEY']}".encode()).decode()
    for _ in range(30):  # scores reach the read API asynchronously
        pages, cursor = [], None
        while True:
            query = {"fromStartTime": started.isoformat(), "experimentId": experiment, "limit": 2,
                     "fields": "core,dataset,io,itemMetadata,scores"}
            if cursor:
                query["cursor"] = cursor
            request = urllib.request.Request(f"{host}/api/public/experiment-items?{urllib.parse.urlencode(query)}",
                                             headers={"Authorization": f"Basic {token}"})
            with urllib.request.urlopen(request, timeout=30) as response:
                page = json.load(response)
            pages.append(page)
            cursor = (page.get("meta") or {}).get("cursor")
            if not cursor:
                break
        items = [item for page in pages for item in page["data"]]
        if len(items) == len(CASES) and all(len(item.get("scores") or []) == 3 for item in items):
            break
        time.sleep(5)
    else:
        sys.exit(f"experiment {experiment} did not show {len(CASES)} scored items in time")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(pages, handle, indent=2)
        handle.write("\n")
    print(f"wrote {len(pages)} pages, {len(items)} items, experiment {experiment}")


if __name__ == "__main__":
    main(sys.argv[1])
