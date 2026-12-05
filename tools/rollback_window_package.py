"""Preview or undo window/package fixes, preserving the earlier issue-audit batch.

Stop StreamCap first. Default: preview. --apply refuses later edits and archives
current bytes before restoring. Built installers and runtime data are untouched.
"""
import argparse
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / "archive/window-package-20261205-checkpoint"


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
