"""Run with python -m unittest discover -s tests. No database or model required."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from flower_cbir.core.features import extract_all_features
from flower_cbir.core.pipeline import extract_image, segment_image
from flower_cbir.core.segmentation import make_cutout
from flower_cbir.services.index_dataset import validate_pair, validate_triplet


class RgbaContractTests(unittest.TestCase):
    def setUp(self):
        y, x = np.ogrid[:384, :384]
        self.mask = np.uint8((x - 192) ** 2 + (y - 192) ** 2 < 135 ** 2) * 255
        self.rgb = np.random.default_rng(17).integers(0, 256, (384, 384, 3), dtype=np.uint8)
        self.rgba = make_cutout(self.rgb, self.mask)

    def test_foreground_preserved_and_background_erased(self):
        np.testing.assert_array_equal(self.rgba[:, :, 3], self.mask)
        np.testing.assert_array_equal(self.rgba[self.mask > 0, :3], self.rgb[self.mask > 0])
        self.assertFalse(self.rgba[self.mask == 0].any())

    @patch("flower_cbir.core.pipeline.run_deeplab")
    def test_rgb_is_segmented_before_erasing_background(self, model):
        model.return_value = self.mask, self.rgb, {}
        result = segment_image(self.rgb)
        np.testing.assert_array_equal(model.call_args.args[0], self.rgb)
        np.testing.assert_array_equal(result["cutout_rgba"], self.rgba)

    @patch("flower_cbir.core.pipeline.run_deeplab")
    def test_hidden_colors_do_not_change_features(self, model):
        hidden = np.dstack((self.rgb, self.mask))
        result = extract_image(hidden)
        model.assert_not_called()
        self.assertEqual(result["segmentation"]["method"], "png_alpha")
        reference = extract_all_features(self.rgba[:, :, :3], self.mask)[0]
        np.testing.assert_array_equal(result["raw_vector"], reference)
        np.testing.assert_array_equal(extract_all_features(self.rgb, self.mask)[0], reference)

    def test_empty_and_inconsistent_alpha_rejected(self):
        with self.assertRaises(ValueError):
            segment_image(np.zeros_like(self.rgba))
        with self.assertRaises(ValueError):
            segment_image(self.rgba, np.roll(self.mask, 2, axis=0))

    def test_gallery_rejects_hidden_rgb_and_disagreement(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "cutout.png"
            mask = Path(folder) / "mask.png"
            Image.fromarray(self.mask).save(mask)
            Image.fromarray(self.rgba).save(image)
            validate_pair(image, mask)
            for invalid in (np.dstack((self.rgb, self.mask)), np.roll(self.rgba, 1, axis=0)):
                Image.fromarray(invalid).save(image)
                with self.assertRaises(ValueError):
                    validate_pair(image, mask)

    def test_rgb_source_must_reproduce_cutout_and_match_fingerprint(self):
        with tempfile.TemporaryDirectory() as folder:
            image, mask, original = (Path(folder) / f"{kind}.png" for kind in ("image", "mask", "original"))
            Image.fromarray(self.rgba).save(image)
            Image.fromarray(self.mask).save(mask)
            Image.fromarray(self.rgb).save(original)
            digest = hashlib.sha256(self.rgb.tobytes()).hexdigest()
            validate_triplet(image, mask, original, digest)
            self.rgb[192, 192] ^= 1
            Image.fromarray(self.rgb).save(original)
            with self.assertRaisesRegex(ValueError, "fingerprint"):
                validate_triplet(image, mask, original, digest)
            with self.assertRaisesRegex(ValueError, "reproduce"):
                validate_triplet(image, mask, original, hashlib.sha256(self.rgb.tobytes()).hexdigest())
