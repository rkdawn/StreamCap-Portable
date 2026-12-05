"""Preview or restore the issue-audit batch; earlier issue fixes are retained.

Stop StreamCap first. Default: preview only. --apply restores the checkpoint,
refusing to overwrite later edits and preserving current bytes in a rescue ZIP.
After this rollback, rollback_issue_fixes.py may restore the preceding batch.
"""

import argparse
import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / "archive/issue-audit-20261205-checkpoint"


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
