import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "clients" / "windows"))

from typi3t_client.replacements import (  # noqa: E402
    MAX_RULES,
    apply_replacements,
    clean_replacements,
)


class ApplyTests(unittest.TestCase):
    def test_simple_phrase(self):
        rules = {"چت جی پی تی": "ChatGPT"}
        self.assertEqual(apply_replacements("من از چت جی پی تی استفاده می‌کنم", rules),
                         "من از ChatGPT استفاده می‌کنم")

    def test_longest_phrase_wins(self):
        rules = {"چت": "chat", "چت جی پی تی": "ChatGPT"}
        self.assertEqual(apply_replacements("چت جی پی تی خوب است", rules), "ChatGPT خوب است")

    def test_only_whole_words(self):
        rules = {"سی": "C"}
        self.assertEqual(apply_replacements("سیب و سی", rules), "سیب و C")
        self.assertEqual(apply_replacements("سی، سی.", rules), "C، C.")
        self.assertEqual(apply_replacements("بسیار", rules), "بسیار")

    def test_half_space_is_optional(self):
        rules = {"می‌خواهم": "می‌خوام"}
        for text in ("می‌خواهم", "میخواهم", "می خواهم"):
            self.assertEqual(apply_replacements(text, rules), "می‌خوام")

    def test_space_matches_half_space(self):
        rules = {"چت جی پی تی": "ChatGPT"}
        self.assertEqual(apply_replacements("چت‌جی‌پی‌تی", rules), "ChatGPT")

    def test_latin_is_case_insensitive(self):
        rules = {"vs code": "VS Code"}
        self.assertEqual(apply_replacements("Vs Code و VS CODE", rules),
                         "VS Code و VS Code")

    def test_persian_letter_variants(self):
        rules = {"کد": "code"}
        self.assertEqual(apply_replacements("كد و کد", rules), "code و code")

    def test_idempotent(self):
        rules = {"چت جی پی تی": "ChatGPT"}
        once = apply_replacements("چت جی پی تی", rules)
        self.assertEqual(apply_replacements(once, rules), once)

    def test_replacements_do_not_cascade(self):
        rules = {"الف": "ب", "ب": "ج"}
        self.assertEqual(apply_replacements("الف", rules), "ب")

    def test_multiple_matches(self):
        rules = {"ای پی آی": "API"}
        self.assertEqual(apply_replacements("ای پی آی و ای پی آی", rules), "API و API")

    def test_empty_inputs(self):
        self.assertEqual(apply_replacements("", {"a": "b"}), "")
        self.assertEqual(apply_replacements("متن", {}), "متن")
        self.assertEqual(apply_replacements("متن", None), "متن")

    def test_empty_target_deletes_the_phrase(self):
        self.assertEqual(apply_replacements("امم بله", {"امم": ""}), "بله")


class ValidationTests(unittest.TestCase):
    def test_strips_whitespace(self):
        self.assertEqual(clean_replacements({"  کد  ": "  code  "}), {"کد": "code"})

    def test_rejects_bad_shapes(self):
        for value in (["a"], "a", 3):
            with self.assertRaises(ValueError):
                clean_replacements(value)
        with self.assertRaises(ValueError):
            clean_replacements({"": "x"})
        with self.assertRaises(ValueError):
            clean_replacements({"a": 1})
        with self.assertRaises(ValueError):
            clean_replacements({"a\nb": "x"})

    def test_rejects_too_many_rules(self):
        rules = {"k%d" % i: "v" for i in range(MAX_RULES + 1)}
        with self.assertRaises(ValueError):
            clean_replacements(rules)

    def test_none_is_empty(self):
        self.assertEqual(clean_replacements(None), {})


if __name__ == "__main__":
    unittest.main()
