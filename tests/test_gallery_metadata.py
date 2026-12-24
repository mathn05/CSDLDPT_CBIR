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
        by_old_name = {r["previous_filename"]: r for r in records.values() if "previous_filename" in r}
        self.assertEqual(len(by_old_name), 876)
        self.assertTrue(set(by_old_name) <= {f"image {i}.png" for i in range(1, 1001)})
        imports = [k for k, r in records.items() if "previous_filename" not in r]
        self.assertEqual(len(imports), 124)
        periwinkles = {f"dua_can_{n:03d}.png" for n in range(1, 17)}
        self.assertEqual(set(imports) - set(sorted(names)[:500]),
                         periwinkles - {"dua_can_001.png"})
        self.assertEqual(sum(records[k]["source_group"] == "iNaturalist" for k in imports), 114)
        self.assertEqual(len({r["label_name"] for r in records.values()}), 65)
        self.assertFalse(any(k.startswith("cuc_cau_gai_") or r["label"] == 10 for k, r in records.items()))
        for name in periwinkles:
            row = records[name]
            self.assertEqual((row["label"], row["label_name"], row["taxon"]),
                             (1132, "Dừa cạn", "Catharanthus roseus"))
            self.assertEqual(row["renamed_from"], name.replace("dua_can_", "cuc_cau_gai_"))
            self.assertEqual(row["label_provenance"], "iNaturalist_observation")
            self.assertNotIn("oxford_id", row)
        self.assertTrue(all(records[k]["attribution"] and records[k]["license"] for k in imports))
        retired = json.loads((root / "metadata.json").read_bytes())["retired_source_sha256"]
        self.assertEqual(len(set(retired)), 98)
        replacements = {k: records[k]["replaces_source_sha256"] for k in imports
                        if "replaces_source_sha256" in records[k]}
        additions = {f"cuc_mat_den_{n:03d}.png" for n in range(10, 21)}
        self.assertEqual(set(replacements), additions | periwinkles | {"anh_tuc_dong_010.png",
                         "cam_chuong_001.png", "cuc_huan_chuong_017.png", "cuc_huan_chuong_018.png"})
        self.assertEqual(replacements["cam_chuong_001.png"],
                         "0c638edf23a1e07caec6a0f3c939197810b10d60f155ffac51b61679d77e89aa")
        self.assertEqual(len(set(replacements.values())), 31)
        self.assertFalse(any(k.startswith("atiso_") or r["label"] == 29 for k, r in records.items()))
        self.assertEqual(sum(r["label_name"] == "Cúc mắt đen" for r in records.values()), 20)
        self.assertTrue(all(records[k]["taxon"] == "Rudbeckia hirta" for k in additions))
        self.assertTrue(set(replacements.values()).isdisjoint(r["source_pixel_sha256"] for r in records.values()))
        self.assertTrue(set(retired).isdisjoint(r["source_pixel_sha256"] for r in records.values()))
        for n in (1, 2):
            self.assertEqual(by_old_name[f"image {n}.png"]["label_provenance"], "visual_review")
        self.assertEqual(by_old_name["image 170.png"]["taxon"], "Nigella damascena")
        self.assertEqual(by_old_name["image 524.png"]["oxford_category"], "orange dahlia")
        self.assertEqual(by_old_name["image 524.png"]["identification_confidence"], "uncertain")
        self.assertEqual(list(records), sorted(names))

    def test_named_gallery_rejects_wrong_prefix_or_sequence(self):
        row = dict(self.row, previous_filename="image 1.png", identification_confidence="source_category")
        for filename in ("hong_001.png", "lac_tien_002.png", "lac_tien_1.png"):
            with self.subTest(filename=filename):
                self.file.write_text(json.dumps({
                    "labels_sha256": "b" * 64, "label_schema": 3, "images": {filename: row}
                }), "utf-8")
                with self.assertRaises(ValueError):
                    load_gallery_metadata(self.folder, [filename])
