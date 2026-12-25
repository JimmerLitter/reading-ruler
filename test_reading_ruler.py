"""Run with: python -m unittest"""

import importlib.util
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

SCRIPT = Path(__file__).with_name("reading_ruler.pyw")
loader = SourceFileLoader("reading_ruler", str(SCRIPT))
rr = importlib.util.module_from_spec(importlib.util.spec_from_loader("reading_ruler", loader))
sys.modules["reading_ruler"] = rr
loader.exec_module(rr)


class BandEdges(unittest.TestCase):
    def test_centred_on_the_configured_point(self):
        self.assertEqual(rr.band_edges(rr.Config(center=0.5, height=100), 1000, 1), (450, 550))

    def test_height_scales_with_dpi(self):
        self.assertEqual(rr.band_edges(rr.Config(center=0.5, height=100), 1000, 1.5), (425, 575))

    def test_stays_on_screen_at_both_ends(self):
        self.assertEqual(rr.band_edges(rr.Config(center=0, height=100), 1000, 1), (0, 100))
        self.assertEqual(rr.band_edges(rr.Config(center=1, height=100), 1000, 1), (900, 1000))

    def test_height_is_limited(self):
        self.assertEqual(rr.band_edges(rr.Config(center=0.5, height=5000), 1000, 1), (100, 900))
        top, bottom = rr.band_edges(rr.Config(center=0.5, height=1), 1000, 1)
        self.assertEqual(bottom - top, rr.MIN_HEIGHT)


class Settings(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sub" / "config.json"

    def test_round_trip(self):
        cfg = rr.Config(center=0.3, height=120, opacity=85)
        rr.save_config(cfg, self.path)
        self.assertEqual(rr.load_config(self.path), cfg)

    def test_missing_file_gives_defaults(self):
        self.assertEqual(rr.load_config(self.path), rr.Config())

    def test_bad_values_fall_back_to_defaults(self):
        self.path.parent.mkdir()
        for text in ("not json", "[]", '{"center": "x", "height": -5, "opacity": 900}', '{"center": NaN}'):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(rr.load_config(self.path), rr.Config(), text)


if __name__ == "__main__":
    unittest.main()
