"""Group signals from all platforms into topic clusters (embeddings, or fuzzy text as fallback)."""

from __future__ import annotations

import math
import re

from rapidfuzz import fuzz

from ..core.models import RawSignal, TopicCluster

STOP = set("""a an the and or but of to in on for with at by from is are was were be been this that these those
it its my your our their i you we they me us them how what why who when which will just now new right
still really very so can do does did vs about into over than as if not no yes all any more most""".split())


def normalize(text: str) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    out = []
    for w in words:
        if w in STOP:
            continue
        for suf in ("ing", "ed", "es", "s"):
            if suf == "s" and (len(w) <= 3 or w.endswith("ss")):
                continue
            if suf != "s" and len(w) <= 4:
                continue
            if w.endswith(suf):
                w = w[: -len(suf)]
                break
        out.append(w)
    return " ".join(out)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def fuzzy_sim(a: str, b: str) -> float:
    """0-1 similarity on normalised text."""
    return fuzz.token_set_ratio(normalize(a), normalize(b)) / 100


def cluster_signals(signals: list[RawSignal], strength: dict[str, float],
                    embeddings: list[list[float]] | None, cos_threshold: float,
                    fuzzy_threshold: float) -> list[TopicCluster]:
    """Greedy clustering: strongest signals seed clusters; others join the most similar one above threshold.

    `strength` maps signal key -> normalised velocity (0-1), so seeds are the hottest items.
    """
    order = sorted(range(len(signals)), key=lambda i: -strength.get(signals[i].key, 0))
    groups: list[list[int]] = []
    centroids: list[list[float]] = []
    for i in order:
        best, best_sim = -1, 0.0
        for g, members in enumerate(groups):
            if embeddings is not None:
                sim = cosine(embeddings[i], centroids[g])
                ok = sim >= cos_threshold
            else:
                sim = max(fuzzy_sim(signals[i].title, signals[j].title) for j in members)
                ok = sim * 100 >= fuzzy_threshold
            if ok and sim > best_sim:
                best, best_sim = g, sim
        if best < 0:
            groups.append([i])
            if embeddings is not None:
                centroids.append(list(embeddings[i]))
        else:
            groups[best].append(i)
            if embeddings is not None:
                n = len(groups[best])
                centroids[best] = [(c * (n - 1) + e) / n for c, e in zip(centroids[best], embeddings[i])]
    clusters = []
    for members in groups:
        sigs = [signals[i] for i in members]
        label = sigs[0].title
        clusters.append(TopicCluster(id=TopicCluster.make_id(normalize(label)), label=label, signals=sigs))
    return clusters
