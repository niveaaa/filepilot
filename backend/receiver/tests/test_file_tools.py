import unittest

from backend.receiver.file_tools import FileTools


class FileToolsTests(unittest.TestCase):
    def test_count_words(self) -> None:
        self.assertEqual(FileTools.count_words("one two\nthree"), 3)

    def test_count_words_empty_text(self) -> None:
        self.assertEqual(FileTools.count_words("  \n\t"), 0)


if __name__ == "__main__":
    unittest.main()
