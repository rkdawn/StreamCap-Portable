"""Restore this issue-fix batch only, retaining the earlier stability changes.

Dry run is the default. --apply explicitly authorizes restoration. Later edits
cause a refusal. Current files are backed up again; newly added files are moved
into that backup rather than deleted. Stop the app before applying a rollback.
"""

import argparse
import hashlib
import json
import os
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / "archive/issue-fixes-20261205-checkpoint"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def rollback(root: Path, checkpoint: Path, apply: bool = False):
    manifest = json.loads((checkpoint / "checkpoint.json").read_text(encoding="utf-8"))
    before = manifest["before"]
    after = manifest["after"]
    if set(before) != set(after):
        raise RuntimeError("Checkpoint has not been finalized")
    plans = []
    originals = {}
    with zipfile.ZipFile(checkpoint / "before.zip") as archive:
        for relative, expected in before.items():
            target = (root / relative).resolve()
            if not target.is_relative_to(root.resolve()) or target == root.resolve():
                raise RuntimeError("Invalid checkpoint path")
            if expected is not None:
                data = archive.read(relative)
                if digest(data) != expected:
                    raise RuntimeError(f"Damaged original backup: {relative}")
                originals[relative] = data
            current = digest(target.read_bytes()) if target.exists() else None
            if current == expected:
                continue
            if current != after[relative]:
                raise RuntimeError(f"Later edit detected, refusing to overwrite: {relative}")
            plans.append((relative, target))
    print("APPLY" if apply else "DRY RUN", "files:", len(plans))
    for relative, _ in plans:
        print("RESTORE" if before[relative] is not None else "ARCHIVE ADDED FILE", relative)
    if not apply or not plans:
        return
    rescue = Path(tempfile.mkdtemp(
        prefix="rollback-rescue-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-", dir=checkpoint,
    ))
    # Preserve all current target bytes before changing any target.
    with zipfile.ZipFile(rescue / "pre-rollback.zip", "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative, target in plans:
            archive.write(target, relative)
    for relative, target in plans:
        if before[relative] is None:
            destination = rescue / "added-files" / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            target.replace(destination)
        else:
            fd, temporary = tempfile.mkstemp(prefix=".rollback-", dir=target.parent)
            with os.fdopen(fd, "wb") as stream:
                stream.write(originals[relative])
            os.replace(temporary, target)
    print("Rollback complete. Current files preserved at:", rescue)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Restore the six checkpointed files (default: preview only)")
    args = parser.parse_args()
    rollback(ROOT, CHECKPOINT, args.apply)


if __name__ == "__main__":
    main()
