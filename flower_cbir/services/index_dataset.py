"""Immutable artifacts built with the query pipeline; database publishing is explicit."""
import hashlib
import json
import os
import time
import uuid
from pathlib import Path

import numpy as np
from PIL import Image

from flower_cbir.core.contract import extraction_contract, file_sha256, fingerprint, verify_contract
from flower_cbir.core.deeplab import get_segmenter
from flower_cbir.core.normalization import SelectiveNormalizer
from flower_cbir.core.pipeline import extract_image
from flower_cbir.core.segmentation import clean_mask
from flower_cbir.core.schema import validate_features
from flower_cbir.services.gallery import load_gallery_metadata
from flower_cbir.settings import PROJECT_ROOT, load_config, relative_project_path


def validate_pair(image_path, mask_path):
    with Image.open(image_path) as image, Image.open(mask_path) as stored_mask:
        if (image.format != "PNG" or image.mode != "RGBA" or image.size != (384, 384)
                or stored_mask.format != "PNG" or stored_mask.mode != "L"
                or stored_mask.size != image.size):
            raise ValueError(f"{image_path.name}: expected a 384x384 RGBA PNG and L mask.")
        rgba, mask = np.asarray(image), np.asarray(stored_mask)
        if (mask.all() or not np.array_equal(mask, clean_mask(mask))
                or not np.array_equal(mask, rgba[:, :, 3]) or np.any(rgba[mask == 0, :3])):
            raise ValueError(f"{image_path.name}: invalid mask, mismatched alpha or nonzero RGB background.")
        return rgba[:, :, :3], stored_mask.info.get('mask_source', 'final_segmentation_v2')


def validate_triplet(image_path, mask_path, original_path, source_hash):
    """The RGB source must reproduce the entire cutout under this exact mask."""
    rgb, provenance = validate_pair(image_path, mask_path)
    with Image.open(original_path) as original, Image.open(mask_path) as mask:
        if original.format != "PNG" or original.mode != "RGB" or original.size != mask.size:
            raise ValueError(f"{original_path.name}: expected a 384x384 RGB source PNG.")
        if hashlib.sha256(original.tobytes()).hexdigest() != source_hash:
            raise ValueError(f"{original_path.name}: source RGB fingerprint differs from metadata.")
        if not np.array_equal(np.where(np.asarray(mask)[:, :, None] > 0, np.asarray(original), 0), rgb):
            raise ValueError(f"{image_path.name}: cutout does not reproduce the source flower.")
    return rgb, provenance


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    os.replace(temporary, path)


def _cached_records(output_dir, version_id, labels_hash):
    if not version_id:
        return {}
    previous = _load_version(output_dir / 'versions' / version_id, output_dir)
    if previous['version_id'] != version_id:
        raise ValueError('Unexpected previous index version.')
    if previous['manifest']['signature']['labels_sha256'] != labels_hash:
        return {}
    return {row['filename']: (row, vector) for row, vector in
            zip(previous['metadata'], previous['raw_features'])}


def _load_version(directory, output_dir, expected_fingerprint=None):
    directory = Path(directory)
    manifest = json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
    verify_contract(manifest['contract'])
    if expected_fingerprint is not None and manifest['fingerprint'] != expected_fingerprint:
        raise ValueError('Index fingerprint does not match its source dataset.')
    for name, expected in manifest['artifact_hashes'].items():
        if file_sha256(directory/name) != expected:
            raise ValueError(f'Index checksum mismatch: {name}')
    raw = np.load(directory/'features_raw.npy', allow_pickle=False)
    normalized = np.load(directory/'features_normalized.npy', allow_pickle=False)
    metadata = json.loads((directory/'metadata.json').read_text(encoding='utf-8'))
    for record in metadata:
        for key in ('image_path', 'mask_path'):
            record[key] = str((PROJECT_ROOT / record[key]).resolve())
    normalizer = SelectiveNormalizer.from_dict(json.loads((directory/'normalizer.json').read_text(encoding='utf-8')))
    validate_features(raw)
    if raw.shape != (len(metadata), 163) or not np.array_equal(normalizer.transform(raw), normalized):
        raise ValueError('Saved features, metadata and normalizer disagree.')
    return {'raw_features': raw, 'normalized_features': normalized, 'metadata': metadata,
            'normalizer': normalizer, 'output_dir': Path(output_dir), 'version_dir': directory,
            'version_id': manifest['version_id'], 'manifest': manifest, 'contract': manifest['contract']}


def build_or_load_index(output_dir=None, force_recompute=False, image_dir=None,
                        mask_dir=None, expected_count=None, reuse_version=None):
    """Index verified RGB, RGBA and mask triplets. Extract features only from cutouts."""
    config = load_config()
    output_dir = Path(output_dir) if output_dir else PROJECT_ROOT/'flower_cbir/data'
    dataset = config['dataset']
    image_dir = Path(image_dir or PROJECT_ROOT / dataset['image_dir']).resolve()
    mask_dir = Path(mask_dir or PROJECT_ROOT / dataset['mask_dir']).resolve()
    expected_count = dataset['expected_count'] if expected_count is None else expected_count
    images = [p for p in image_dir.iterdir() if p.suffix.lower() in {'.png', '.jpg', '.jpeg'}]
    if not images or (expected_count and len(images) != expected_count):
        raise ValueError(f'Expected {expected_count} source images, found {len(images)}.')
    if len({p.stem for p in images}) != len(images):
        raise ValueError('Image stems must be unique across file formats.')
    labels_hash, sources = load_gallery_metadata(image_dir.parent, [p.name for p in images])
    original_dir = image_dir.parent / 'originals'
    if {p.name for p in original_dir.glob('*.png')} != set(sources):
        raise ValueError(f'Gallery originals differ in {original_dir}')
    if not mask_dir.is_dir():
        raise FileNotFoundError(f'Missing reviewed mask directory: {mask_dir}')
    if {p.name for p in mask_dir.glob('*.png')} != {p.name for p in images}:
        raise ValueError(f'Gallery file names differ in {mask_dir}')
    images.sort(key=lambda p: sources[p.name]['original_filename'])
    for path in (images[0], mask_dir / images[0].name):
        if path.is_file() and path.stat().st_size < 1024 and path.read_bytes().startswith(b'version https://git-lfs.'):
            raise ValueError('Gallery images are Git LFS pointers. Run git lfs pull before indexing.')
    contract = extraction_contract()
    segmenter = get_segmenter()
    model_info = segmenter.info

    cached = {} if force_recompute else _cached_records(output_dir, reuse_version, labels_hash)
    metadata, timings = [], []
    for position, image_path in enumerate(images, 1):
        start = time.perf_counter()
        source = sources[image_path.name]
        image_hash = file_sha256(image_path)
        mask_path = mask_dir / image_path.name
        original_path = original_dir / image_path.name
        rgb, provenance = validate_triplet(image_path, mask_path, original_path, source['source_pixel_sha256'])
        source['original_path'] = relative_project_path(original_path)
        prior = cached.get(image_path.name)
        if prior:
            row, _ = prior
            if (all(row.get(key) == value for key, value in source.items())
                    and Path(row['image_path']) == image_path and Path(row['mask_path']) == mask_path
                    and row['image_sha256'] == image_hash and mask_path.is_file()
                    and row['mask_sha256'] == file_sha256(mask_path)):
                metadata.append({**row, 'image_path': relative_project_path(image_path),
                                 'mask_path': relative_project_path(mask_path)})
                continue
            del cached[image_path.name]

        if image_path.suffix.lower() != '.png':
            raise ValueError(f'{image_path.name}: catalog inputs must be PNG 384x384.')
        pixel_hash = hashlib.sha256(rgb.tobytes()).hexdigest()
        mask_sha = file_sha256(mask_path)
        timings.append((time.perf_counter()-start)*1000)
        metadata.append({**source, 'filename': image_path.name,
            'image_path': relative_project_path(image_path), 'mask_path': relative_project_path(mask_path),
            'image_sha256': image_hash, 'mask_sha256': mask_sha,
            'pixel_sha256': pixel_hash, 'mask_provenance': provenance})
        if position % 100 == 0 or position == len(images):
            print(f'Gallery masks selected: {position}/{len(images)}', flush=True)
    signature = {'records': metadata, 'contract': contract, 'model_runtime': model_info,
                 'labels_sha256': labels_hash}
    identity = fingerprint(signature)
    version_id = contract['extractor_version']+'-'+identity[:20]
    directory = output_dir/'versions'/version_id
    original = _load_version(directory, output_dir, identity) if (directory / 'manifest.json').is_file() else None
    if original is not None and not force_recompute:
        return original
    raw_vectors, areas = [], []
    reused = 0
    started = time.perf_counter()
    for position, item in enumerate(metadata, 1):
        with Image.open(PROJECT_ROOT / item['mask_path']) as mask_image:
            mask = np.asarray(mask_image.convert('L'))
        if item['filename'] in cached:
            raw_vectors.append(cached[item['filename']][1])
            areas.append(float((mask > 0).mean()))
            reused += 1
            continue
        extracted = extract_image(PROJECT_ROOT / item['image_path'], supplied_mask=mask)
        raw_vectors.append(extracted['raw_vector'])
        areas.append(float((extracted['mask_binary']>0).mean()))
        if position % 100 == 0 or position == len(metadata):
            print(f'Shared 163D extractor: {position}/{len(metadata)}', flush=True)
    raw = np.asarray(raw_vectors, dtype=np.float32)
    validate_features(raw)
    if original is not None:
        if not np.array_equal(original['raw_features'], raw):
            raise ValueError('Re-extraction differs from the immutable index with the same signature.')
        return original
    directory.mkdir(parents=True, exist_ok=True)
    normalizer = SelectiveNormalizer(epsilon=config['epsilon']).fit(raw)
    normalized = normalizer.transform(raw)
    np.save(directory/'features_raw.npy', raw)
    np.save(directory/'features_normalized.npy', normalized)
    atomic_json(directory/'metadata.json', metadata)
    atomic_json(directory/'normalizer.json', normalizer.to_dict())
    elapsed = time.perf_counter()-started
    summary = {'total_images': len(metadata), 'feature_dims': 163, 'failed_count': 0,
               'reused_vectors': reused, 'extracted_vectors': len(metadata) - reused,
               'extraction_time_s': elapsed, 'avg_ms_per_image': elapsed*1000/len(metadata),
               'segmentation_ms_sum': sum(timings),
               'area_fraction_percentiles': np.percentile(areas,[0,25,50,75,100]).tolist()}
    manifest = {'version_id': version_id, 'fingerprint': identity,
        'pipeline_version': config['pipeline_version'], 'contract': contract,
        'model_runtime': model_info, 'signature': signature, 'summary': summary,
        'artifact_hashes': {name: file_sha256(directory/name) for name in
            ['features_raw.npy','features_normalized.npy','metadata.json','normalizer.json']}}
    atomic_json(directory/'manifest.json', manifest)
    atomic_json(output_dir/'active_index.json', {'fingerprint': identity,
        'directory': directory.relative_to(output_dir).as_posix(), 'version_id': version_id})
    return _load_version(directory, output_dir, identity)
