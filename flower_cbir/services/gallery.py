"""The current dataset's source identities and labels, shared by CBIR and DeepLab."""
import json
import re
from pathlib import Path


_SHA256 = re.compile(r"[0-9a-f]{64}")
# Source numbers overlap between collections. Preserve the local index IDs
# independently of the database primary keys and the displayed file numbers.
_ID_OFFSETS = {
    "numbered": 0,
    "secondary": 100000,
    "replacement": 200000,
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
    classes = {}
    for name, entry in images.items():
        if not isinstance(entry, dict) or "label" not in entry:
            raise ValueError(f"{name}: missing metadata or label.")
        original = entry.get("original_filename")
        source = entry.get("source_group")
        label = entry["label"]
        pixel_hash = entry.get("source_pixel_sha256")
        if not isinstance(source, str) or source not in _ID_OFFSETS:
            raise ValueError(f"{name}: invalid source group.")
        prefix = r"replacement_[a-zA-Z0-9]+_" if source == "replacement" else "image_"
        match = re.fullmatch(prefix + r"([0-9]+)\.png", original) if isinstance(original, str) else None
        if not match or original in originals:
            raise ValueError(f"{name}: invalid or duplicate original filename.")
        source_id = int(match[1])
        image_id = _ID_OFFSETS[source] + source_id
        if source_id < 1 or image_id in ids:
            raise ValueError(f"{name}: invalid or duplicate source identity.")
        provenance = entry.get("label_provenance")
        if type(label) is not int or not all(
            isinstance(entry.get(k), str) and entry[k].strip()
            for k in ("label_name", "taxon", "label_note")
        ):
            raise ValueError(f"{name}: missing flower identification.")
        if provenance == "oxford_image_match":
            if (source != "numbered" or not 1 <= label <= 102 or entry.get("oxford_id") != source_id
                    or entry.get("confidence") != "source" or entry.get("match_inliers", 0) < 9
                    or not 0.85 <= entry.get("match_correlation", 0) <= 1):
                raise ValueError(f"{name}: inconsistent Oxford match.")
        elif provenance == "visual_review":
            if (label < 1001 or entry.get("oxford_id") is not None
                    or entry.get("confidence") not in {"likely", "uncertain"}):
                raise ValueError(f"{name}: visual labels need a local code and confidence.")
        else:
            raise ValueError(f"{name}: invalid label provenance.")
        identity = (entry["label_name"], entry["taxon"])
        if classes.setdefault(label, identity) != identity:
            raise ValueError(f"{name}: conflicting names for label {label}.")
        if not isinstance(pixel_hash, str) or not _SHA256.fullmatch(pixel_hash) or pixel_hash in hashes:
            raise ValueError(f"{name}: invalid or duplicate source RGB fingerprint.")
        originals.add(original)
        ids.add(image_id)
        hashes.add(pixel_hash)
        records[name] = {
            "image_id": image_id, "source_id": source_id, "original_filename": original,
            "source_pixel_sha256": pixel_hash, "source_group": source, "label": label,
            "label_provenance": provenance,
            **{k: entry[k] for k in ("taxon", "label_name", "label_note", "confidence",
                                      "oxford_id", "match_inliers", "match_correlation",
                                      "model_suggestions", "oxford_category", "gbif_usage_key") if k in entry},
        }
    return digest, records
