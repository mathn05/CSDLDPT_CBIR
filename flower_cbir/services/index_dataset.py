"""Recompute the whole gallery from the alpha channel of the current PNGs."""
import hashlib
import time

import numpy as np
from PIL import Image

from flower_cbir.core.contract import extraction_contract, file_sha256, verify_contract
from flower_cbir.core.pipeline import extract_image
from flower_cbir.core.segmentation import clean_mask
from flower_cbir.core.schema import validate_features
from flower_cbir.services.gallery import load_gallery_metadata
from flower_cbir.settings import PROJECT_ROOT, load_config


def read_cutout(image_path):
    with Image.open(image_path) as image:
        if image.format != 'PNG' or image.mode != 'RGBA' or image.size != (384, 384):
            raise ValueError(f'{image_path}: expected a 384x384 RGBA PNG.')
        rgba = np.asarray(image)
    alpha = rgba[:, :, 3]
    if (not alpha.any() or alpha.all() or not np.array_equal(alpha, clean_mask(alpha))
            or np.any(rgba[alpha == 0, :3])):
        raise ValueError(f'{image_path}: invalid alpha or nonzero RGB background.')
    return rgba


def validate_pair(image_path, mask_path=None):
    """A separate mask is optional. When supplied for auditing it must equal alpha."""
    rgba = read_cutout(image_path)
    if mask_path is not None:
        with Image.open(mask_path) as mask:
            if mask.format != 'PNG' or mask.mode != 'L' or not np.array_equal(mask, rgba[:, :, 3]):
                raise ValueError(f'{image_path}: mismatched mask.')
    return rgba


def validate_triplet(image_path, mask_path, original_path, source_hash):
    rgba = validate_pair(image_path, mask_path)
    with Image.open(original_path) as original:
        if original.format != 'PNG' or original.mode != 'RGB' or original.size != (384, 384):
            raise ValueError(f'{original_path}: expected a 384x384 RGB source PNG.')
        rgb = np.asarray(original)
    if hashlib.sha256(rgb.tobytes()).hexdigest() != source_hash:
        raise ValueError(f'{original_path}: source RGB fingerprint differs from metadata.')
    if not np.array_equal(np.where(rgba[:, :, 3:] > 0, rgb, 0), rgba[:, :, :3]):
        raise ValueError(f'{image_path}: cutout does not reproduce the source flower.')
    return rgba


def build_index():
    """Read all source images anew. No feature cache or historical snapshots."""
    dataset = load_config()['dataset']
    directory = PROJECT_ROOT / dataset['image_dir']
    originals = directory.parent / 'originals'
    files = sorted(directory.glob('*.png'))
    names = {p.name for p in files}
    if len(files) != dataset['expected_count'] or {p.name for p in originals.glob('*.png')} != names:
        raise ValueError('Expected a complete, paired gallery of PNG cutouts and originals.')
    _, sources = load_gallery_metadata(directory.parent, names)
    contract = extraction_contract()
    start = time.perf_counter()
    records, vectors = [], []
    for i, path in enumerate(files, 1):
        source = sources[path.name]['source_pixel_sha256']
        digest = file_sha256(path)
        rgba = validate_triplet(path, None, originals / path.name, source)
        vector = extract_image(rgba)['raw_vector']
        records.append((path.name, source, digest))
        vectors.append(vector)
        if i % 100 == 0:
            print(f'Extracted {i}/{len(files)} images from PNG alpha', flush=True)
    verify_contract(contract)
    raw = validate_features(np.stack(vectors))
    print(f'Extracted {len(raw)} x {raw.shape[1]} in {time.perf_counter()-start:.2f}s', flush=True)
    return {'records': records, 'raw_features': raw, 'contract': contract}
