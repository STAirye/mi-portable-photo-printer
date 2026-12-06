"""Printer error handling that does not need hardware."""

from __future__ import annotations

import unittest

from mizink.printer import PrinterError, _check_status


class StatusErrorTests(unittest.TestCase):
    def test_no_error_passes(self):
        _check_status({"error": 0, "category": "printing", "sub_category": "printing"})

    def test_no_paper_raises_with_code_and_hint(self):
        with self.assertRaises(PrinterError) as ctx:
            _check_status({"error": -7103, "category": "processing",
                           "sub_category": "load_paper"})
        message = str(ctx.exception)
        self.assertIn("-7103", message)
        self.assertIn("paper", message)

    def test_load_paper_7101_raises_with_hint(self):
        with self.assertRaises(PrinterError) as ctx:
            _check_status({"error": -7101, "category": "error",
                           "sub_category": "load_paper"})
        message = str(ctx.exception)
        self.assertIn("-7101", message)
        self.assertIn("paper", message)

    def test_unknown_error_still_raises(self):
        with self.assertRaises(PrinterError) as ctx:
            _check_status({"error": -9999, "category": "processing",
                           "sub_category": "printing"})
        self.assertIn("-9999", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
