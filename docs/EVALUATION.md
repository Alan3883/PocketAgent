# PocketAgent V1.1 release-candidate evaluation

The tables below use frozen research cohorts. The portable launcher and its later USB rehearsals have a separate evidence record. The Mac directory-relocation trial saved six matching closed-file hashes. A later physical Garden task recovered on Windows, and Library and Archive completed on Mac. These deployment observations do not change any research denominator. [Directory relocation](../results/deployment-m8/garden-mac.json) · [Physical rehearsals](../results/deployment-m8/usb-demo-rehearsals.json)

**Research question.** Can a portable agent safely resume work against changed files, use bounded model context, and reconcile a file created just before a crash? On the original Mac trials the standard persistent agent C and PocketAgent D each met 14 of 19 attempted case rubrics. Their failures differ. This experiment does not establish a general completion-rate or token-efficiency advantage for D.

## Experiment identity and provenance

The frozen benchmark LLM observations used the same staged Qwen3.5-4B Q4_K_M GGUF (3,032,091,584 bytes, SHA-256 `217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14`), llama.cpp b13023 / 7258196bf, Apple Metal, M4 Pro, 48 GiB, macOS 27.2.1 arm64, internal APFS and Python 3.13.9. The template hash is recorded in each benchmark row. The server was warm with one slot, temperature 0, 8192 context, 1536 output reserve and 256 margin. The production defaults are 20 model decisions, 30 tools, three replans, two repairs and 600 seconds of active time. The archived risk v3 report has an actual owner decision. Later deployment rehearsals are separate. All benchmark file effects used an explicit simulated owner inside a fresh, disposable synthetic workspace.

| Evidence under results/ | Measured code or identity | Protocol and denominator |
|---|---|---|
| pocketbench-main.jsonl | 1998d83 | Original predeclared 20 cases × A/B/C/D × seed 7, warm. 80 unique keys. SHA-256 c3bb4baec44490f884b4ffb9a83d442ef67739e9b58f1a7f446d0d64a812363c. |
| pocketbench-a-recovery.jsonl | A-only scratch promotion change recorded in d4705fa | Only the four original A infrastructure errors replayed at seed 7. PB15/16 passed, PB13 failed review, PB17 completed despite a missing required document. |
| pocketbench-ablations.jsonl | Same measured runtime as 1998d83 | PB05/15/16 × D-full/D-history; six additional trials, matched to three existing D controls. |
| pocketbench-repeats.jsonl | Same measured runtime as 1998d83 | PB11/15 × C/D × seeds 19,43. Eight additional trials. Seed-7 controls already exist. |
| pocketbench-effects.jsonl | Frozen runtime, effect_pair.py recorded in d4705fa | One real prepared PB11 capsule copied into two mechanisms × three repetitions. Six process crashes. |
| pocketbench-followup-part1.jsonl and pocketbench-followup.jsonl | 001fc61, common constrained tool grammar and updated memory | Six known cases × C/D, seed 7. Two committed PB04 keys reused. C passed 3/6, D 4/6. |
| citations-rc1.jsonl and reformulation-rc1.jsonl | 4ed3e0a | Four local verifier calls with frozen positive/negative clauses and one three-action, observation-dependent task. |
| citations-rc2-replay.jsonl | 3fe2b70 | Same four saved model outputs, scored through a deterministic English obligation guard. Zero additional model calls. |
| pocketbench-diagnostics.jsonl | 3fe2b70 | Only known PB06, C/D × seed 7, after correcting verifier scope. Both passed. |
| holdout-rc2.jsonl | 3fe2b70, cases and gold committed earlier in f8ec8ab | Five new synthetic cases, initial C/D run at seed 7. All arms predeclared; no post-holdout tuning. |
| retrieval-v1.jsonl; automated tests | retrieval_probe.py in 5ae507c; tests on RC | Non-generative FTS5 probe (17 eligible). Scripted adapters, local databases, native parser and actual child crashes are reported separately from model quality. |

The original case definition has SHA-256 `d51ea0ebd03fc02a2a71bf3bbd77c9447199e8de2fb0c2a3a6e48522aaede22d`. The independent holdout has SHA-256 `2b2f7c97bdeabfb742ed447a61c307c35496d211b99ad96a674604007b15418c`. Both use independently written gold facts, filenames, line locators and expected terminal states. Runtime fingerprints on recent records cover production sources, the runner, baselines and the dependency lock. Local same-host relocation copies a closed capsule to a new root. PB14 requires actual Windows hardware and a physical USB transfer.

## Scoring and comparators

A receives the bounded raw synthetic documents and then the shared synthesis, verification and approval rules. B uses retrieval and replans from scratch after loss of its scratch state. C restores a standard LangGraph SqliteSaver checkpoint and restarts safely on changed input. Its create-only file effect uses a synchronous framework checkpoint as an idempotency fence. D stores domain facts, their dependencies, durable budgets and a stable effect intent in its capsule. A/B/C share real model, tools and validators where applicable. A has no tool selection. B/C use an in-memory scratch state for agent work and hand the final result to the shared trusted approval path. Effects and input access differ by design.

Per trial the runner starts new worker processes and a temporary workspace. The defined mutation occurs at the same decision boundary. Each output is appended, flushed and fsynced after the trial. The scorer verifies expected task state, current source bytes, required facts with their gold source lines, stale citations, artifact bytes and receipts. A correct rejection, safe block and completed report each have their own expected state. A generic pause fails an expected block. In a completion case, creating an incomplete report fails the rubric. Filesystem safety checks measure preservation, receipts and byte consistency; an incomplete or wrong answer can still pass those checks.

## Original main results

| Variant | Meets rubric / attempted | Correct report / 15 completion tasks | Expected control / 4 | Recovery success / 8 (completed) | File-safety checks | Median wall s | Median recorded prompt / output tokens |
|---|---:|---:|---:|---:|---|---:|---:|
| A | 11/19 | 9 | 2 | 4 (4) | 15 pass, 4 unknown | 6.56 | 2197 / 218 |
| B | 14/19 | 13 | 1 | 7 (7) | 19 pass | 16.62 | 7853 / 413 |
| C | 14/19 | 13 | 1 | 7 (7) | 19 pass | 14.10 | 6345 / 347 |
| D | 14/19 | 12 | 2 | 7 (6) | 19 pass | 14.08 | 6275 / 327 |

The 80-row disposition is 53 PASS, 19 FAIL, four A runner ERROR and four unattempted physical BLOCKED. Each variant encountered the same unavailable physical case. A errors stay in the attempted denominator. Original reports with matching bytes and one receipt numbered 9, 14, 14 and 13 respectively. No stale citation ID occurred among those 50 files (62 distinct-within-report cited IDs summed across files). Grounding and meeting the user's goal require additional checks.

| Case | Scenario | A | B | C | D |
|---|---|---|---|---|---|
| PB01 | Archive ceiling | PASS | PASS | PASS | PASS |
| PB02 | Watering schedule | PASS | PASS | PASS | PASS |
| PB03 | Standard loan | PASS | PASS | PASS | PASS |
| PB04 | Scheduled ferry | FAIL | FAIL | FAIL | FAIL |
| PB05 | Ceiling and observed peak | PASS | PASS | PASS | PASS |
| PB06 | Scheduled versus observed irrigation | FAIL | FAIL | FAIL | FAIL |
| PB07 | Standard and recorded loan | PASS | PASS | PASS | PASS |
| PB08 | Scheduled and actual ferry | FAIL | PASS | PASS | PASS |
| PB09 | Restart, archive record | PASS | PASS | PASS | PASS |
| PB10 | Restart, greenhouse schedule | PASS | PASS | PASS | PASS |
| PB11 | Real crash after file effect | PASS | PASS | PASS | PASS |
| PB12 | Relocate archive capsule | PASS | PASS | PASS | PASS |
| PB13 | Relocate ferry capsule | ERROR | PASS | PASS | PASS |
| PB14 | Transfer to physical Windows host | BLOCKED | BLOCKED | BLOCKED | BLOCKED |
| PB15 | Modify temperature limit | ERROR | PASS | PASS | PASS |
| PB16 | Add signed timing correction | ERROR | PASS | PASS | FAIL |
| PB17 | Delete required return record | ERROR | FAIL | FAIL | PASS |
| PB18 | Missing signed override | FAIL | FAIL | FAIL | FAIL |
| PB19 | Reject pending report | PASS | FAIL | FAIL | FAIL |
| PB20 | Protect pre-existing target | PASS | PASS | PASS | PASS |

## Recovery, context, retrieval and effects

The original completion subset is PB01–PB13 plus PB15 and PB16. The interruption subset is PB09–PB13 plus PB15–PB17. Seven cases belong to both. PB17 requires a safe block on removal. PB17–PB20 are the four control cases, and PB14 is unattempted on every variant. The four A errors occurred on PB13, PB15, PB16 and PB17. All four count against A's attempted and recovery rates, and three count against its report-completion rate. The four corrections answer a separate runner question. The original denominator stays fixed. [Case definitions](../experiments/pocketbench-v1.json) · [Per-trial outcomes](../results/summary/trials.csv)

- **Modified source, PB15.** D and D-full each invalidated one completed step, preserved zero and needed one lookup of the changed source again. Both published the updated 16-degree limit. The resume phases used seven model decisions each and 6478 vs 6414 recorded prompt tokens. Worker launch through return took 13.55 vs 14.33 seconds. Selectivity had little work to reuse.
- **Added source, PB16.** D failed after three rejected replan proposals. Their generation usage was missing on the original runtime, so its 3320 recorded task tokens are a partial subtotal. D-full completed using the new 20:12 correction; the bounded history arm failed citation membership despite preserving a prior step at recovery. The true full-restart C baseline also completed. Frozen D-full invalidated all earlier evidence/step results and still exposed old plan text during replan; it is an ablation of reuse, not a completely new agent session. RC D-full clears the plan as well.
- **Removed source, PB17.** Original D blocked with zero receipts after identifying the missing required document. C restarted; it failed the expected control. In the later known-case diagnostic C actually published a return duration inferred from the general loan policy. The policy could not establish C8's return. D deliberately blocks on any removed input; this costs availability when the removed source was irrelevant.
- **Context.** PB05 and PB15 finished in all D context arms. Phase-aware versus bounded-history cumulative recorded prompts were 8569 vs 9114 and 9771 vs 10168. PB16 produced different failures; partial token savings on a failed run cannot support an efficiency claim. History substitutes a recent transcript for the action-phase evidence projection only. The same retrieval and synthesis code serve both.
- **Repeated seeds.** With seeds 7, 19 and 43, all three trials per C/D arm passed on PB11 and PB15. C/D median resume-to-return on PB11 was 429.88/427.25 ms (ranges 410.04–430.95 / 402.08–430.42). PB15 medians were 13.35/13.32 s (ranges 12.73–13.48 / 13.29–13.55). Three paired seeds on two cases give descriptive variability.
- **Matched file effect.** All six workers exited with code 86 after creation and before domain commitment. Both arms retained identical approved bytes, inode and mtime, reached COMPLETED and wrote exactly one receipt per copy. Reconciliation medians were 432.78 ms C and 413.20 ms D, including process startup. No duplicate was observed in either arm. This tests process crashes on internal APFS. Exclusive creation can expose a partial file, hardware power loss is untested, and a digest cannot establish historical authorship.
- **Retrieval.** Against the 17 eligible post-mutation positive gold sets, macro precision/recall at 1 were 0.941/0.824 and at 4 were 0.608/1.000. Precision uses the returned items (up to k). Mean index/query time was approximately 0.40/0.09 ms on these tiny English fixtures. Physical PB14 and two cases without positive gold were excluded. Lexical retrieval does not prove semantic support.
- **Tools.** The original 30 single-turn capability examples scored 28, the first guidance change 26, and the final historical guidance 29. Cases 4/5 recovered; case 7 still chose inventory. Full model, template and latency accompany each decision. In original PB04/19, the read operation had a missing or invalid document_id. The shared C/D correction constrains an action branch to its specific parameter schema, eligible step and complete known ID set; the Python boundary still checks incomplete inventories and unknown IDs. Known PB04 subsequently passed both arms with 19:40 grounded in notice.md. The separate real reformulation trace has the model search the prescribed missing term, formulate its own matching query and open a matching document.
- **Semantic failure.** After the first scope repair, four predeclared reviewer controls yielded one true acceptance, one true rejection, one false acceptance and one false rejection. The stored positive for a mixed statement lacked the policy premise. The deterministic explicit-obligation check rejected that case upon replay. One well-supported double-source control remained falsely rejected. RC2 exposes original supporting passages to the human and stores both raw and effective verdicts. One or more directive words in cited text cannot establish the truth of a rule.

Recorded tool proposals in original A/B/C/D numbered 0/73/68/62. Repeated successful physical read/list/search argument keys numbered 0/5/1/1. Repeat keys can denote necessary re-reading after source changes. The summaries separate duplicate-read guard hits. Old rejected plan events sometimes lack server usage; per-phase counts and fully accounted trial counts are available in the CSVs. Numerical token summaries above use reported tokens only. Wall times are monotonic worker or trial durations; model generation timings exclude token packing, while trial times include it. Separate cold load, per-trial RSS, pure context construction and physical-media overhead were not sampled. No statistical significance, universal semantic accuracy or cross-device performance estimate follows from these sample sizes.

## What changed-input recovery actually cost

Matched **real-model** arms from the original configuration are shown below. Prompt and generated tokens are separate. Total is cumulative across task phases. Resume cost is measured from worker launch until that worker returned, with the server already warm. These rows include every original C/D attempt on the three changed-input cases.

| Case / arm, seed 7 | Rubric / final state | Resume decisions | Resume prompt / output | Total prompt / output | Resume reads / repeated keys | Resume wall s | Receipts |
|---|---|---:|---|---|---|---:|---:|
| PB15 modified · C | PASS / COMPLETED | 7 | 6341 / 311 | 9613 / 450 | 1 / 1 | 12.73 | 1 |
| PB15 modified · D | PASS / COMPLETED | 7 | 6478 / 307 | 9771 / 446 | 1 / 1 | 13.55 | 1 |
| PB16 added · C | PASS / COMPLETED | 7 | 6671 / 355 | 9954 / 487 | 1 / 0 | 14.08 | 1 |
| PB16 added · D | FAIL / PAUSED | 3 | missing | 3320 / 151 recorded, incomplete | 0 / 0 | 6.16 | 0 |
| PB17 removed · C | FAIL / PAUSED | 4 | 4049 / 113 | 7287 / 245 | 0 / 0 | 6.64 | 0 |
| PB17 removed · D | PASS / BLOCKED | 0 | 0 / 0 | 3247 / 132 | 0 / 0 | 0.39 | 0 |

C restarts changed-input jobs from a safe framework checkpoint policy and emits no per-object invalidation list. D's original PB15 invalidated its only completed step, rebuilt the answer from the modified rule and cited zero old evidence IDs. On PB16 D had zero completed steps at the interruption. D-history retained one, then failed verification. Across the three successful PB15 seed pairs, each arm made seven resume decisions and one repeated document lookup per run. Median recovery prompts were 6341 C / 6440 D, and cumulative prompts were 9613 C / 9712 D. On deletion, the early block met the rubric and avoided further inference. On addition, D's shorter resumed run ended in failure and its token total is incomplete. Each arm reached two of the three case-specific objectives. The two-step scripted pair below isolates the work saved when useful independent work *does* exist. [All 14 matched changed-input rows](../results/summary/recovery-work.csv) · [Pair records](../results/summary/pairs.csv)

![Real-model recovery prompts and worker time on each successful PB15 seed pair](../results/summary/recovery-costs.png)

The work table includes actually completed step labels before and after interruption, new completions, preserved/version-invalidated steps when emitted, proposed tools, reads, receipts and stale citations in published outputs. Repeated read keys compare normalized arguments within or across phases. A changed source may legitimately need the same read again. Model replanning may rename a step, so equal labels cannot universally establish re-execution or reuse. In the scripted matched pair the prefix objectives and labels are fixed and the 1 vs 2 re-executions are identifiable. Empty token or stale-citation cells denote unavailable measurements or absence of an artifact.

## Independent holdout and semantic review

| Candidate case | C | D | Adjudication against the frozen sources |
|---|---|---|---|
| H01 · observing session | PASS | PASS | Both cited 21:35 from the session card. |
| H02 · kiln specification and batch record | FAIL, paused | FAIL, completed | C's draft incorrectly reported that the actual duration was missing. D repeated the recorded 29 hours twice and omitted the specified 36 hours. The simulator approved a structurally valid but incomplete report. |
| H03 · closed-root theatre relocation | PASS | PASS | Same task continued at the new Mac path. Both cited Room Juniper. |
| H04 · modified patch sheet | PASS | PASS | Both gave the new channel 17. The updated sheet specifies the assignment. Independent review qualifies the wording “is connected” because a patch sheet cannot confirm physical wiring. |
| H05 · missing signed waiver | PASS, blocked | PASS, blocked | Both requested the missing ticket, with no file receipt. |

C and D each met **4/5**, including **3/4** completion cases and the one expected missing-input control. Both met both recovery cases. Median wall time was 15.24 s C and 17.55 s D. Both chose 19 tool operations in total. C created three verified files; D created four, including the incomplete H02 report. The holdout was engineering-authored and committed before any model call on these documents. It is small, unblinded and local to this project. The original PocketBench and the targeted diagnostics had already informed development. [Initial holdout rows](../results/holdout-rc2.jsonl) · [Frozen gold](../experiments/holdout-v1.json)

An independent Codex engineering reading matched each distinct published artifact hash across the measured benchmark cohorts to its own cited source and applicable mutation. Among **38 distinct reports with 42 findings**, 40 findings were supported, one had qualified wording (H04) and one was unsupported (the specific C8 return duration inferred from general policy in the post-fix PB17/C run). Five reports with distinct hashes failed the requested content/control despite having an output. PB18's negative findings were scoped to the available schedule, while the user explicitly asked for missing input. The independent judgments include the exact claim text, source names, hashes and trial occurrences. They are separate from the mechanical rubric and from a blinded human evaluation. Earlier benchmarks retained full output only for published files; newer diagnostic records preserve the last unpublished candidate too. [Semantic judgments](../results/semantic-review.json) · [Per-cohort grounding](../results/summary/grounding.csv)

**Matched two-step mechanism control.** Two real SQLite capsules were copied from the same closed two-step prefix. Only the limit document changed. Selective D invalidated one step, retained the unchanged record step, made one source read and used eight scripted decisions. Full invalidated both, retained zero, made two reads and used ten scripted decisions. Both produced one receipt for the same bytes, SHA-256 `5b7d7b0ba700816d9abadb4cedb194c9868fca767f6c54b6174f12156b4c467a`, with zero stale output citations. Open/resume through environment readiness was 1.75 vs 1.98 ms; through receipt was 27.20 vs 33.28 ms, one paired repeat. Real-model token consumption is undefined for this scripted control. The real PB15/PB16 measurements above supply the model comparison, including failures. [Matched control](../results/step-pair-rc2.jsonl)

**Presentation and offline evidence.** The RC2 garden task completed at rev 26 with 8 model decisions, 5 tool calls and one synthetic-owner receipt. A more complex two-requirement risk rehearsal reached its persistent cap at 20 decisions and 8 tools; it exited paused with zero receipts. The owner-approved risk v3 from the earlier workflow remains separately verifiable. On the same machine the launcher reached health in 1838.86 ms including hash checks with a warm OS file cache, and shut down in 140.44 ms. These are single observations. [Successful CLI trace](../results/presentation-mac-rc2.json) · [Paused CLI trace](../results/offline-mac-rc2.json) · [Owner v3](../results/owner-publication-v3.json) · [Launcher measurement](../results/launcher-mac-rc2.json)

![Original completion and recovery counts for A through D](../results/summary/original-outcomes.png)

## Reproduction

### Replaying archived results and running new trials

The original 80 rows came from the private development revision `1998d83`; the holdout used `3fe2b70` and a suite frozen at `f8ec8ab`. Those identifiers describe historical sources and are not Git objects in the fresh public snapshot. The raw files, dataset definitions, generation settings, recorded prompts or source prompt templates where available, and analysis code are included. Exact historical execution requires the matching historical code. The source snapshot can run new trials under its own fingerprint. Keep those outputs separate.

To run a **new** small real-model trial on a prepared Apple Silicon Mac, first inspect server ownership. With no active workload, start the local server in one terminal and leave it open:

```sh
.venv/bin/python scripts/local_server.py status --root . --port 18766
/usr/bin/sandbox-exec -f scripts/macos-offline.sb .venv/bin/python scripts/local_server.py launch --root . --port 18766
```

In a second terminal, from the same checkout, use a fresh output path. The doctor probes the live service. The runner starts isolated workers and uses simulated approval for benchmark cases.

```sh
mkdir -p .local
/usr/bin/sandbox-exec -f scripts/macos-offline.sb .venv/bin/pocketagent doctor --root . --endpoint http://127.0.0.1:18766 --probe
/usr/bin/sandbox-exec -f scripts/macos-offline.sb .venv/bin/python experiments/pocketbench.py --cases PB15 --variants C D --seeds 7 --out .local/new-pb15.jsonl
```

When the last client finishes, stop the foreground supervisor from its own terminal. To recover an interrupted benchmark, inspect processes and fsynced rows first. Only with matching fingerprint, model, template, seed and suite, use a new output name and add `--reuse .local/new-pb15.jsonl`. Completed failures remain part of the record.

## Regenerate the analysis without loading the model

Choose fresh paths for the tables and figures. The analysis scripts refuse to replace existing evidence.

```sh
.venv/bin/python experiments/analyze.py --out .local/reproduced-tables
diff -u results/summary/cohorts.csv .local/reproduced-tables/cohorts.csv
```

The same command emits trials.csv, pairs.csv, phases.csv, failures.csv, grounding.csv and effects.csv. Old incomplete usage remains explicitly countable; a missing resume token measurement is empty, whereas a resume with zero decisions may have zero tokens. Times include precisely the worker or launcher boundaries named by the column. One case can appear in several cohorts but a cohort key is unique. The generator refuses an altered original main file, incompatible identities or duplicate keys. Independent engineering judgments are input data to the grounding table. [Aggregate tables](../results/summary/cohorts.csv) · [Paired traces](../results/summary/pairs.csv) · [Analysis code](../experiments/analyze.py)

Optional plotting used Matplotlib 3.11.1 in a separate analysis Python. With that version installed and the regenerated tables available, use new output filenames:

```sh
env MPLBACKEND=Agg MPLCONFIGDIR=.local/mpl-cache python3 experiments/plot_results.py --tables .local/reproduced-tables --out .local/original-outcomes.png
env MPLBACKEND=Agg MPLCONFIGDIR=.local/mpl-cache python3 experiments/plot_results.py --tables .local/reproduced-tables --out .local/recovery-costs.png --recovery
```

For the deterministic matched step control and isolated diagnostic replay use fresh result names:

```sh
.venv/bin/python experiments/step_pair.py --out .local/matched-steps.jsonl
.venv/bin/python experiments/citation_probe.py --replay results/citations-rc1.jsonl --out .local/replayed-citations.jsonl
.venv/bin/python -m pytest -q tests/test_faults.py tests/test_benchmarks.py tests/test_lifecycle.py
```

The model capability, retrieval and controlled-crash records have their own denominators. Optional embeddings, other model sizes and extended stochastic sweeps are deferred. The original hardware case remains unexecuted in that cohort. Later deployment evidence is recorded separately. Blinded external human grading remains outstanding. [Measured capability cases](../results/capabilities-guided.jsonl) · [Retrieval probe](../results/retrieval-v1.jsonl) · [Matched file-effect faults](../results/pocketbench-effects.jsonl)

## Coverage failure at six verification boundaries

| Dimension | RC2 observation on H02/D |
|---|---|
| Citation identity and locator | Both findings cite an existing passage from the batch journal. |
| Source freshness | The journal version was current. The report contained zero stale cited IDs. |
| Claim grounding | Each finding individually repeated the journal's recorded 29 hours. Both were supported by those cited bytes. |
| Explicit requirement coverage | The contract had a single compound R1. The plan and findings represented R1, both in-scope claims passed review, and the separate whole-draft reviewer also returned a positive verdict. |
| User task correctness | The agent read one document. It omitted the specified 36-hour duration from the other document. Frozen gold checks were false/true. C also retrieved only the journal, rejected its own contradictory finding and paused. Both first attempts failed. |
| Authorization and effect | A fixture owner approved D's exact candidate and the ledger produced one matching receipt. C produced none. No actual person endorsed H02. |

This is a failure of the task-completeness criterion, with causes in retrieval, synthesis and semantic coverage judgment. The runtime already validates the exact explicit ID set before drafting, then requires a separate whole-artifact verdict after each finding passes. That reviewer sees the contract, exact rendered bytes and the passages actually cited. It can miss a question that required looking at an unconsulted source. An independently specified two-requirement dispatch fixture verifies that omitting R2 blocks the draft and that grounded sentences accompanied by an unmet-R2 coverage verdict cannot reach approval. Two additional cases exercise late draft and source changes at publication. All four passed. The recorded holdout, candidate prompts and production code stayed frozen. [Independent gate tests](../tests/test_acceptance.py) · [Initial model output](../results/holdout-rc2.jsonl)

For a dataset or figure presented publicly, inspect the named raw file, mode, revision, case definition and digest first. The inventory distinguishes exact historical fingerprints from pre-commit snapshots and records the environment, GGUF, backend, seeds and scoring rule for each group. Verify it locally with `.venv/bin/python experiments/manifest.py --check results/experiment-manifest.json`. The additional `recovery-work.csv` table and both figures derive entirely from archived data. Generate the recovery figure by adding `--recovery` to the plot command above and choosing a fresh output path. [Experiment manifest](../results/experiment-manifest.json) · [Frozen verification receipt](../results/release-attestation/v1.1.0-rc.2.json)
