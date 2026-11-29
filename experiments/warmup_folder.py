#!/usr/bin/env python3
"""Does a warm-up in one folder help pi in another folder?

    satyrn start
    python3.14 experiments/warmup_folder.py [--model gpt-oss:20b] [--system-prompt FILE]
    satyrn stop

`satyrn code` warms up in the folder the conversation opens in. A warm-up at `satyrn start` would
have to use another folder, and pi names the working folder in its system prompt, before the
tool definitions. Ollama reuses its cache only up to the first token that differs, so this
measures what is read when pi asks "Reply with OK." in:

1. folder A, with the model freshly loaded (nothing cached): the whole context,
2. folder B, after A: what a warm-up at `satyrn start` would leave to read,
3. folder B again: what is left after a warm-up in the same folder (as `satyrn code` does).

Needs a server started with `satyrn start` (the timings come from its log, .runtime/ollama.log).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from satyrn_local import bench, ollama, piagent  # noqa: E402
from satyrn_local.layout import Layout, Pins  # noqa: E402


def ask(layout: Layout, pins: Pins, model: str, folder: Path, system_prompt: str | None) -> dict:
    """pi answers the warm-up prompt once in ``folder``; returns what Ollama read and how long it took."""
    args = ["--print", "--no-session", "--model", piagent.model_ref(model)]
    if system_prompt:
        args += ["--system-prompt", system_prompt]
    offset = layout.logfile.stat().st_size
    began = time.monotonic()
    subprocess.run(
        piagent.command(layout, [*args, bench.WARMUP_PROMPT]),
        env=piagent.env(layout, pins),
        cwd=folder,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
    )
    seconds = time.monotonic() - began
    with layout.logfile.open(encoding="utf-8", errors="replace") as log:
        log.seek(offset)
        first = ollama.request_timings(log.read())[0]
    return {"seconds": seconds, "read_tokens": first["read_tokens"], "read_s": first["read_s"]}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--model", default="gpt-oss:20b")
    p.add_argument("--system-prompt", type=Path, help="another system prompt instead of config/context/pi.md")
    args = p.parse_args()
    layout = Layout(ROOT)
    pins = Pins.load(layout.pins_file)
    if not ollama.is_up(pins):
        raise SystemExit("start the server first: satyrn start")
    system_prompt = args.system_prompt.read_text(encoding="utf-8") if args.system_prompt else None
    piagent.write_config(layout, pins)
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        if args.model in ollama.loaded_models(pins):
            ollama.unload(pins, args.model)  # nothing left in the cache
        print(f"loading {args.model}: {ollama.load(pins, args.model):.0f}s", flush=True)
        steps = [("folder A, nothing cached", Path(a)), ("folder B, after A", Path(b)), ("folder B again", Path(b))]
        print("\n| Step | Read (tokens) | Read (s) | Whole warm-up (s) |\n| --- | ---: | ---: | ---: |")
        for label, folder in steps:
            r = ask(layout, pins, args.model, folder, system_prompt)
            print(f"| {label} | {r['read_tokens']} | {r['read_s']:.1f} | {r['seconds']:.1f} |", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
