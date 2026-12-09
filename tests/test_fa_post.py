import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "core"))

from voicecore.asr import FakeTranscriber  # noqa: E402
from voicecore.session import DictationSession, SessionConfig  # noqa: E402
from voicecore.text import normalize_numbers, post_process, rejoin_prefixes  # noqa: E402


class NumberTests(unittest.TestCase):
    def test_two_word_numbers(self):
        self.assertEqual(normalize_numbers("بیست و سه"), "23")
        self.assertEqual(normalize_numbers("سی و پنج"), "35")

    def test_hundreds_and_scales(self):
        self.assertEqual(normalize_numbers("صد و بیست"), "120")
        self.assertEqual(normalize_numbers("هزار و دویست"), "1200")
        self.assertEqual(normalize_numbers("دو هزار و پانصد"), "2500")
        self.assertEqual(normalize_numbers("یک میلیون و دویست هزار"), "1200000")

    def test_small_single_digits_stay_words(self):
        self.assertEqual(normalize_numbers("یک کتاب و هشت تا"), "یک کتاب و هشت تا")

    def test_larger_single_number_becomes_digits(self):
        self.assertEqual(normalize_numbers("دوازده"), "12")
        self.assertEqual(normalize_numbers("بیست"), "20")

    def test_bare_scale_stays_a_word(self):
        self.assertEqual(normalize_numbers("هزار"), "هزار")

    def test_independent_numbers_are_not_merged(self):
        self.assertEqual(normalize_numbers("چهار و پنج"), "چهار و پنج")
        self.assertEqual(normalize_numbers("بیست و پنج و ده"), "25 و 10")
        self.assertEqual(normalize_numbers("سه بیست"), "سه 20")

    def test_wrong_order_is_not_merged(self):
        self.assertEqual(normalize_numbers("سه هزار"), "3000")
        self.assertEqual(normalize_numbers("سه صد"), "سه 100")

    def test_decimals(self):
        self.assertEqual(normalize_numbers("سه ممیز چهارده"), "3.14")
        self.assertEqual(normalize_numbers("صفر ممیز پنج"), "0.5")
        self.assertEqual(normalize_numbers("صفر ممیز صفر پنج"), "0.05")

    def test_glued_numbers(self):
        self.assertEqual(normalize_numbers("سی\u200cوپنج"), "35")
        self.assertEqual(normalize_numbers("بیست\u200cوسه"), "23")
        self.assertEqual(normalize_numbers("بیستوسه"), "23")

    def test_punctuation_is_preserved(self):
        self.assertEqual(normalize_numbers("بیست،"), "20،")
        self.assertEqual(
            normalize_numbers("قیمتش بیست و سه هزار تومان است."),
            "قیمتش 23000 تومان است.",
        )

    def test_words_around_numbers(self):
        self.assertEqual(
            normalize_numbers("از ساعت بیست و یک تا بیست و دو"),
            "از ساعت 21 تا 22",
        )

    def test_empty(self):
        self.assertEqual(normalize_numbers(""), "")
        self.assertEqual(normalize_numbers("سلام دنیا"), "سلام دنیا")


class RejoinTests(unittest.TestCase):
    def test_standalone_prefix_is_joined(self):
        self.assertEqual(rejoin_prefixes("می کنم"), "می\u200cکنم")
        self.assertEqual(rejoin_prefixes("نمی روم"), "نمی\u200cروم")

    def test_already_joined_is_unchanged(self):
        value = "می\u200cخواهم"
        self.assertEqual(rejoin_prefixes(value), value)

    def test_only_whole_words(self):
        self.assertEqual(rejoin_prefixes("نیمه کاره"), "نیمه کاره")
        self.assertEqual(rejoin_prefixes("میز"), "میز")

    def test_sentence(self):
        self.assertEqual(
            rejoin_prefixes("می کنم و نمی روم"),
            "می\u200cکنم و نمی\u200cروم",
        )


class PostProcessTests(unittest.TestCase):
    def test_combined(self):
        self.assertEqual(
            post_process("می کنم بیست و سه تا"),
            "می\u200cکنم 23 تا",
        )

    def test_empty(self):
        self.assertEqual(post_process(""), "")


class SessionIntegrationTests(unittest.TestCase):
    def _session(self, text: str, **config) -> DictationSession:
        settings = dict(session_id="s1", max_seconds=10.0)
        settings.update(config)
        session = DictationSession(SessionConfig(**settings), FakeTranscriber(text))
        session.push_audio(b"\x00\x00" * 160)
        return session

    def test_session_applies_post_processing(self):
        event = self._session("می کنم بیست و سه").stop()
        self.assertEqual(event["text"], "می\u200cکنم 23")

    def test_session_can_disable_post_processing(self):
        event = self._session("می کنم بیست و سه", post_process=False).stop()
        self.assertEqual(event["text"], "می کنم بیست و سه")

    def test_session_skips_post_processing_for_other_languages(self):
        event = self._session("می کنم بیست و سه", language="en").stop()
        self.assertEqual(event["text"], "می کنم بیست و سه")


if __name__ == "__main__":
    unittest.main()
