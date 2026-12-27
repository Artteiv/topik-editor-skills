"""Pictures cut out of a PDF page: where, what is wrong with them, and the
parts of one picture joined."""

import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
try:
    from PIL import Image, ImageDraw
    import pages
except ImportError:  # run with the Python of `topik setup`
    raise unittest.SkipTest("needs the environment of `topik setup`")


class PagesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        # Two pages of 500 x 1000 points: a box of 1000 is easy to place.
        first, second = (Image.new("RGB", (500, 1000), "white") for _ in range(2))
        draw = ImageDraw.Draw(first)
        draw.rectangle((100, 100, 200, 200), fill="black")
        draw.rectangle((300, 100, 400, 160), fill="black")
        cls.pdf = Path(cls.folder.name) / "exam.pdf"
        first.save(cls.pdf, save_all=True, append_images=[second], resolution=72)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def cut(self, *boxes):
        out = Path(self.folder.name) / self.id()
        return pages.cut_boxes([{"page": 1, "target": {"what": "options", "number": i + 1},
                                 "option": 1, **b} for i, b in enumerate(boxes)], self.pdf, out)

    def test_counts_and_draws_pages(self):
        self.assertEqual(pages.page_count(self.pdf), 2)
        self.assertEqual(pages.render_page(self.pdf, 2, 2).size, (1000, 2000))
        with self.assertRaisesRegex(pages.PackError, "2 pages, no page 3"):
            pages.render_page(self.pdf, 3, 1)

    def test_pages_for_the_text_check_go_in_one_picture_file(self):
        with Image.open(io.BytesIO(pages.pages_tiff(self.pdf, [2, 1]))) as tiff:
            self.assertEqual((tiff.format, tiff.n_frames, tiff.mode, tiff.size),
                             ("TIFF", 2, "L", (1500, 3000)))
            self.assertEqual(tiff.getextrema(), (255, 255))  # page 2 is blank
            tiff.seek(1)
            self.assertLess(tiff.getextrema()[0], 40)

    def test_a_box_that_is_not_one(self):
        for box in ([500, 100, 400, 300], [0, 0, 1200, 300]):
            with self.assertRaisesRegex(pages.PackError, "within 0-1000"):
                self.cut({"box_2d": box})

    def test_cuts_at_four_times_the_size_with_a_margin_of_eight(self):
        # The black square with white around it: 120 x 120 points.
        cut = self.cut({"box_2d": [90, 180, 210, 420]})[0]
        self.assertEqual(cut["size"], [120 * 4 + 16, 120 * 4 + 16])
        self.assertEqual(cut["problems"], [])

    def test_a_box_at_the_page_edge_stays_on_the_page(self):
        self.assertEqual(self.cut({"box_2d": [0, 0, 210, 420]})[0]["size"], [210 * 4 + 8, 210 * 4 + 8])

    def test_says_what_is_wrong(self):
        blank, small, through = self.cut(
            {"box_2d": [500, 100, 600, 300]}, {"box_2d": [120, 250, 124, 400]},
            {"box_2d": [90, 180, 150, 420]})  # through the middle of the square
        self.assertEqual(blank["problems"], ["blank"])
        self.assertEqual(small["problems"], ["too_small"])
        self.assertEqual(through["problems"], ["ink_at_edge"])

    def test_the_noise_of_a_grey_scan_is_not_ink(self):
        grey = Image.new("RGB", (400, 400), (200, 200, 200))
        ImageDraw.Draw(grey).rectangle((0, 0, 400, 30), fill=(170, 170, 170))
        self.assertEqual(pages.problems(pages.inked(grey, pages.paper(grey))), ["blank"])

    def test_a_side_that_cuts_the_edge_of_a_frame_moves_out(self):
        # The square ends at 200 points; the box at 195, its margin at 197.
        cut = self.cut({"box_2d": [90, 180, 195, 420]})[0]
        self.assertEqual(cut["problems"], [])
        # Down to the first empty line under the square.
        self.assertEqual(cut["size"], [120 * 4 + 16, (201 - 88) * 4 + 1])

    def test_a_neighbour_in_the_margin_is_left_out(self):
        # The right square starts at 300 points, inside the margin of the box.
        cut = self.cut({"box_2d": [90, 180, 210, 598]})[0]
        self.assertEqual(cut["problems"], [])
        self.assertEqual(cut["size"], [(300 - 88) * 4, 120 * 4 + 16])

    def test_joins_the_parts_of_one_material(self):
        target = {"what": "material", "number": 5}
        cuts = self.cut({"box_2d": [90, 180, 210, 420], "target": target, "option": None},
                        {"box_2d": [90, 580, 170, 820], "target": target, "option": None})
        self.assertEqual([c["box_2d"] for c in cuts], [[90, 180, 210, 820]])

    def test_the_same_picture_has_the_same_file(self):
        a, b = self.cut({"box_2d": [90, 180, 210, 420]}, {"box_2d": [90, 180, 210, 420]})
        self.assertEqual((a["file"], a["sha256"]), (b["file"], b["sha256"]))


if __name__ == "__main__":
    unittest.main()
