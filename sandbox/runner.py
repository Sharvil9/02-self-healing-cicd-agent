"""Trusted entrypoint baked into the image; never supplied by a target repository."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def inventory(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and ".pytest_cache" not in path.parts
    }


def main():
    source, work = Path("/input"), Path("/work")
    shutil.copytree(source, work, dirs_exist_ok=True)
    before = inventory(work)
    commands = json.loads(sys.argv[1])
    for command in commands:
        completed = subprocess.run(command, cwd=work, check=False, env=os.environ.copy())
        if inventory(work) != before:
            print("Validator rejected runtime modification of repository files", file=sys.stderr)
            return 120
        if completed.returncode:
            return completed.returncode if completed.returncode > 0 else 128 - completed.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
