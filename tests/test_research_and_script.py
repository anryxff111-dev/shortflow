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
