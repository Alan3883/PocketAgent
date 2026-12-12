"""Assemble a fresh relocatable distribution from pinned release archives and locked wheels."""
import argparse
import csv
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import struct
import subprocess
import tarfile
import tempfile
from urllib.parse import quote
import zipfile
import zstandard

import local_server as server

ROOT = Path(__file__).resolve().parents[1]
PYTHON = {
    "macos-arm64": ("aarch64-apple-darwin", "29d38bd5fbe267b37cecac990015c662796edcf51c2f5e321d59ec06a1850816"),
    "windows-x64": ("x86_64-pc-windows-msvc", "f4c22b31ddbf8d7824cbcba2d8707621c2c8fab1fb6d2c1810c2bb0304d8e9a8"),
}
MODEL_LICENSE = ("https://huggingface.co/Qwen/Qwen3.5-4B/resolve/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a/LICENSE",
                 "bbedc3fda3305820b977265f01b8619d87570a6739de3a5582c3464840f1e57a")
SCRIPTS = ("portable_entry.py", "launcher.py", "terminal_view.py", "portable_tasks.py", "local_server.py",
           "init_demo.py", "check_network.py", "macos-offline.sb")
CRT_ARCHIVE = "vc14_runtime-14.52.37029-h0e191be_46.conda"
PYTHON_NOTICES = ("https://codeload.github.com/astral-sh/python-build-standalone/tar.gz/4012f5bc3a4be4535c71740e47fd35279a8143b0",
                  "2cb159f0fa7755b91e1247f45ff72a7ce23a33817a2869cc732aad63d570f2fe")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")


def cached(path, url, expected, offline):
    if path.exists() or offline:
        server.verify(path, expected)
    else:
        # A failed or interrupted transfer cannot become the reusable cached archive.
        with tempfile.TemporaryDirectory(dir=path.parent) as temp:
            downloaded = Path(temp)/path.name
            server.fetch(downloaded, url, expected)
            downloaded.replace(path)
    return path


def install_python(runtime, temp, cache, key, offline):
    triple, expected = PYTHON[key]
    name = f"cpython-3.13.9+20251120-{triple}-install_only_stripped.tar.gz"
    url = "https://github.com/astral-sh/python-build-standalone/releases/download/20251120/" + quote(name)
    archive = cached(cache/(key+".tar.gz"), url, expected, offline)
    unpack = temp/(key+"-python")
    with tarfile.open(archive) as bundle:
        bundle.extractall(unpack, filter="data")
    original = unpack/"python"
    dest = runtime/"python"
    def ignore(folder, names):
        # Keep the interpreter, stdlib and native libraries. Installation tools are prep-only.
        if Path(folder) == original/"bin":
            return set(names) - {"python3.13"}
        return set(names) & {"__pycache__", "site-packages", "Scripts", "include", "Include", "pkgconfig"}
    shutil.copytree(original, dest, symlinks=False, ignore=ignore)
    exe = dest/("python.exe" if key == "windows-x64" else "bin/python3.13")
    return {"version":"3.13.9", "release":"20251120", "archive":name, "url":url,
            "archive_sha256":expected, "executable_sha256":sha(exe)}


def python_notices(destination, cache, offline):
    destination.mkdir()
    archive = cached(cache/"python-build-standalone-notices.tar.gz", *PYTHON_NOTICES, offline)
    with tarfile.open(archive) as bundle:
        for member in bundle:
            path = PurePosixPath(member.name)
            if (member.isfile() and len(path.parts) == 2 and
                    (path.name.startswith("LICENSE") or path.name == "python-licenses.rst")):
                (destination/path.name).write_bytes(bundle.extractfile(member).read())


def stage_backend(runtime, temp, key):
    name, expected = server.ASSETS[key]
    mac = key == "macos-arm64"
    archive = ROOT/"runtime"/key/("backend.tar.gz" if mac else "backend.zip")
    server.verify(archive, expected)
    extracted = temp/(key+"-backend")
    if mac:
        with tarfile.open(archive) as bundle:
            bundle.extractall(extracted, filter="data")
        extracted = extracted/("llama-"+server.BUILD)
    else:
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.namelist():
                path = PurePosixPath(item)
                if path.is_absolute() or ".." in path.parts or "\\" in item or ":" in item:
                    raise ValueError("Unsafe native archive path")
            bundle.extractall(extracted)
    dest = runtime/"backend"
    dest.mkdir()
    for path in sorted(extracted.iterdir()):
        keep = (path.name in {"llama-server", "llama-server.exe"} or path.name.startswith("LICENSE")
                or path.suffix in {".dylib", ".dll", ".metal"})
        if keep and ("-impl" not in path.name or "server-impl" in path.name):
            shutil.copy2(path, dest/path.name)
    return {"release":server.BUILD, "archive_sha256":expected,
            "url":f"https://github.com/ggml-org/llama.cpp/releases/download/{server.BUILD}/{name}",
            "files":{p.name:sha(p) for p in sorted(dest.iterdir())}}


def install_packages(runtime, temp, key, reqs, env, offline):
    unpack = temp/(key+"-wheels")
    subprocess.run(["uv", "pip", "install", "--no-python-downloads", "--python-version", "3.13.9",
                    "--python-platform", PYTHON[key][0], "--only-binary", ":all:", "--require-hashes",
                    "--link-mode", "copy", "--target", str(unpack), "-r", str(reqs),
                    *(["--offline"] if offline else [])], cwd=ROOT, env=env, check=True)
    dest = runtime/"packages"
    shutil.copytree(unpack, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".lock", "uv_cache.json"))
    # uv creates host CLI wrappers at the target root. The application imports these libraries directly.
    for wrappers in ("bin", "Scripts"):
        directory = dest/wrappers
        if directory.is_dir():
            shutil.rmtree(directory)
    # The wheel inventory should describe the shipped files, including after moving the bundle.
    for record in dest.glob("*.dist-info/RECORD"):
        with record.open(newline="", encoding="utf-8") as f:
            rows = [row for row in csv.reader(f) if (dest/row[0]).is_file()]
        with record.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)
    packages = {}
    for dist in metadata.distributions(path=[str(dest)]):
        meta = dist.metadata
        packages[meta["Name"]] = {"version":dist.version,
                "license":(meta.get("License-Expression") or meta.get("License") or "").split("\n")[0][:200],
                "wheel_tags":[l[5:] for l in dist.read_text("WHEEL").splitlines() if l.startswith("Tag: ")]}
    return packages


def pe_x64(path):
    with path.open("rb") as binary:
        if binary.read(2) != b"MZ":
            return False
        binary.seek(0x3c)
        offset = struct.unpack("<I", binary.read(4))[0]
        binary.seek(offset)
        return binary.read(6) == b"PE\0\0\x64\x86"


def stage_windows_crt(stage, runtime, cache, offline):
    # The release backend and the PyMuPDF extension both import MSVCP140.dll.
    # The process image directory must work even on a host with no system redist.
    url = "https://conda.anaconda.org/conda-forge/win-64/" + CRT_ARCHIVE
    archive = cached(cache/CRT_ARCHIVE, url, server.CRT_SHA, offline)
    names = {"msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"}
    files = {}
    with zipfile.ZipFile(archive) as package:
        for name in package.namelist():
            if not name.endswith(".tar.zst"):
                continue
            with package.open(name) as compressed, zstandard.ZstdDecompressor().stream_reader(compressed) as raw:
                with tarfile.open(fileobj=raw, mode="r|") as tar:
                    for member in tar:
                        if not member.isfile():
                            continue
                        if member.name.startswith("Library/bin/") and Path(member.name).name in names:
                            dll = Path(member.name).name
                            data = tar.extractfile(member).read()
                            for process in ("backend", "python"):
                                rel = process+"/"+dll
                                path = runtime/rel
                                path.write_bytes(data)
                                files[rel] = sha(path)
                        elif member.name == "info/licenses/LICENSE.TXT":
                            (stage/"licenses/Microsoft-VC-runtime.txt").write_bytes(tar.extractfile(member).read())
    if len(files) != 2*len(names) or not (stage/"licenses/Microsoft-VC-runtime.txt").is_file():
        raise ValueError("Incomplete Windows runtime/terms")
    return {"archive":CRT_ARCHIVE, "archive_sha256":server.CRT_SHA, "url":url, "files":files}


def assemble(stage, work, cache, offline):
    env = {**os.environ, "UV_CACHE_DIR": str(ROOT/".uv-cache"), "UV_PYTHON_DOWNLOADS":"never"}
    reqs = work/"requirements.txt"
    subprocess.run(["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--no-header", "--quiet",
                    "--output-file", str(reqs), *(["--offline"] if offline else [])], cwd=ROOT, env=env, check=True)
    for sub in ("tasks", "logs", "cache", "models", "scripts", "licenses", "docs"):
        (stage/sub).mkdir()
    for name in ("Start_Mac.command", "Start_Windows.bat", "README_PORTABLE.md"):
        shutil.copy2(ROOT/name, stage/name)
    # cmd.exe convention; the source is equally readable on Unix.
    batch = stage/"Start_Windows.bat"
    batch.write_bytes(batch.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    shutil.copy2(ROOT/"docs/HARDWARE_VALIDATION.md", stage/"docs")
    for script in SCRIPTS:
        shutil.copy2(ROOT/"scripts"/script, stage/"scripts"/script)
    shutil.copytree(ROOT/"src/pocketagent", stage/"src/pocketagent", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    garden = stage/"data/fixtures/garden"
    garden.mkdir(parents=True)
    for name, body in json.loads((ROOT/"experiments/pocketbench-v1.json").read_bytes())["documents"]["garden"].items():
        (garden/name).write_bytes(body.encode("utf-8"))
    risk = stage/"data/fixtures/risk"
    risk.mkdir()
    for name in ("policy.md", "incidents.txt"):
        shutil.copyfile(ROOT/"data/fixtures/risk"/name, risk/name)
    for fixture in ("library", "archive"):
        shutil.copytree(ROOT/"data/fixtures"/fixture, stage/"data/fixtures"/fixture)
    shutil.copy2(cached(cache/"Qwen-LICENSE", *MODEL_LICENSE, offline), stage/"licenses/Qwen-LICENSE")
    python_notices(stage/"licenses/python-build-standalone", cache, offline)
    shutil.copy2(ROOT/"uv.lock", stage/"licenses/uv.lock")
    shutil.copy2(reqs, stage/"licenses/requirements.txt")
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True)
    inputs = ["src/pocketagent", "scripts", "data/fixtures", "uv.lock", "pyproject.toml", "experiments/pocketbench-v1.json",
              "Start_Mac.command", "Start_Windows.bat", "README_PORTABLE.md", "docs/HARDWARE_VALIDATION.md"]
    changes = subprocess.run(["git", "status", "--porcelain", "--", *inputs], cwd=ROOT,
                             capture_output=True, text=True, check=True)
    manifest = {"schema":1, "core_baseline_revision":"3fe2b70", "source_revision":revision.stdout.strip(),
                "build_inputs_clean":not changes.stdout.strip(), "uv_lock_sha256":sha(ROOT/"uv.lock"),
                "python_licenses":{"source":PYTHON_NOTICES[0], "sha256":PYTHON_NOTICES[1]},
                "model":{"name":server.MODEL, "sha256":server.MODEL_SHA, "revision":server.REV,
                         "url":f"https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/resolve/{server.REV}/{server.MODEL}",
                         "license":"Apache-2.0", "license_source":MODEL_LICENSE[0]}, "platforms":{}}
    for key in PYTHON:
        runtime = stage/"runtime"/key
        runtime.mkdir(parents=True)
        print("Staging", key, flush=True)
        interpreter = install_python(runtime, work, cache, key, offline)
        backend = stage_backend(runtime, work, key)
        packages = install_packages(runtime, work, key, reqs, env, offline)
        manifest["platforms"][key] = {"python":interpreter, "backend":backend, "packages":packages}
        if key == "windows-x64":
            manifest["platforms"][key]["msvc"] = stage_windows_crt(stage, runtime, cache, offline)
            native = [p for p in runtime.rglob("*") if p.suffix.lower() in {".pyd",".dll",".exe"}]
            if not native or not all(pe_x64(p) for p in native):
                raise ValueError("Unexpected architecture in staged Windows executables or extensions")
            manifest["platforms"][key]["verified_x64_pe_files"] = len(native)
    shutil.copy2(stage/"runtime/macos-arm64/backend/LICENSE", stage/"licenses/llama.cpp-LICENSE")
    shutil.copyfile(ROOT/"models"/server.MODEL, stage/"models"/server.MODEL)
    server.verify(stage/"models"/server.MODEL, server.MODEL_SHA)
    hashes = {}
    for parent, dirs, files in os.walk(stage):
        names = dirs + files
        if len({n.casefold() for n in names}) != len(names):
            raise ValueError(f"Case collision in {parent}")
        for name in names:
            path = Path(parent)/name
            if path.is_symlink():
                raise ValueError(f"Unexpected symbolic link: {path}")
        for name in files:
            path = Path(parent)/name
            rel = path.relative_to(stage).as_posix()
            hashes[rel] = server.MODEL_SHA if rel == "models/"+server.MODEL else sha(path)
    write_json(stage/"files.sha256.json", hashes)
    manifest["files_index_sha256"] = sha(stage/"files.sha256.json")
    manifest["payload_files"] = len(hashes)
    write_json(stage/"portable-manifest.json", manifest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT/"dist/PocketAgentUSB")
    parser.add_argument("--offline", action="store_true", help="require prewarmed project-local caches")
    args = parser.parse_args()
    out = args.out.absolute()
    if out.exists() or out.is_symlink():
        parser.error("Choose a new destination; existing bundles and tasks are preserved")
    out.parent.mkdir(parents=True, exist_ok=True)
    cache = ROOT/".local/portable-cache"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".portable-build-") as temp:
        work = Path(temp)
        stage = work/"PocketAgentUSB"
        stage.mkdir()
        assemble(stage, work, cache, args.offline)
        if out.exists() or out.is_symlink():
            raise FileExistsError(out)
        stage.rename(out)
    print(out)


if __name__ == "__main__":
    main()
