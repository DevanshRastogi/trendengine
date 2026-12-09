from __future__ import annotations

from datetime import timedelta

from trendengine.core.models import ClusterRating, RawSignal, SourceName, TopicCluster, utcnow
from trendengine.llm.fake import fake_llm
from trendengine.llm.router import LLMRouter
from trendengine.pipeline.cluster import cluster_signals, normalize
from trendengine.pipeline.generate import _guard, generate_draft
from trendengine.pipeline.score import compose, heuristic_rating, lifecycle, novelty, signal_strengths
from trendengine.sources.collect import load_fixture_signals
from trendengine.core.models import ScoredIdea, ScoreBreakdown, Writeup


def sig(src, id_, title, hours=10, **m):
    return RawSignal(source=SourceName(src), id=id_, title=title, published_at=utcnow() - timedelta(hours=hours),
                     metrics=m, url=f"https://x/{id_}")


def test_normalize_strips_stopwords_and_suffixes():
    assert normalize("The AI agents are replacing jobs") == "ai agent replac job"


def test_fuzzy_clustering_merges_same_topic_and_splits_others(settings):
    signals = load_fixture_signals()
    strength = {s.key: 0.5 for s in signals}
    clusters = cluster_signals(signals, strength, None, 0.8, settings.pipeline.fuzzy_similarity)
    by_member = {s.id: c.id for c in clusters for s in c.signals}
    assert by_member["yt1"] == by_member["rd1"]          # same story on YouTube and Reddit
    assert by_member["rd5"] == by_member["yt5"]          # CS degree
    assert by_member["yt1"] != by_member["US:football"]  # unrelated


def test_embedding_clustering_uses_cosine():
    a = sig("youtube", "a", "x")
    b = sig("reddit", "b", "y")
    c = sig("trends", "c", "z")
    clusters = cluster_signals([a, b, c], {}, [[1, 0], [0.99, 0.05], [0, 1]], 0.9, 100)
    assert sorted(len(c.signals) for c in clusters) == [1, 2]


def test_strengths_are_bounded_and_ordered(settings, store):
    s1 = sig("reddit", "1", "hot", hours=2, score=5000, comments=900)
    s2 = sig("reddit", "2", "meh", hours=20, score=40, comments=3)
    s3 = sig("reddit", "3", "mid", hours=10, score=400, comments=50)
    st = signal_strengths([s1, s2, s3], store, "2026-12-09", settings)
    assert all(0 < v < 1 for v in st.values())
    assert st[s1.key] > st[s3.key] > st[s2.key]


def test_baseline_used_once_history_exists(settings, store):
    old = [sig("reddit", f"o{i}", "x", hours=10, score=10 + i, comments=1) for i in range(12)]
    for s in old:
        s.community = "jobs"
    store.save_signals("2026-12-01", old)
    assert store.baseline_stats("reddit", "jobs", "2026-12-09", 10) is not None


def test_compose_rewards_convergence_and_is_bounded(settings):
    rating = ClusterRating(index=0, label="t", niche_fit=10, format_fit=10,
                           emotion={"fear": 10, "money": 10, "status": 10, "curiosity": 10, "controversy": 10})
    w = settings.normalized_weights()
    one = compose(1.0, rating, 1, "early", 1.0, settings, w)
    three = compose(1.0, rating, 3, "early", 1.0, settings, w)
    assert three.total == 100.0 and one.total < three.total
    peaked = compose(1.0, rating, 3, "peaked", 1.0, settings, w)
    assert peaked.total < three.total


def test_lifecycle_stages():
    young = TopicCluster(id="a", label="a", signals=[sig("reddit", "1", "x", hours=5)])
    old = TopicCluster(id="b", label="b", signals=[sig("reddit", "2", "x", hours=200)])
    falling = TopicCluster(id="c", label="c", signals=[sig("reddit", "3", "x", hours=5)], trend_slope=-0.3)
    assert lifecycle(young, 48) == "early"
    assert lifecycle(old, 48) == "peaked"
    assert lifecycle(falling, 48) == "peaked"


def test_novelty_penalises_repeats():
    assert novelty("AI agents replacing analysts", None, [("AI agents replacing analysts", None)]) == 0
    assert novelty("CS degree worth it", None, [("AI agents replacing analysts", None)]) > 0.4


def test_heuristic_rejects_off_niche():
    assert heuristic_rating(0, ["championship game score"]).reject
    assert not heuristic_rating(0, ["AI is replacing junior jobs"]).reject


def _idea():
    s = sig("youtube", "v1", "AI agents replace analysts", views=1000)
    c = TopicCluster(id="c", label="AI agents replacing analysts", signals=[s])
    return ScoredIdea(idea_id="c", label=c.label, cluster=c, score=ScoreBreakdown(total=80))


def test_generate_draft_offline(settings, store):
    router = LLMRouter(settings, store, [], fake=fake_llm)
    draft = generate_draft(_idea(), router, settings)
    assert len(draft.hooks) == 8
    assert draft.hooks[0].judge_score >= draft.hooks[-1].judge_score
    shots = draft.writeup.storyboard
    assert shots[0].t == 0 and all(abs(b.t - (a.t + a.duration)) < 0.01 for a, b in zip(shots, shots[1:]))


def test_guard_flags_unsourced_claims():
    w = Writeup.model_validate({
        "script": [{"beat": "hook", "line": "x", "source_url": "https://made.up/"}],
        "storyboard": [], "caption": "c", "hashtags": ["#ai", "future of work"], "carousel": [],
        "claims_to_verify": [{"claim": "73% of jobs vanish", "source_url": "https://made.up/"}],
    })
    w = _guard(w, {"https://x/v1"})
    assert w.script[0].source_url == ""
    assert w.claims_to_verify[0].claim.startswith("[UNSOURCED")
    assert w.hashtags == ["ai", "futureofwork"]
