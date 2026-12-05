import contextlib
import io
import json
import os
import tempfile
import unittest
from browser_dom_snapshot_differ import DomSnapshotDiffer
from browser_dom_snapshot_differ.cli import main


class TestBrowserDomSnapshotDiffer(unittest.TestCase):
    def test_detects_modal_alert_and_disabled_button(self):
        before = {
            "role": "RootWebArea",
            "children": [
                {"id": "btn", "role": "button", "name": "Submit", "disabled": False},
            ],
        }
        after = {
            "role": "RootWebArea",
            "children": [
                {"id": "btn", "role": "button", "name": "Submit", "disabled": True},
                {"id": "a1", "role": "alert", "name": "Payment declined"},
                {"id": "m1", "role": "dialog", "name": "Verify Identity", "modal": True},
            ],
        }
        diff = DomSnapshotDiffer().diff(before, after)
        self.assertTrue(diff.modal_opened)
        self.assertEqual(diff.alerts_appeared, ["Payment declined"])
        kinds = [e.kind for e in diff.events]
        self.assertEqual(set(kinds[:2]), {"MODAL_OPENED", "ALERT_APPEARED"})
        self.assertIn("STATE_CHANGED", kinds)

    def test_detects_focus_shift_and_value_change(self):
        before = {"role": "RootWebArea", "children": [
            {"id": "u", "role": "textbox", "name": "User", "focused": True, "value": ""},
            {"id": "p", "role": "textbox", "name": "Pass", "focused": False, "value": ""},
        ]}
        after = {"role": "RootWebArea", "children": [
            {"id": "u", "role": "textbox", "name": "User", "focused": False, "value": "ada"},
            {"id": "p", "role": "textbox", "name": "Pass", "focused": True, "value": ""},
        ]}
        diff = DomSnapshotDiffer().diff(before, after)
        self.assertEqual(diff.focus_target, "Pass")
        kinds = {e.kind for e in diff.events}
        self.assertIn("FOCUS_CHANGED", kinds)
        self.assertIn("VALUE_CHANGED", kinds)

    def test_detects_layout_shift_above_threshold(self):
        before = {"role": "RootWebArea", "children": [
            {"id": "b1", "role": "button", "name": "Continue", "bounds": [100, 100, 80, 30]},
        ]}
        after = {"role": "RootWebArea", "children": [
            {"id": "b1", "role": "button", "name": "Continue", "bounds": [100, 200, 80, 30]},
        ]}
        diff = DomSnapshotDiffer(min_layout_shift_px=20.0).diff(before, after)
        self.assertTrue(any(e.kind == "LAYOUT_SHIFT" for e in diff.events))

    def test_identical_snapshots_report_no_changes(self):
        snap = {"role": "RootWebArea", "children": [{"id": "x", "role": "button", "name": "OK"}]}
        diff = DomSnapshotDiffer().diff(snap, snap)
        self.assertFalse(diff.has_changes)
        self.assertIn("No semantic DOM changes", diff.to_prompt_digest())

    def test_detects_removed_controls_without_ids(self):
        before = {"role": "RootWebArea", "children": [{"role": "button", "name": "Close"}]}
        after = {"role": "RootWebArea", "children": []}
        diff = DomSnapshotDiffer().diff(before, after)
        self.assertTrue(any(e.kind == "CONTROL_REMOVED" and e.name == "Close" for e in diff.events))

    def test_cli_default_and_file_pair(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main([])
        self.assertEqual(rc, 0)
        self.assertIn("MODAL_OPENED", buf.getvalue())

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f1, \
             tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f2:
            json.dump({"role": "RootWebArea", "children": []}, f1)
            json.dump({"role": "RootWebArea", "children": [{"id": "n", "role": "alert", "name": "Error!"}]}, f2)
            p1, p2 = f1.name, f2.name
        try:
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = main(["--before-file", p1, "--after-file", p2, "--format", "json"])
            self.assertEqual(rc2, 0)
            payload = json.loads(buf2.getvalue())
            self.assertEqual(payload["alerts_appeared"], ["Error!"])
        finally:
            os.remove(p1)
            os.remove(p2)
