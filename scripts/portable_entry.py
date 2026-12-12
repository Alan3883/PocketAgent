"""Isolated bootstrap for the two packaged entry points."""
import os
from pathlib import Path
import platform
import sys


def main():
    root = Path(__file__).resolve().parents[1]
    scripts = root/"scripts"
    sys.path.insert(0, str(scripts))
    from local_server import platform_key
    target = platform_key(platform.system(), platform.machine())
    runtime = root/"runtime"/target
    python = runtime/"python"
    executable = python/("python.exe" if os.name == "nt" else "bin/python3.13")
    if (Path(sys.executable).resolve() != executable or Path(sys.prefix).resolve() != python
            or not sys.flags.isolated or not sys.flags.no_site or sys.version_info[:3] != (3, 13, 9)):
        raise SystemExit("Start with the bundled interpreter and the platform's Start entry point")
    sys.path[:0] = [str(root/"src"), str(runtime/"packages")]
    os.environ.update(LANGCHAIN_TRACING_V2="false", LANGSMITH_TRACING="false", HF_HUB_OFFLINE="1")
    if sys.argv[1:] == ["--network-check"] and target == "macos-arm64":
        import runpy
        runpy.run_path(str(scripts/"check_network.py"), run_name="__main__")
        return 0
    from launcher import main as launch
    return launch()


if __name__ == "__main__":
    raise SystemExit(main())
