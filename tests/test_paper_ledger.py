"""PaperLedger: manual counter, pending job, banner decisions (no Tk)."""

from __future__ import annotations

import unittest

from mizink.paper_ledger import PaperLedger, PaperWarning, pref_int


class PrefIntTests(unittest.TestCase):
    def test_defaults_and_clamping(self):
        self.assertEqual(pref_int(None), 0)
        self.assertEqual(pref_int("7"), 7)
        self.assertEqual(pref_int(3.9), 3)
        self.assertEqual(pref_int(-4), 0)
        self.assertEqual(pref_int("nope"), 0)


class DefaultsTests(unittest.TestCase):
    def test_constructor_defaults(self):
        led = PaperLedger()
        self.assertEqual((led.total, led.remaining), (0, 0))
        self.assertIs(led.pending, False)
        self.assertEqual(led.pending_sheets, 1)

    def test_constructor_keeps_explicit_values(self):
        led = PaperLedger(total=5, remaining=2, pending=True, pending_sheets=3)
        self.assertEqual((led.total, led.remaining), (5, 2))
        self.assertIs(led.pending, True)
        self.assertEqual(led.pending_sheets, 3)


class LoadTests(unittest.TestCase):
    def test_from_prefs_reads_both_keys(self):
        led = PaperLedger.from_prefs({"paper_total": 5, "paper_remaining": 2})
        self.assertEqual((led.total, led.remaining), (5, 2))

    def test_from_prefs_defaults_and_never_migrates(self):
        self.assertEqual(PaperLedger.from_prefs({}).total, 0)
        # Historical behaviour: total without remaining starts at zero sheets.
        led = PaperLedger.from_prefs({"paper_total": 10})
        self.assertEqual((led.total, led.remaining), (10, 0))

    def test_from_prefs_ignores_non_dict(self):
        self.assertEqual(PaperLedger.from_prefs(None).total, 0)
        self.assertEqual(PaperLedger.from_prefs([1, 2]).total, 0)

    def test_to_prefs_round_trip(self):
        led = PaperLedger.from_prefs({"paper_total": 20, "paper_remaining": 7})
        self.assertEqual(led.to_prefs(),
                         {"paper_total": 20, "paper_remaining": 7})
        self.assertEqual(PaperLedger.from_prefs(led.to_prefs()).remaining, 7)


class StateTests(unittest.TestCase):
    def test_enabled_and_low(self):
        self.assertFalse(PaperLedger(0, 0).enabled)
        self.assertTrue(PaperLedger(1, 0).enabled)
        self.assertFalse(PaperLedger(0, 3).low)
        self.assertFalse(PaperLedger(0, 2).low)
        self.assertTrue(PaperLedger(5, 2).low)
        self.assertFalse(PaperLedger(5, 3).low)

    def test_mark_pending_clamps_sheets(self):
        led = PaperLedger()
        led.mark_pending(-2)
        self.assertTrue(led.pending)
        self.assertEqual(led.pending_sheets, 0)
        led.mark_pending(3)
        self.assertEqual(led.pending_sheets, 3)


class NewPackTests(unittest.TestCase):
    def test_new_pack_resets_without_pending(self):
        led = PaperLedger(3, 1)
        led.new_pack(20)
        self.assertEqual((led.total, led.remaining), (20, 20))
        self.assertIs(led.pending, False)

    def test_acknowledged_pending_is_deducted(self):
        led = PaperLedger(10, 0)
        led.mark_pending(3)
        led.new_pack(20, acknowledge_pending=True)
        self.assertEqual((led.total, led.remaining), (20, 17))
        self.assertIs(led.pending, False)

    def test_unacknowledged_pending_keeps_full_pack(self):
        led = PaperLedger(10, 0)
        led.mark_pending(3)
        led.new_pack(20, acknowledge_pending=False)
        self.assertEqual((led.total, led.remaining), (20, 20))
        self.assertIs(led.pending, False)

    def test_new_pack_default_does_not_acknowledge_pending(self):
        led = PaperLedger(10, 0)
        led.mark_pending(3)
        led.new_pack(20)
        self.assertEqual(led.remaining, 20)

    def test_pending_larger_than_pack_clamps_to_zero(self):
        led = PaperLedger()
        led.mark_pending(30)
        led.new_pack(20, acknowledge_pending=True)
        self.assertEqual(led.remaining, 0)

    def test_pending_sheets_stays_until_the_next_error(self):
        led = PaperLedger()
        led.mark_pending(4)
        led.new_pack(20, acknowledge_pending=True)
        self.assertEqual(led.pending_sheets, 4)


class AdjustTests(unittest.TestCase):
    def test_adjust_raises_total_and_clears_pending(self):
        led = PaperLedger(10, 2)
        led.mark_pending(2)
        led.adjust(12)
        self.assertEqual((led.total, led.remaining), (12, 12))
        self.assertIs(led.pending, False)

    def test_adjust_never_lowers_total(self):
        led = PaperLedger(20, 5)
        led.adjust(3)
        self.assertEqual((led.total, led.remaining), (20, 3))

    def test_adjust_clamps_negative(self):
        led = PaperLedger(20, 5)
        led.adjust(-1)
        self.assertEqual(led.remaining, 0)


class ConsumeTests(unittest.TestCase):
    def test_disabled_counter_is_a_no_op(self):
        led = PaperLedger(0, 0)
        self.assertEqual(led.consume(5), 0)
        self.assertEqual((led.total, led.remaining), (0, 0))

    def test_consume_exact_and_clamped(self):
        led = PaperLedger(10, 9)
        self.assertEqual(led.consume(2), 2)
        self.assertEqual(led.remaining, 7)
        self.assertEqual(led.consume(99), 7)
        self.assertEqual(led.remaining, 0)
        self.assertEqual(led.consume(1), 0)

    def test_consume_zero_and_negative(self):
        led = PaperLedger(10, 9)
        self.assertEqual(led.consume(0), 0)
        self.assertEqual(led.consume(-3), 0)
        self.assertEqual(led.remaining, 9)


class WarningTests(unittest.TestCase):
    def test_disabled_or_empty_queue_has_no_banner(self):
        self.assertIsNone(PaperLedger(0, 0).warning(5, 1))
        self.assertIsNone(PaperLedger(10, 5).warning(0, 1))
        self.assertIsNone(PaperLedger(10, 5).warning(-2, 1))

    def test_exact_fit_has_no_banner(self):
        self.assertIsNone(PaperLedger(10, 5).warning(5, 1))
        self.assertIsNone(PaperLedger(10, 6).warning(3, 2))

    def test_need_banner_fields(self):
        aviso = PaperLedger(10, 5).warning(6, 1)
        self.assertIsInstance(aviso, PaperWarning)
        self.assertEqual(aviso.kind, "need")
        self.assertEqual((aviso.photos, aviso.copies, aviso.needed, aviso.remaining),
                         (6, 1, 6, 5))

    def test_copies_multiply_the_need(self):
        aviso = PaperLedger(10, 5).warning(3, 2)
        self.assertEqual((aviso.copies, aviso.needed), (2, 6))

    def test_last_sheet_is_a_need_banner_not_no_paper(self):
        aviso = PaperLedger(10, 1).warning(2, 1)
        self.assertEqual(aviso.kind, "need")
        self.assertEqual(aviso.remaining, 1)

    def test_no_paper_banner(self):
        aviso = PaperLedger(10, 0).warning(1, 1)
        self.assertEqual(aviso.kind, "no_paper")
        self.assertEqual(aviso.remaining, 0)

    def test_zero_photos_never_warns_even_with_a_bad_counter(self):
        led = PaperLedger(10, 0)
        led.remaining = -1
        self.assertIsNone(led.warning(0, 1))

    def test_copies_are_at_least_one(self):
        aviso = PaperLedger(10, 5).warning(6, 0)
        self.assertEqual((aviso.copies, aviso.needed), (1, 6))


class TrimLimitTests(unittest.TestCase):
    def test_trim_limit(self):
        self.assertEqual(PaperLedger(10, 5).trim_limit(2), 2)
        self.assertEqual(PaperLedger(10, 5).trim_limit(1), 5)
        self.assertEqual(PaperLedger(10, 0).trim_limit(3), 0)
        self.assertEqual(PaperLedger(10, 5).trim_limit(0), 5)


if __name__ == "__main__":
    unittest.main()
