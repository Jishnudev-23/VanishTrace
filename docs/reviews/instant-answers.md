# Review: instant answers and the exe check

## Why
On this PC (6 GB RAM, no usable graphics card) llama3.2:3b needed 137 to 141 s for "What should
I remove first?", called medium risks "high" and showed a tool name to the user.

## What it does (`backend/assistant/instant.py`)
- Answers a fixed set of whole questions from the database, before any model is asked: what to
  do first, highest risk, explain finding N, what was found, Vanish or Full Erase, and how to
  reset a device.
- Strict matching: extra words send the question to the model.
- Works without Ollama. With the cloud model switched on, these questions send nothing.
- Each answer is labelled "no AI used" and has an "Ask the model instead" link (`ask_model`).
- Uses stored scores and reasons, leaves out erased and "not mine" findings, and labels test data.

## Limits kept
- Read only. Suggestions go through `tools.propose_action` and execute nothing.
- Findings of a consenting target get no erase suggestion.
- Scanned text is shortened, stripped of formatting and shown as text only.
- Audited as `assistant_instant_answer` with the kind of question, not its text.

## Tests
`tests/test_instant_answers.py`. The older assistant tests now send `ask_model`, because they
test how a hostile or wrong model is contained.

## Packaged app
`tools/check_desktop.ps1` and `docs/exe-test.md` test the exe on a VM. The exe itself has not
been run yet: Smart App Control blocks it on the development PC.
