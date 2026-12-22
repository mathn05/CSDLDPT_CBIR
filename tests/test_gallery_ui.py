"""UI regression test using actual local cutouts without a database or inference worker."""
import unittest
from unittest.mock import patch

import numpy as np
from streamlit.testing.v1 import AppTest

from flower_cbir.core.normalization import SelectiveNormalizer
from flower_cbir.core.pipeline import extract_image
from flower_cbir.settings import PROJECT_ROOT


class GalleryUiTests(unittest.TestCase):
    def test_gallery_query_and_reranking(self):
        images = PROJECT_ROOT / "dataset/images"
        files = sorted(images.glob("*.png"))[:6]
        vectors = np.array([extract_image(path)["raw_vector"] for path in files])
        normalizer = SelectiveNormalizer().fit(vectors)
        index = {
            "raw_features": vectors, "normalized_features": normalizer.transform(vectors),
            "normalizer": normalizer, "version_id": "test-rgba",
            "metadata": [{"image_id": i, "image_path": str(p), "filename": p.name,
                          "label_name": p.stem.rsplit("_", 1)[0], "taxon": "Test",
                          "previous_filename": f"image {i}.png", "label_note": "Test",
                          "identification_confidence": "uncertain" if i == 1 else "likely"}
                         for i, p in enumerate(files, 1)],
        }
        with patch("flower_cbir.services.database.FlowerDatabase") as factory:
            db = factory.return_value
            db.active_version.return_value = index["version_id"]
            db.load_index.return_value = index
            app = AppTest.from_file(str(PROJECT_ROOT / "flower_cbir/app.py"), default_timeout=30).run()
            self.assertFalse(app.exception or app.error)
            self.assertEqual(len(app.get("image")), 6)
            group = files[0].stem.rsplit("_", 1)[0]
            app.selectbox[0].select(group).run()
            self.assertEqual(len(app.get("image")), sum(p.stem.rsplit("_", 1)[0] == group for p in files))
            app.checkbox[0].check().run()
            self.assertEqual(len(app.get("image")), 1)
            file = files[0]
            app.get("file_uploader")[0].upload(file.name, file.read_bytes(), "image/png").run()
            app.button[0].click().run()
            self.assertFalse(app.exception or app.error)
            displayed = [widget.proto.imgs[0] for widget in app.get("image")]
            self.assertEqual(displayed[0].caption, "Ảnh gốc tải lên")
            self.assertIn("Mask", displayed[1].caption)
            self.assertIn("tách nền", displayed[2].caption)
            matches = app.session_state["result"]["results"]
            self.assertEqual(len(matches), 5)
            self.assertEqual(matches[0]["filename"], file.name)
            for image, row in zip(displayed[3:8], matches):
                self.assertEqual(image.caption, f"#{row['rank']} · {row['filename']}")
                self.assertTrue(image.url.endswith(".png"))
            self.assertIn(163, [len(table.value) for table in app.dataframe])
            app.slider[0].set_value(0.75).run()
            self.assertFalse(app.exception or app.error)
            self.assertTrue(app.session_state["result"]["reused_query_features"])
            db.log_retrieval.assert_called_once()
