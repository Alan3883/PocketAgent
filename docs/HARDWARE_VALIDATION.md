# Hardware evidence and USB transfer

| Evidence | What was exercised | Boundary |
|---|---|---|
| Frozen RC2 on Apple Silicon / APFS | Restricted-network inference, same-Mac directory relocation and process-crash tests. Source repository: `results/presentation-mac-rc2.json` | The physical PB14 case was skipped in all four original arms. |
| Standalone Mac runtime on APFS | Closed-file transfer hashes, new process, explicit review and matching receipt. Source repository: `results/deployment-m8/garden-mac.json` | Host stayed the same. |
| Mac on physical exFAT | The initial SQLite allocation workaround and AppleDouble filtering allowed new databases, a real pause and resume through review. Source repository: `results/deployment-m8/usb-exfat-sqlite.json` | Covers the tested filesystem and driver. |
| Native Windows 11 x64, build 88f5589 | Owner's terminal record showed revision 8 on Mac, 23 at Windows review and 26 after authorized creation. The output matched the creation receipt. | One physical Garden transfer, unchanged sources. |
| Later three-demo bundle, December 11 | Garden paused on Mac and completed on Windows. Library and changed-rule Archive completed on Mac. Each output matched its draft, approval, intent and sole receipt. Source repository: `results/deployment-m8/usb-demo-rehearsals.json` | Host attribution pairs task events with timestamped native launcher starts. No independent network isolation, Windows-wide test suite or controlled 60–180 second timeout measurement in these three runs. |

The snapshot contains launcher source for the tested package. A new build has its own manifest, including the Git revision and current documentation. The rehearsal manifest identifies the actual bundle used. Run the acceptance checks on the specific copy and host you intend to use.

## Before transport on macOS

1. Use a writable exFAT drive on which execution is allowed. Keep a separate backup. In Finder copy the **entire** prepared `PocketAgentUSB` directory to a fresh destination. Preserve all task files, SQLite sidecars, runtimes, notices and manifests. Leave any existing task store in place.
2. Open Terminal **in the copied bundle**. Run the following commands. The diagnostics exercise imports, locks, exclusive creation and a real SQLite commit/reopen on that volume.

```sh
/bin/sh ./Start_Mac.command --verify-files
/bin/sh ./Start_Mac.command --check
/bin/sh ./Start_Mac.command
```

3. Enter `/demo` → **1**. At the saved pause, record the task ID, run, revision, evidence and remaining budget. Use `/exit`. If you borrowed an existing server, first close clients and stop it from its owner's terminal. Close editors and file viewers using the drive.
4. From the same bundle save the hash map **off the USB** after all task writers close:

```sh
proof=$(mktemp -d)
shasum -a 256 portable-manifest.json
/bin/sh ./Start_Mac.command --transfer-hashes > "$proof/before.json"
printf '%s\n' "$proof/before.json"
cd ~
```

Eject using Finder and wait for confirmation. Carry the closed hash map to Windows separately. For a same-Mac relocation test, compare the same command's output at the new location before opening the launcher. No part of this procedure formats a disk.

## On Windows

Open PowerShell **in the transferred bundle**. For an offline test, disconnect Ethernet and Wi-Fi and record the network state. Compare the trusted manifest digest and closed task hashes before opening the task:

```powershell
Get-FileHash .\portable-manifest.json -Algorithm SHA256
.\Start_Windows.bat --verify-files
if ($LASTEXITCODE -ne 0) { throw 'Package verification failed' }
$before = Get-Content -Raw (Read-Host 'Path to saved before.json') | ConvertFrom-Json
$raw = .\Start_Windows.bat --transfer-hashes
if ($LASTEXITCODE -ne 0) { throw 'Could not hash closed tasks' }
$after = ($raw -join [Environment]::NewLine) | ConvertFrom-Json
function HashRows($map) {
  foreach ($task in $map.PSObject.Properties) {
    foreach ($file in $task.Value.PSObject.Properties) {
      "$($task.Name)|$($file.Name)|$($file.Value)"
    }
  }
}
$left = @(HashRows $before)
$right = @(HashRows $after)
if (!$left.Count -or !$right.Count -or (Compare-Object $left $right)) { throw 'Task transfer mismatch' }
.\Start_Windows.bat --check
if ($LASTEXITCODE -ne 0) { throw 'Runtime diagnostics failed' }
.\Start_Windows.bat
```

Use `/resume` to select the original task. Inspect the new run ID, retained evidence, document delta and carried budget. Review each cited passage and the exact draft. If correct, confirm the displayed authorization. Inspect the output and `/details` receipt; independently hash the **displayed output file** with PowerShell:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath (Read-Host 'Published report path')
```

Retain the bundle digest, two host architectures, filesystem, before/after hash comparison, task and run identities, observed transitions, approval and receipt outcome. Keep private task records on the owner's storage. Exit normally and use Windows **Safely Remove Hardware**. For a failed check, preserve the existing files and logs; return to the last closed good copy. The protocol assumes a trusted local owner, working file locks and exclusive creation. Sudden power loss, forced unplugging and hostile concurrent changes have no general durability guarantee.
