"""Preview or undo only the portable packaging batch, preserving prior fixes.

Stop the app first. Default: preview. --apply checks hashes and archives current
bytes before restoring. ZIP outputs and runtime data are never removed.
"""
import argparse
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / "archive/portable-package-20261205-checkpoint"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Restore this batch (default: preview only)")
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("streamcap_rollback", ROOT / "tools/rollback_issue_fixes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.rollback(ROOT, CHECKPOINT, args.apply)


if __name__ == "__main__":
    main()
