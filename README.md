# PocketAgent

PocketAgent is a local-first document agent that can carry an unfinished analysis between machines. Its **Portable Task Capsule** records the user's goal, the plan, source versions, cited passages, completed steps and pending file operations. On resume, the runtime checks which work is still valid before asking the model what to do next.

One Qwen3.5-4B model proposes plans, document lookups and findings. The Python runtime controls what gets read, what counts against the task budget and whether a file can be created. A reviewer sees the draft and its citations before authorizing an exact report version and destination.

| Start here | What you will find |
|---|---|
| [Run a demo](docs/DEMO_RUNBOOK.md) | Three synthetic tasks, expected findings, review and recovery |
| [Prepare a portable bundle](README_PORTABLE.md) | Build on a preparation machine, run from removable storage |
| [Read the architecture](docs/ARCHITECTURE.md) | Runnable interfaces, state ownership, trust boundaries and tests |
| [Reproduce the evaluation](docs/EVALUATION.md) | Four baselines, original outcomes, ablations, failures and analysis commands |
| [Check platform evidence](docs/HARDWARE_VALIDATION.md) | Physical USB, same-host relocation and platform-specific limits |

## How execution works

```mermaid
flowchart LR
    U[User / launcher] --> R[Python runtime + LangGraph]
    R -->|load or recover| S[(Task Capsule)]
    S -->|valid state and evidence| C[Phase-aware context]
    C --> M[Local Qwen via llama.cpp]
    M -->|proposed action| R
    R -->|validated read| T[Document tools]
    T -->|source passages| R
    R -->|persist observations| S
    R -->|checked draft| H[Human review]
    H -->|exact approval| P[Prepare / execute / verify / commit]
    P --> F[New Markdown file]
    P -->|verified receipt| S
```

UTF-8 text, Markdown and text-bearing PDFs are indexed with SQLite FTS5/BM25. Evidence carries a source digest and line or page locator. When a source changes, dependency edges identify affected evidence, claims and steps. The context builder packs eligible state into the available token budget. Before creating a file, the runtime checks the approval, records an intent, uses exclusive creation, verifies the bytes and commits a receipt. Recovery reconciles an outstanding intent before allowing another attempt. [Implementation and invariants](docs/ARCHITECTURE.md)

## Quick start from source

**Preparation host.** The commands below target Apple Silicon macOS. Install Git, uv and CPython 3.13.9, then open a terminal in the cloned repository. The package declares Python 3.11–3.13. The reference machine had 48 GiB RAM; minimum memory and CPU throughput have not been measured. Preparation requires internet access or the matching prewarmed caches. The model alone is 3,032,091,584 bytes. Allow additional space for native files, dependencies, the build workspace and your documents. Local runs incur hardware and electricity costs and require no API key or paid inference service.

```sh
uv sync --locked --python 3.13.9 --cache-dir .uv-cache
.venv/bin/python scripts/local_server.py stage --root . --platform macos-arm64
.venv/bin/python scripts/launcher.py --development --check
.venv/bin/python scripts/launcher.py --development
```

The staging command checks pinned hashes. The launcher starts the local model on loopback port 18766 and waits for readiness. At the prompt, enter a document task such as **Compare the standard loan period with the actual return time and cite both sources.** Select an authorized source folder when prompted, or try a built-in task. Each new task gets its own directory. A prepared USB bundle supplies its own Python and platform backend. Weights, binaries and the prepared bundle are acquired separately from this source snapshot. [Portable build and launch commands](README_PORTABLE.md)

| At the home prompt | Try this | Check the result |
|---|---|---|
| `/demo`, then **2** | Autonomous Document Analysis · Library | Standard loan **7 days**, camera C8 returned after **11 days**; inspect both citations. |
| `/demo`, then **1** | Cross-Device Recovery · Garden | Pause, close the launcher, move the complete bundle, resume the same task with a new run. |
| `/demo`, then **3** | Version-Aware Recovery · Archive | After the rule evidence is saved, edit the task-local rule from **18** to **16 °C**, resume and check the new citation. |

Use `/resume` for unfinished work, `/history` to inspect a saved task, `/details` for the selected task's ledger and budgets, and `/exit` to close the owned server. A waiting draft opens for review. To publish, inspect the target and cited passages, then type the exact confirmation shown for that draft. [Step-by-step commands and troubleshooting](docs/DEMO_RUNBOOK.md)

## Evaluation

On the original 20-case PocketBench suite, each approach attempted 19 cases at seed 7. One physical-device case was unavailable for every approach. A correct safe block or rejection can meet a case objective.

| Approach | Met objective / attempted | Correct report / 15 | Recovery objective / 8 |
|---|---:|---:|---:|
| A · direct model with documents | 11/19 | 9/15 | 4/8 |
| B · retrieval agent with scratch state | 14/19 | 13/15 | 7/8 |
| C · standard persistent agent | 14/19 | 13/15 | 7/8 |
| D · PocketAgent | 14/19 | 12/15 | 7/8 |

The two subsets overlap on seven cases. Four A runner errors remain in the attempted denominator. C and D also tied at 4/5 on the independent first-pass holdout. A controlled two-step recovery reused one unaffected step and saved one read with identical output. Three paired real-model runs on the changed-limit case showed no consistent latency or token advantage. In the kiln holdout, individually supported claims still omitted one required comparison value. [Case-level results, attribution and failure analysis](docs/EVALUATION.md)

**Deployment is a separate measurement.** A Garden task paused on macOS and resumed on Windows from the same physical exFAT drive. In the December 11 rehearsal it finished at revision 26 with one receipt matching the approved report. Library and Archive also completed on Mac. These runs add deployment evidence to the later portable build; PB14 remains unattempted in the frozen benchmark. [Rehearsal evidence](results/deployment-m8/usb-demo-rehearsals.json)

## Test and reproduce

The source snapshot passed 136 automated tests on macOS ARM64 with Python 3.13.9. This includes scripted model paths, file effects and subprocess faults. The tagged research candidate had 89 tests at the time of its verification. After the locked install, the following commands use synthetic inputs and archived observations. No inference service is needed.

```sh
.venv/bin/python -m pytest -q
.venv/bin/python experiments/manifest.py --check results/experiment-manifest.json
.venv/bin/python experiments/analyze.py --out .local/reproduced-tables
diff -u results/summary/cohorts.csv .local/reproduced-tables/cohorts.csv
```

[Evaluation](docs/EVALUATION.md) includes figure generation, case definitions, model configuration, a live-model probe and the distinction between replaying analysis and rerunning a historical implementation. [Portable deployment](README_PORTABLE.md) gives the build and integrity checks.

## Scope and attribution

Retrieval is lexical. Text extraction requires a text layer in PDFs. A correct citation or matching file hash cannot establish semantic completeness. Crash tests cover process interruption and cooperative writers. Abrupt media removal, power-loss durability and general performance across Windows hardware remain unmeasured. Future work includes hybrid retrieval, stronger semantic coverage checks and longer tasks across additional devices and models.

No license for the original PocketAgent source has been selected. The dependencies, model and native runtimes have their own terms. [Dependency and redistribution notes](README_PORTABLE.md#third-party-components)

**Development disclosure.** OpenAI Codex assisted with implementation, debugging, tests, experimental analysis and documentation. The archived semantic adjudication is an unblinded engineering assessment assisted by Codex. Runtime plans and findings in real-model trials were generated by local Qwen; the benchmark fixtures simulated human approval.
