# Credits

## Satyrn AI

This project builds on [Satyrn AI](https://satyrn.ai/), “AI Our Way”: “a human-centric home for
Python developers to do AI Our Way”. The idea of running a coding agent on your own computer,
the `satyrn` name, the fine-tuning pipeline that `satyrn train` follows and the engine behind
[`satyrn-codegen`](satyrn-engine.md) come from the Satyrn projects. [The Satyrn
projects](projects.md) lists their repositories and what this project uses from each.

## Built with

`satyrn` downloads these in pinned, checksum-verified versions (see
[Reproducibility](reproducibility.md)); nothing is installed system-wide.

| Project | What it does here |
| --- | --- |
| [Ollama](https://ollama.com) | Serves the models on your computer. |
| [pi](https://pi.dev) | Coding agent that `satyrn code` starts by default. |
| [Open Interpreter](https://github.com/openinterpreter/openinterpreter) | The other coding agent. |
| [Node.js](https://nodejs.org) | Runs pi. |
| [gpt-oss](https://openai.com/index/introducing-gpt-oss/) | `gpt-oss:20b`, the default model. |
| [Qwen](https://github.com/QwenLM) | Qwen3 models to compare in [Choose a model](models.md); Qwen2.5-0.5B-Instruct for [training](train.md). |
| [PyTorch](https://pytorch.org), [Transformers](https://github.com/huggingface/transformers), [PEFT](https://github.com/huggingface/peft) | `satyrn train small`. |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | Its converter turns a trained model into a GGUF file for Ollama. |

## Data

`satyrn data` builds its datasets from these sources. [Create a dataset](data.md) lists each one
with its license and the commit it is pinned to.

- The [CPython documentation](https://github.com/python/cpython) and the
  [PEPs](https://github.com/python/peps).
- [StructuredRegex](https://github.com/xiye17/StructuredRegex) (Ye et al. 2020),
  [NL-RX-Turk and KB13](https://github.com/nicholaslocascio/deep-regex) (Locascio et al. 2016)
  and [Lingua Franca](https://github.com/davisjam/LinguaFranca-FSE19) (Davis et al. 2019), for
  the [regex tasks](data.md#regex-tasks).

## This site

Made with [Sphinx](https://www.sphinx-doc.org), [MyST](https://myst-parser.readthedocs.io) and
the [Furo](https://github.com/pradyunsg/furo) theme.
