"""The offline pilot accepts only these public synthetic inputs and one new target."""

LARGE = "catalog.txt"
SMALL = "quick.txt"
REFERENCE = "palette.py"
TARGET = "test_palette.py"
QUESTION = "What is the catalog color?"
SPEC = "Create a unittest for the palette's catalog color."
COLOR = "violet"
ROW = "display-only filler"
FILES = {
    LARGE: (ROW + "\n") * 359 + f"catalog color: {COLOR}\n",
    SMALL: f"catalog color: {COLOR}\n",
    REFERENCE: f'COLOR = "{COLOR}"\n',
}


def test_source(color):
    return (
        "import unittest\n\nfrom palette import COLOR\n\n\n"
        "class PaletteTest(unittest.TestCase):\n"
        "    def test_color(self):\n"
        f"        self.assertEqual(COLOR, {color!r})\n"
    )
