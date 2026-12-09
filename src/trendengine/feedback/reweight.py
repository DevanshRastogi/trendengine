"""Closed loop: which score factors actually predicted engagement? Suggest (and optionally apply) new weights."""

from __future__ import annotations

import statistics


def engagement(m: dict[str, float]) -> float:
    """Share-and-save weighted engagement per person reached: the signals the IG algorithm rewards most."""
    reach = max(m.get("reach", 0), m.get("views", 0) * 0.5, 1.0)
    return (4 * m.get("shares", 0) + 3 * m.get("saves", 0) + 2 * m.get("comments", 0) + m.get("likes", 0)) / reach


def pearson(xs: list[float], ys: list[float]) -> float:
    if len(xs) < 3 or statistics.pstdev(xs) == 0 or statistics.pstdev(ys) == 0:
        return 0.0
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / (len(xs) * statistics.pstdev(xs) * statistics.pstdev(ys))


def suggest_weights(rows: list[tuple[dict, dict]], current: dict[str, float], learning_rate: float
                    ) -> tuple[dict[str, float], dict[str, float]]:
    """rows = [(metrics, score_breakdown)]. Returns (correlations, suggested normalised weights)."""
    eng = [engagement(m) for m, _ in rows]
    corr = {k: round(pearson([float(s.get(k, 0)) for _, s in rows], eng), 3) for k in current}
    new = {k: max(0.05, w * (1 + learning_rate * corr[k])) for k, w in current.items()}
    total = sum(new.values())
    return corr, {k: round(v / total, 3) for k, v in new.items()}


def report_md(n: int, corr: dict[str, float], current: dict[str, float], suggested: dict[str, float],
              applied: bool, min_posts: int) -> str:
    lines = ["# Scoring feedback", "", f"Posts with metrics: {n} (minimum to learn: {min_posts})", "",
             "| factor | correlation with engagement | current weight | suggested |", "|---|---|---|---|"]
    for k in current:
        lines.append(f"| {k} | {corr.get(k, 0):+.2f} | {current[k]:.3f} | {suggested.get(k, current[k]):.3f} |")
    lines += ["", "Applied: **yes**" if applied else
              "Applied: no (set `feedback.auto_apply: true` or copy the suggested weights into settings.yaml)"]
    return "\n".join(lines) + "\n"
