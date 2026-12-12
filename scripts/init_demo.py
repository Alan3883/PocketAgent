"""Create a fresh synthetic portable workspace; never replace an existing directory."""
import argparse
import json
from pathlib import Path
import shutil


def create_fixture(target, fixture):
    target.mkdir(parents=True,exist_ok=False)
    repo=Path(__file__).resolve().parents[1]
    source=target/"workspace/source"
    fixture_dir = repo/"data/fixtures"/fixture
    if fixture_dir.is_dir():
        shutil.copytree(fixture_dir,source)
    elif fixture == "garden":
        source.mkdir(parents=True)
        docs=json.loads((repo/"experiments/pocketbench-v1.json").read_bytes())["documents"]["garden"]
        for name,body in docs.items():
            (source/name).write_text(body,encoding="utf-8")
    else:
        raise FileNotFoundError(f"Missing fixture: {fixture}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("--fixture",choices=["risk","garden"],default="risk")
    args=p.parse_args()
    create_fixture(args.root, args.fixture)
    print("Created new synthetic workspace")


if __name__ == "__main__":
    main()
