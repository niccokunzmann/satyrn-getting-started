# Train a model

Training changes a model's weights so that it learns from a [dataset](data.md). `satyrn train`
is the command for it. There are two kinds of training run:

| | Small training | Real training |
| --- | --- | --- |
| Where | this computer, on the CPU | a rented NVIDIA GPU, for example on [RunPod](https://www.runpod.io/) or [Molab](https://molab.marimo.io/) |
| Model | Qwen2.5-0.5B-Instruct (0.5 billion parameters) | the Satyrn base models, for example Qwen3.8-27B |
| Purpose | check that the dataset and the training work, see what training looks like | a model that is better at new Python and that you can use with `satyrn code` |
| Command | `satyrn train small` | not in `satyrn` yet; use satyrn-models' [tutorial](https://github.com/satyrn-ai/satyrn-models/blob/main/docs/trainer_tutorial.md) |

A GPU is not just faster for real training: satyrn-models' trainer
([Unsloth](https://unsloth.ai/)) runs only on NVIDIA GPUs, and a 27-billion-parameter model
needs about 54 GB of memory just for its weights. The small training uses plain
[PyTorch](https://pytorch.org/) on the CPU instead, so it runs on any computer with 8 GB of
free memory.

## Small training on this computer

Create the example dataset first, then train:

```bash
satyrn data cpython
satyrn train small
```

The first run downloads its tools (PyTorch for the CPU and the Hugging Face libraries, about
1 GB) and the model (1 GB) into `.runtime/train/`. The trained adapter is 35 MB. All of them are pinned with their SHA-256.

`satyrn train small` then

1. splits the dataset into pieces of 512 tokens and keeps about one in ten back to test with
   (the *validation* set),
2. measures how well the untrained model predicts the validation pieces (the *validation loss*),
3. trains a [LoRA adapter](https://huggingface.co/docs/peft/main/en/conceptual_guides/lora):
   small extra weights next to the model's own, the same method satyrn-models uses,
4. measures the validation loss again every quarter of the run and at the end,
5. saves the adapter to `training/<run>/adapter/`.

While it trains, it shows its progress, the time it still needs and the loss:

```text
step 100/200   50%  loss 2.012  9.5 s/step  elapsed 0:16:50  remaining ~0:19:35
```

The loss tells you how badly the model predicted the next word of the text; it should go down.
If the validation loss goes down as well, the model has learned something general about the
documents and not only memorized the pieces it trained on.

At the end it prints the result:

```text
validation loss 2.145 -> 1.930 after 200 steps (0:36:03)
adapter: training/20261124-small/adapter
```

A whole run takes about 35 minutes on a laptop CPU (Intel i7-13700H). This is a real run with
the defaults on the example dataset:

| After step | 0 | 50 | 100 | 150 | 200 |
| --- | --- | --- | --- | --- | --- |
| Validation loss | 2.145 | 2.009 | 1.963 | 1.937 | 1.930 |

200 steps read 0.16 of the dataset, so this shows that the training works, not a finished model.

### Use the trained model with satyrn code

At the end, `satyrn train small` makes the trained model ready for `satyrn code`: it adds the
adapter to the model's own weights and imports the result into the project's Ollama as
`trained:<run>`. Then:

```bash
satyrn code ~/ai-code -m trained:20261124-small   # use it once
satyrn use trained:20261124-small                 # or make it your default
satyrn models                                     # it is listed with the prepared models
```

Tab completion knows the trained models too. `satyrn train export` does the same step for an
earlier run, or again after you deleted the model:

```bash
satyrn train export                    # the newest run with an adapter
satyrn train export 20261124-small     # a named run
```

It needs `satyrn setup` (for Ollama) and starts a temporary model server if none is running,
like `satyrn pull`. In Ollama the model takes 1 GB; the adapter in `training/<run>/adapter/`
stays as it is. Remove the model again with `satyrn ollama rm trained:<run>`.

How it is made:

1. the adapter is merged into a copy of the pinned base model (`merge_and_unload` of peft),
2. llama.cpp's converter, at a commit pinned in `pins.toml`, turns the merged weights into a
   GGUF file with 16-bit weights, the format Ollama runs,
3. Ollama imports the file with the chat template of Qwen2.5 in
   `config/train/qwen2.5.template`, which includes tool calls,
4. the export checks that Ollama reports the model as able to call tools; `satyrn code` needs
   that.

The intermediate files in `.runtime/train/export/` are deleted at the end.

```{warning}
The small model is for seeing the whole path work, from dataset to `satyrn code`. With half a
billion parameters it is far too small to work as a coding agent. In `satyrn check` it called
the `write` tool correctly and finished after a minute, but it wrote a wrong one-line program
to `/tmp/sqrt.py` instead of its working folder and then claimed to have run it. Asked what
PEP 750 adds, it answered in fluent English and wrongly (PEP 750 adds template strings): 200
steps over a sixth of the dataset do not teach it the new Python. Real training of a large
model is what makes a model that is better at new Python.
```

### Train the same model further

A trained model can be used and then trained again. `--continue` starts a new run from the
adapter of an earlier one instead of from an untrained adapter:

```bash
satyrn train small --continue 20261124-small
```

The new run

- takes the dataset, LoRA rank and seed of the run it continues, so the validation pieces are
  the same and the losses compare,
- trains on the pieces the earlier runs have not seen yet: the first run used pieces 1–200,
  the second uses 201–400, and so on; after the whole dataset it starts again from the first,
- has a learning rate schedule of its own (warm-up, then down to zero),
- is a run of its own in `training/<run>/`, and at the end becomes the model `trained:<run>`.
  The earlier run and its model stay as they are, so you can compare the two in `satyrn code`.

`satyrn train status` shows which run a run continues and how many steps the model has had in
all.

### Is more training better?

Measured with the example dataset: the first run of 200 steps, then two more rounds of 200
with `--continue`, each on pieces the model had not seen yet:

| Steps in all | 0 | 200 | 400 | 600 |
| --- | --- | --- | --- | --- |
| Validation loss | 2.145 | 1.930 | 1.876 | 1.830 |
| Gain of the round | | 0.215 | 0.054 | 0.046 |
| Training loss, mean of the round | | 2.002 | 1.924 | 1.892 |

- **More training still helps here:** the validation loss falls in every round, on pieces the
  model never trained on, so it is learning about the documents and not memorizing.
- **Each round brings less.** The first 200 steps did four times as much as each of the next
  two. A model learns the general form of the text (Markdown, the language of the Python docs)
  first and the content slowly.
- **The whole dataset is about six rounds.** 600 steps used half of the 1213 training pieces,
  each once. After that the pieces repeat. Then watch the validation loss: when it stops falling
  or rises while the training loss keeps falling, the model memorizes the pieces, and more
  training makes it worse (*overfitting*). Stop there and use the run with the lowest
  validation loss.
- **A lower loss is not yet knowledge you can ask for.** Asked what PEP 750 adds or which
  prefix template strings have, all three models answered fluently and wrongly. This training
  only teaches the model to continue documents; answering questions about them is what
  satyrn-models' next stages (SFT on questions and answers, then RL) are for, with a much
  larger model.
- **It does not make the model a coding agent.** In `satyrn check`, the model after 200 steps
  made one real tool call (and wrote a wrong program); the model after 600 steps typed its tool
  call into the answer as text and wrote on until the time limit. A model of half a billion
  parameters is too small for agent work, however long it trains on documents, and training on
  documents makes its tool calls worse; see the next section.

On this computer one round takes 35–47 minutes, a whole pass over the dataset about four hours.

### Was the untrained model just as weak?

Was the small model weak at tool calls from the start, or did the training make it weaker? To
compare, `satyrn train export --base` imports the untrained Qwen2.5-0.5B-Instruct into Ollama
as `untrained:qwen2.5-0.5b`, the same way as the trained models: the same converter, 16-bit
weights, chat template and sampling settings. Only the weights differ.

```bash
satyrn train export --base
python3.14 experiments/small_models.py --seeds 20
```

`experiments/small_models.py` asks every model the same short requests through Ollama, each
with seeds 1 to 20, so the run repeats exactly. Two requests need pi's `write` tool, the others
are plain questions. A program checks every answer:

| Request | Right when |
| --- | --- |
| hello.py: “Create the file hello.py that prints Hello, World!” | a `write` call for `hello.py` with `Hello, World!` in it |
| notes.txt: “Write the text 'buy milk' into the file notes.txt.” | a `write` call for `notes.txt` with `buy milk` in it |
| 17 + 25, answer with the number only | `42` |
| The capital of Japan, in one word | `Tokyo` |
| A Python function `is_even(n)` | the code parses and tests the remainder of 2 |
| What does PEP 750 add? | “template string” |
| Which prefix do template strings have? | `t` |

Right answers of 20:

| Model | hello.py | notes.txt | 17 + 25 | capital | is_even | PEP 750 | prefix |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| untrained | **12** (8 empty) | 20 | 20 | 20 | 20 | 0 | 0 |
| 200 steps (`20261124-small`) | **14** (5 empty, 1 code) | 20 | 20 | 20 | 20 | 0 | 0 |
| 400 steps (`20261125-round2`) | **3** (13 code, 4 typed) | 20 | 20 | 20 | 20 | 0 | 0 |
| 600 steps (`20261125-round3`) | **1** (3 code, 16 typed) | 20 | 20 | 20 | 20 | 0 | 0 |
| regex model (`20261126-regex`) | **0** (17 code, 3 typed) | **0** (20 code) | 20 | 20 | 20 | 0 | 0 |

*Empty*: the reply is empty. Asked for the raw text, the untrained model wrote a tool call with
`"print('Hello, World!\')"` in it; `\'` is not valid JSON, so Ollama cannot read the call
and drops it. *Code*: the model writes the program into its reply instead of calling the tool.
*Typed*: the tool call is in the reply as text (JSON or XML), which does nothing.

- **The untrained model was not better at chatting.** Simple questions and the small function
  were right every time, with every model, before and after training.
- **It was better at tool calls than the longer-trained models.** The untrained model and the
  model after 200 steps tried to call the tool every time and called it right in 12 and 14 of
  20 requests. After 400 and 600 steps they hardly call it any more: they write the code into
  the reply, or type the call as text. Training on documents teaches the model to write text,
  and tool calls are not part of that text.
- **The regex model never calls a tool.** It trained on questions answered with a bare regex, so
  it answers everything with bare code. It is a model for one task, used without tools (see
  [Train a regex model](#train-a-regex-model)).
- **No model knew PEP 750**, before or after training on the Python 3.15 documents (see
  [Is more training better?](#is-more-training-better)).
- **In `satyrn check`** the untrained model ended after 37 s with an empty answer and no file,
  like the empty hello.py replies. The model after 200 steps made one real tool call (a wrong
  program), the model after 600 steps typed its call as text until the time limit.

So the small model was weak at tool calls from the start, and training on documents made it
weaker. A model that is to keep calling tools needs tool calls in its training data, as
satyrn-models' later stages (SFT and RL on agent conversations) have.

### Train a regex model

The documents of Python are too much for a small model on a CPU. A regex is a small language
instead, and every answer can be checked. The [regex tasks](data.md#regex-tasks) train the same
small model to write regexes for Python, grep and sed:

```bash
satyrn data regex
satyrn train test --base                       # the untrained model, as a baseline
satyrn train small --data datasets/regex/train.jsonl --steps 800 --lr 2e-4 --name 20261126-regex
satyrn train test 20261126-regex               # the same test with the trained adapter
```

For a dataset of questions and answers (rows with `messages`), `satyrn train small` fine-tunes
instead of continuing pretraining:

- each row becomes a chat in Qwen's format, exactly the text Ollama sends to the model, without
  a system message;
- the loss counts only the answer, not the question: the model learns to answer, not to write
  questions;
- several short rows are packed into one piece of up to 512 tokens; a step trains on one piece,
  about five tasks.

`satyrn train test` lets a model answer every task of `datasets/regex/test.jsonl` (648 tasks,
none of whose regexes is in the training split), always with the most likely next word, so the
result is repeatable. The answer is taken out of its text the same way for every model (the
first line or the inside of a code block, without quotes, backticks or a `grep -E '…'` around
it), and it counts as right when it passes the task's tests: any regex that matches what it
should and nothing else, not only the one in the dataset. It prints the share of right answers,
by dialect, kind of task and source, and keeps each answer in `training/tests/`.

| Command | Model |
| --- | --- |
| `satyrn train test RUN` | the base model with the adapter of a training run |
| `satyrn train test --base` | the untrained Qwen2.5-0.5B-Instruct |
| `satyrn train test --model NAME` | a model in the project's Ollama, for example `gpt-oss:20b` or `trained:<run>` |

`--limit N` takes N tasks spread evenly over the file, for a quick look.

#### Before and after

A real run with the commands above: 800 steps of 2e-4 took 1:56 on the laptop CPU and read
about a quarter of the training tasks (0.23 passes). The validation loss fell steadily:

| After step | 0 | 200 | 400 | 600 | 800 |
| --- | --- | --- | --- | --- | --- |
| Validation loss | 1.439 | 0.713 | 0.579 | 0.458 | 0.417 |

On the 648 test tasks the trained model writes a right regex **five times as often** as the
untrained one:

| Right answers | Untrained | Trained (800 steps) |
| --- | ---: | ---: |
| **All 648 tasks** | **40 (6 %)** | **200 (31 %)** |
| Python (316) | 19 | 98 |
| `grep -E` (185) | 13 | 58 |
| `grep` (127) | 2 | 35 |
| `sed -E` (10) | 3 | 6 |
| `sed` (10) | 3 | 3 |
| from a description (254) | 16 | 94 |
| from a description and examples (229) | 14 | 74 |
| from examples only (100) | 3 | 10 |
| fix a wrong regex (16) | 0 | 5 |
| translate between dialects (29) | 1 | 8 |
| sed substitution (20) | 6 | 9 |

- **It learned the dialects.** The untrained model wrote `\d`, `\w` or lookaheads in 69 of 127
  basic `grep` answers, which grep does not know: 2 of them were right. The trained model writes
  `[0-9]`, `[[:alnum:]_]` and `\{3\}` (4 answers still have `\d` or `\w`) and gets 35 right.
- **It learned the form of the answer:** only the regex. 77 answers of the untrained model had
  `re.compile(…)`, `import re` or an explanation around it, none of the trained model's.
- **It is right in its own way.** Of the 200 right answers, 94 differ from the regex in the
  dataset, for example `[A-Za-z]` for `[a-zA-Z]` or a different grouping. They count, because
  they pass the tests.
- **Its mistakes are real mistakes,** not format: a class where alternatives were meant
  (`^[Jan|Feb|…]$` instead of `^(Jan|Feb|…)$`), a missing space (`\d{4}(?:\d{2}){3}` for card
  numbers), half of a long description. It is best on the kinds of regex it trained most on
  (this project's concepts, 49 %) and weakest on people's long descriptions from StructuredRegex
  (21 %), on real-world regexes from Lingua Franca (17 %) and on finding a regex from examples
  alone (10 %).
- **The sed rows are few** (10 of each dialect in the test split), too few to say more than that
  `sed -E` went from 3 to 6.
- 14 tasks that the untrained model got right are now wrong; 174 are newly right.

The model in Ollama (`trained:20261126-regex`, 16-bit GGUF) answers like the adapter in
PyTorch: on 48 tasks spread over the test set (`--limit 48`) the adapter got 15 right and the
Ollama model 14, and 34 of the 48 answers are the same character for character (the two compute
with slightly different rounding).

For comparison, `gpt-oss:20b`, the default model of `satyrn code`, on the same 48 tasks:

| Model | Right of 48 | Time per task |
| --- | ---: | ---: |
| Qwen2.5-0.5B untrained | 2 | 2 s |
| Qwen2.5-0.5B trained (800 steps) | 15 | 2 s |
| gpt-oss:20b | 18 | 5 min |

The 18 understate gpt-oss: `satyrn train test` lets a model write at most 512 tokens, and gpt-oss
thinks before it answers. For 27 of the 48 tasks it gave no answer within that limit; of the 21
answers it gave, 18 were right. It is better at regexes than the small model, but on this CPU it
took four hours for 48 tasks, the small model under two minutes.

This is a quarter of a pass. The validation loss was still falling, so more steps with
`--continue` are likely to help; `satyrn train test` shows whether they do.

### Watch a running training

From another terminal:

```bash
satyrn train status
```

It shows the state of the newest run: running, finished or failed, the step, the loss and the
time remaining. Every run keeps its files in `training/<run>/`:

| File | Content |
| --- | --- |
| `train.log` | everything the run printed |
| `metrics.jsonl` | one line per step: loss, learning rate, seconds per step; one line per validation |
| `status.json` | the latest state, which `satyrn train status` reads |
| `adapter/` | the trained LoRA weights |

### When something goes wrong

The training stops with an error instead of carrying on with a broken model:

- when the loss is not a number (`nan` or `inf`), the usual sign that training has diverged
  (try a lower `--lr`),
- when the dataset is missing or empty,
- when the run is interrupted with {kbd}`Ctrl+C`; the state becomes `stopped`.

`status.json` and `train.log` then say what happened.

### Options

| Option | Default | Meaning |
| --- | --- | --- |
| `--data FILE` | `datasets/python3.15/cpt.jsonl` | the dataset to train on |
| `--steps N` | 200 | number of training steps, one 512-token piece each |
| `--lr RATE` | 1e-4 | learning rate, as satyrn-models uses for this stage |
| `--rank R` | 16 | LoRA rank: more extra weights with a higher rank |
| `--name NAME` | date and time + `small` | name of the run folder in `training/` |
| `--threads N` | two thirds of the CPUs | CPU threads for PyTorch; see [Speed](#speed) |
| `--continue RUN` | | train the model of an earlier run further; see [Train the same model further](#train-the-same-model-further) |

The data order and the starting weights of the adapter come from a fixed seed, so a run is
repeatable: a second run from scratch gave the same validation losses to the last digit, the
same adapter and the same model in Ollama, byte for byte (the same SHA-256). Its numbers can
still differ slightly on another computer or with another `--threads`.

### Speed

PyTorch's threads wait for each other at every step, so a single busy CPU holds all of them up.
Using every CPU is therefore the slowest choice. Measured on the development machine
(13 CPUs, Intel i7-13700H), one step of 512 tokens:

| Threads | 4 | 6 | 8 | 12 | 13 (all) |
| --- | --- | --- | --- | --- | --- |
| Seconds per step | 13.8 | 10.1 | **9.2** | 9.8 | 17.9 |

The default, two thirds of the CPUs, is 8 there. Leave the computer to itself while it trains:
other work, such as building a dataset at the same time, made steps two to three times slower.

## Real training on a GPU

Real training is the next step and not part of `satyrn` yet. Until it is, train with
satyrn-models directly, following its
[tutorial](https://github.com/satyrn-ai/satyrn-models/blob/main/docs/trainer_tutorial.md) on a
rented GPU. The dataset that `satyrn data cpython` creates has the same path and format as the
one in satyrn-models (`datasets/python3.15/cpt.jsonl`), so you can copy it there. The trained
model is exported as a 4-bit GGUF file, which Ollama can run.
