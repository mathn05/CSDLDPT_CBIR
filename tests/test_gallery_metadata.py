"""Single-source gallery metadata checks, independent of PostgreSQL and torch."""
import json
from pathlib import Path
import tempfile
import unittest

from flower_cbir.services.gallery import load_gallery_metadata
from flower_cbir.settings import PROJECT_ROOT


class GalleryMetadataTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / "metadata.json"
        self.row = {
            "original_filename": "image_00123.png",
            "label": 77,
            "source_group": "numbered", "label_provenance": "oxford_image_match",
            "label_name": "Lạc tiên", "taxon": "Passiflora", "confidence": "source",
            "oxford_id": 123, "match_inliers": 90, "match_correlation": 0.99,
            "label_note": "Matched source photograph.",
            "source_pixel_sha256": "a" * 64,
        }

    def read(self, rows):
        self.file.write_text(json.dumps({"labels_sha256": "b" * 64, "images": rows}), "utf-8")
        return load_gallery_metadata(self.folder, list(rows))[1]

    def test_numbered_slots_do_not_assign_species(self):
        extra = dict(self.row, original_filename="image_0123.png", label=1001,
                     source_group="secondary", label_provenance="visual_review",
                     confidence="uncertain", oxford_id=None, source_pixel_sha256="c" * 64)
        rows = self.read({"image 1.png": self.row, "image 2.png": extra})
        self.assertEqual(rows["image 1.png"]["label"], 77)
        self.assertEqual(rows["image 2.png"]["label"], 1001)
        self.assertNotEqual(rows["image 1.png"]["image_id"], rows["image 2.png"]["image_id"])
        with self.assertRaises(ValueError):
            self.read({"image 2.png": dict(extra, label=77)})

    def test_missing_or_duplicate_records_are_rejected(self):
        self.read({"image 1.png": self.row})
        with self.assertRaises(ValueError):
            load_gallery_metadata(self.folder, ["image 2.png"])
        self.file.write_text('{"images": {"x": {}, "x": {}}}', "utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load_gallery_metadata(self.folder, ["x"])

    def test_duplicate_rgb_fingerprints_are_rejected(self):
        other = dict(self.row, original_filename="image_00555.png", oxford_id=555)
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.read({"image 1.png": self.row, "image 2.png": other})

    def test_dataset_consistency(self):
        root = PROJECT_ROOT / "dataset"
        names = {p.name for p in (root / "images").glob("*.png")}
        self.assertEqual(names, {p.name for p in (root / "masks").glob("*.png")})
        _, records = load_gallery_metadata(root, names)
        self.assertEqual(len(records), 1000)
        self.assertEqual(names, {p.name for p in (root / "originals").glob("*.png")})
        self.assertTrue(all(r["label"] and r["taxon"] for r in records.values()))
        self.assertEqual(sum(r["label_provenance"] == "oxford_image_match" for r in records.values()), 840)
        for n in (1, 2):
            self.assertEqual(records[f"image {n}.png"]["label_provenance"], "visual_review")
