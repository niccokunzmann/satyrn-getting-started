"""satyrn train: the root command for training a model on a dataset (docs/train.md).

`satyrn train small` runs a small LoRA training on the CPU (runners/train_small.py) in a venv of
its own, with a pinned model; its tools live in .runtime/train/, its runs in training/<run>/.
`satyrn train test` scores a model on the test split of a question dataset (satyrn data regex).
`satyrn train export` merges a run's adapter into the model and imports it into the project's
Ollama as ``trained:<run>``, so that `satyrn code -m trained:<run>` can use it; with ``--base``
it imports the untrained model the same way, as ``untrained:qwen2.5-0.5b``, for comparisons.
Real training needs a rented NVIDIA GPU and is not part of satyrn yet.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import fetch, gitpin, ollama, pyenv, settings
from .layout import IS_WINDOWS, Asset, Layout, Pins

RUNNER = Path(__file__).parent / "runners" / "train_small.py"
EXPORTER = Path(__file__).parent / "runners" / "export_model.py"
ANSWERER = Path(__file__).parent / "runners" / "answer_tasks.py"
TEST_DATA = "datasets/regex/test.jsonl"
PREFIX = "trained:"  # Ollama name of a run's model: trained:<run>
BASE_MODEL = "untrained:qwen2.5-0.5b"  # the pinned model without training (satyrn train export --base)
BASE_RECORD = "untrained.json"  # in .runtime/train/ once BASE_MODEL is in Ollama
MODEL_FILE = "model.json"  # in training/<run>/ once the run's model is in Ollama
# The Qwen2.5 defaults from the model's generation_config.json.
PARAMETERS = {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "repeat_penalty": 1.1}
DEFAULT_DATA = "datasets/python3.15/cpt.jsonl"
STEPS, LR, RANK, SEQ_LEN, SEED = 200, 1e-4, 16, 512, 3407  # seed and lr as in satyrn-models
ACTIVE = {"preparing", "validating", "training"}
# PyTorch's threads wait for each other at every step, so one busy CPU holds all of them up. Measured
# on 13 CPUs (docs/train.md): 13 threads 17.9 s/step, 12: 9.8, 8: 9.2, 6: 10.1, 4: 13.8.
THREADS = max(1, (os.cpu_count() or 3) * 2 // 3)
TUTORIAL = "https://github.com/satyrn-ai/satyrn-models/blob/main/docs/trainer_tutorial.md"


def hms(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def model_dir(layout: Layout, pins: Pins) -> Path:
    return layout.train_dir / "models" / pins.data["train"]["model"]["name"].split("/")[-1]


def prepare(layout: Layout, pins: Pins) -> tuple[Path, Path]:
    """The venv's Python and the model folder, made or checked."""
    print("Python packages (PyTorch for the CPU, transformers, peft):")
    requirements = layout.root / "config" / "train" / "requirements.txt"
    python = pyenv.ensure(layout.train_dir / "venv", requirements, layout.train_dir)
    model = pins.data["train"]["model"]
    target = model_dir(layout, pins)
    print(f"model {model['name']} at revision {model['revision'][:12]}:")
    base = f"https://huggingface.co/{model['name']}/resolve/{model['revision']}"
    for file, sha256 in model["files"].items():
        asset = Asset(target.name, model["revision"], f"{base}/{file}", file, sha256)
        fetch.download(asset, target, name=file)
    return python, target


def env(layout: Layout) -> dict[str, str]:
    """No network and nothing in ~/.cache: the model is already in .runtime/train."""
    return pyenv.env(layout.train_dir) | {
        "HF_HOME": str(layout.train_dir / "hf-home"),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "TOKENIZERS_PARALLELISM": "false",
    }


def continuation(layout: Layout, args: argparse.Namespace) -> list[str]:
    """Runner arguments that continue the run ``args.continue_run``: its adapter, data, rank and seed."""
    earlier = layout.training / args.continue_run
    adapter = earlier / "adapter"
    if not (adapter / "adapter_config.json").is_file() or not (earlier / "config.json").is_file():
        raise SystemExit(f"run {args.continue_run} has no adapter to continue from; see: satyrn train status")
    config = json.loads((earlier / "config.json").read_text(encoding="utf-8"))
    rank = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))["r"]
    data = Path(config["data"])
    for option, given, used in (("--data", args.data and args.data.resolve(), data), ("--rank", args.rank, rank)):
        if given is not None and given != used:
            raise SystemExit(f"{option} comes from the run that is continued ({used}); leave it out")
    if not data.is_file():
        raise SystemExit(f"the dataset of run {args.continue_run} is gone: {data}")
    digest = fetch.sha256_file(data)
    if config.get("data_sha256", digest) != digest:
        raise SystemExit(f"{data} has changed since run {args.continue_run}; it cannot be continued on it")
    state = json.loads((earlier / "status.json").read_text(encoding="utf-8"))
    # The adapter is saved at each validation; a stopped run continues from its last one.
    steps_done = state.get("step", 0) if state.get("state") == "finished" else saved_step(earlier)
    args.data, args.rank = data, rank
    return [
        "--resume", str(adapter), "--continues", earlier.name,
        "--offset", str(config.get("offset", 0) + steps_done),
        "--steps-before", str(config.get("steps_before", 0) + steps_done),
    ]  # fmt: skip


def saved_step(run: Path) -> int:
    """The step of the last saved adapter: the last validation in metrics.jsonl."""
    step = 0
    for line in (run / "metrics.jsonl").read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if "eval_loss" in entry:
            step = entry["step"]
    return step


def small(layout: Layout, pins: Pins, args: argparse.Namespace) -> int:
    extra = continuation(layout, args) if args.continue_run else []
    args.rank = args.rank or RANK
    data = (args.data or layout.root / DEFAULT_DATA).resolve()
    if not data.is_file():
        raise SystemExit(f"dataset {data} not found; create it first: satyrn data cpython")
    if args.steps < 1:
        raise SystemExit("--steps must be at least 1")
    run = layout.training / (args.name or f"{datetime.now().astimezone():%Y%m%d-%H%M}-small")
    if run.exists() and any(run.iterdir()):
        raise SystemExit(f"{run} exists already; choose another --name")
    python, model = prepare(layout, pins)
    print(f"training (watch it from another terminal: satyrn train status {run.name}):")
    command = [str(python), "-P", str(RUNNER), "--model", str(model), "--data", str(data), "--out", str(run)]
    command += ["--steps", str(args.steps), "--lr", str(args.lr), "--rank", str(args.rank)]
    command += ["--seq-len", str(SEQ_LEN), "--seed", str(SEED), "--threads", str(args.threads)]
    command += ["--data-sha256", fetch.sha256_file(data), *extra]
    sys.stdout.flush()  # our lines before the trainer's, also in a log file
    process = subprocess.Popen(command, env=env(layout))
    try:
        code = process.wait()
    except KeyboardInterrupt:  # the trainer got Ctrl+C too and records "stopped"
        return process.wait()
    if code != 0:
        return code
    try:
        layout.ollama_exe()
    except SystemExit:
        print(f"to use it with satyrn code: satyrn setup, then satyrn train export {run.name}")
        return 0
    return export(layout, pins, run.name)


def model_name(run: str) -> str:
    """The run's model in Ollama; a tag allows letters, digits, `_`, `.` and `-`."""
    return PREFIX + re.sub(r"[^A-Za-z0-9_.-]", "-", run)[:128]


def modelfile(layout: Layout, weights: Path) -> str:
    template = (layout.root / "config" / "train" / "qwen2.5.template").read_text(encoding="utf-8")
    lines = [f"FROM {weights}", f'TEMPLATE """{template}"""']
    lines += [f'PARAMETER stop "{stop}"' for stop in ("<|im_start|>", "<|im_end|>")]
    lines += [f"PARAMETER {key} {value}" for key, value in PARAMETERS.items()]
    return "\n".join(lines) + "\n"


def export(layout: Layout, pins: Pins, name: str | None = None, *, base: bool = False) -> int:
    """Merge the run's adapter into the model and import the result into Ollama as trained:<run>.

    With ``base``, the untrained model takes the same path without an adapter (BASE_MODEL), so a
    comparison differs only in the weights: same converter, chat template and parameters.
    """
    if base:
        if name:
            raise SystemExit("name a run or --base, not both")
        return import_model(layout, pins, BASE_MODEL, None, layout.train_dir / BASE_RECORD, {})
    with_adapter = [run for run in runs(layout) if (run / "adapter" / "adapter_config.json").is_file()]
    if name:
        run = layout.training / name
        if run not in with_adapter:
            names = ", ".join(r.name for r in with_adapter) or "-"
            raise SystemExit(f"run {name} has no adapter; runs with one: {names}")
    elif with_adapter:
        run = max(with_adapter, key=lambda p: (p / "status.json").stat().st_mtime)
    else:
        raise SystemExit("no training run with an adapter yet; train one: satyrn train small")
    state = json.loads((run / "status.json").read_text(encoding="utf-8"))
    target = model_name(run.name)
    print(f"model of run {run.name} for satyrn code, as {target}:")
    if state.get("state") != "finished":
        print(f"  note     the run is {state.get('state')}; its adapter is from the last validation")
    record = {"state": state.get("state"), "step": state.get("step")}
    return import_model(layout, pins, target, run, run / MODEL_FILE, record)


def import_model(layout: Layout, pins: Pins, target: str, run: Path | None, record_file: Path, record: dict) -> int:
    """Convert the base model, with the adapter of ``run`` merged in if given, and import it into Ollama."""
    if run is None:
        print(f"the untrained model for comparisons, as {target}:")
    python, base = prepare(layout, pins)
    convert = pins.data["train"]["convert"]
    print("llama.cpp's converter (git commit from pins.toml):")
    converter = layout.train_dir / "llama.cpp"
    gitpin.checkout(convert["repo"], convert["commit"], converter, convert["paths"])
    work = layout.train_dir / "export" / (run.name if run else "untrained")
    gguf = work / "model.gguf"
    print("export:")
    weights = base  # the untrained model is converted as it is
    if run is not None:
        weights = work / "weights"
        command = [str(python), "-P", str(EXPORTER), "--model", str(base), "--adapter", str(run / "adapter")]
        sys.stdout.flush()
        subprocess.run([*command, "--out", str(weights)], env=env(layout), check=True)
    work.mkdir(parents=True, exist_ok=True)
    with (work / "convert.log").open("w", encoding="utf-8") as log:
        command = [str(python), "-P", str(converter / "convert_hf_to_gguf.py"), "--outtype", "f16"]
        done = subprocess.run(
            [*command, "--outfile", str(gguf), str(weights)],
            env=env(layout) | {"PYTHONPATH": str(converter)},  # its package conversion/ is next to it
            stdout=log,
            stderr=log,
            check=False,
        )
    if done.returncode != 0:
        raise SystemExit(f"the conversion to GGUF failed; see {work / 'convert.log'}")
    if run is not None:
        shutil.rmtree(weights)
    print(f"  gguf     {gguf.stat().st_size / 1e9:.1f} GB, 16 bit")
    (work / "Modelfile").write_text(modelfile(layout, gguf), encoding="utf-8")
    print("  import   into Ollama")
    sys.stdout.flush()
    with ollama.running(layout, pins):
        create = [str(layout.ollama_exe()), "create", target, "-f", str(work / "Modelfile")]
        subprocess.run(create, env=ollama.server_env(layout, pins), check=True)
        capabilities = ollama.api(pins, "/api/show", {"model": target}, timeout=60).get("capabilities", [])
        digest = ollama.model_digest(pins, target)
    shutil.rmtree(work)  # Ollama has its own copy now
    if "tools" not in capabilities:
        raise SystemExit(f"Ollama does not offer tool calls for {target} ({capabilities}); satyrn code needs them")
    record = {"model": target, "digest": digest} | record
    record_file.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"  ready    {target} ({', '.join(capabilities)})")
    print(f"\nuse it once:        satyrn code DIR -m {target}")
    print(f"make it the default: satyrn use {target}")
    return 0


def trained_models(layout: Layout) -> dict[str, dict]:
    """The runs' models that are in Ollama, with what `satyrn models` and the agents need."""
    found = {}
    for record_file in [*sorted(layout.training.glob(f"*/{MODEL_FILE}")), layout.train_dir / BASE_RECORD]:
        try:
            record = json.loads(record_file.read_text(encoding="utf-8"))
        except OSError, ValueError:
            continue
        name = record.get("model", "")
        if name == BASE_MODEL:
            description = "Qwen2.5-0.5B-Instruct untrained, exported like the trained runs, for comparisons"
        else:
            description = f"Qwen2.5-0.5B-Instruct trained with satyrn train (run {record_file.parent.name})"
        if (name.startswith(PREFIX) or name == BASE_MODEL) and settings.is_pulled(layout, name):
            found[name] = {
                "description": description,
                "kind": "dense, 0.5B parameters, trained here",
                "download_gb": 0,
                "memory_gb": 1.5,
                "dense": False,
                "trained": True,
            }
    return found


def is_alive(pid: int) -> bool:
    if IS_WINDOWS:
        return True  # no cheap check without extra packages; the state file says the rest
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def describe(name: str, state: dict, *, alive: bool) -> list[str]:
    """Lines for `satyrn train status`."""
    phase = state.get("state", "unknown")
    if phase in ACTIVE and not alive:
        phase = "ended unexpectedly (its process is gone)"
    lines = [f"run {name}: {phase}"]
    if state.get("continues"):
        lines.append(f"  continues {state['continues']} (the model had {state.get('steps_before', 0)} steps before)")
    steps, step = state.get("steps"), state.get("step")
    if step is not None and steps:
        loss = f", loss {state['loss']:.3f}" if "loss" in state else ""
        speed = f", {state['seconds_per_step']:.1f} s/step" if "seconds_per_step" in state else ""
        lines.append(f"  step {step}/{steps} ({100 * step // steps}%){loss}{speed}")
    if "elapsed" in state:
        remaining = f", remaining ~{hms(state['remaining'])}" if phase in ACTIVE and "remaining" in state else ""
        lines.append(f"  elapsed {hms(state['elapsed'])}{remaining}")
    if "eval_loss_start" in state:
        lines.append(f"  validation loss {state['eval_loss_start']:.3f} at the start, {state['eval_loss']:.3f} latest")
    if state.get("error"):
        lines.append(f"  error: {state['error']}")
    if state.get("adapter"):
        lines.append(f"  adapter: {state['adapter']}")
    return lines


def runs(layout: Layout) -> list[Path]:
    return sorted(p.parent for p in layout.training.glob("*/status.json"))


def status(layout: Layout, name: str | None) -> int:
    found = runs(layout)
    if not found:
        print("no training runs yet; start one: satyrn train small")
        return 1
    run = layout.training / name if name else max(found, key=lambda p: (p / "status.json").stat().st_mtime)
    if not (run / "status.json").is_file():
        raise SystemExit(f"no run {run.name}; runs: {', '.join(p.name for p in found)}")
    state = json.loads((run / "status.json").read_text(encoding="utf-8"))
    print("\n".join(describe(run.name, state, alive=is_alive(int(state.get("pid", 0))))))
    print(f"  log: {(run / 'train.log').relative_to(layout.root)}")
    if (run / MODEL_FILE).is_file():
        model = json.loads((run / MODEL_FILE).read_text(encoding="utf-8"))["model"]
        print(f"  model: {model}, for satyrn code -m {model}")
    return 1 if state.get("state") in {"failed", "stopped"} else 0


def show(layout: Layout) -> int:
    print("Train a model on a dataset (docs: train.md):\n")
    print("  satyrn train small     a small LoRA training on this computer's CPU: Qwen2.5-0.5B on")
    print(f"                         {DEFAULT_DATA}; checks that dataset and training work")
    print("  satyrn train status    progress of the newest run")
    print("  satyrn train export    make a run's model usable: satyrn code -m trained:<run>\n")
    print("Real training needs a rented NVIDIA GPU and is not part of satyrn yet; until then use")
    print(f"satyrn-models' tutorial: {TUTORIAL}")
    if not (layout.root / DEFAULT_DATA).is_file():
        print("\nFirst create the dataset: satyrn data cpython")
    return 0


def test(layout: Layout, pins: Pins, args: argparse.Namespace) -> int:
    """Answer every task of a test file with a model and check the answers (docs/train.md)."""
    from .regex import score  # noqa: PLC0415 - only this command needs it

    if sum(bool(x) for x in (args.run, args.base, args.model)) != 1:
        raise SystemExit("name one model: a training run (satyrn train test RUN), --base or --model NAME")
    data = (args.data or layout.root / TEST_DATA).resolve()
    if not data.is_file():
        raise SystemExit(f"test tasks {data} not found; create them first: satyrn data regex")
    tasks = [json.loads(line) for line in data.read_text(encoding="utf-8").splitlines() if line.strip()]
    every = len(tasks)
    if args.limit and args.limit < every:  # an even spread over the file: every source, every kind
        tasks = [tasks[i * every // args.limit] for i in range(args.limit)]
    label = args.run or ("base" if args.base else re.sub(r"[^\w.-]", "_", args.model))
    stem = f"{label}-{data.stem}" + (f"-{len(tasks)}" if len(tasks) < every else "")
    folder = layout.training / "tests"
    folder.mkdir(parents=True, exist_ok=True)

    def file(kind: str) -> Path:
        return folder / f"{stem}.{kind}"

    answers = file("answers.jsonl")
    print(f"{len(tasks)} tasks from {data.relative_to(layout.root) if data.is_relative_to(layout.root) else data}")
    if args.rescore:
        if not answers.is_file():
            raise SystemExit(f"no saved answers to check again: {answers}")
        print(f"checking the saved answers again: {answers.relative_to(layout.root)}")
        outputs = {e["id"]: e["output"] for e in map(json.loads, answers.read_text(encoding="utf-8").splitlines())}
    elif args.model:
        outputs = _ollama_answers(layout, pins, args.model, tasks, answers)
    else:
        asked = data
        if len(tasks) < every:
            asked = file("tasks.jsonl")
            asked.write_text("".join(json.dumps(x) + "\n" for x in tasks), encoding="utf-8")
        outputs = _torch_answers(layout, pins, args, asked, answers)
    print("checking the answers with Python, grep and sed")
    results = []
    for task in tasks:
        output = outputs.get(task["id"], "")
        answer, ok = score.right(task, output)
        results.append(
            {k: task[k] for k in ("id", "source", "task", "dialect")}
            | {"output": output, "answer": answer, "right": ok}
        )
    with file("results.jsonl").open("w", encoding="utf-8") as handle:
        for r in results:
            handle.write(json.dumps(r) + "\n")
    summary = score.summary(results) | {"model": label, "data": str(data), "data_sha256": fetch.sha256_file(data)}
    file("summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(score.table(summary))
    print(f"each answer: {file('results.jsonl').relative_to(layout.root)}")
    return 0


def _torch_answers(layout: Layout, pins: Pins, args: argparse.Namespace, data: Path, answers: Path) -> dict[str, str]:
    """Answers of the base model, or of the base model with a run's adapter, in PyTorch (greedy)."""
    adapter = None
    if args.run:
        adapter = layout.training / args.run / "adapter"
        if not (adapter / "adapter_config.json").is_file():
            raise SystemExit(f"run {args.run} has no adapter; see: satyrn train status")
    python, model = prepare(layout, pins)
    command = [str(python), "-P", str(ANSWERER), "--model", str(model), "--data", str(data), "--out", str(answers)]
    command += ["--threads", str(args.threads), *(["--adapter", str(adapter)] if adapter else [])]
    print(f"answering with {'the adapter of ' + args.run if args.run else 'the untrained model'} (greedy):")
    sys.stdout.flush()
    if subprocess.run(command, env=env(layout), check=False).returncode:
        raise SystemExit("answering failed; see the lines above")
    return {e["id"]: e["output"] for e in map(json.loads, answers.read_text(encoding="utf-8").splitlines())}


def _ollama_answers(layout: Layout, pins: Pins, model: str, tasks: list[dict], answers: Path) -> dict[str, str]:
    """Answers from a model in the project's Ollama: temperature 0, so they are repeatable."""
    outputs = {}
    with ollama.running(layout, pins), answers.open("w", encoding="utf-8") as handle:
        for i, task in enumerate(tasks, 1):
            body = {
                "model": model,
                "messages": [task["messages"][0]],
                "stream": False,
                "options": {"temperature": 0, "seed": 0, "num_predict": 512},
            }
            output = ollama.api(pins, "/api/chat", body, timeout=1800)["message"]["content"]
            outputs[task["id"]] = output
            handle.write(json.dumps({"id": task["id"], "output": output}) + "\n")
            if i % 10 == 0 or i == len(tasks):
                print(f"  answered {i}/{len(tasks)}", flush=True)
    return outputs
