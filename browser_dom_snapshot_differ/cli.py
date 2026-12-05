"""CLI for Browser DOM Snapshot Differ."""
import argparse
import json
from typing import List, Optional
from .core import DomSnapshotDiffer


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Compute semantic diffs between consecutive browser DOM/AX snapshots")
    parser.add_argument("--before-file", help="Path to before snapshot JSON")
    parser.add_argument("--after-file", help="Path to after snapshot JSON")
    parser.add_argument("--min-shift", type=float, default=24.0, help="Minimum px movement for layout shift")
    parser.add_argument("--format", choices=("summary", "json"), default="summary", help="Output format")
    args = parser.parse_args(argv)

    if args.before_file and args.after_file:
        with open(args.before_file, "r", encoding="utf-8") as fh:
            before = json.load(fh)
        with open(args.after_file, "r", encoding="utf-8") as fh:
            after = json.load(fh)
    else:
        before = {
            "role": "RootWebArea",
            "name": "Checkout",
            "children": [
                {"id": "email", "role": "textbox", "name": "Email", "focused": True, "bounds": [40, 80, 200, 32]},
                {"id": "pay", "role": "button", "name": "Pay", "disabled": False, "bounds": [40, 140, 100, 36]},
            ],
        }
        after = {
            "role": "RootWebArea",
            "name": "Checkout",
            "children": [
                {"id": "email", "role": "textbox", "name": "Email", "value": "bad", "focused": False, "bounds": [40, 80, 200, 32]},
                {"id": "pay", "role": "button", "name": "Pay", "disabled": True, "bounds": [40, 140, 100, 36]},
                {"id": "err1", "role": "alert", "name": "Invalid email address"},
                {"id": "dlg1", "role": "dialog", "name": "Session Warning", "modal": True},
            ],
        }

    diff = DomSnapshotDiffer(min_layout_shift_px=args.min_shift).diff(before, after)
    if args.format == "json":
        print(json.dumps({
            "before_count": diff.before_count,
            "after_count": diff.after_count,
            "modal_opened": diff.modal_opened,
            "alerts_appeared": diff.alerts_appeared,
            "events": [
                {"kind": e.kind, "priority": e.priority, "role": e.role, "name": e.name, "detail": e.detail}
                for e in diff.events
            ],
        }, indent=2))
    else:
        print(diff.to_prompt_digest())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
