"""Subprocess-only fault injection on a synthetic test workspace."""
import os
from pathlib import Path
import sys

from pocketagent.publication import decide, publish
from pocketagent.state import Capsule


def main():
    root, task, point = sys.argv[1:]
    with Capsule.open(Path(root),task) as cap:
        decide(cap,cap.load().approval,True)  # Explicit simulated human in test worker only.
        def crash(observed):
            if observed == point:
                os._exit(86)
        publish(cap,hook=crash)


if __name__ == "__main__":
    main()
