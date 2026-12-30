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


def _clean_json_text(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _sanitize_seo(script: ShortScript, niche: str) -> ShortScript:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["tech_ai"])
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

    # YouTube limits total tag length to ~500 chars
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
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["tech_ai"])
    word_budget = max(65, min(145, int(target_duration_sec * 2.5)))
    notes_block = f"\nExtra creator instructions: {custom_notes.strip()}" if custom_notes.strip() else ""
    return f"""You are an elite YouTube Shorts writer & growth strategist targeting a global English-speaking audience.

Niche: {preset['name']} ({preset['description']})
Topic: {candidate.title}
Context: {candidate.summary}{notes_block}

Write a viral, high-retention 9:16 YouTube Short script (~{target_duration_sec} seconds, around {word_budget} spoken words total).

Rules:
1. Scene 1 MUST be a punchy 2-3 second curiosity hook. Never say "Hey guys" or "Welcome back".
2. Split into 5 to 6 crisp scenes. Each scene narration should be 14 to 24 spoken words.
3. For each scene, provide a concrete stock-video search query (`visual_query`, 2-4 English keywords like "server room neon lights" or "astronaut floating space") and a 2-4 word `visual_caption` overlay header.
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
            "temperature": 0.75,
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
        "temperature": 0.75,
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


def _smart_fallback_script(candidate: TopicCandidate, niche: str) -> ShortScript:
    preset = NICHE_PRESETS.get(niche, NICHE_PRESETS["tech_ai"])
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
    )
    return _sanitize_seo(script, niche)


async def generate_short_script(
    candidate: TopicCandidate,
    niche: str = "tech_ai",
    target_duration_sec: int = 42,
    custom_notes: str = "",
) -> ShortScript:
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
            scenes = [
                SceneCue(
                    scene_number=idx + 1,
                    narration=str(item.get("narration", "")).strip(),
                    visual_query=str(item.get("visual_query", "cinematic abstract")).strip(),
                    visual_caption=str(item.get("visual_caption", "")).strip().upper()[:28],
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
                    thumbnail_headline=str(raw_dict.get("thumbnail_headline") or "MUST WATCH").upper()[:24],
                    hook=str(raw_dict.get("hook") or scenes[0].narration),
                    full_narration=" ".join(s.narration for s in scenes),
                    scenes=scenes,
                    provider_used=used,
                )
                return _sanitize_seo(script, niche)
        except Exception as exc:
            logger.warning("Invalid LLM JSON schema (%s); using fallback", exc)

    return _smart_fallback_script(candidate, niche)
