"""Generate an offline, read-only feature inspection sheet for the current CBIR gallery."""
import json
import sys
from collections import Counter
from pathlib import Path
from contextlib import closing

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from flower_cbir.core.distance import compute_group_distances, hellinger_dist
from flower_cbir.core.schema import FEATURE_NAMES, HS, VALUE, F1, F2, F3, F4, IEP
from flower_cbir.services.database import FlowerDatabase
from flower_cbir.settings import default_weights


def describe(i):
    if i < 72:
        h, s = divmod(i, 6)
        return f"H từ {30*h}° đến dưới {30*(h+1)}°, S từ {s}/6 đến " + (f"dưới {s+1}/6" if s < 5 else "1 (kể cả 1)")
    if i < 78:
        return f"Độ sáng V từ {i-72}/6 đến " + (f"dưới {i-71}/6" if i < 77 else "1 (kể cả 1)")
    if i < 96:
        ring, offset = divmod(i-78, 6)
        channel = ["L* (độ sáng)", "a* (lục – đỏ)", "b* (lam – vàng)"][offset//2]
        stat = ["Trung bình", "Độ lệch chuẩn"][offset%2]
        return f"{stat} {channel} ở vành {ring+1} từ tâm"
    if i < 124:
        p, r, k = (8, 1, i-96) if i < 106 else (16, 2, i-106)
        pattern = f"mẫu đồng nhất có {k} bit 1" if k <= p else "các mẫu không đồng nhất"
        return f"LBP {p} điểm, bán kính {r} px · Tỷ lệ {pattern}"
    if i < 128:
        return ["Độ tròn 4πA/P²", "Độ đặc · diện tích hoa / diện tích bao lồi",
                "Cạnh dài / cạnh ngắn của hộp xoay", "Diện tích hoa / diện tích hộp xoay"][i-124]
    if i < 140:
        return f"Biên độ Fourier bậc {i-127} của 128 bán kính, chia biên độ bậc 0"
    if i < 156:
        ring, angle = divmod(i-140, 4)
        return f"Tỷ trọng độ mạnh gradient ở vành {ring+1}, hướng tương đối {angle*45}°"
    if i < 161:
        return f"Tỷ lệ pixel cạnh Canny trong vành {i-155} trên 5 vành"
    return ["Độ dốc mật độ cạnh từ vành trong ra ngoài", "Hệ số biến thiên của 5 mật độ cạnh"][i-161]


def evaluate(raw, z, records):
    # The candidate pool stays at N-1. Unknown labels do not count as Oxford matches.
    labels = np.array([m['label'] if m.get('label_provenance') in
                       ('oxford_image_match', 'Oxford_imagelabels.mat') else -1 for m in records])
    counts = Counter(labels)
    ids = np.array([m['image_id'] for m in records])
    queries = [i for i, lab in enumerate(labels) if lab != -1 and counts[lab] > 1]
    if not queries:
        raise ValueError('No eligible Oxford queries')
    weights = default_weights()
    hs = raw[:, HS]
    # Pool adjacent 2 x 2 bins, preserving the total probability of each image.
    coarse = hs.reshape(len(hs), 6, 2, 3, 2).sum(axis=(2, 4)).reshape(len(hs), 18)
    assert np.allclose(coarse.sum(axis=1), 1, atol=2e-6, rtol=0)
    scores = []
    hist_dist = []
    for i in queries:
        a, b, c, d, _ = compute_group_distances(z[i], z)
        h = hellinger_dist(hs[i], hs)
        hist_dist.append(np.delete(h, i))
        pooled = (hellinger_dist(coarse[i], coarse) + hellinger_dist(z[i, VALUE], z[:, VALUE])) * .5
        def combine(color):
            return weights[0]*color + weights[1]*b + weights[2]*c + weights[3]*d
        matched = []
        for dist in (a, pooled, combine(a), combine(pooled)):
            dist = dist.copy()
            dist[i] = np.inf
            best = np.lexsort((ids, dist))[:5]
            matched.append(labels[best] == labels[i])
        scores.append(matched)
    scores = np.asarray(scores)
    summary = []
    for j in range(4):
        rows = scores[:, j]
        summary.append([int(rows[:, 0].sum()), int(rows.sum()), int(rows.any(axis=1).sum())])
    print("P@1, correct in top five, Hit@5", len(queries), summary)
    print("HS zeros, pooled zeros", (hs == 0).mean(), (coarse == 0).mean())
    print("HS distances", np.percentile(hist_dist,[0,25,50,75,95,100]))
    print("Top 5 changed in number of relevant hits (coarse wins, ties, losses)")
    for j in (0, 2):
        dif = scores[:,j+1].sum(1).astype(int) - scores[:,j].sum(1)
        print((dif>0).sum(), (dif==0).sum(), (dif<0).sum())
    return dict(q=len(queries), scores=summary, coarse=float((coarse==0).mean()), weights=weights)


def main():
    with closing(FlowerDatabase()) as db:
        db.conn.execute("SET default_transaction_read_only = on")
        data = db.load_index()
    raw, z, meta = data['raw_features'], data['normalized_features'], data['metadata']
    assert np.isfinite(raw).all() and np.isfinite(z).all()
    print('gallery key', data['gallery_key'])
    evaluation = evaluate(raw, z, meta)
    print('IEP all zero', [m['filename'] for m,v in zip(meta, raw[:,IEP]) if not np.any(v)])
    for part in [HS, VALUE, F1, F2, F3, F4, slice(None)]:
        a = raw[:,part]
        print(part, (a==0).sum(), np.all(a==0,axis=1).sum(), a.min(),a.max())
    payload = dict(key=data['gallery_key'], names=[m['filename'] for m in meta],
                   labels=FEATURE_NAMES, meanings=[describe(i) for i in range(len(FEATURE_NAMES))],
                   raw=raw.tolist(), norm=z.tolist(), evaluation=evaluation)
    template = (ROOT / 'tools' / 'vector_inspector.html').read_text(encoding='utf-8')
    output = ROOT / 'docs' / 'Demo_163_chieu.html'
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    output.write_text(template.replace('/*DATA*/', body), encoding='utf-8')
    print(output)


if __name__ == '__main__':
    main()
