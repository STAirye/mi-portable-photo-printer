"""Translation catalogue and queue-math tests (no hardware, no window)."""

from __future__ import annotations

import string
import unittest
from pathlib import Path

from mizink import i18n
from mizink.queue_math import (
    fotos_pendientes,
    hojas_consumidas,
    hojas_necesarias,
    recortar_impresas,
)

_GUI = Path(__file__).resolve().parent.parent / "mizink" / "gui.py"


def _placeholders(text: str) -> set[str]:
    return {campo for _, campo, _, _ in string.Formatter().parse(text) if campo}


class CatalogueTests(unittest.TestCase):
    def test_both_languages_have_the_same_keys(self):
        es = set(i18n._CATALOG["es"])
        en = set(i18n._CATALOG["en"])
        self.assertEqual(es - en, set(), "missing English keys")
        self.assertEqual(en - es, set(), "keys only in English")

    def test_placeholders_match_between_languages(self):
        for clave, texto_es in i18n._CATALOG["es"].items():
            texto_en = i18n._CATALOG["en"][clave]
            self.assertEqual(
                _placeholders(texto_es), _placeholders(texto_en),
                f"placeholder mismatch in {clave!r}",
            )

    def test_every_key_used_by_the_gui_exists(self):
        import re

        fuente = _GUI.read_text(encoding="utf-8")
        usadas = set(re.findall(r'tr\(\s*"([a-z0-9_]+)"', fuente))
        self.assertGreater(len(usadas), 40)
        faltan = usadas - set(i18n._CATALOG["es"])
        self.assertEqual(faltan, set(), f"keys missing from the catalogue: {faltan}")


class TranslateTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language(i18n.DEFAULT)

    def test_default_is_spanish(self):
        i18n.set_language(None)
        self.assertEqual(i18n.get_language(), "es")
        self.assertIn("papel", i18n.tr("paper_confirm").lower())

    def test_english_translation_and_format(self):
        i18n.set_language("en")
        self.assertEqual(i18n.tr("btn_print"), "Print")
        self.assertIn("4", i18n.tr("printed_summary", x=4, y=4))
        self.assertIn("sheets", i18n.tr("banner_need", necesarias=4, detalle="", restantes=3))

    def test_unknown_language_keeps_default(self):
        self.assertEqual(i18n.set_language("fr"), "es")
        self.assertEqual(i18n.set_language("en"), "en")

    def test_missing_key_does_not_raise(self):
        self.assertEqual(i18n.tr("no_existe_esta_clave"), "no_existe_esta_clave")

    def test_label_round_trip(self):
        for codigo, etiqueta in i18n.LANGUAGES.items():
            self.assertEqual(i18n.language_from_label(etiqueta), codigo)


class QueueMathTests(unittest.TestCase):
    """The paper banner counts the photos still queued, not the whole list."""

    def test_pending_photos(self):
        self.assertEqual(fotos_pendientes(4, 0), 4)
        self.assertEqual(fotos_pendientes(4, 3), 1)
        self.assertEqual(fotos_pendientes(4, 4), 0)
        self.assertEqual(fotos_pendientes(4, 9), 0)

    def test_sheets_needed_with_copies(self):
        self.assertEqual(hojas_necesarias(3, 1), 3)
        self.assertEqual(hojas_necesarias(3, 2), 6)
        self.assertEqual(hojas_necesarias(0, 3), 0)

    def test_mid_queue_banner_uses_remaining_photos(self):
        # 6 photos queued, 4 already printed, 5 sheets left, 1 copy: fits.
        pendientes = fotos_pendientes(6, 4)
        self.assertFalse(hojas_necesarias(pendientes, 1) > 5)
        # The old full-list check (6 > 5) was the false positive.
        self.assertTrue(hojas_necesarias(6, 1) > 5)

    def test_recortar_impresas_drops_printed_photos(self):
        # After a cancel/error with 1 of 3 printed, only the remaining 2 stay
        # (F-07): the next run must not reprint the already-printed photo.
        self.assertEqual(recortar_impresas(["a", "b", "c"], 1), ["b", "c"])
        self.assertEqual(recortar_impresas(["a", "b", "c"], 0), ["a", "b", "c"])
        self.assertEqual(recortar_impresas(["a", "b"], 3), [])
        self.assertEqual(recortar_impresas([], 1), [])

    def test_hojas_consumidas_measured_vs_fallback(self):
        # The printer's own count wins (0 means none were printed) (F-08).
        self.assertEqual(hojas_consumidas(2, 3), 2)
        self.assertEqual(hojas_consumidas(0, 3), 0)
        # Unknown count -> the requested copies are the upper bound.
        self.assertEqual(hojas_consumidas(None, 3), 3)


if __name__ == "__main__":
    unittest.main()
