import tempfile
import unittest
from pathlib import Path

from PIL import Image
from source_profile import analyze, compare


class SourceProfileTest(unittest.TestCase):
    device = (480, 480, 60)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.face = Path(folder.name)
        self.xml = self.face / "watchface.xml"
        self.xml.write_text("""<WatchFace><Scene><PartDraw>
            <Transform value="[MINUTE_TENS_DIGIT] + [MINUTE_TENS_DIGIT]"/>
            <Transform value="[SECOND_MILLISECOND]"/>
            <Transform value="[HEART_RATE]"/>
            </PartDraw></Scene></WatchFace>""")

    def report(self):
        return analyze(self.face, self.device)

    def test_rollover_attribution_and_stable_fields(self):
        r = self.report()
        self.assertEqual(r["unmodeledSources"], ["HEART_RATE"])
        self.assertEqual(r["metrics"]["minuteDependentFields"], 1)
        self.assertEqual(r["metrics"]["hourDependentFields"], 2)
        self.assertEqual(r["scenarios"]["subsecond"], ["/WatchFace/Scene[1]/PartDraw[1]/Transform[2]/@value"])

    def test_growth_and_profile_mismatch(self):
        before = self.report()
        self.xml.write_text(self.xml.read_text().replace("</Scene>", "<PartDraw/></Scene>"))
        self.assertEqual(compare(self.report(), before)["xmlElements"], 1)
        with self.assertRaises(ValueError):
            compare(analyze(self.face, (426, 426, 60)), before)

    def test_multiframe_and_broken_assets(self):
        assets = self.face / "assets"
        assets.mkdir()
        file = assets / "pulse.gif"
        a, b = (Image.new("RGB", (4, 4), color) for color in ("white", "red"))
        a.save(file, save_all=True, append_images=[b])
        self.xml.write_text('<WatchFace><Scene><Image resource="gone"/></Scene></WatchFace>')
        report = self.report()
        self.assertEqual(report["metrics"]["decodedFrameBytes"], 128)
        self.assertIn("missing packaged resource gone", report["diagnostics"][0])
        file.write_bytes(b"GIF")
        self.assertIn("pulse.gif", self.report()["diagnostics"][0])
