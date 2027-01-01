from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable

import httpx

from app.config import NICHE_PRESETS

logger = logging.getLogger(__name__)


@dataclass
class TopicCandidate:
    title: str
    summary: str
    source: str
    url: str = ""
    score: float = 1.0
    keywords: list[str] = field(default_factory=list)


NICHE_SUBREDDITS: dict[str, list[str]] = {
    "pet_ranking": ["aww", "AnimalsBeingDerps", "rarepuppers"],
    "3d_pet_stories": ["aww", "Eyebleach", "ImaginaryAww"],
    "tech_ai": ["technology", "artificial", "Futurology"],
    "science_space": ["space", "science", "EverythingScience"],
    "psychology_facts": ["psychology", "todayilearned", "neuroscience"],
    "history_mysteries": ["history", "ArtefactPorn", "todayilearned"],
    "finance_business": ["economics", "business", "stocks"],
}

EVERGREEN_TOPIC_BANK: dict[str, list[tuple[str, str, list[str]]]] = {
    "pet_ranking": [
        (
            "Ranking Funniest Cat Attitude Moments 😾 (#2 Was Robbed?)",
            "Five hilarious cats with main-character attitude, dramatic side-eyes, and zero regrets.",
            ["cat glasses", "angry cat", "playful black cat", "cat hiding", "cute cat"],
        ),
        (
            "Ranking Sleepiest Puppies Passing Out Anywhere 🐶💤",
            "Five exhausted puppies and kittens falling asleep mid-play in the funniest spots.",
            ["sleeping puppies", "sleeping kitten", "sleepy dog", "puppy resting", "cozy cat"],
        ),
        (
            "Ranking Cutest Corgis & Puppies With Zero Chill 🐕⚡",
            "Five chaotic puppies sprinting, chasing balls, and acting way bigger than they are.",
            ["corgi chasing ball", "corgi running", "puppy playing toy", "hungry puppies", "happy dog"],
        ),
        (
            "Ranking Sneakiest Kittens Caught Red-Handed 🐱🚨",
            "Five mischievous kittens hiding, ambushing toys, and pretending nothing happened.",
            ["kitten hiding", "kittens fighting", "playful kitten", "black cat toy", "cute kitten"],
        ),
        (
            "Ranking Most Dramatic Dogs Ever Caught on Camera 😭",
            "Five overly dramatic dogs demanding attention, belly rubs, and instant snacks.",
            ["panting dog", "dog petted", "puppy sitting", "border collie bowl", "happy dog"],
        ),
        (
            "Ranking Best Polite Pet Moments 🐾 (Wait for #1)",
            "Countdown of the five most polite cats and puppies waiting nicely and stealing hearts.",
            ["polite cat", "puppy sitting", "kitten lying", "dog petted", "happy cat"],
        ),
        (
            "Ranking Cutest Pets Demanding Cuddles 🥺",
            "Five needy kittens and puppies refusing to let go until they get maximum cuddles.",
            ["cat cuddles", "dog petted", "kitten lying", "sleeping puppies", "happy cat"],
        ),
        (
            "Ranking Angry But Cute Pets 😤 (Last One Is Chaos)",
            "Five tiny cats and puppies trying to look terrifying while being 100% adorable.",
            ["cat glasses", "kittens fighting", "playful black cat", "puppy sitting", "cute puppy"],
        ),
        (
            "Ranking Funniest Pet Fails & Clumsy Moments 💀",
            "Five hilarious clumsy cat jumps, puppy slips, and cartoon-style pet fails.",
            ["corgi chasing ball", "kittens fighting", "puppy grass", "playful cat", "funny dog"],
        ),
        (
            "Ranking Best Pet Zoomies & Soccer Saves ⚽🐾",
            "Five athletic cats and dogs pulling off insane saves and full-speed yard zoomies.",
            ["corgi chasing ball", "corgi running", "playful black cat", "puppy toy", "happy dog"],
        ),
        (
            "Ranking Smartest Pets Outsmarting Humans 🧠",
            "Five clever cats and dogs acting way too smart for their own good.",
            ["cat glasses", "border collie", "playful black cat", "puppy sitting", "happy dog"],
        ),
        (
            "Ranking Tiny Pets Acting Like Big Bosses 😎",
            "Five tiny puppies and kittens thinking they run the entire house.",
            ["cat glasses", "kittens fighting", "kitten hiding", "corgi puppy", "tiny puppy"],
        ),
        (
            "Ranking Hungriest Pets Caught Begging For Snacks 🍖",
            "Five food-obsessed puppies and kittens doing anything for one extra treat.",
            ["hungry puppies", "border collie bowl", "puppy eating", "homeless kittens eating", "happy dog"],
        ),
        (
            "Ranking Purest Happy Dog Smiles That Heal Your Day ❤️",
            "Five wholesome, tail-wagging puppies radiating pure joy in 20 seconds.",
            ["panting dog", "corgi running", "dog petted", "puppy toy", "happy dog"],
        ),
    ],
    "3d_pet_stories": [
        (
            "Ranking Top 5 Adorable 3D Animated Pet Adventures",
            "Five Pixar-style 3D animated cute puppies and kittens on heartwarming little adventures.",
            ["3d cute golden retriever puppy", "3d animated fluffy kitten", "3d puppy wearing sunglasses", "3d corgi puppy jumping", "3d sleepy puppy"],
        ),
        (
            "Ranking Top 5 Funniest 3D Pets Trying Human Jobs",
            "Imagine cute 3D animated dogs and cats working as chefs, pilots, and detectives.",
            ["3d animated dog chef", "3d animated cat detective", "3d puppy pilot", "3d dog astronaut", "3d kitten DJ"],
        ),
        (
            "Ranking Top 5 Coziest 3D Pet Bedtime Moments",
            "Heartwarming 3D animated puppies and kittens curling up in magical cozy rooms.",
            ["3d puppy sleeping blanket", "3d kitten moonlit window", "3d puppy fireplace", "3d bunny cozy bed", "3d puppy dreaming"],
        ),
    ],
    "tech_ai": [
        (
            "Why Photonic Chips Could Make Silicon Look Slow",
            "Researchers are replacing electrical wires inside microchips with laser light pulses, cutting AI energy consumption dramatically while boosting compute bandwidth.",
            ["photonic chip laser", "computer processor circuit", "server data center"],
        ),
        (
            "How Humanoid Robots Learn New Skills Overnight",
            "Modern simulation engines train robots through millions of virtual physics trials in hours before transferring those movements directly into real hardware.",
            ["humanoid robot", "robotics lab", "artificial intelligence screen"],
        ),
        (
            "The Quiet Physics Limit Stopping Faster CPUs",
            "Transistors are now only a few atoms wide, forcing engineers to stack chips vertically in 3D instead of shrinking circuits further.",
            ["silicon wafer microchip", "computer hardware close up", "semiconductor factory"],
        ),
        (
            "How AI Models Compress Petabytes Into Gigabytes",
            "Large neural networks do not store files like a database; they encode statistical relationships across billions of weighted connections.",
            ["neural network abstract", "data center glowing", "software developer code"],
        ),
        (
            "Why Solid-State Batteries Change Electric Aviation",
            "By swapping liquid electrolytes for solid ceramic layers, next-generation batteries double energy density and resist overheating.",
            ["electric battery tech", "electric aircraft", "clean energy laboratory"],
        ),
    ],
    "science_space": [
        (
            "Why Time Moves Faster on Mount Everest Than at Sea Level",
            "Earth's gravity warps spacetime enough that atomic clocks at high altitude tick measurably faster than identical clocks on the beach.",
            ["mountain peak sunrise", "space clock earth", "cosmos galaxies"],
        ),
        (
            "The Planet Where It Rains Molten Glass Sideways",
            "Exoplanet HD 189733b whips silicate particles through 5,400 mph winds, turning atmospheric clouds into razor-sharp glass rain.",
            ["exoplanet space", "storm clouds lightning", "nebula stars"],
        ),
        (
            "Why Deep Ocean Creatures Glow Neon Blue",
            "More than three-quarters of deep-sea organisms generate bioluminescence to hunt, camouflage silhouettes, or signal mates in total darkness.",
            ["bioluminescent jellyfish", "deep ocean underwater", "marine biology"],
        ),
        (
            "What Happens Inside the Quietest Room on Earth",
            "Anechoic chambers absorb 99.99% of sound waves, making your own heartbeat and blood flow audible within seconds.",
            ["sound studio acoustic", "science laboratory", "ear sound waves"],
        ),
        (
            "How Voyager 1 Still Sends Signals From Interstellar Space",
            "Over 15 billion miles from Earth, a 23-watt radio transmitter powered by decaying plutonium still whispers telemetry back to NASA dishes.",
            ["space probe satellite", "radio telescope night", "milky way stars"],
        ),
    ],
    "psychology_facts": [
        (
            "Why Your Brain Remembers Unfinished Tasks Twice as Strongly",
            "Known as the Zeigarnik Effect, open loops keep working memory alert until you write the next step down.",
            ["person writing notebook", "brain focus study", "clock desk workspace"],
        ),
        (
            "The 20-Second Rule That Breaks Bad Habits",
            "Adding just twenty seconds of friction to a distraction makes your brain switch effortlessly toward healthier defaults.",
            ["smartphone desk focus", "morning routine coffee", "person reading book"],
        ),
        (
            "Why Looking at Water Calms Your Nervous System",
            "Acoustic patterns of ocean waves and wide blue horizons shift attention from threat scanning to restorative default-mode networks.",
            ["ocean waves aerial", "person meditating beach", "calm lake sunrise"],
        ),
        (
            "How Mirror Neurons Shape Group Emotions in Seconds",
            "Human brains subtly synchronize posture, tone, and stress levels with people nearby before conscious thought catches up.",
            ["people talking cafe", "eye contact portrait", "team meeting collaboration"],
        ),
        (
            "Why Explaining a Concept Out Loud Doubles Retention",
            "The Feynman Technique immediately exposes hidden gaps in understanding that silent rereading masks.",
            ["student teaching whiteboard", "library study desk", "person speaking mic"],
        ),
    ],
    "history_mysteries": [
        (
            "The 2,000-Year-Old Greek Device Built Like an Analog Computer",
            "Recovered from a shipwreck in 1901, the Antikythera Mechanism used thirty bronze gears to predict eclipses decades in advance.",
            ["ancient bronze gears", "greek temple ruins", "archaeology museum"],
        ),
        (
            "Why Roman Concrete Outlasted Modern Steel Structures",
            "Volcanic ash and quicklime clasts let Roman seawalls self-heal microscopic cracks when seawater seeped in.",
            ["roman colosseum ruins", "ancient stone architecture", "ocean seawall rocks"],
        ),
        (
            "The Forgotten Library That Survived Beneath Volcanic Ash",
            "Carbonized scrolls from Herculaneum are now being virtually unrolled using X-ray tomography and AI ink detection.",
            ["ancient scroll manuscript", "volcano vesuvius", "museum artifact"],
        ),
        (
            "How Medieval Builders Aligned Cathedrals Without Lasers",
            "Master masons used geometric ratios, plumb lines, and sun-shadow tracking to keep towering stone vaults balanced for centuries.",
            ["gothic cathedral stone", "stained glass sunlight", "architecture arches"],
        ),
    ],
    "finance_business": [
        (
            "Why Razor Companies Practically Give Away the Handle",
            "The classic captive-product model earns minimal margin up front to lock in years of high-margin recurring refills.",
            ["retail store shopping", "business strategy chart", "factory packaging line"],
        ),
        (
            "How Shipping Containers Quietly Cut Global Prices by 90%",
            "Before standardized steel boxes in 1956, loading a cargo ship took weeks of manual labor instead of eighteen hours.",
            ["cargo ship containers", "port crane logistics", "global trade map"],
        ),
        (
            "Why Airlines Make More From Loyalty Points Than Seats",
            "Co-branded credit card partnerships generate predictable multi-billion-dollar cash flow even when ticket margins stay razor thin.",
            ["airplane wing clouds", "credit card terminal", "airport terminal travelers"],
        ),
        (
            "The Decoy Pricing Trick Hidden on Every Menu",
            "Adding a slightly overpriced middle or decoy tier nudges shoppers toward the exact high-margin option businesses want to sell.",
            ["coffee shop menu", "customer paying cafe", "business analytics laptop"],
        ),
    ],
}


def _normalize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", text.lower()))


def is_duplicate_topic(candidate_title: str, recent_topics: Iterable[str], threshold: float = 0.55) -> bool:
    cand_tokens = _normalize(candidate_title)
    if not cand_tokens:
        return False
    for prev in recent_topics:
        prev_tokens = _normalize(prev)
        if not prev_tokens:
            continue
        overlap = len(cand_tokens & prev_tokens) / max(1, min(len(cand_tokens), len(prev_tokens)))
        if overlap >= threshold:
            return True
    return False


async def fetch_google_trends(client: httpx.AsyncClient, geo: str = "US") -> list[TopicCandidate]:
    url = f"https://trends.google.com/trending/rss?geo={geo}"
    resp = await client.get(url, timeout=8.0)
    resp.raise_for_status()
    root = ET.fromstring(resp.text)
    items: list[TopicCandidate] = []
    for idx, item in enumerate(root.findall(".//item")[:15]):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        news_title = ""
        for child in item:
            if child.tag.endswith("news_item"):
                nt = child.findtext("{https://trends.google.com/trending/rss}news_item_title")
                if nt:
                    news_title = nt.strip()
                    break
        summary = news_title or f"Trending search topic across the globe right now: {title}."
        items.append(
            TopicCandidate(
                title=title,
                summary=summary,
                source="google_trends",
                url=url,
                score=max(0.5, 1.5 - idx * 0.05),
                keywords=[title],
            )
        )
    return items


STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "have", "what",
    "why", "how", "when", "where", "who", "are", "was", "were", "now", "new", "ask",
    "show", "tell", "about", "after", "before", "over", "under", "could", "would",
}


def _extract_keywords(text: str, fallback: list[str] | None = None) -> list[str]:
    tokens = [
        t for t in re.findall(r"[A-Za-z0-9]+", text)
        if len(t) >= 3 and t.lower() not in STOPWORDS
    ]
    phrases: list[str] = []
    if len(tokens) >= 2:
        phrases.append(f"{tokens[0]} {tokens[1]}".lower())
    if len(tokens) >= 4:
        phrases.append(f"{tokens[2]} {tokens[3]}".lower())
    for tok in tokens:
        if len(phrases) >= 4:
            break
        if tok.lower() not in " ".join(phrases):
            phrases.append(tok.lower())
    return phrases or (fallback or ["modern technology", "science research"])


async def fetch_hacker_news(client: httpx.AsyncClient) -> list[TopicCandidate]:
    resp = await client.get("https://hacker-news.firebaseio.com/v0/topstories.json", timeout=8.0)
    resp.raise_for_status()
    ids = resp.json()[:25]
    items: list[TopicCandidate] = []
    for idx, story_id in enumerate(ids[:14]):
        try:
            r = await client.get(f"https://hacker-news.firebaseio.com/v0/item/{story_id}.json", timeout=5.0)
            data = r.json() or {}
            title = (data.get("title") or "").strip()
            if not title or len(title) < 16:
                continue
            if title.startswith(("Ask HN:", "Tell HN:", "Launch HN:", "Who is hiring")):
                continue
            clean_title = re.sub(r"^(Show HN:|HN:)\s*", "", title).strip()
            items.append(
                TopicCandidate(
                    title=clean_title,
                    summary=f"Trending technology story ({data.get('score', 100)} upvotes): {clean_title}.",
                    source="hacker_news",
                    url=data.get("url") or f"https://news.ycombinator.com/item?id={story_id}",
                    score=1.4 - idx * 0.04,
                    keywords=_extract_keywords(clean_title, ["software technology", "computer hardware"]),
                )
            )
        except Exception:
            continue
    return items


async def fetch_reddit_trends(client: httpx.AsyncClient, niche: str) -> list[TopicCandidate]:
    subreddits = NICHE_SUBREDDITS.get(niche, ["todayilearned", "technology"])
    headers = {"User-Agent": "YouTubeShortsAutomator/1.0 (educational research tool)"}
    items: list[TopicCandidate] = []
    for sub in subreddits[:2]:
        try:
            resp = await client.get(f"https://www.reddit.com/r/{sub}/hot.json?limit=8", headers=headers, timeout=7.0)
            if resp.status_code != 200:
                continue
            children = resp.json().get("data", {}).get("children", [])
            for idx, child in enumerate(children):
                post = child.get("data", {})
                if post.get("stickied") or post.get("over_18"):
                    continue
                title = (post.get("title") or "").strip()
                if len(title) < 15:
                    continue
                selftext = (post.get("selftext") or "").strip()[:260]
                summary = selftext if selftext else f"High-engagement discussion from r/{sub}: {title}."
                items.append(
                    TopicCandidate(
                        title=title,
                        summary=summary,
                        source=f"reddit_r_{sub}",
                        url=f"https://reddit.com{post.get('permalink', '')}",
                        score=1.35 - idx * 0.05,
                        keywords=[sub],
                    )
                )
        except Exception:
            continue
    return items


async def fetch_wikipedia_featured(client: httpx.AsyncClient) -> list[TopicCandidate]:
    now = datetime.now(timezone.utc)
    url = f"https://en.wikipedia.org/api/rest_v1/feed/featured/{now:%Y/%m/%d}"
    headers = {"User-Agent": "YouTubeShortsAutomator/1.0"}
    resp = await client.get(url, headers=headers, timeout=8.0)
    resp.raise_for_status()
    data = resp.json()
    items: list[TopicCandidate] = []
    tfa = data.get("tfa")
    if tfa and tfa.get("titles"):
        items.append(
            TopicCandidate(
                title=tfa["titles"].get("normalized", "Featured History Story"),
                summary=(tfa.get("extract") or "")[:300],
                source="wikipedia_featured",
                url=tfa.get("content_urls", {}).get("desktop", {}).get("page", ""),
                score=1.25,
            )
        )
    for dyk in data.get("onthisday", [])[:5]:
        text = (dyk.get("text") or "").strip()
        year = dyk.get("year")
        if text:
            items.append(
                TopicCandidate(
                    title=f"What Happened in {year}: {text[:72]}",
                    summary=text[:300],
                    source="wikipedia_onthisday",
                    score=1.15,
                )
            )
    return items


def _score_for_niche(candidate: TopicCandidate, niche: str) -> float:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["tech_ai"])
    seed_tokens = _normalize(" ".join(preset.get("seed_keywords", [])) + " " + preset.get("name", ""))
    cand_tokens = _normalize(candidate.title + " " + candidate.summary)
    relevance = len(seed_tokens & cand_tokens) * 0.35
    source_bonus = 0.0
    if niche == "tech_ai" and candidate.source == "hacker_news":
        source_bonus = 0.35
    elif niche in ("history_mysteries", "science_space") and candidate.source.startswith("wikipedia"):
        source_bonus = 0.3
    elif candidate.source.startswith("reddit_r_"):
        source_bonus = 0.25
    return candidate.score + relevance + source_bonus


async def discover_topics(
    niche: str = "pet_ranking",
    recent_topics: Iterable[str] = (),
    limit: int = 8,
) -> list[TopicCandidate]:
    recent_list = list(recent_topics)
    candidates: list[TopicCandidate] = []
    is_pet_niche = niche in ("pet_ranking", "3d_pet_stories")

    async with httpx.AsyncClient(follow_redirects=True) as client:
        fetchers = [
            fetch_reddit_trends(client, niche),
        ]
        if not is_pet_niche:
            fetchers.append(fetch_google_trends(client))
        if niche in ("tech_ai", "finance_business", "science_space"):
            fetchers.append(fetch_hacker_news(client))
        if niche in ("history_mysteries", "science_space", "psychology_facts"):
            fetchers.append(fetch_wikipedia_featured(client))

        for coro in fetchers:
            try:
                candidates.extend(await coro)
            except Exception as exc:
                logger.debug("Trend source skipped (%s)", exc)

    # For pet niches, keep external candidates only if they clearly relate to pets/animals
    if is_pet_niche:
        pet_words = {"cat", "cats", "kitten", "kittens", "dog", "dogs", "puppy", "puppies", "pet", "pets", "kitty", "pup", "pupper", "doggo"}
        candidates = [
            c for c in candidates
            if (_normalize(c.title + " " + c.summary) & pet_words)
        ]

    # Always append curated niche bank for guaranteed niche fit & reliability
    for title, summary, kws in EVERGREEN_TOPIC_BANK.get(niche, EVERGREEN_TOPIC_BANK["pet_ranking"]):
        candidates.append(
            TopicCandidate(
                title=title,
                summary=summary,
                source="curated_niche_bank",
                score=1.35 if is_pet_niche else 1.05,
                keywords=kws,
            )
        )

    filtered: list[TopicCandidate] = []
    seen_local: list[str] = list(recent_list)
    for cand in candidates:
        if is_duplicate_topic(cand.title, seen_local):
            continue
        cand.score = _score_for_niche(cand, niche)
        filtered.append(cand)
        seen_local.append(cand.title)

    if not filtered:
        # If every bank item was previously used, recycle bank with slight variation tag
        for title, summary, kws in EVERGREEN_TOPIC_BANK.get(niche, EVERGREEN_TOPIC_BANK["tech_ai"]):
            filtered.append(
                TopicCandidate(
                    title=f"{title} (Deep Dive)",
                    summary=summary,
                    source="curated_niche_bank",
                    score=1.0,
                    keywords=kws,
                )
            )

    filtered.sort(key=lambda c: c.score, reverse=True)
    return filtered[:limit]


async def pick_best_topic(
    niche: str,
    recent_topics: Iterable[str] = (),
    custom_topic: str | None = None,
) -> TopicCandidate:
    if custom_topic and custom_topic.strip():
        clean = custom_topic.strip()
        return TopicCandidate(
            title=clean,
            summary=f"Creator-requested YouTube Short exploring: {clean}.",
            source="manual_topic",
            score=2.0,
            keywords=clean.split()[:4],
        )

    topics = await discover_topics(niche=niche, recent_topics=recent_list if (recent_list := list(recent_topics)) else (), limit=5)
    return topics[0]
