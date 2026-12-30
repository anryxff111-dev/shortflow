from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field

from app.config import NICHE_PRESETS, settings
from app.pipeline.research import TopicCandidate

logger = logging.getLogger(__name__)


class SceneCue(BaseModel):
    scene_number: int
    narration: str
    visual_query: str
    visual_caption: str
    mood: str = "intriguing"
    rank: int | None = None
    rank_label: str = ""


class ShortScript(BaseModel):
    topic: str
    title: str
    description: str
    tags: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    thumbnail_headline: str
    hook: str
    full_narration: str
    scenes: list[SceneCue]
    provider_used: str = "smart_template"
    layout_mode: str = "standard"
    banner_top: str = ""
    banner_highlight: str = ""
    banner_subhook: str = ""


def _clean_json_text(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _sanitize_seo(script: ShortScript, niche: str) -> ShortScript:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["pet_ranking"])
    default_hashtags = preset.get("hashtags", ["#Shorts"])
    hashtags = [h if h.startswith("#") else f"#{h}" for h in (script.hashtags or default_hashtags)]
    if "#Shorts" not in hashtags and "#shorts" not in [h.lower() for h in hashtags]:
        hashtags.insert(0, "#Shorts")
    hashtags = hashtags[:6]

    title = script.title.strip()
    if "#shorts" not in title.lower() and len(title) <= 90:
        title = f"{title} #Shorts"
    if len(title) > 98:
        title = title[:95].rstrip() + "..."

    desc = script.description.strip()
    tag_line = " ".join(hashtags)
    if tag_line not in desc:
        desc = f"{desc}\n\n{tag_line}"

    clean_tags: list[str] = []
    seen: set[str] = set()
    total_len = 0
    for t in script.tags + ["shorts", "youtube shorts", preset["name"]]:
        t_clean = re.sub(r"[^\w\s-]", "", t).strip()
        if not t_clean or t_clean.lower() in seen:
            continue
        if total_len + len(t_clean) + 1 > 450:
            break
        seen.add(t_clean.lower())
        clean_tags.append(t_clean)
        total_len += len(t_clean) + 1

    script.title = title
    script.description = desc
    script.hashtags = hashtags
    script.tags = clean_tags
    script.full_narration = " ".join(s.narration.strip() for s in script.scenes if s.narration.strip())
    return script


def _build_prompt(candidate: TopicCandidate, niche: str, target_duration_sec: int, custom_notes: str) -> str:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["pet_ranking"])
    layout_mode = preset.get("layout_mode", "standard")
    notes_block = f"\nExtra creator instructions: {custom_notes.strip()}" if custom_notes.strip() else ""

    if layout_mode == "ranking":
        return f"""You are a viral YouTube Shorts editor like AniRank / Niki Ranks / AuraShorts making fast-paced 5-to-1 PET RANKING Shorts.

Niche: {preset['name']} ({preset['description']})
Topic: {candidate.title}
Context: {candidate.summary}{notes_block}

Write a super snappy ~20-25 second countdown ranking script with EXACTLY 5 scenes ordered from Rank 5 down to Rank 1 (#5 -> #4 -> #3 -> #2 -> #1).

Rules:
1. Keep each narration ULTRA-SHORT and punchy (6 to 10 spoken words, ~3.5 seconds per clip), e.g. "Number 5, Paws! So polite!", ..., "And number 1, Pure Chaos!"
2. Provide `banner_top` (2-3 words, e.g. "Ranking BEST"), `banner_highlight` (2-3 words, e.g. "POLITE PETS"), and `banner_subhook` (e.g. "(Don't miss the last one!)").
3. Each scene MUST include `rank` (5 down to 1), `rank_label` (1-3 punchy words for the floating leaderboard like "Paws", "Cuddle Time", "Zero Chill", "Lion King"), `visual_caption` (1-3 BIG reaction words for bottom overlay like "PAWS!", "SO EVIL?!"), and `visual_query` (cat/dog B-roll keywords).
4. Output ONLY valid JSON:
{{
  "title": "Viral title under 65 chars",
  "description": "2-sentence description asking viewers which rank won",
  "tags": ["pet ranking", "cat shorts", "dog shorts", "shorts", ...],
  "hashtags": ["#Shorts", "#Cats", "#Dogs", "#PetRanking"],
  "thumbnail_headline": "TOP 5 PETS",
  "banner_top": "Ranking BEST",
  "banner_highlight": "POLITE PETS",
  "banner_subhook": "(Don't miss the last one!)",
  "hook": "Opening punchline",
  "scenes": [
    {{
      "scene_number": 1,
      "rank": 5,
      "rank_label": "Polite Paws",
      "narration": "Number 5, politely asking for a tiny treat.",
      "visual_query": "polite kitten",
      "visual_caption": "PAWS!",
      "mood": "hook"
    }}
  ]
}}"""

    word_budget = max(65, min(145, int(target_duration_sec * 2.5)))
    return f"""You are an elite YouTube Shorts writer & growth strategist targeting a global English-speaking audience.

Niche: {preset['name']} ({preset['description']})
Topic: {candidate.title}
Context: {candidate.summary}{notes_block}

Write a viral, high-retention 9:16 YouTube Short script (~{target_duration_sec} seconds, around {word_budget} spoken words total).

Rules:
1. Scene 1 MUST be a punchy 2-3 second curiosity hook. Never say "Hey guys" or "Welcome back".
2. Split into 5 to 6 crisp scenes. Each scene narration should be 14 to 24 spoken words.
3. For each scene, provide a concrete stock-video search query (`visual_query`, 2-4 English keywords) and a 2-4 word `visual_caption` overlay header.
4. End with a sharp twist, takeaway, or thought-provoking loop back to the hook.
5. Output ONLY valid JSON matching this schema:
{{
  "title": "Punchy curiosity YouTube title under 75 chars",
  "description": "2-sentence engaging YouTube description + question for comments",
  "tags": ["8 to 12 SEO keywords without #"],
  "hashtags": ["#Shorts", "#RelevantTag1", "#RelevantTag2", "#RelevantTag3"],
  "thumbnail_headline": "2-4 BOLD WORDS",
  "hook": "Exact opening hook line",
  "scenes": [
    {{
      "scene_number": 1,
      "narration": "Spoken sentence...",
      "visual_query": "concrete b-roll keywords",
      "visual_caption": "SHORT HEADER",
      "mood": "dramatic"
    }}
  ]
}}"""


async def _call_gemini(prompt: str) -> dict[str, Any]:
    api_key = settings.effective_gemini_key()
    model = settings.gemini_model
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.8,
            "responseMimeType": "application/json",
        },
    }
    async with httpx.AsyncClient(timeout=35.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(_clean_json_text(text))


async def _call_openai_compat(prompt: str) -> dict[str, Any]:
    api_key = settings.effective_openai_key()
    base = settings.openai_base_url.rstrip("/")
    url = f"{base}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": settings.openai_model,
        "temperature": 0.8,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You output strictly valid JSON for viral English YouTube Shorts."},
            {"role": "user", "content": prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=35.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
    text = data["choices"][0]["message"]["content"]
    return json.loads(_clean_json_text(text))


def _smart_ranking_fallback_script(candidate: TopicCandidate, niche: str) -> ShortScript:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["pet_ranking"])
    title_clean = re.sub(r"\s+", " ", candidate.title).strip().rstrip(".")
    lower_t = title_clean.lower()
    subhook = "(Don't miss the last one!)"

    if "polite" in lower_t:
        banner_top, banner_hi = "Ranking BEST", "POLITE PETS"
        entries = [
            (5, "Dap-Up", "Number 5, giving a polite little handshake before anything else happens!", "POLITE PAW!", "polite kitten", "hook"),
            (4, "Hello!", "Number 4, politely greeting everybody in the room with gentle paws!", "HELLO!", "cute cat", "intriguing"),
            (3, "Paws", "Number 3, holding hands so gently like a tiny furry gentleman!", "PAWS!", "puppy paw", "tension"),
            (2, "Wait Turn", "Number 2, patiently waiting for treats without making a single sound!", "SO POLITE!", "gentle dog", "reveal"),
            (1, "True Angel", "And number 1, the sweetest, most polite little sweetheart you will ever meet!", "PURE ANGEL!", "happy kitten", "outro"),
        ]
    elif "cuddle" in lower_t:
        banner_top, banner_hi = "Ranking CUTEST", "DEMANDING CUDDLES"
        subhook = "(Last one won't let go!)"
        entries = [
            (5, "Stay Here", "Number 5, refusing to let you leave the room without extra cuddles!", "STAY HERE!", "cute kitten", "hook"),
            (4, "Shoulder Hug", "Number 4, climbing straight onto your shoulder for a warm hug!", "CUTIE!", "fluffy dog", "intriguing"),
            (3, "Snuggles", "Number 3, demanding non-stop belly rubs and attention right this second!", "CUDDLE TIME?!", "cuddle kitten", "tension"),
            (2, "So Clingy", "Number 2, maximum clingy mode unlocked and zero personal space left!", "SO CLINGY!", "sleepy puppy", "reveal"),
            (1, "Won't Let Go", "And number 1, literally hugging onto your arm and never letting go!", "HUG ME!", "happy cat", "outro"),
        ]
    elif "angry" in lower_t:
        banner_top, banner_hi = "Ranking ANGRY", "BUT CUTE PETS"
        entries = [
            (5, "No Touch", "Number 5, acting super tough even though nobody is actually scared!", "NO TOUCH!", "angry cat", "hook"),
            (4, "Meow Snake", "Number 4, delivering a tiny fierce hiss with zero actual damage!", "TINY ROAR!", "feisty kitten", "intriguing"),
            (3, "Side Eye", "Number 3, throwing the most dramatic side eye in pet history!", "SIDE EYE!", "dramatic dog", "tension"),
            (2, "So Evil", "Number 2, quietly plotting pure adorable chaos from the living room!", "SO EVIL!", "grumpy cat", "reveal"),
            (1, "Tiny Boss", "And number 1, furious yet way too cute to ever take seriously!", "TINY BOSS!", "cute puppy", "outro"),
        ]
    elif "fall" in lower_t or "fail" in lower_t:
        banner_top, banner_hi = "Ranking FUNNIEST", "PET FAILS"
        entries = [
            (5, "Slippery", "Number 5, zero traction on the floor during a full speed turn!", "WHOOPS!", "funny cat fall", "hook"),
            (4, "Missed Jump", "Number 4, calculating that living room jump completely wrong!", "MISSED!", "cat jump", "intriguing"),
            (3, "Lion King", "Number 3, classic brother help me cliffhanger moment right here!", "LION KING!", "playful kitten", "tension"),
            (2, "Wipeout", "Number 2, full speed crash landing straight into the soft cushions!", "WIPEOUT!", "clumsy puppy", "reveal"),
            (1, "Gravity Won", "And number 1, gravity undefeated and taking zero prisoners today!", "GRAVITY WON!", "funny dog", "outro"),
        ]
    elif "soccer" in lower_t or "zoom" in lower_t:
        banner_top, banner_hi = "Ranking BEST", "PET SAVES"
        entries = [
            (5, "Turbo Run", "Number 5, full stadium sprint across the yard at top speed!", "TURBO!", "dog running", "hook"),
            (4, "Goalie Paw", "Number 4, pulling off an insane reflex save out of nowhere!", "WHAT A SAVE!", "cat playing ball", "intriguing"),
            (3, "Meower", "Number 3, flying through the air like prime Manuel Meower!", "MANUEL MEOWER!", "jumping cat", "tension"),
            (2, "Dribble Pro", "Number 2, ankle-breaker dribble moves past every defender on the floor!", "ANKLE BREAKER!", "puppy ball", "reveal"),
            (1, "Champion", "And number 1, undefeated world champion claiming the trophy right here!", "CHAMPION!", "happy dog", "outro"),
        ]
    else:
        banner_top, banner_hi = "Ranking BEST", "PET MOMENTS"
        entries = [
            (5, "Polite Paws", "Number 5, tiny fearless paws stealing the whole spotlight right away!", "WAIT FOR IT!", "cute kitten", "hook"),
            (4, "Turbo Digger", "Number 4, digging at full speed like buried treasure is underneath!", "DIGGING!", "dog digging", "intriguing"),
            (3, "Zero Chill", "Number 3, pure chaotic zoomies mode activated across the room!", "ZERO CHILL!", "playful puppy", "tension"),
            (2, "Dramatic", "Number 2, acting like the main character in every single frame!", "DRAMATIC!", "funny cat", "reveal"),
            (1, "Pure Chaos", "And number 1, unstoppable goofy chaos stealing the entire show today!", "PURE CHAOS!", "happy dog", "outro"),
        ]

    kw_pool = [k for k in (candidate.keywords or []) if len(k.strip()) >= 3]
    scenes: list[SceneCue] = []
    for idx, (rank, label, narration, reaction_pop, default_q, mood) in enumerate(entries):
        query = kw_pool[idx] if idx < len(kw_pool) else default_q
        scenes.append(
            SceneCue(
                scene_number=idx + 1,
                rank=rank,
                rank_label=label,
                narration=narration,
                visual_query=query,
                visual_caption=reaction_pop,
                mood=mood,
            )
        )

    words = [w for w in re.findall(r"[A-Za-z0-9']+", title_clean) if len(w) > 2]
    script = ShortScript(
        topic=candidate.title,
        title=title_clean[:78],
        description=(
            f"{title_clean} — {subhook}\n\n"
            f"{candidate.summary}\n\n"
            "Which rank was your favorite (#5 to #1)? Comment below and subscribe!"
        ),
        tags=[w.lower() for w in words[:6]] + ["pet ranking", "cat shorts", "dog shorts", "ranking shorts", "funny pets"],
        hashtags=list(preset.get("hashtags", ["#Shorts", "#Pets"])),
        thumbnail_headline=f"TOP 5 {banner_hi}"[:24],
        hook=scenes[0].narration,
        full_narration=" ".join(s.narration for s in scenes),
        scenes=scenes,
        provider_used="smart_template",
        layout_mode="ranking",
        banner_top=banner_top,
        banner_highlight=banner_hi,
        banner_subhook=subhook,
    )
    return _sanitize_seo(script, niche)


def _smart_fallback_script(candidate: TopicCandidate, niche: str) -> ShortScript:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["pet_ranking"])
    if preset.get("layout_mode") == "ranking":
        return _smart_ranking_fallback_script(candidate, niche)

    title_clean = re.sub(r"\s+", " ", candidate.title).strip().rstrip(".")
    short_title = title_clean[:68].rstrip(" .,:")
    summary = re.sub(r"\s+", " ", candidate.summary).strip()
    if len(summary) > 220:
        summary = summary[:217].rsplit(" ", 1)[0] + "."
    if not summary.endswith((".", "!", "?")):
        summary += "."

    seed_kws = preset.get("seed_keywords", ["modern technology", "future innovation", "digital world"])
    kw_list = [k for k in (candidate.keywords or []) if len(k.strip()) >= 4]
    q1 = kw_list[0] if len(kw_list) > 0 else seed_kws[0]
    q2 = kw_list[1] if len(kw_list) > 1 else (seed_kws[1] if len(seed_kws) > 1 else seed_kws[0])
    q3 = kw_list[2] if len(kw_list) > 2 else (seed_kws[2] if len(seed_kws) > 2 else seed_kws[0])
    q4 = seed_kws[0]

    words = [w for w in re.findall(r"[A-Za-z0-9']+", title_clean) if len(w) > 2]
    headline = " ".join(words[:3]).upper() if words else "WAIT FOR THIS"
    hook_subject = short_title.rstrip("?!")

    scenes = [
        SceneCue(
            scene_number=1,
            narration=f"Almost nobody realized the real story behind {hook_subject}.",
            visual_query=q1,
            visual_caption="WAIT FOR THIS",
            mood="hook",
        ),
        SceneCue(
            scene_number=2,
            narration=summary if summary else f"Here is why {hook_subject} is suddenly catching everyone off guard.",
            visual_query=q2,
            visual_caption="THE BREAKDOWN",
            mood="intriguing",
        ),
        SceneCue(
            scene_number=3,
            narration="For years, experts assumed the traditional approach had hit an unbreakable wall.",
            visual_query=q3,
            visual_caption="THE OLD LIMIT",
            mood="tension",
        ),
        SceneCue(
            scene_number=4,
            narration="Instead of minor tweaks, the core design flipped the entire equation upside down.",
            visual_query=q4,
            visual_caption="THE SHIFT",
            mood="reveal",
        ),
        SceneCue(
            scene_number=5,
            narration=f"That single insight explains why {hook_subject} is trending worldwide right now. Follow for daily breakthroughs.",
            visual_query=q1,
            visual_caption="YOUR TAKE?",
            mood="outro",
        ),
    ]

    seo_title = f"{short_title} Explained in 40 Seconds"
    if len(seo_title) > 76:
        seo_title = short_title[:74]

    script = ShortScript(
        topic=candidate.title,
        title=seo_title,
        description=(
            f"Breaking down {candidate.title} in under a minute.\n\n"
            f"{summary}\n\n"
            "What do you think happens next? Drop your thoughts below and subscribe for daily Shorts!"
        ),
        tags=[w.lower() for w in words[:6]] + [preset["name"].lower(), "trending", "facts", "explained"],
        hashtags=list(preset.get("hashtags", ["#Shorts"])),
        thumbnail_headline=headline,
        hook=scenes[0].narration,
        full_narration=" ".join(s.narration for s in scenes),
        scenes=scenes,
        provider_used="smart_template",
        layout_mode="standard",
    )
    return _sanitize_seo(script, niche)


async def generate_short_script(
    candidate: TopicCandidate,
    niche: str = "pet_ranking",
    target_duration_sec: int = 38,
    custom_notes: str = "",
) -> ShortScript:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["pet_ranking"])
    layout_mode = preset.get("layout_mode", "standard")
    provider = settings.llm_provider.lower().strip()
    has_gemini = bool(settings.effective_gemini_key())
    has_openai = bool(settings.effective_openai_key())

    prompt = _build_prompt(candidate, niche, target_duration_sec, custom_notes)
    raw_dict: dict[str, Any] | None = None
    used = "smart_template"

    try:
        if provider in ("auto", "gemini") and has_gemini:
            raw_dict = await _call_gemini(prompt)
            used = f"gemini:{settings.gemini_model}"
        elif provider in ("auto", "openai") and has_openai:
            raw_dict = await _call_openai_compat(prompt)
            used = f"openai:{settings.openai_model}"
    except Exception as exc:
        logger.warning("LLM generation failed (%s); falling back to smart template", exc)
        raw_dict = None

    if raw_dict and isinstance(raw_dict.get("scenes"), list) and raw_dict["scenes"]:
        try:
            total_sc = len(raw_dict["scenes"])
            scenes = [
                SceneCue(
                    scene_number=idx + 1,
                    rank=int(item["rank"]) if item.get("rank") is not None else (total_sc - idx if layout_mode == "ranking" else None),
                    rank_label=str(item.get("rank_label") or f"Clip #{total_sc - idx}").strip()[:22],
                    narration=str(item.get("narration", "")).strip(),
                    visual_query=str(item.get("visual_query", "funny cat")).strip(),
                    visual_caption=str(item.get("visual_caption", "")).strip().upper()[:24],
                    mood=str(item.get("mood", "engaging")).strip(),
                )
                for idx, item in enumerate(raw_dict["scenes"])
                if str(item.get("narration", "")).strip()
            ]
            if scenes:
                script = ShortScript(
                    topic=candidate.title,
                    title=str(raw_dict.get("title") or candidate.title),
                    description=str(raw_dict.get("description") or candidate.summary),
                    tags=[str(t) for t in raw_dict.get("tags", [])],
                    hashtags=[str(h) for h in raw_dict.get("hashtags", [])],
                    thumbnail_headline=str(raw_dict.get("thumbnail_headline") or "TOP 5 PETS").upper()[:24],
                    hook=str(raw_dict.get("hook") or scenes[0].narration),
                    full_narration=" ".join(s.narration for s in scenes),
                    scenes=scenes,
                    provider_used=used,
                    layout_mode=layout_mode,
                    banner_top=str(raw_dict.get("banner_top") or "Ranking BEST")[:24],
                    banner_highlight=str(raw_dict.get("banner_highlight") or "PET MOMENTS").upper()[:24],
                    banner_subhook=str(raw_dict.get("banner_subhook") or "(Don't miss the last one!)")[:36],
                )
                return _sanitize_seo(script, niche)
        except Exception as exc:
            logger.warning("Invalid LLM JSON schema (%s); using fallback", exc)

    return _smart_fallback_script(candidate, niche)
