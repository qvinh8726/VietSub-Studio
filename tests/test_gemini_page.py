"""The Gemini Notebook page flow, driven against a scripted page instead of a browser."""
import unittest
from unittest.mock import patch

try:
    from . import _isolation  # python -m unittest tests.test_gemini_page
except ImportError:
    import _isolation  # noqa: F401  (python -m unittest discover -s tests)

import app
from vietsub.services.translate import gemini

SOURCE = "1\n00:00:01,000 --> 00:00:02,000\n你好\n\n2\n00:00:03,000 --> 00:00:04,000\n我们走吧\n"
TRANSLATED = "1\n00:00:01,000 --> 00:00:02,000\nXin chào\n\n2\n00:00:03,000 --> 00:00:04,000\nChúng ta đi thôi\n"
INPUT, SUBMIT, RESPONSE, STOP = "div.ql-editor", "button.send", "div.reply", "button.stop-button"


class Element:
    def __init__(self, text="", *, visible=True, enabled=True, blocks=(), fails=False):
        self.text, self.visible, self.enabled, self.blocks, self.fails = text, visible, enabled, list(blocks), fails
        self.clicks, self.filled = 0, None

    def is_visible(self):
        return self.visible

    def is_enabled(self):
        return self.enabled

    def inner_text(self):
        return self.text() if callable(self.text) else self.text

    def click(self, timeout=None):
        if self.fails:
            raise RuntimeError("element is detached")
        self.clicks += 1

    def focus(self):
        pass

    def fill(self, value, timeout=None):
        if self.fails:
            raise TimeoutError("fill timed out")
        self.filled = value

    def locator(self, selector):
        return Locator(self.blocks if selector == "pre" else [])


class Locator:
    def __init__(self, elements):
        self.elements = list(elements)

    def count(self):
        return len(self.elements)

    def nth(self, index):
        return self.elements[index]

    @property
    def first(self):
        return self.elements[0]

    @property
    def last(self):
        return self.elements[-1]

    def all_inner_texts(self):
        return [element.inner_text() for element in self.elements]


class Page:
    def __init__(self, url="https://notebooklm.google.com/notebook/abc", **elements):
        self.url, self.elements, self.waited = url, elements, 0

    def locator(self, selector):
        if selector == "broken":
            raise RuntimeError("bad selector")
        return Locator(self.elements.get(selector, []))

    def wait_for_timeout(self, milliseconds):
        self.waited += milliseconds


class GeminiPageTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(app, "log_to_app"))
        self.enterContext(patch.object(gemini.time, "sleep"))
        self.enterContext(patch.object(app, "cancel_event", app.Event()))
        self.enterContext(patch.object(app, "shutdown_event", app.Event()))

    def test_the_first_visible_and_enabled_element_wins_and_a_bad_selector_is_skipped(self):
        hidden, disabled, usable = Element(visible=False), Element(enabled=False), Element()
        page = Page(a=[hidden], b=[disabled, usable])
        self.assertIs(gemini.first_visible_locator(page, ("broken", "a", "b")), disabled)
        self.assertIs(gemini.first_visible_locator(page, ("broken", "a", "b"), require_enabled=True), usable)
        self.assertIsNone(gemini.first_visible_locator(page, ("a", "missing")))

    def test_a_google_sign_in_page_or_a_sign_in_button_means_login_is_needed(self):
        self.assertTrue(gemini.edge_page_needs_login(Page("https://accounts.google.com/v3/signin")))
        self.assertTrue(gemini.edge_page_needs_login(Page("https://myaccount.accounts.google.com/")))
        self.assertFalse(gemini.edge_page_needs_login(Page("https://notaccounts.google.com.evil.example/")))
        self.assertTrue(gemini.edge_page_needs_login(Page(**{app.GEMINI_LOGIN_SELECTORS[1]: [Element("Sign in")]})))
        self.assertFalse(gemini.edge_page_needs_login(Page(**{INPUT: [Element()]})))

    def test_waiting_for_the_prompt_ends_on_the_prompt_on_login_or_on_the_deadline(self):
        prompt = Element()
        self.assertIs(gemini.wait_for_gemini_prompt(Page(**{INPUT: [prompt]})), prompt)
        self.assertIsNone(gemini.wait_for_gemini_prompt(Page("https://accounts.google.com/signin")))
        empty = Page()
        with patch.object(gemini.time, "monotonic", side_effect=[0, 5, 16]):
            self.assertIsNone(gemini.wait_for_gemini_prompt(empty, timeout_seconds=15))
        self.assertEqual(empty.waited, 500, "it polled once before the deadline passed")
        app.cancel_event.set()
        with self.assertRaises(app.WorkflowCancelled):
            gemini.wait_for_gemini_prompt(Page())

    def test_the_last_reply_and_the_stop_button(self):
        first, last = Element("cũ"), Element("mới")
        page = Page(**{RESPONSE: [first, last], STOP: [Element()]})
        self.assertIs(gemini.find_last_response(page, ("div.none", RESPONSE)), last)
        self.assertIsNone(gemini.find_last_response(page, ("div.none",)))
        self.assertTrue(gemini.is_gemini_generating(page))
        self.assertTrue(gemini.stop_gemini_generation(page))
        self.assertEqual(page.elements[STOP][0].clicks, 1)
        self.assertFalse(gemini.is_gemini_generating(Page(**{STOP: [Element(visible=False)]})))
        self.assertFalse(gemini.stop_gemini_generation(Page(**{STOP: [Element(fails=True)]})))

    def chunk(self, page, prompt):
        return gemini.translate_gemini_chunk(page, prompt, (RESPONSE,), (SUBMIT,), SOURCE, 1, 1, None,
                                             source_lang="ch", glossary=None)

    def test_a_chunk_is_sent_once_and_read_when_the_reply_stops_growing(self):
        # The reply grows while the stop button shows, then stays the same for three polls.
        texts = iter(["", "1\n00:00:01,000 -->", TRANSLATED, TRANSLATED, TRANSLATED, TRANSLATED, TRANSLATED, TRANSLATED])
        seen = {"text": ""}
        stop = Element()

        def reply_text():
            seen["text"] = next(texts, TRANSLATED)
            stop.visible = seen["text"] != TRANSLATED
            return seen["text"]

        reply = Element(reply_text, blocks=[Element(TRANSLATED)])
        prompt, submit = Element(), Element()
        page = Page(**{RESPONSE: [reply], SUBMIT: [submit], STOP: [stop]})
        result = self.chunk(page, prompt)
        self.assertEqual(result.strip(), TRANSLATED.strip())
        self.assertEqual(submit.clicks, 1)
        self.assertIn("你好", prompt.filled)
        self.assertIn("我们走吧", prompt.filled)

    def test_a_chunk_that_cannot_be_typed_or_sent_fails_before_anything_is_submitted(self):
        submit = Element()
        with self.assertRaisesRegex(RuntimeError, r"Không thể nạp đoạn dịch 1/1 .*TimeoutError"):
            self.chunk(Page(**{SUBMIT: [submit]}), Element(fails=True))
        with self.assertRaisesRegex(RuntimeError, "Không tìm thấy nút gửi"):
            self.chunk(Page(**{SUBMIT: [Element(enabled=False)]}), Element())
        self.assertEqual(submit.clicks, 0)

    def test_cancelling_while_gemini_answers_presses_stop_and_ends_the_job(self):
        stop, submit = Element(), Element()
        page = Page(**{RESPONSE: [Element("đang trả lời")], SUBMIT: [submit], STOP: [stop]})
        submit.click = lambda timeout=None: app.cancel_event.set()
        with self.assertRaises(app.WorkflowCancelled):
            self.chunk(page, Element())
        self.assertEqual(stop.clicks, 1)

    def test_a_reply_that_never_settles_is_stopped_after_five_minutes(self):
        stop = Element()
        page = Page(**{RESPONSE: [Element("đang trả lời")], SUBMIT: [Element()], STOP: [stop]})
        with patch.object(gemini.time, "monotonic", side_effect=[0, 10, 301]), self.assertRaisesRegex(TimeoutError, "quá 5 phút"):
            self.chunk(page, Element())
        self.assertEqual(stop.clicks, 1)


if __name__ == "__main__":
    unittest.main()
