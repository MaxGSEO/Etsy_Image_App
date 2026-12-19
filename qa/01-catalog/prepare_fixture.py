
"""Materialize baseline and integration snapshots inside this worktree."""
import shutil
import subprocess
from pathlib import Path

QA = Path(__file__).resolve().parent
ROOT = QA.parent.parent
BASELINE = "fff05e78d93a2b57acca9838bc043e981880fcba"
OWNED_UI = {"static/listing.css", "static/listing.js"}
PATCHES = ("listing-workflow-api.patch", "listings-projection.patch", "html.patch", "shell-navigation.patch")


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def main():
    paths = git("ls-tree", "-r", "--name-only", BASELINE).decode("utf-8").splitlines()
    for kind in ("before", "candidate"):
        snapshot = QA / "_runtime" / kind
        for name in paths:
            file = snapshot / name
            file.parent.mkdir(parents=True, exist_ok=True)
            if kind == "candidate" and name in OWNED_UI:
                shutil.copyfile(ROOT / name, file)
            else:
                file.write_bytes(git("show", BASELINE + ":" + name))
        if kind == "candidate":
            for patch in PATCHES:
                git("apply", "--directory=" + snapshot.relative_to(ROOT).as_posix(), str(QA / patch))
        print(snapshot)


if __name__ == "__main__":
    main()
