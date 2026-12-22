"""Single-source gallery metadata checks, independent of PostgreSQL and torch."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock

from flower_cbir.services.gallery import load_gallery_metadata
from flower_cbir.services.index_store import _rename_previous_gallery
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
        self.assertEqual(len(by_old_name), 891)
        self.assertTrue(set(by_old_name) <= {f"image {i}.png" for i in range(1, 1001)})
        imports = [k for k, r in records.items() if "previous_filename" not in r]
        self.assertEqual(len(imports), 109)
        # The consolidation moved the last three imported gerberas past position 500.
        self.assertEqual(set(imports) - set(sorted(names)[:500]),
                         {f"dong_tien_{n:03d}.png" for n in (26, 27, 28)})
        self.assertEqual(sum(records[k]["source_group"] == "iNaturalist" for k in imports), 98)
        self.assertTrue(all(records[k]["attribution"] and records[k]["license"] for k in imports))
        retired = json.loads((root / "metadata.json").read_bytes())["retired_source_sha256"]
        self.assertEqual(len(set(retired)), 98)
        replacements = {k: records[k]["replaces_source_sha256"] for k in imports
                        if "replaces_source_sha256" in records[k]}
        additions = {f"cuc_mat_den_{n:03d}.png" for n in range(10, 21)}
        self.assertEqual(set(replacements), additions | {"anh_tuc_dong_010.png",
                         "cuc_huan_chuong_017.png", "cuc_huan_chuong_018.png"})
        self.assertEqual(len(set(replacements.values())), 14)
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

    def test_rename_requires_complete_matching_sources_before_writing(self):
        connection = MagicMock()
        old = "image 1.png"
        batch = [dict(self.row, previous_filename=old, filename="lac_tien_001.png")]
        connection.execute.return_value.fetchall.return_value = [(19, old, "b" * 64)]
        with self.assertRaisesRegex(ValueError, "partial replacement"):
            _rename_previous_gallery(connection, {old, "image 2.png"}, batch)
        with self.assertRaisesRegex(ValueError, "RGB match"):
            _rename_previous_gallery(connection, {old}, batch)
        connection.cursor.assert_not_called()
        connection.execute.return_value.fetchall.return_value = [(19, old, "a" * 64)]
        _rename_previous_gallery(connection, {old}, batch)
        cursor = connection.cursor.return_value.__enter__.return_value
        self.assertEqual(cursor.executemany.call_args.args[1], [("lac_tien_001.png", 19)])

    def test_label_revision_preserves_imported_photo_ids(self):
        connection = MagicMock()
        names = {"old.png", "kept.png"}
        batch = [dict(filename="kept.png", source_pixel_sha256="a"*64),
                 dict(filename="new.png", renamed_from="old.png", source_pixel_sha256="b"*64)]
        connection.execute.return_value.fetchall.return_value = [
            (1, "kept.png", "a"*64), (2, "old.png", "b"*64)]
        _rename_previous_gallery(connection, names, batch, ["c"*64])
        cursor = connection.cursor.return_value.__enter__.return_value
        self.assertEqual(cursor.executemany.call_args.args[1], [("new.png", 2)])
        batch[1]["renamed_from"] = "wrong.png"
        with self.assertRaisesRegex(ValueError, "Unexpected filename"):
            _rename_previous_gallery(connection, names, batch, ["c"*64])
        cursor.executemany.assert_called_once()

    def test_same_name_replacements_and_label_renames_merge_in_either_order(self):
        connection = MagicMock()
        batch = [dict(filename="new.png", renamed_from="old.png", source_pixel_sha256="a"*64),
                 dict(filename="rose.png", source_pixel_sha256="b"*64, replaces_source_sha256="c"*64)]
        for name in ("old.png", "new.png"):
            for digest in ("b"*64, "c"*64):
                connection.execute.return_value.fetchall.return_value = [
                    (1, name, "a"*64), (2, "rose.png", digest)]
                _rename_previous_gallery(connection, {name, "rose.png"}, batch, ["d"*64])
                expected = [("new.png", 1)] if name == "old.png" else []
                if digest == "c"*64:
                    expected.append(("retired:2:" + digest, 2))
                cursor = connection.cursor.return_value.__enter__.return_value
                self.assertEqual(cursor.executemany.call_args.args[1], expected)
        connection.execute.return_value.fetchall.return_value = [
            (1, "old.png", "a"*64), (2, "rose.png", "e"*64)]
        with self.assertRaisesRegex(ValueError, "RGB match"):
            _rename_previous_gallery(connection, {"old.png", "rose.png"}, batch, ["d"*64])

    def test_replacement_accepts_only_documented_predecessors(self):
        db = MagicMock()
        item = dict(filename="new.png", renamed_from="old.png", source_pixel_sha256="a"*64,
                    replaces_source_sha256="b"*64, earlier_source_sha256="c"*64)
        for digest in ("b"*64, "c"*64):
            db.execute.return_value.fetchall.return_value = [(7, "old.png", digest)]
            _rename_previous_gallery(db, {"old.png"}, [item])
            cursor = db.cursor.return_value.__enter__.return_value
            self.assertEqual(cursor.executemany.call_args.args[1], [("retired:7:" + digest, 7)])
        db.execute.return_value.fetchall.return_value = [(7, "old.png", "d"*64)]
        with self.assertRaisesRegex(ValueError, "RGB match"):
            _rename_previous_gallery(db, {"old.png"}, [item])

    def test_replacement_retires_only_verified_old_ids(self):
        connection = MagicMock()
        names = {"old.png", "kept.png"}
        batch = [dict(filename="kept.png", previous_filename="image 1.png", source_pixel_sha256="a"*64),
                 dict(filename="old.png", source_pixel_sha256="b"*64)]
        connection.execute.return_value.fetchall.return_value = [
            (1, "kept.png", "a"*64), (2, "old.png", "c"*64)]
        with self.assertRaisesRegex(ValueError, "RGB match"):
            _rename_previous_gallery(connection, names, batch, ["d"*64])
        connection.cursor.assert_not_called()
        _rename_previous_gallery(connection, names, batch, ["c"*64])
        cursor = connection.cursor.return_value.__enter__.return_value
        self.assertEqual(cursor.executemany.call_args.args[1], [("retired:2:" + "c"*64, 2)])
