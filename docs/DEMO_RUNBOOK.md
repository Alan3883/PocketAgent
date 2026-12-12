# Try the three document tasks

Use the [source quick start](../README.md#quick-start-from-source) or a [prepared bundle](../README_PORTABLE.md). Start the launcher, wait for local inference readiness, then enter `/demo`. Each selection creates a separate task using synthetic documents and the real local model. The examples below describe what to check; generated prose and action sequences can vary.

## Library · compare a policy with a record

1. Enter `/demo`, then **2**. The request compares the standard camera loan duration with C8's actual return duration.
2. Watch for the model's plan, source reads and saved passages. At `WAITING_APPROVAL`, read the draft and both citations. The policy allows **seven days** and the return record says **eleven days**. The record also mentions the absence of a signed extension. The task asks for a duration comparison.
3. Select **Approve and publish** only if the comparison and evidence are correct. Inspect the operation, output target, version and hash. Type the exact confirmation the launcher displays. **Review later** leaves the draft pending. **Reject** requires a separate explicit choice.
4. At `COMPLETED`, inspect the report and its source labels. `/open` opens the verified file and `/open folder` opens its directory. The on-disk Markdown retains the approved bytes.

## Garden · pause on one device and resume on another

1. Enter `/demo`, then **1**. Garden asks about the scheduled watering time and the observed irrigation time. The demo requests a safe pause after two decisions. Inspect the actual `PAUSED` reason, available evidence, task ID, run ID and budget in `/details`.
2. Use `/exit`. Wait for the owning local server to stop. For a USB transfer, save closed-file hashes, close other applications using the volume, and eject normally. Copy the complete closed bundle when testing directory relocation. [Transfer and verification commands](HARDWARE_VALIDATION.md)
3. On the destination, start the launcher, enter `/resume` and choose the saved task. Inspect the stable task ID, new run ID, preserved evidence and source delta. The budget carries forward. Moving unchanged documents should leave their versions valid.
4. Review the cited **06:30** schedule and **08:10** observation. Approve only the displayed artifact if correct. Check the final receipt and report digest in `/details`. One physical rehearsal moved from a Mac pause at revision 8 to Windows review at 23 and completion at 26. An unchanged corpus in this demo exercises transport and recovery; Archive exercises invalidation. [Deployment records](../results/deployment-m8/usb-demo-rehearsals.json)

## Archive · change a source after it has been read

1. Enter `/demo`, then **3**. The request asks for the current maximum permitted archive temperature. The launcher requests a pause after three decisions.
2. Wait for **Archive evidence saved**. This checks for a persisted passage from `rules.md` containing the original 18-degree limit. If the evidence is missing, leave the input intact and inspect `/details`. Preserve that run as an incomplete demonstration.
3. Open **only the task-local path printed by the launcher**, under that task's `workspace/source/`. Replace `18 degrees Celsius` with `16 degrees Celsius` in the rule, then save. Keep the distributed fixture unchanged.
4. Use `/resume` and select the same task. Check the modified source, invalidated records and recovery route. The final draft should cite the updated rule and give **16 °C**. The shift log's observed temperature answers a different question. Review the exact bytes and target before authorizing the file. The December 11 rehearsal invalidated three objects and produced one matching receipt. [Rehearsal extract](../results/deployment-m8/usb-demo-rehearsals.json)

## Navigation and failure handling

| Situation | What to do |
|---|---|
| Start your own analysis | Enter the goal at home, then supply the folder whose documents you authorize the launcher to copy. Supported sources are UTF-8 TXT/MD and PDFs with a text layer. |
| Inspect a saved task | `/history` opens a stored task without advancing execution. `/resume` selects unfinished tasks and runs the recovery path. Use `/back` or cancel at a selection prompt. |
| Inspect a pending decision | Open the waiting task. `/exact` in the review screen shows the original Markdown. `/approve` and `/reject` act on a selected waiting draft; each uses the runtime confirmation. |
| Pause active work | Ctrl+C requests a cooperative pause. Wait for the safe checkpoint before exiting or transporting the bundle. |
| Model startup fails | Check `/details logs` if the menu opened, or read the two files under `logs/` in the prepared bundle. Distinguish a port conflict, native loader failure and a health timeout. Stop an owned service from its own terminal. |
| A model call times out | The default request limit is **180 seconds**, capped by the remaining persistent decision deadline. Set a positive `POCKETAGENT_REQUEST_TIMEOUT_SECONDS` before launch to configure it. `/details` shows task budgets and the saved reason. Resuming preserves consumed budget. |
| A draft is incomplete or an effect is blocked | Review the passages and requirement coverage. Keep questionable output pending or explicitly reject it. For an existing target or a digest conflict, preserve the file and receipt and inspect the ledger. Never clear a capsule to force a retry. |

## Process-isolated offline run on macOS

The Mac bundle entry applies the loopback-only profile to the launcher and child. To run the development launcher under the same profile on a prepared Mac:

```sh
/usr/bin/sandbox-exec -f scripts/macos-offline.sb .venv/bin/python scripts/launcher.py --development
```

With that launcher ready, a second terminal in the checkout can test the restriction:

```sh
/usr/bin/sandbox-exec -f scripts/macos-offline.sb .venv/bin/python scripts/check_network.py
```

The probe expects local health and an explicit permission denial for its outbound socket. An ordinary network timeout is inconclusive. Keep the owning launcher open during the check, then use `/exit`. The historical RC2 restricted-network trace used a same-Mac directory move and a simulated reviewer. [Recorded RC2 trace](../results/presentation-mac-rc2.json)
