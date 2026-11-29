# Generate code

The model works in one folder: it can read and write files there and run programs. Give it a
folder for this purpose, not your home directory. `satyrn code` creates the folder if needed.
If the model server is not running, it asks whether to start it.

`satyrn code` uses your default coding agent, pi unless you chose Open Interpreter (see
[Choose the coding agent](setup.md#choose-the-coding-agent)). Add `--open-interpreter` or `--pi`
to use the other one for a single session, for example `satyrn code ~/ai-code --open-interpreter`.

## Talk to it

```bash
satyrn code ~/ai-code
```

With pi, type your request right away; pi shows each file it reads or writes and each command
it runs. With Open Interpreter, the first time you use a folder, it asks whether you trust it, because settings
inside a folder can run code. Choose *1. Trust and continue* for a folder of your own; the answer
is remembered. Its screens still say "Codex" in places, as in that question and in the hint
*Ask Codex to do anything*: Open Interpreter is based on OpenAI's Codex CLI. `satyrn` asks it to
call itself Satyrn (`OPEN_INTERPRETER_PRODUCT_NAME`); version 0.0.60 does not support that yet,
and a change that adds it has been prepared for Open Interpreter. The header shows what
actually runs:

```text
>_ Open Interpreter (v0.0.60)
model:     ollama gpt-oss:20b
directory: /home/you/ai-code
```

The model has read the coding agent's context in advance, at `satyrn start` and again in the
background while you type your first request, so the first answer comes sooner (see
[Speed](speed.md); `--no-warmup` turns it off). Type a request and press {kbd}`Enter`. The interpreter shows each command the model runs and
its output, and may ask for your approval first. You can ask for changes in the same
conversation. {kbd}`Ctrl+C` leaves. Without a folder, `satyrn code` works in the current one.

## Example: hello world

A real session with Open Interpreter and `gpt-oss:20b` on a laptop CPU without GPU (Intel i7-13700H), recorded with
`docs/example/record.py`. The animation on the [front page](index.md) shows its important
moments; here is all of it as text, starting after `satyrn code ~/ai-code` and the trust
question:

```{literalinclude} example/hello-world.txt
:language: text
```

The model worked for 4 minutes 23 seconds, longer than [usual](models.md#benchmark), for two
reasons that Ollama's log shows: it was the first request after the model was loaded, so the
model read the whole context first, and the interactive interface sent a second request of its
own at the same moment, which the CPU worked on first. `codex resume` is wording inherited
from Codex; with satyrn, a session continues with `satyrn interpreter resume ID`.

The recording, with everything shown and its timing, is
{download}`hello-world.cast <example/hello-world.cast>` in
[asciicast](https://docs.asciinema.org/manual/asciicast/v2/) format; `asciinema play` replays it.
`uv run docs/example/record.py` records a new session (the model server must be running).

## One request, no conversation

```bash
satyrn code ~/ai-code -p "Write fizzbuzz.py that prints FizzBuzz for 1 to 15. Run it and tell me the output."
```

With `-p`, the model works on the request until it is done, prints its answer and exits. This
is handy in scripts; it is also how this project's tests and benchmarks drive the model. The
model may write files only in the folder (and in temporary folders).

Both forms accept `-m MODEL` to use another model than your default for this one time, for
example `-m qwen3.6:35b-a3b` or its number, `-m 2`. Only the models that `satyrn models` lists
can be used: Open Interpreter needs instructions and settings for each model, and those exist
only for the listed ones. See [Add a model that is not listed](models.md#add-a-model-that-is-not-listed).

## Write good requests

The model only knows what you tell it and what it finds in the folder.

- Name the file and the language: *Create `wordcount.py` that …* works better than *count words*.
- Say how to check the result: *… then run it on `README.md` and show the output.*
- For changes, point at the file: *In `wordcount.py`, ignore case when counting.*
- Keep each request to one step. Ask for the next change after you have seen the result.

The model is told to check its work by running it and to finish with a short summary of what
it changed. See [How it works](how-it-works.md) for everything it is told.

## Use the coding agents directly

`satyrn pi …` and `satyrn interpreter …` run the project's copies of pi and Open Interpreter with
the project's settings and pass every argument on, so all of their own options are available:

```bash
satyrn pi --help                                   # pi's own options
```


```bash
satyrn interpreter --oss -C ~/ai-code             # what `satyrn code ~/ai-code` runs
satyrn interpreter exec --help                     # its non-interactive mode
```

Their settings and history stay in `.runtime/pi-home` and `.runtime/interpreter-home`, so a pi
or Open Interpreter you may have installed before is not touched. `satyrn ollama …` does the same for
Ollama's command line, for example `satyrn ollama list`.

## Stop

```bash
satyrn stop
```

The model stays in memory for 30 minutes after its last request, then Ollama frees the memory
on its own. `stop` ends the server right away.
