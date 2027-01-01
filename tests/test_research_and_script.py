import asyncio

from app.pipeline.research import TopicCandidate, discover_topics, is_duplicate_topic
from app.pipeline.scriptwriter import generate_short_script


def test_duplicate_topic_detection():
    recent = ["Why Photonic Chips Could Make Silicon Look Slow"]
    assert is_duplicate_topic("Why photonic chips replace silicon", recent)
    assert not is_duplicate_topic("How Deep Sea Jellyfish Produce Bioluminescence", recent)


def test_discover_topics_filters_recent():
    recent = ["Why Photonic Chips Could Make Silicon Look Slow"]
    topics = asyncio.run(discover_topics(niche="tech_ai", recent_topics=recent, limit=5))
    assert len(topics) >= 1
    assert all("Photonic Chips" not in t.title for t in topics)


def test_generate_short_script_constraints():
    cand = TopicCandidate(
        title="How Quantum Tunneling Affects Modern Microchips",
        summary="As transistors shrink to just a few nanometers, electrons can tunnel straight through insulating barriers.",
        source="unit_test",
        keywords=["quantum microchip", "silicon wafer", "server rack"],
    )
    script = asyncio.run(generate_short_script(cand, niche="tech_ai", target_duration_sec=40))
    assert "#shorts" in script.title.lower()
    assert len(script.title) <= 100
    assert len(script.scenes) >= 4
    assert sum(len(t) for t in script.tags) <= 500
    assert script.thumbnail_headline


def test_generate_pet_ranking_script_countdown():
    cand = TopicCandidate(
        title="Ranking Top 5 Funniest Dog Moments Caught on Camera",
        summary="Countdown of the five funniest dogs doing zoomies and goofy reactions.",
        source="unit_test",
        keywords=["funny dog", "cute puppy", "happy dog", "playful puppy", "golden retriever"],
    )
    script = asyncio.run(generate_short_script(cand, niche="pet_ranking", target_duration_sec=35))
    assert script.layout_mode == "ranking"
    assert len(script.scenes) == 5
    assert [s.rank for s in script.scenes] == [5, 4, 3, 2, 1]
    assert script.banner_top and script.banner_highlight
    assert all(s.rank_label for s in script.scenes)

    pet_topics = asyncio.run(discover_topics(niche="pet_ranking", limit=5))
    assert pet_topics
    assert any(
        any(w in t.title.lower() for w in ("pet", "cat", "dog", "puppy", "kitten"))
        for t in pet_topics
    )


def test_sleepy_script_and_clip_keyword_matcher():
    import random
    from app.pipeline.media import _ascii_clean, _score_candidate_match
    from app.pipeline.voiceover import _scene_clause_break_words

    cand = TopicCandidate(
        title="Ranking Sleepiest Puppies & Kittens Passing Out",
        summary="Five exhausted puppies falling asleep mid-play.",
        source="unit_test",
        keywords=["sleeping puppies", "sleeping kitten", "dog resting grass", "little cats lying", "puppy sleeping"],
    )
    script = asyncio.run(generate_short_script(cand, niche="pet_ranking"))
    assert "watch" in script.scenes[0].narration.lower() or "wait" in script.scenes[0].narration.lower()
    assert "sleep" in script.full_narration.lower()
    assert "turbo digger" not in script.full_narration.lower()

    assert _ascii_clean("(#2 made me cry laughing 💀)") == "(#2 made me cry laughing )" or _ascii_clean("(#2 made me cry laughing 💀)") == "(#2 made me cry laughing)"
    breaks = _scene_clause_break_words("Gravity staying undefeated! Rate 1 to 10!")
    assert "undefeated" in breaks

    rng = random.Random(42)
    s_match = _score_candidate_match("group-of-puppies-sleeping-in-a-pile-48739", "sleeping puppies Nap Pile", "k1", [], set(), rng)
    s_mismatch = _score_candidate_match("young-corgi-chasing-after-a-tennis-ball-45868", "sleeping puppies Nap Pile", "k2", [], set(), rng)
    assert s_match > s_mismatch
