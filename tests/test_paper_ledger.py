"""PaperLedger: manual counter, lifetime counter, warnings (no Tk)."""

from __future__ import annotations

import unittest

from mizink.paper_ledger import PaperLedger, PaperWarning, counter_int, pref_int


class PrefIntTests(unittest.TestCase):
    def test_defaults_and_clamping(self):
        self.assertEqual(pref_int(None), 0)
        self.assertEqual(pref_int("7"), 7)
        self.assertEqual(pref_int(3.9), 3)
        self.assertEqual(pref_int(-4), 0)
        self.assertEqual(pref_int("nope"), 0)


class CounterIntTests(unittest.TestCase):
    def test_accepts_non_negative_ints(self):
        self.assertEqual(counter_int(0), 0)
        self.assertEqual(counter_int(42), 42)
        self.assertEqual(counter_int("42"), 42)
        self.assertEqual(counter_int(42.9), 42)

    def test_rejects_missing_garbage_bool_and_negative(self):
        self.assertIsNone(counter_int(None))
        self.assertIsNone(counter_int(True))
        self.assertIsNone(counter_int(False))
        self.assertIsNone(counter_int(-1))
        self.assertIsNone(counter_int("nope"))
        self.assertIsNone(counter_int(object()))


class DefaultsTests(unittest.TestCase):
    def test_constructor_defaults(self):
        led = PaperLedger()
        self.assertEqual((led.total, led.remaining), (0, 0))
        self.assertIsNone(led.baseline)
        self.assertIsNone(led.counter)
        self.assertFalse(led.anchored)

    def test_constructor_keeps_explicit_values(self):
        led = PaperLedger(total=5, remaining=2, baseline=100, counter=103)
        self.assertEqual((led.total, led.remaining), (5, 2))
        self.assertEqual((led.baseline, led.counter), (100, 103))
        self.assertTrue(led.anchored)

    def test_half_an_anchor_is_dropped(self):
        only_baseline = PaperLedger(total=5, remaining=2, baseline=100)
        self.assertIsNone(only_baseline.baseline)
        self.assertIsNone(only_baseline.counter)
        only_counter = PaperLedger(total=5, remaining=2, counter=100)
        self.assertIsNone(only_counter.baseline)
        self.assertIsNone(only_counter.counter)

    def test_invalid_anchor_values_are_dropped(self):
        led = PaperLedger(total=5, remaining=2, baseline="x", counter=-1)
        self.assertIsNone(led.baseline)
        self.assertIsNone(led.counter)


class LoadTests(unittest.TestCase):
    def test_from_prefs_reads_all_keys(self):
        led = PaperLedger.from_prefs({
            "paper_total": 5,
            "paper_remaining": 2,
            "paper_baseline": 100,
            "paper_counter": 103,
        })
        self.assertEqual((led.total, led.remaining), (5, 2))
        self.assertEqual((led.baseline, led.counter), (100, 103))

    def test_from_prefs_old_config_has_no_anchor(self):
        led = PaperLedger.from_prefs({"paper_total": 5, "paper_remaining": 2})
        self.assertEqual((led.total, led.remaining), (5, 2))
        self.assertIsNone(led.baseline)
        self.assertIsNone(led.counter)

    def test_from_prefs_defaults(self):
        self.assertEqual(PaperLedger.from_prefs({}).total, 0)
        led = PaperLedger.from_prefs({"paper_total": 10})
        self.assertEqual((led.total, led.remaining), (10, 0))

    def test_from_prefs_ignores_non_dict(self):
        self.assertEqual(PaperLedger.from_prefs(None).total, 0)
        self.assertEqual(PaperLedger.from_prefs([1, 2]).total, 0)

    def test_to_prefs_round_trip(self):
        led = PaperLedger.from_prefs({
            "paper_total": 20,
            "paper_remaining": 7,
            "paper_baseline": 100,
            "paper_counter": 113,
        })
        self.assertEqual(led.to_prefs(), {
            "paper_total": 20,
            "paper_remaining": 7,
            "paper_baseline": 100,
            "paper_counter": 113,
        })
        self.assertEqual(PaperLedger.from_prefs(led.to_prefs()).to_prefs(),
                         led.to_prefs())


class StateTests(unittest.TestCase):
    def test_enabled_and_low(self):
        self.assertFalse(PaperLedger(0, 0).enabled)
        self.assertTrue(PaperLedger(1, 0).enabled)
        self.assertFalse(PaperLedger(0, 3).low)
        self.assertFalse(PaperLedger(0, 2).low)
        self.assertTrue(PaperLedger(5, 2).low)
        self.assertFalse(PaperLedger(5, 3).low)

    def test_anchored_needs_enabled_and_a_full_reading(self):
        self.assertFalse(PaperLedger(0, 0, 100, 100).anchored)
        self.assertFalse(PaperLedger(5, 5).anchored)
        self.assertTrue(PaperLedger(5, 5, 100, 100).anchored)


class NewPackTests(unittest.TestCase):
    def test_new_pack_resets_and_clears_an_old_anchor(self):
        led = PaperLedger(3, 1, 100, 102)
        led.new_pack(20)
        self.assertEqual((led.total, led.remaining), (20, 20))
        self.assertEqual((led.baseline, led.counter), (102, 102))
        self.assertTrue(led.anchored)

    def test_new_pack_without_any_reading_stays_unanchored(self):
        led = PaperLedger(3, 1)
        led.new_pack(20)
        self.assertEqual((led.total, led.remaining), (20, 20))
        self.assertIsNone(led.baseline)
        self.assertIsNone(led.counter)
        self.assertFalse(led.anchored)

    def test_new_pack_uses_a_fresh_reading(self):
        led = PaperLedger(3, 1, 100, 102)
        led.new_pack(20, printed_total=110)
        self.assertEqual((led.baseline, led.counter), (110, 110))
        self.assertEqual(led.remaining, 20)

    def test_new_pack_ignores_a_bad_fresh_reading(self):
        led = PaperLedger(3, 1, 100, 102)
        led.new_pack(20, printed_total=-5)
        self.assertEqual((led.baseline, led.counter), (102, 102))

    def test_new_pack_clamps_and_zero_disables(self):
        led = PaperLedger(3, 1, 100, 102)
        led.new_pack(-4)
        self.assertEqual((led.total, led.remaining), (0, 0))
        self.assertEqual((led.baseline, led.counter), (102, 102))
        self.assertFalse(led.anchored)
        self.assertFalse(led.enabled)


class AdjustTests(unittest.TestCase):
    def test_adjust_raises_total_and_clamps_negative(self):
        led = PaperLedger(20, 5, 100, 105)
        led.adjust(3)
        self.assertEqual((led.total, led.remaining), (20, 3))
        led.adjust(-1)
        self.assertEqual(led.remaining, 0)

    def test_adjust_never_lowers_total(self):
        led = PaperLedger(20, 5)
        led.adjust(3)
        self.assertEqual((led.total, led.remaining), (20, 3))

    def test_adjust_raises_total_to_the_correction(self):
        led = PaperLedger(10, 2)
        led.adjust(12)
        self.assertEqual((led.total, led.remaining), (12, 12))

    def test_adjust_moves_the_anchor_to_keep_the_correction(self):
        led = PaperLedger(10, 10, 100, 100)
        led.adjust(5)
        self.assertEqual(led.baseline, 95)
        # One more sheet at the printer: the manual 5 becomes 4.
        self.assertEqual(led.observe(101), 1)
        self.assertEqual(led.remaining, 4)

    def test_adjust_without_a_counter_clears_the_anchor(self):
        led = PaperLedger(10, 10)
        led.adjust(5)
        self.assertIsNone(led.baseline)
        self.assertIsNone(led.counter)

    def test_adjust_on_a_disabled_counter_clears_the_anchor(self):
        led = PaperLedger(0, 0, 100, 100)
        led.adjust(0)
        self.assertIsNone(led.baseline)
        self.assertIsNone(led.counter)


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

    def test_consume_does_not_move_the_anchor(self):
        led = PaperLedger(10, 10, 100, 100)
        led.consume(2)
        self.assertEqual((led.baseline, led.counter), (100, 100))
        led.observe(102)
        self.assertEqual(led.remaining, 8)


class ObserveTests(unittest.TestCase):
    def test_bad_reading_is_ignored(self):
        for value in (None, "nope", -1, True):
            led = PaperLedger(10, 7, 100, 103)
            self.assertIsNone(led.observe(value))
            self.assertEqual((led.remaining, led.baseline, led.counter),
                             (7, 100, 103))

    def test_disabled_counter_is_a_no_op(self):
        led = PaperLedger(0, 0)
        self.assertIsNone(led.observe(100))
        self.assertIsNone(led.baseline)
        self.assertIsNone(led.counter)

    def test_first_reading_anchors_to_the_manual_state(self):
        led = PaperLedger(10, 9)
        self.assertEqual(led.observe(100), 0)
        self.assertEqual((led.remaining, led.baseline, led.counter),
                         (9, 99, 100))
        # The next sheet is counted from the anchor.
        self.assertEqual(led.observe(101), 1)
        self.assertEqual(led.remaining, 8)

    def test_first_reading_at_zero_remaining_anchors_to_total(self):
        led = PaperLedger(10, 0)
        led.observe(100)
        self.assertEqual(led.baseline, 90)
        self.assertEqual(led.remaining, 0)

    def test_anchored_reading_sets_the_absolute_remaining(self):
        led = PaperLedger(10, 10, 100, 100)
        self.assertEqual(led.observe(103), 3)
        self.assertEqual(led.remaining, 7)
        self.assertEqual(led.counter, 103)

    def test_repeated_reading_is_idempotent(self):
        led = PaperLedger(10, 7, 100, 103)
        self.assertEqual(led.observe(103), 0)
        self.assertEqual(led.remaining, 7)

    def test_stale_reading_does_not_undo_a_provisional_consumption(self):
        # The job's event has not arrived yet; the same counter reading must
        # not restore the sheets the fallback already deducted.
        led = PaperLedger(10, 10, 100, 100)
        led.consume(2)
        self.assertEqual(led.observe(100), 0)
        self.assertEqual(led.remaining, 8)
        # The fresh event then confirms the same value.
        self.assertEqual(led.observe(102), 0)
        self.assertEqual(led.remaining, 8)

    def test_reading_can_restore_a_provisional_over_deduction(self):
        led = PaperLedger(10, 2, 100, 105)
        self.assertEqual(led.observe(106), -2)
        self.assertEqual(led.remaining, 4)

    def test_big_jump_clamps_at_zero(self):
        led = PaperLedger(10, 10, 100, 100)
        self.assertEqual(led.observe(999), 10)
        self.assertEqual(led.remaining, 0)

    def test_backwards_counter_re_anchors_and_preserves_remaining(self):
        led = PaperLedger(10, 5, 100, 105)
        self.assertEqual(led.observe(102), 0)
        self.assertEqual((led.remaining, led.baseline, led.counter),
                         (5, 97, 102))
        self.assertEqual(led.observe(103), 1)
        self.assertEqual(led.remaining, 4)

    def test_external_print_while_the_gui_was_away_is_counted(self):
        # New pack anchored at 100; the GUI saw two sheets, then was closed.
        led = PaperLedger(10, 10, 100, 100)
        led.consume(2)
        led.observe(102)
        self.assertEqual(led.remaining, 8)
        # A paused job resumed outside the GUI: the next reading is 103.
        self.assertEqual(led.observe(103), 1)
        self.assertEqual(led.remaining, 7)

    def test_reading_does_not_go_above_total(self):
        # A corrupt prefs anchor (baseline > counter) would otherwise make the
        # formula exceed the pack size; the upper clamp keeps the display sane.
        led = PaperLedger(10, 5, 110, 105)
        self.assertEqual(led.observe(106), -5)
        self.assertEqual(led.remaining, 10)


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
