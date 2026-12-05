"""Rehearse all three rollback batches in a disposable project-local copy."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    spec = importlib.util.spec_from_file_location("rollback_rehearsal", ROOT / "tools/rollback_issue_fixes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    checkpoints = [ROOT / "archive" / name for name in (
        "window-package-20261205-checkpoint",
        "issue-audit-20261205-checkpoint",
        "issue-fixes-20261205-checkpoint",
    )]
    with tempfile.TemporaryDirectory(prefix="window-package-rollback-", dir=ROOT / ".cache") as temporary:
        fixture = Path(temporary)
        for checkpoint in checkpoints:
            manifest = json.loads((checkpoint / "checkpoint.json").read_text(encoding="utf-8"))
            for relative in manifest["before"]:
                source = ROOT / relative
                if source.is_file():
                    target = fixture / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
        for index, checkpoint in enumerate(checkpoints):
            copied = fixture / "archive" / f"checkpoint-{index}"
            copied.mkdir(parents=True)
            for name in ("checkpoint.json", "before.zip"):
                shutil.copy2(checkpoint / name, copied / name)
            with contextlib.redirect_stdout(io.StringIO()):
                module.rollback(fixture, copied, apply=True)
            manifest = json.loads((copied / "checkpoint.json").read_text(encoding="utf-8"))
            for relative, expected in manifest["before"].items():
                target = fixture / relative
                actual = hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else None
                assert actual == expected, (checkpoint.name, relative)
            with zipfile.ZipFile(next(copied.glob("rollback-rescue-*/pre-rollback.zip"))) as archive:
                assert archive.testzip() is None
            print("PASS", checkpoint.name)
    print("PASS: all three rollback layers restored exact prior bytes in a disposable copy; real worktree unchanged")


if __name__ == "__main__":
    main()
