# Traceable CAD

**An explainable clinical interview prototype for panic-like episodes, including episodes that wake a patient from sleep.**

Traceable CAD asks follow-up questions and produces a ranked differential, a conditional plan, and safety-net advice. Expand any reported item to trace it back to the patient's words, the finding, the rule, and the cited source claim.

## Quick start

Use Python 3.11 and run these commands from the repository root. The default mock extractor runs offline and needs no API key.

**Windows PowerShell**

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
powershell -ExecutionPolicy Bypass -File scripts/serve.ps1
```

**macOS or Linux**

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
sh scripts/serve.sh
```

Open [the interview UI](http://127.0.0.1:8000/). Use the preloaded case or enter your own with age and sex. Click **Start interview** and type the patient's answers. Expand **Why this question?** to inspect the selected action and the reasons alternatives ranked lower. The findings ledger updates after each answer.

For a scripted demo, activate the virtual environment and run the official sample case. Open the resulting `report.html` under `runs/`.

```sh
python -m cad --mock-llm --answers eval/vignettes/official_case.yaml
```

## How it works

```mermaid
flowchart TD
    A["Patient statement or answer"] --> B["Structured findings with patient quotes"]
    B --> C["Safety checks and evidence rules"]
    C --> D{"Which strategy picks the next action?<br/>S1 red flag · S2 must-not-miss key feature<br/>S3 separate top hypotheses · S4 confirm leader"}
    D -->|"Continue within the action limit"| E["Ask the next question"]
    E --> A
    D -->|"Stop"| F["Audit and render the report"]
```

1. **Extract findings.** The mock extractor or optional LLM maps English, Persian, or Finglish input to a closed vocabulary. Findings retain verbatim spans and distinguish present, absent, and unknown.
2. **Score illness scripts.** Each hypothesis has an illness script: a row of the feature x hypothesis matrix in `kb/scripts.yaml`. Each cell holds ordinal weights from -2 to +2 for each answer, plus its cited source. A hypothesis's belief score is the sum of its cells that fired, each traced to its cell and claim. History alone caps a hypothesis at +1, unless two independent history features or an exam or lab result support it. The engine also checks safety rules and gates, and builds the plan from the `next_steps` of differential hypotheses.
3. **Select the next action (hypothesis-driven).** Four ordered strategies choose each question, exam item, or lab, and each logs its name and a plain-language reason:
   - **S1** asks an unresolved red flag first.
   - **S2** tests a key feature of each must-not-miss hypothesis in play, most dangerous first.
   - **S3** asks the item that best separates the top 2-3 hypotheses, and logs the top three candidates with their separation scores.
   - **S4** confirms or excludes the leader with one indicated exam or lab.

   Follow-up questions become eligible only after their `requires` condition is met (`kb/features.yaml`). The interview stops when the leader is at least 2 points ahead and no must-not-miss hypothesis is untested, or after five actions.
4. **Audit and explain.** The engine checks each output item's trace and records why any item was dropped. The source viewer shows claim citations, locators, and available excerpts.

## Inspect and replay a run

| File | Contents |
| --- | --- |
| `report.html` | Differential, conditional plan, safety-net advice, uncertainty ledger, and expandable traces |
| `transcript.json` | Interview data and structured extractions for replay |
| `steps.jsonl` | Pipeline events, rule IDs, timings, and usage where applicable |
| `manifest.json` | Knowledge-base hash, model and engine details, stop reason, and report hash |

Replay a saved run with `python -m cad --replay path/to/transcript.json`. The [HTTP API docs](http://127.0.0.1:8000/docs) are available while the web server is running.

## Repository guide

| Path | Role |
| --- | --- |
| [cad/](cad/) | Engine, extraction, question selection, audit, CLI, and web API |
| [kb/](kb/) | YAML findings, features (one item per action), illness-script matrix (`scripts.yaml`), hypotheses, sources, rules, labs, and plans |
| [eval/](eval/) | Scripted vignettes and evaluation runner |
| [tests/](tests/) | Automated engine, knowledge-base, and API checks |
| [BUILD_SPEC_v3.md](BUILD_SPEC_v3.md) | Project specification and implementation phases |

```sh
python -m pytest -q
python scripts/kb_tools.py check
python eval/run_eval.py --mock-llm
```

For live extraction, run `python -m cad` to configure Anthropic or OpenRouter. Start the web UI with `powershell -ExecutionPolicy Bypass -File scripts/serve.ps1 -Llm` on Windows or `sh scripts/serve.sh --llm` on macOS or Linux. See [.env.example](.env.example) and [config.yaml](config.yaml) for settings.

## Project status

Traceable CAD is a competition prototype for demonstrations and evaluation. Knowledge-base entries pending physician review are tracked in [REVIEW_QUEUE.md](REVIEW_QUEUE.md) and, cell by cell for the illness-script matrix, in [REVIEW_MATRIX.md](REVIEW_MATRIX.md). Unresolved entries are listed in [PLACEHOLDERS.md](PLACEHOLDERS.md).
