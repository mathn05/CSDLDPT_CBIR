"""The only image -> mask -> 163D entry point, for batch import and queries."""
import time

import numpy as np

from flower_cbir.core.deeplab import run_deeplab
from flower_cbir.core.features import extract_all_features
from flower_cbir.core.preprocess import decode_image
from flower_cbir.core.segmentation import clean_mask, create_mask_overlay, make_cutout
from flower_cbir.settings import load_config


def segment_image(source, supplied_mask=None):
    timings = {}
    started = time.perf_counter()
    rgb, alpha = decode_image(source)
    mask = supplied_mask if supplied_mask is not None else alpha
    timings['decode_ms'] = (time.perf_counter()-started)*1000
    started = time.perf_counter()
    if mask is None:
        mask, overlay, model_info = run_deeplab(rgb)
        segmentation = {'method': load_config()['segmentation']['method'], **model_info}
    else:
        if np.shape(mask) != rgb.shape[:2]:
            raise ValueError("Mask dimensions must match the input image.")
        mask = clean_mask(np.asarray(mask))
        overlay = create_mask_overlay(rgb, mask)
        if alpha is not None and supplied_mask is not None and not np.array_equal(mask, alpha):
            raise ValueError("Supplied mask and PNG alpha disagree.")
        segmentation = {'method': 'supplied_mask' if supplied_mask is not None else 'png_alpha'}
    rgba = make_cutout(rgb, mask)
    timings['segmentation_ms'] = (time.perf_counter()-started)*1000
    return {'image_rgb': rgb, 'cutout_rgba': rgba, 'mask_binary': mask, 'overlay': overlay,
            'segmentation': segmentation, 'timings': timings}


def extract_image(source, supplied_mask=None):
    result = segment_image(source, supplied_mask)
    started = time.perf_counter()
    rgb = np.ascontiguousarray(result['cutout_rgba'][:, :, :3])
    vector, explanation = extract_all_features(rgb, result['mask_binary'])
    timings = result['timings']
    timings['extraction_ms'] = (time.perf_counter()-started)*1000
    return {**result, 'raw_vector': vector, 'explanation': explanation}
