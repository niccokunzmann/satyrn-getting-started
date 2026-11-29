"""Let the coding agent read its fixed context in advance, so the first answer comes sooner.

The agent answers "Reply with OK." once, in the background, as a session of its own; the user's
conversation sees nothing of it. Ollama keeps what it has read in its cache while the model
stays loaded, so the first real request reads only what differs (docs/speed.md).

`satyrn start` warms up in an empty folder of its own: the agent's context differs between
folders only in the folder's name near the end (and an AGENTS.md there), so `satyrn code` in any
folder later reads only those few tokens. `satyrn code` warms up once more in its own folder.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import agentconfig, bench, ollama, piagent, settings
from .layout import IS_WINDOWS, Layout, Pins

PROMPT = bench.WARMUP_PROMPT


def start(layout: Layout, pins: Pins, harness: str, model: str, folder: Path) -> None:
    """Start the warm-up in ``folder`` in the background; output goes to .runtime/warmup.log."""
    if harness == "pi":
        piagent.write_config(layout, pins)
        args = ["--print", "--no-session", "--model", piagent.model_ref(model), PROMPT]
        cmd, env, cwd = piagent.command(layout, args), piagent.env(layout, pins), folder
    else:
        agentconfig.write_catalog(layout, pins)
        cmd = [str(layout.interpreter_exe()), "exec", "--oss", "-m", model, "--skip-git-repo-check", "--ephemeral"]
        cmd, env, cwd = [*cmd, "-C", str(folder), PROMPT], bench.interpreter_env(layout, pins), None
    with (layout.runtime / "warmup.log").open("w", encoding="utf-8") as log:
        subprocess.Popen(
            cmd,
            env=env,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=not IS_WINDOWS,
        )


def start_server(layout: Layout, pins: Pins, *, warm: bool = True) -> None:
    """`satyrn start`: start Ollama, load the default model and, if it was not running, warm up."""
    if not ollama.start(layout, pins) or not warm:
        return
    model = settings.default_model(layout, pins)
    harness = settings.default_harness(layout)
    ready = settings.is_pulled(layout, model) and (
        piagent.is_installed(layout, pins) if harness == "pi" else layout.interpreter_exe().is_file()
    )
    if not ready:
        return
    folder = layout.runtime / "warmup"
    folder.mkdir(parents=True, exist_ok=True)
    start(layout, pins, harness, model, folder)
    print(f"{harness} reads its context once in the background, so the first answer comes sooner (--no-warmup: not)")
