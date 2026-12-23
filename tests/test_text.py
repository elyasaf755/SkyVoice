import unittest

from skyvoice.text import sentences


class Sentences(unittest.TestCase):
    def test_no_ends_a_sentence_unless_a_number_follows(self):
        self.assertEqual(sentences("The answer is no. Then we go on."), ["The answer is no.", "Then we go on."])
        self.assertEqual(sentences("Take bus No. 5 today."), ["Take bus No. 5 today."])

    def test_titles_do_not_end_a_sentence(self):
        self.assertEqual(sentences("Ask Dr. Cohen. He knows."), ["Ask Dr. Cohen.", "He knows."])


if __name__ == "__main__":
    unittest.main()
