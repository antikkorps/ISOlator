import io
import unittest

from isolator.console import Cancelled, Console, human_size


def console(*answers):
    replies = list(answers)

    def read(prompt):
        out.write(prompt)
        if not replies:
            raise EOFError
        return replies.pop(0)
    out = io.StringIO()
    return Console(read, out), out


class HumanSizeTest(unittest.TestCase):
    def test_decimal_units_as_printed_on_the_box(self):
        self.assertEqual(human_size(128043712512), "128.0 GB")
        self.assertEqual(human_size(4_700_000_000), "4.7 GB")
        self.assertEqual(human_size(900_000_000), "900 MB")


class ChooseTest(unittest.TestCase):
    def test_returns_the_index(self):
        con, _ = console("2")
        self.assertEqual(con.choose("Pick", ["a", "b"]), 1)

    def test_empty_answer_takes_the_default(self):
        con, _ = console("")
        self.assertEqual(con.choose("Pick", ["a", "b"], default=0), 0)

    def test_invalid_answer_asks_again(self):
        con, out = console("9", "x", "1")
        self.assertEqual(con.choose("Pick", ["a", "b"]), 0)
        self.assertEqual(out.getvalue().count("Pick"), 3)

    def test_end_of_input_cancels(self):
        con, _ = console()
        with self.assertRaises(Cancelled):
            con.choose("Pick", ["a"])


class ConfirmTest(unittest.TestCase):
    def test_default_no(self):
        con, _ = console("")
        self.assertFalse(con.confirm("Sure?"))

    def test_yes(self):
        con, _ = console("y")
        self.assertTrue(con.confirm("Sure?"))

    def test_default_yes(self):
        con, _ = console("")
        self.assertTrue(con.confirm("Sure?", default=True))


class ProgressTest(unittest.TestCase):
    def test_percentage_on_one_line(self):
        con, out = console()
        con.progress(50, 200)
        con.progress(200, 200)
        self.assertEqual(out.getvalue(), "\r   25%\r  100%\n")


if __name__ == "__main__":
    unittest.main()
