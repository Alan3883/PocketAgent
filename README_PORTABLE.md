# Prepare and run PocketAgentUSB

One directory carries a shared GGUF, the application, separate macOS ARM64 and Windows x64 runtimes, synthetic fixtures and a writable task store. End users start a prepared bundle directly. Building one requires networked preparation or a complete local cache.

## Build on Apple Silicon macOS

Use Git, uv and Python 3.13.9. Start in a **committed Git checkout**. The builder records the checkout HEAD and whether its build inputs are clean. The public snapshot has its own commit after publication; the historical RC2 identifier in the manifest refers to the research lineage. Use a fresh destination. One earlier complete bundle was about 3.4 GB. Budget additional disk for the model, cached wheels, archives and temporary staging; leave at least 5 GB free on the destination for the bundle and task growth.

```sh
uv sync --locked --python 3.13.9 --cache-dir .uv-cache
.venv/bin/python scripts/local_server.py stage --root . --platform macos-arm64
.venv/bin/python scripts/local_server.py stage --root . --platform windows-x64
.venv/bin/python scripts/build_portable.py --out dist/PocketAgentUSB
/bin/sh dist/PocketAgentUSB/Start_Mac.command --verify-files
```

The first build obtains the pinned standalone interpreters, binary wheels, notices and Windows CRT. Both backend archives and the shared GGUF must already be staged. Once preparation caches are warm, `.venv/bin/python scripts/build_portable.py --offline --out dist/PocketAgentUSB-offline` uses those inputs for a new destination. The builder writes a payload index and a manifest binding it. Save the trusted manifest digest separately. Comparing the copy against a trusted digest detects changes to both the index and payload. `--verify-files` checks the listed fixed files; task files, caches and logs are mutable.

## Launch a prepared bundle

Run inside the directory containing the launchers. On macOS double-click **Start_Mac.command** or run:

```sh
/bin/sh ./Start_Mac.command --check
/bin/sh ./Start_Mac.command
```

On Windows x64, open PowerShell in the bundle directory:

```powershell
.\Start_Windows.bat --verify-files
.\Start_Windows.bat --check
.\Start_Windows.bat
```

The launcher uses bundle-relative paths, bundled Python 3.13.9, native libraries and one local inference process. It offers a prompt and `/demo`; `--classic` selects the older numbered interface. Sources and reports live inside individual directories under `tasks/`. Each fresh demo preserves earlier tasks. Startup diagnostics check the model and backend, FTS5, imports, file creation, locking and a SQLite commit/reopen on the target volume. See `logs/launcher-startup.log` and `logs/llama-server.log` for startup failures.

The Mac entry applies a per-process network restriction allowing the configured loopback connection. Windows uses loopback inference. Disconnect external networking when measuring offline Windows execution. Use a writable, executable volume that supports the application's locks and exclusive file creation. Always close open tasks before transport. For physical transfer, follow [the hardware procedure](docs/HARDWARE_VALIDATION.md).

## Third-party components

| Component | Source and terms to review before distributing binaries |
|---|---|
| Qwen3.5-4B GGUF, Q4_K_M | The pinned model card identifies Apache-2.0. The builder verifies the artifact digest and includes the model license. [Publisher](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/tree/8d43d974efc48399cb58957ad49c8b26bf5a109c) |
| llama.cpp b13023 | MIT notice from the release accompanies the prepared backend. [Upstream release](https://github.com/ggml-org/llama.cpp/releases/tag/b13023) |
| CPython and standalone distributions | The builder includes standalone distribution notices. Bundled components can have separate terms. [CPython licenses](https://docs.python.org/3/license.html) · [Standalone release](https://github.com/astral-sh/python-build-standalone/releases/tag/20251120) |
| PyMuPDF and other wheels | PyMuPDF offers AGPL and commercial licensing. Review the applicable terms before distributing the application or binaries. Inspect each installed wheel's metadata and notices. [PyMuPDF licensing](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) |
| Windows C++ runtime | The builder includes the app-local libraries and the package's Microsoft runtime terms. Check redistribution rights for the intended distribution. [Packaging source](https://github.com/conda-forge/vc-feedstock) |

The source repository includes the dependency lockfile and preparation code. Selecting a license for PocketAgent's original code and authorizing binary distribution are separate owner decisions.
