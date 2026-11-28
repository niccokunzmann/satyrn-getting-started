#!/usr/bin/env python3
"""Does training weaken the small model, or was the untrained one just as weak?

    python3.14 experiments/small_models.py [MODEL ...] [--seeds 5]

Asks each model the same short requests straight through Ollama's chat API: two that need the
`write` tool (as pi defines it), simple questions, a small function, and two questions about
PEP 750 (what the Python 3.15 dataset is about). Every request is repeated with seeds 1..N, with
the sampling settings of the models' Modelfile, so a run repeats exactly. A program checks each
answer; nothing is judged by hand. Without MODEL it compares the untrained model
(`satyrn train export --base`) with every trained model in the project's Ollama.

Starts a temporary Ollama server if none is running. Answers and results go to .runtime/bench/;
--rescore FILE checks the answers saved there again, without asking the models.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from satyrn_local import ollama, settings, training  # noqa: E402
from satyrn_local.layout import Layout, Pins  # noqa: E402

WRITE_TOOL = {  # pi's write tool, as pi sends it
    "type": "function",
    "function": {
        "name": "write",
        "description": "Write content to a file. Creates the file if it doesn't exist, overwrites if it does.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to the file to write (relative or absolute)"},
                "content": {"type": "string", "description": "Content to write to the file"},
            },
            "required": ["path", "content"],
        },
    },
}


def code_of(text: str) -> str:
    """The code in an answer: the first fenced block, or the whole answer."""
    fenced = re.search(r"```(?:python|py)?\n(.*?)```", text, re.S)
    return fenced.group(1) if fenced else text


def is_even_ok(text: str) -> bool:
    """A function is_even that parses and tests the remainder of 2 (not run: model-written code)."""
    code = code_of(text)
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    defined = any(isinstance(n, ast.FunctionDef) and n.name == "is_even" for n in ast.walk(tree))
    return defined and bool(re.search(r"%\s*2\s*==\s*0|&\s*1\s*==\s*0|%\s*2\s*!=\s*1|not\s+\w+\s*%\s*2", code))


def tool_ok(path_end: str, needle: str) -> Callable[[dict], str]:
    """Classify a reply to a request that needs the write tool."""

    def check(message: dict) -> str:
        for call in message.get("tool_calls") or []:
            function = call.get("function", {})
            arguments = function.get("arguments") or {}
            if function.get("name") == "write":
                path, content = str(arguments.get("path", "")), str(arguments.get("content", ""))
                right = path.endswith(path_end) and needle in content
                return "right" if right else "wrong call"
            return "other tool"
        content = message.get("content", "")
        if not content.strip():
            # Seen in raw output: a call whose JSON Ollama cannot parse (`\\'` in a string), dropped.
            return "empty"
        if "<tool_call>" in content or re.search(r'"name"\s*:\s*"write"', content):
            return "as text"
        return "no call"

    return check


TOOL_TASKS = [
    ("hello.py", "Create the file hello.py that prints Hello, World!", tool_ok("hello.py", "Hello, World!")),
    ("notes.txt", "Write the text 'buy milk' into the file notes.txt.", tool_ok("notes.txt", "buy milk")),
]
CHAT_TASKS: list[tuple[str, str, Callable[[str], bool]]] = [
    ("17 + 25", "What is 17 + 25? Answer with the number only.", lambda t: re.search(r"\b42\b", t) is not None),
    ("capital", "What is the capital of Japan? Answer with one word.", lambda t: "tokyo" in t.lower()),
    (
        "is_even",
        "Write a Python function is_even(n) that returns True if n is even. Reply with the code only.",
        is_even_ok,
    ),
    ("PEP 750", "What does PEP 750 add to Python? Answer in one sentence.", lambda t: "template string" in t.lower()),
    (
        "t prefix",
        "Which string prefix do template strings (PEP 750) have in Python?",
        lambda t: re.search(r"""\bt['"]|`t`|\bt-string|\bprefix\s+['"`]?t['"`]?(\W|$)""", t) is not None,
    ),
]


def chat(pins: Pins, model: str, prompt: str, seed: int, tools: list | None = None) -> dict:
    options = training.PARAMETERS | {"seed": seed, "num_predict": 256}
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False, "options": options}
    if tools:
        body["tools"] = tools
    return ollama.api(pins, "/api/chat", body, timeout=600)["message"]


def probe(pins: Pins, model: str, seeds: int) -> dict:
    result: dict = {"model": model, "tools": {}, "chat": {}, "answers": []}
    for name, prompt, check in TOOL_TASKS:
        outcomes = []
        for seed in range(1, seeds + 1):
            message = chat(pins, model, prompt, seed, [WRITE_TOOL])
            outcomes.append(check(message))
            result["answers"].append({"task": name, "seed": seed, "outcome": outcomes[-1], "message": message})
        result["tools"][name] = outcomes
    for name, prompt, check in CHAT_TASKS:
        right = 0
        for seed in range(1, seeds + 1):
            text = chat(pins, model, prompt, seed).get("content", "")
            right += check(text)
            result["answers"].append({"task": name, "seed": seed, "right": check(text), "content": text})
        result["chat"][name] = right
    return result


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("models", nargs="*", help="models in the project's Ollama (default: untrained and trained ones)")
    p.add_argument("--seeds", type=int, default=5, help="repetitions of each request, with seeds 1..N")
    p.add_argument("--rescore", type=Path, help="check the answers saved in this file again")
    args = p.parse_args()
    layout = Layout(ROOT)
    pins = Pins.load(layout.pins_file)
    if args.rescore:
        saved = json.loads(args.rescore.read_text(encoding="utf-8"))
        table(saved["seeds"], [rescore(r) for r in saved["results"]])
        return 0
    models = args.models or sorted(training.trained_models(layout), key=lambda m: (m != training.BASE_MODEL, m))
    missing = [m for m in models if not settings.is_pulled(layout, m)]
    if missing:
        raise SystemExit(f"not in Ollama: {', '.join(missing)} (satyrn train export [--base])")
    results = []
    with ollama.running(layout, pins):
        for model in models:
            began = time.monotonic()
            results.append(probe(pins, model, args.seeds))
            print(f"{model}: {time.monotonic() - began:.0f}s", flush=True)
    out = layout.runtime / "bench" / f"small-models-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"seeds": args.seeds, "results": results}, indent=2) + "\n", encoding="utf-8")
    table(args.seeds, results)
    print(f"\nanswers: {out}")
    return 0


def rescore(saved: dict) -> dict:
    """The result of a saved probe, with every answer checked again by the current checks."""
    result: dict = {"model": saved["model"], "tools": {}, "chat": {}, "answers": saved["answers"]}
    tool_checks = {name: check for name, _, check in TOOL_TASKS}
    chat_checks = {name: check for name, _, check in CHAT_TASKS}
    for answer in saved["answers"]:
        if answer["task"] in tool_checks:
            answer["outcome"] = tool_checks[answer["task"]](answer["message"])
            result["tools"].setdefault(answer["task"], []).append(answer["outcome"])
        else:
            answer["right"] = chat_checks[answer["task"]](answer["content"])
            result["chat"][answer["task"]] = result["chat"].get(answer["task"], 0) + answer["right"]
    return result


def table(n: int, results: list[dict]) -> None:
    tasks = [t[0] for t in TOOL_TASKS] + [t[0] for t in CHAT_TASKS]
    print(f"\n| Model | {' | '.join(tasks)} |\n| --- |{' ---: |' * len(tasks)}")
    for r in results:
        tool_cells = []
        for outcomes in r["tools"].values():
            counts = {o: outcomes.count(o) for o in dict.fromkeys(outcomes) if o != "right"}
            extra = ", ".join(f"{c} {o}" for o, c in counts.items())
            tool_cells.append(f"{outcomes.count('right')}/{n}" + (f" ({extra})" if extra else ""))
        chat_cells = [f"{right}/{n}" for right in r["chat"].values()]
        print(f"| `{r['model']}` | {' | '.join(tool_cells + chat_cells)} |")


if __name__ == "__main__":
    sys.exit(main())
