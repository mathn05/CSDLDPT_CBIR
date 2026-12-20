"""Immutable artifacts built with the query pipeline; database publishing is explicit."""
import hashlib
import json
import os
import time
import uuid
from pathlib import Path

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from scipy.io import loadmat

from flower_cbir.core.contract import extraction_contract, file_sha256, fingerprint, verify_contract
from flower_cbir.core.deeplab import get_segmenter
from flower_cbir.core.normalization import SelectiveNormalizer
from flower_cbir.core.pipeline import extract_image
from flower_cbir.core.preprocess import load_image
from flower_cbir.core.schema import validate_features
from flower_cbir.settings import PROJECT_ROOT, load_config, relative_project_path

PREDICTED_SOURCE = 'deeplabv3plus_v2_postprocessed'


def save_predicted_mask(path, mask):
    """Publish a complete PNG, without replacing a mask supplied concurrently."""
    info = PngInfo()
    info.add_text('mask_source', PREDICTED_SOURCE)
    temporary = path.with_name(f'.{path.stem}.{uuid.uuid4().hex}.tmp')
    try:
        Image.fromarray(mask).save(temporary, format='PNG', pnginfo=info)
        try:
            os.link(temporary, path)
        except FileExistsError:
            pass
    finally:
        temporary.unlink(missing_ok=True)


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    os.replace(temporary, path)


def _load_source_names(images, dataset_dir):
    """Validate source IDs before assigning labels or reusing any cached vectors."""
    # Sequential gallery numbers are for display. The MAT file uses the original IDs.
    mapping_path = dataset_dir / 'filename_map.json'
    original_names = {}
    if mapping_path.is_file():
        original_names = json.loads(mapping_path.read_text(encoding='utf-8'))
        if (set(original_names) != {p.name for p in images}
                or len(set(original_names.values())) != len(images)):
            raise ValueError('filename_map.json must match the gallery one-to-one.')
    elif any(p.stem.startswith('image ') for p in images):
        raise FileNotFoundError(f'Missing original IDs for numbered images: {mapping_path}')
    additions_path = dataset_dir / 'added_images.json'
    additions = json.loads(additions_path.read_text(encoding='utf-8')) if additions_path.is_file() else {}
    for name, entry in additions.items():
        if original_names.get(name) != entry['original_filename']:
            raise ValueError(f'Inconsistent supplemental image mapping: {name}')
    # Reused numbers are not Oxford IDs, even if the source filename looks numeric.
    retired_path = dataset_dir / 'excluded_images.json'
    if retired_path.is_file():
        retired = json.loads(retired_path.read_text(encoding='utf-8'))
        reused_names = {n.removeprefix('retired ') for n in retired if n.startswith('retired ')}
        if (reused_names & original_names.keys()) - additions.keys():
            raise ValueError('Reused numbers require dataset/added_images.json to identify unlabeled sources.')
    return original_names, additions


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
    """Use reviewed masks for known gallery images and predict missing masks.

    Existing RGB 384x384 images retain their published framing. Source images
    are never modified. All tools call extract_image for the feature vector.
    """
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
    original_names, additions = _load_source_names(images, image_dir.parent)
    images.sort(key=lambda p: original_names.get(p.name, p.name))
    if not mask_dir.is_dir():
        raise FileNotFoundError(f'Missing reviewed mask directory: {mask_dir}')
    for path in (images[0], mask_dir / images[0].name):
        if path.is_file() and path.stat().st_size < 1024 and path.read_bytes().startswith(b'version https://git-lfs.'):
            raise ValueError('Gallery images are Git LFS pointers. Run git lfs pull before indexing.')
    contract = extraction_contract()
    segmenter = get_segmenter()
    model_info = segmenter.info

    labels_path = PROJECT_ROOT / dataset['labels_mat']
    labels_hash = file_sha256(labels_path) if labels_path.is_file() else None
    labels = loadmat(labels_path)['labels'].ravel() if labels_hash else []
    cached = {} if force_recompute else _cached_records(output_dir, reuse_version, labels_hash)
    metadata, timings = [], []
    for position, image_path in enumerate(images, 1):
        original_name = original_names.get(image_path.name, image_path.name)
        supplemental = image_path.name in additions
        label_source = 'unlabeled_anh_them' if supplemental else dataset['label_provenance']
        image_hash = file_sha256(image_path)
        mask_path = mask_dir / image_path.name
        prior = cached.get(image_path.name)
        if prior:
            row, _ = prior
            if (row['original_filename'] == original_name and row['label_provenance'] == label_source
                    and Path(row['image_path']) == image_path and Path(row['mask_path']) == mask_path
                    and row['image_sha256'] == image_hash and mask_path.is_file()
                    and row['mask_sha256'] == file_sha256(mask_path)):
                metadata.append({**row, 'image_path': relative_project_path(image_path),
                                 'mask_path': relative_project_path(mask_path)})
                continue
            del cached[image_path.name]

        if image_path.suffix.lower() != '.png':
            raise ValueError(f'{image_path.name}: catalog inputs must be PNG 384x384.')
        rgb = load_image(image_path)
        pixel_hash = hashlib.sha256(rgb.tobytes()).hexdigest()
        start = time.perf_counter()
        if not mask_path.is_file():
            save_predicted_mask(mask_path, segmenter.predict(rgb))
        with Image.open(mask_path) as stored_mask:
            provenance = stored_mask.info.get('mask_source', 'final_segmentation_v2')
        mask_sha = file_sha256(mask_path)
        timings.append((time.perf_counter()-start)*1000)
        try:
            source_id = int(Path(original_name).stem.split('_')[-1])
        except ValueError:
            if original_names:
                raise ValueError(f'Invalid original filename: {original_name}')
            source_id = position
        metadata.append({'image_id': 100000 + source_id if supplemental else source_id,
            'source_id': source_id, 'filename': image_path.name,
            'original_filename': original_name,
            'image_path': relative_project_path(image_path), 'mask_path': relative_project_path(mask_path),
            'image_sha256': image_hash, 'mask_sha256': mask_sha,
            'pixel_sha256': pixel_hash, 'mask_provenance': provenance,
            'label': int(labels[source_id-1]) if not supplemental and 1 <= source_id <= len(labels) else None,
            'label_provenance': label_source})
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
