import json
from pathlib import Path
import tempfile
import unittest

from compare import compare
from evals import report
from suite import CASES


class Comparison(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.files = [Path(folder.name) / p for p in ("old", "new")]
        self.cases = [c for c in CASES if c.domain == "math"]
        for file, mistake in zip(self.files, self.cases):
            pred = {c.id: c.answer if c != mistake else None for c in self.cases}
            file.write_text(json.dumps(report(self.cases, pred, "score")), encoding="utf-8")

    def test_equal_totals_can_hide_changes(self):
        row = compare(*self.files)["math"]
        self.assertEqual(row, {"total": 4, "before": 3, "after": 3, "gained": ["arith-1"], "lost": ["arith-2"]})

    def test_invalid_inputs(self):
        original = self.files[0].read_text()
        for change in ({"mode": "reference_self_check"}, {"rasengan": True}, {"version": "0"},
                       {"items": []}, {"items": [{"id": c.id, "status": "missing"} for c in self.cases]}):
            with self.subTest(change=change):
                self.files[0].write_text(json.dumps(json.loads(original) | change))
                with self.assertRaises(ValueError):
                    compare(*self.files)
