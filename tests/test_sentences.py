import unittest

from brain.sentences import SentenceBuffer


class SentenceTest(unittest.TestCase):
    def test_only_first_segment_has_aggressive_boundary(self):
        cutter = SentenceBuffer()
        self.assertEqual(cutter.feed("今天我们先从这里开始，"), ["今天我们先从这里开始，"])
        self.assertEqual(cutter.feed("下一步我们聊另一件事，"), [])
        self.assertEqual(cutter.feed("然后举个例子。"), ["下一步我们聊另一件事，然后举个例子。"])

    def test_english_first_segment_threshold(self):
        cutter = SentenceBuffer()
        self.assertEqual(cutter.feed("Wait three words, then"), [])
        self.assertEqual(cutter.feed(" try it again—"), ["Wait three words, then try it again—"])
        self.assertEqual(cutter.feed("Take it very slowly: it helps!"), ["Take it very slowly: it helps!"])

    def test_dots_across_chunks(self):
        cutter = SentenceBuffer()
        for piece in ("Ask Mr.", " Jones and Dr.", " Lee about v2.", "0 at example.", "com and 1.", "5."):
            self.assertEqual(cutter.feed(piece), [])
        self.assertEqual(cutter.feed(" Then go!"), ["Ask Mr. Jones and Dr. Lee about v2.0 at example.com and 1.5.",
                                                    "Then go!"])
        self.assertEqual(cutter.feed("Go."), [])
        self.assertEqual(cutter.finish(), "Go.")

    def test_tag_fragment_is_not_spoken(self):
        cutter = SentenceBuffer()
        self.assertEqual(cutter.feed("[no"), [])
        self.assertEqual(cutter.feed("d]你好。"), ["你好。"])
        self.assertEqual(cutter.feed("[til?"), [])
        self.assertEqual(cutter.feed("t]再见。"), ["再见。"])
        self.assertEqual(cutter.feed("[til"), [])
        self.assertEqual(cutter.finish(), "")

    def test_ascii_dash_does_not_split_url_scheme(self):
        cutter = SentenceBuffer()
        self.assertEqual(cutter.feed("Go to the site https://example.com-"), [])
        self.assertEqual(cutter.feed("-"), ["Go to the site https://example.com--"])
