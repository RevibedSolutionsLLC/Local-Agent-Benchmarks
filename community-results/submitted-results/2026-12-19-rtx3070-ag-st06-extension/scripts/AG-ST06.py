import json
import time
import random
import re
import ctypes
import argparse
import urllib.request
from pathlib import Path
from datetime import datetime

parser = argparse.ArgumentParser()
parser.add_argument("--minutes", type=int, default=60)
parser.add_argument("--tasks", type=int, default=100)
args = parser.parse_args()

# Set BENCHMARK_ROOT environment variable to your benchmark workspace root.
import os
ROOT = Path(os.environ.get("BENCHMARK_ROOT", "."))
BASE = "htt[local path removed]"
CONTEXT = 262144
SOFT_CONTEXT_LIMIT = 250000

folder = ROOT / "agent-endurance" / f"AG-ST06-{datetime.now():%Y%m%d-%H%M%S}"
folder.mkdir(parents=True, exist_ok=False)

source = max(
    (ROOT / "extended-context-16gb").glob("CT05-*"),
    key=lambda p: p.stat().st_mtime
)

original = json.loads(
    (source / "request.json").read_text(encoding="utf-8")
)

previous = json.loads(
    (source / "response.json").read_text(encoding="utf-8")
)

document = (source / "document.txt").read_text(encoding="utf-8")

class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]

def memory():
    state = MEMORYSTATUSEX()
    state.dwLength = ctypes.sizeof(state)

    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(
        ctypes.byref(state)
    ):
        raise RuntimeError("Memory status query failed")

    return {
        "total_ram_mib": state.ullTotalPhys // 1048576,
        "free_ram_mib": state.ullAvailPhys // 1048576
    }

def get_models():
    with urllib.request.urlopen(BASE + "/v1/models", timeout=10) as r:
        return json.load(r)["data"]

model = next(m for m in get_models() if m["id"] == "qwen4")

if model["context_length"] != CONTEXT:
    raise RuntimeError("Expected 256K server configuration")

if model.get("status", {}).get("value") != "loaded":
    raise RuntimeError("Model is not loaded")

if memory()["free_ram_mib"] < 3072:
    raise RuntimeError("Insufficient initial memory headroom")

records = {}

pattern = re.compile(
    r"Record (\d+)\. Project identifier (PROJECT-\d+)\."
    r".*?Quantity (\d+) units at unit price (\d+) dollars\."
)

for match in pattern.finditer(document):
    number, project, qty, price = match.groups()

    records[int(number)] = {
        "project": project,
        "quantity": int(qty),
        "price": int(price)
    }

if len(records) != 2900:
    raise RuntimeError(f"Expected 2900 records; found {len(records)}")

def schema(name, description, properties):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False
            }
        }
    }

tools = [
    schema(
        "lookup_inventory",
        "Look up inventory using a project identifier or resolved SKU.",
        {"identifier": {"type": "string"}}
    ),
    schema(
        "search_catalog",
        "Resolve an inventory identifier after an ITEM_NOT_FOUND error.",
        {"query": {"type": "string"}}
    ),
    schema(
        "calculate_price",
        "Multiply the required quantity by the unit price.",
        {
            "quantity": {"type": "integer"},
            "unit_price": {"type": "integer"}
        }
    )
]

history = original["messages"] + [{
    "role": "assistant",
    "content": previous["choices"][0]["message"]["content"]
}]

rng = random.Random(42003)
selected = rng.sample(sorted(records), args.tasks)

start = time.perf_counter()
deadline = start + args.minutes * 60

stats = {
    "test": "AG-ST06",
    "context": CONTEXT,
    "initial_document_tokens": previous["usage"]["prompt_tokens"],
    "physical_ram_mib": memory()["total_ram_mib"],
    "completed_tasks": 0,
    "passed_tasks": 0,
    "failed_tasks": 0,
    "api_calls": 0,
    "tool_calls": 0,
    "recovery_passes": 0,
    "prompt_tokens": 0,
    "cached_tokens": 0,
    "generated_tokens": 0,
    "decode_ms": 0.0,
    "drafted": 0,
    "accepted": 0,
    "maximum_prompt": 0,
    "minimum_free_ram_mib": memory()["free_ram_mib"],
    "consecutive_failures": 0,
    "stop_reason": "Running"
}

def append_log(name, value):
    with (folder / name).open("a", encoding="utf-8") as f:
        f.write(json.dumps(value) + "\n")

def save_summary():
    stats["elapsed_seconds"] = round(time.perf_counter() - start, 3)

    stats["weighted_decode_tps"] = round(
        1000 * stats["generated_tokens"] / max(stats["decode_ms"], 1),
        2
    )

    stats["cache_pct"] = round(
        100 * stats["cached_tokens"] / max(stats["prompt_tokens"], 1),
        4
    )

    stats["draft_acceptance_pct"] = round(
        100 * stats["accepted"] / max(stats["drafted"], 1),
        2
    )

    (folder / "summary.json").write_text(
        json.dumps(stats, indent=2), encoding="utf-8"
    )

def make_request(messages, task, turn):
    mem = memory()

    stats["minimum_free_ram_mib"] = min(
        stats["minimum_free_ram_mib"],
        mem["free_ram_mib"]
    )

    if mem["free_ram_mib"] < 2048:
        raise RuntimeError("Memory floor reached")

    body = {
        "model": "qwen4",
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
        "temperature": 0,
        "max_tokens": 1536,
        "stream": False
    }

    request = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    before = time.perf_counter()

    with urllib.request.urlopen(request, timeout=480) as r:
        response = json.load(r)

    seconds = time.perf_counter() - before
    usage = response.get("usage", {})
    timings = response.get("timings", {})

    prompt = usage.get("prompt_tokens", 0)
    cached = usage.get("prompt_tokens_details", {}).get(
        "cached_tokens", timings.get("cache_n", 0)
    )

    stats["api_calls"] += 1
    stats["prompt_tokens"] += prompt
    stats["cached_tokens"] += cached
    stats["generated_tokens"] += usage.get("completion_tokens", 0)
    stats["decode_ms"] += timings.get("predicted_ms", 0)
    stats["drafted"] += timings.get("draft_n", 0)
    stats["accepted"] += timings.get("draft_n_accepted", 0)

    stats["maximum_prompt"] = max(
        stats["maximum_prompt"], prompt
    )

    mem = memory()

    stats["minimum_free_ram_mib"] = min(
        stats["minimum_free_ram_mib"],
        mem["free_ram_mib"]
    )

    append_log("calls.jsonl", {
        "task": task,
        "turn": turn,
        "seconds": round(seconds, 3),
        "usage": usage,
        "timings": timings,
        "memory": mem,
        "choice": response["choices"][0]
    })

    save_summary()

    return response["choices"][0]["message"]

def run_task(task, number):

    record = records[number]

    project = record["project"]
    qty = record["quantity"]
    price = record["price"]

    available = rng.randrange(2, 60)
    recovery = task % 5 == 0

    sku = f"CAT-{number:05d}" if recovery else project

    expected = {
        "record": number,
        "project_id": project,
        "sku": sku,
        "quantity": qty,
        "available": available,
        "sufficient": available >= qty,
        "total": qty * price
    }

    plan = [
        ("lookup_inventory", {"identifier": project})
    ]

    if recovery:
        plan.extend([
            ("search_catalog", {"query": project}),
            ("lookup_inventory", {"identifier": sku})
        ])

    plan.append((
        "calculate_price",
        {"quantity": qty, "unit_price": price}
    ))

    working = list(history)

    working.append({
        "role": "user",
        "content": (
            f"Agent task {task}. Inspect record {number} in the "
            "original complete project register. Retrieve its "
            "project identifier and quantity. Use lookup_inventory "
            "with that exact project identifier. If the inventory "
            "tool reports ITEM_NOT_FOUND, resolve the identifier "
            "using search_catalog and retry lookup_inventory. "
            "Use calculate_price with the record quantity and "
            "inventory unit price. Return only a JSON object with "
            "the keys record, project_id, sku, quantity, available, "
            "sufficient, total. Use the tools rather than guessing."
        )
    })

    position = 0

    for turn in range(1, 9):

        if time.perf_counter() >= deadline:
            raise RuntimeError("Duration limit reached")

        if stats["maximum_prompt"] >= SOFT_CONTEXT_LIMIT:
            raise RuntimeError("Context headroom limit reached")

        message = make_request(working, task, turn)

        calls = message.get("tool_calls") or []

        if calls:

            if len(calls) != 1:
                return False, "Expected one sequential tool call"

            call = calls[0]
            function = call["function"]
            name = function["name"]
            arguments = function["arguments"]

            if isinstance(arguments, str):
                arguments = json.loads(arguments)

            if position >= len(plan):
                return False, "Unexpected additional tool call"

            wanted_name, wanted_args = plan[position]

            if name != wanted_name or arguments != wanted_args:

                append_log("tool_errors.jsonl", {
                    "task": task,
                    "turn": turn,
                    "expected": [wanted_name, wanted_args],
                    "actual": [name, arguments]
                })

                return False, "Incorrect tool or arguments"

            if name == "lookup_inventory":

                if recovery and position == 0:
                    result = {
                        "error": "ITEM_NOT_FOUND",
                        "identifier": project,
                        "message": "Resolve with search_catalog."
                    }
                else:
                    result = {
                        "sku": sku,
                        "available": available,
                        "unit_price": price
                    }

            elif name == "search_catalog":

                result = {
                    "query": project,
                    "matches": [sku]
                }

            elif name == "calculate_price":

                result = {"total": qty * price}

            else:
                return False, "Unknown tool"

            working.append({
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": calls
            })

            working.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "content": json.dumps(result)
            })

            stats["tool_calls"] += 1
            position += 1

            continue

        answer = message.get("content") or ""

        try:
            actual = json.loads(answer)
        except (ValueError, TypeError):
            actual = None

        passed = position == len(plan) and actual == expected

        append_log("answers.jsonl", {
            "task": task,
            "record": number,
            "passed": passed,
            "recovery": recovery,
            "expected": expected,
            "actual": actual,
            "tools_completed": position,
            "tools_expected": len(plan)
        })

        if passed:
            working.append({
                "role": "assistant",
                "content": answer
            })

            history[:] = working

            if recovery:
                stats["recovery_passes"] += 1

        return passed, "Complete" if passed else "Wrong final answer"

    return False, "Turn limit reached"

print("=== AG-ST06: MAXIMUM CONTEXT AGENT ENDURANCE ===", flush=True)
print("Duration minutes:", args.minutes, flush=True)
print("Maximum tasks:", args.tasks, flush=True)
print("Starting document tokens:", stats["initial_document_tokens"], flush=True)
print("Results:", folder, flush=True)

save_summary()

try:

    for task, number in enumerate(selected, 1):

        if time.perf_counter() >= deadline:
            stats["stop_reason"] = "Time limit"
            break

        if stats["maximum_prompt"] >= SOFT_CONTEXT_LIMIT:
            stats["stop_reason"] = "Context headroom limit"
            break

        print(
            f"\nTask {task}, record {number}, "
            f"free RAM {memory()['free_ram_mib']} MiB",
            flush=True
        )

        before = time.perf_counter()

        passed, reason = run_task(task, number)

        stats["completed_tasks"] += 1

        if passed:
            stats["passed_tasks"] += 1
            stats["consecutive_failures"] = 0
        else:
            stats["failed_tasks"] += 1
            stats["consecutive_failures"] += 1

        seconds = time.perf_counter() - before

        append_log("tasks.jsonl", {
            "task": task,
            "record": number,
            "passed": passed,
            "reason": reason,
            "seconds": round(seconds, 3),
            "memory": memory()
        })

        save_summary()

        print(
            f"{'PASS' if passed else 'FAIL'} | "
            f"{seconds:.2f}s | "
            f"{stats['passed_tasks']}/{stats['completed_tasks']} | "
            f"API calls {stats['api_calls']} | "
            f"context {stats['maximum_prompt']} | "
            f"elapsed {(time.perf_counter()-start)/60:.1f} min",
            flush=True
        )

        if stats["consecutive_failures"] >= 3:
            stats["stop_reason"] = "Three consecutive task failures"
            break

    else:
        stats["stop_reason"] = "Task limit"

except KeyboardInterrupt:

    stats["stop_reason"] = "Manual stop"

except Exception as exc:

    stats["stop_reason"] = f"{type(exc).__name__}: {exc}"

finally:

    save_summary()

    (folder / "conversation.json").write_text(
        json.dumps(history, indent=2), encoding="utf-8"
    )

    print("\n=== FINAL AGENT ENDURANCE RESULTS ===")
    print(json.dumps(stats, indent=2))
    print("Saved:", folder)



