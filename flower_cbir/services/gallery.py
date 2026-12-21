"""The current dataset's source identities and labels, shared by CBIR and DeepLab."""
import json
import re
from pathlib import Path


_SHA256 = re.compile(r"[0-9a-f]{64}")
# Source numbers overlap between collections. Preserve the local index IDs
# independently of the database primary keys and the displayed file numbers.
_ID_OFFSETS = {
    "provisional_filename_mapping": 0,
    "unlabeled_anh_them": 100000,
    "unlabeled_replacement": 200000,
}


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate metadata key: {key}")
        result[key] = value
    return result


def load_gallery_metadata(dataset_dir, filenames):
    """Read the source label digest and the index fields for exactly these files."""
    path = Path(dataset_dir) / "metadata.json"
    document = json.loads(path.read_bytes(), object_pairs_hook=_unique_keys)
    if not isinstance(document, dict) or not isinstance(document.get("images"), dict):
        raise ValueError(f"Missing images in {path}")
    digest = document.get("labels_sha256")
    if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
        raise ValueError("Invalid checksum for the original label source.")
    images = document["images"]
    if not images or set(images) != set(filenames):
        raise ValueError("metadata.json must match the gallery one-to-one.")

    records = {}
    hashes, ids, originals = set(), set(), set()
    for name, entry in images.items():
        if not isinstance(entry, dict) or "label" not in entry:
            raise ValueError(f"{name}: missing metadata or label.")
        original = entry.get("original_filename")
        source = entry.get("label_provenance")
        label = entry["label"]
        pixel_hash = entry.get("source_pixel_sha256")
        if not isinstance(source, str) or source not in _ID_OFFSETS:
            raise ValueError(f"{name}: invalid label provenance.")
        prefix = r"replacement_[a-zA-Z0-9]+_" if source == "unlabeled_replacement" else "image_"
        match = re.fullmatch(prefix + r"([0-9]+)\.png", original) if isinstance(original, str) else None
        if not match or original in originals:
            raise ValueError(f"{name}: invalid or duplicate original filename.")
        source_id = int(match[1])
        image_id = _ID_OFFSETS[source] + source_id
        if source_id < 1 or image_id in ids:
            raise ValueError(f"{name}: invalid or duplicate source identity.")
        if label is not None and (type(label) is not int or not 1 <= label <= 102
                                  or source != "provisional_filename_mapping"):
            raise ValueError(f"{name}: unexpected species label.")
        if not isinstance(pixel_hash, str) or not _SHA256.fullmatch(pixel_hash) or pixel_hash in hashes:
            raise ValueError(f"{name}: invalid or duplicate source RGB fingerprint.")
        originals.add(original)
        ids.add(image_id)
        hashes.add(pixel_hash)
        records[name] = {
            "image_id": image_id, "source_id": source_id, "original_filename": original,
            "source_pixel_sha256": pixel_hash, "label": label, "label_provenance": source,
        }
    return digest, records
