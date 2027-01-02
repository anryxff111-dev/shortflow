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

    title = re.sub(r"\s+", " ", script.title).strip()
    if "#shorts" not in title.lower() and len(title) <= 85:
        title = f"{title} #Shorts"
    if len(title) > 95:
        title = title[:92].rstrip() + "..."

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
        return f"""You are a viral YouTube Shorts editor like AniRank / Niki Ranks / AuraShorts making ultra-retentive 5-to-1 PET RANKING Shorts engineered to break 100K+ views.

Niche: {preset['name']} ({preset['description']})
Topic: {candidate.title}
Context: {candidate.summary}{notes_block}

Write a fast-paced ~20-24 second countdown ranking script with EXACTLY 5 scenes ordered from Rank 5 down to Rank 1 (#5 -> #4 -> #3 -> #2 -> #1).

Retention & Comment-Bait Rules:
1. Scene 1 (#5) MUST start with a 3-word curiosity hook before/with #5 (e.g. "Wait for #1! Number 5..."), keeping each scene 7 to 11 punchy spoken words.
2. Scene 4 (#2) should spark mild ranking debate (e.g. "Number 2 had me dying, lowkey robbed of #1!").
3. Scene 5 (#1) MUST end with a punchy comment question ("And number 1, pure legend — was number 2 robbed? Comment!").
4. Provide `banner_top` (2-3 words), `banner_highlight` (2-3 words), and `banner_subhook` (e.g. "(#2 was ROBBED?!)" or "(Rate #1 1-10 👇)").
5. Each scene MUST include `rank` (5 down to 1), `rank_label` (1-3 funny words), `visual_caption` (1-3 BIG reaction words), and `visual_query`.
6. Output ONLY valid JSON:
{{
  "title": "High-CTR mobile title under 58 chars with 1 emoji",
  "description": "2-sentence description asking viewers which rank won + debate prompt",
  "tags": ["pet ranking", "cat shorts", "dog shorts", "shorts", ...],
  "hashtags": ["#Shorts", "#Cats", "#Dogs", "#PetRanking"],
  "thumbnail_headline": "TOP 5 PETS",
  "banner_top": "Ranking BEST",
  "banner_highlight": "POLITE PETS",
  "banner_subhook": "(#2 was ROBBED?!)",
  "hook": "Opening punchline",
  "scenes": [
    {{
      "scene_number": 1,
      "rank": 5,
      "rank_label": "Polite Paws",
      "narration": "Wait for number 1! Number 5, politely asking for snacks.",
      "visual_query": "polite kitten",
      "visual_caption": "SO POLITE!",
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
    subhook = "(#2 was ROBBED?!)"

    if "trick" in lower_t or "smart" in lower_t:
        banner_top, banner_hi = "Ranking SMARTEST", "DOG TRICKS"
        subhook = "(Wait for #1!)"
        entries = [
            (5, "Polite Shake", "Wait till the end! Number 5, crisp paw shake.", "SO POLITE!", "giving paw sitting dog", "hook"),
            (4, "Stand Tall", "Number 4, balancing cleanly on two legs.", "BALANCE!", "hind legs standing border collie", "intriguing"),
            (3, "Teddy Catch", "Number 3, fast reflexes catching his teddy.", "LOCKED IN!", "teddy bear catches pitbull", "tension"),
            (2, "High Five", "Number 2, massive high five — robbed of #1?!", "ROBBED?!", "hi-five paw border collie", "reveal"),
            (1, "Pro Catch", "And number 1, insane mid-air frisbee catch! Comment!", "PRO LEVEL!", "frisbee mid-air catches dog", "outro"),
        ]
    elif "sleep" in lower_t or "nap" in lower_t or "passing out" in lower_t:
        banner_top, banner_hi = "Ranking SLEEPIEST", "PUPPIES EVER"
        subhook = "(Try not to yawn!)"
        entries = [
            (5, "Cloud Nap", "Watch closely! Number 5, completely knocked out.", "OUT COLD!", "albino sleeping dog", "hook"),
            (4, "Couch Potato", "Number 4, melting deep into the sofa.", "SO COZY!", "sleeping couch red kitten", "intriguing"),
            (3, "Slow Wake", "Number 3, refusing to open those sleepy eyes.", "FIVE MORE MIN!", "waking up slow nap kitten", "tension"),
            (2, "Mini Loaf", "Number 2, waking up confused — robbed?!", "ROBBED?!", "sleeping gray kitten waking", "reveal"),
            (1, "Puppy Pile", "And number 1, ultimate puppy sleep pile! Comment!", "PURE GOLD!", "sleeping pile puppies group", "outro"),
        ]
    elif "coolest" in lower_t or "rent free" in lower_t or "attitude" in lower_t:
        banner_top, banner_hi = "Ranking COOLEST", "CATS EVER"
        subhook = "(#2 was ROBBED?!)"
        entries = [
            (5, "Shades Stare", "Watch this! Number 5, cooler than everybody here.", "TOO COOL!", "glasses turning face cat", "hook"),
            (4, "Box King", "Number 4, owning his brand new cardboard castle.", "BOX KING!", "cardboard box plays cat", "intriguing"),
            (3, "Hat Cat", "Number 3, chillin comfortably inside a sun hat.", "COZY FIT!", "inside hat siamese cat", "tension"),
            (2, "Club Vibe", "Number 2, vibing in shades — robbed of #1?!", "ROBBED?!", "glasses dark dancing cat", "reveal"),
            (1, "Hunter Mode", "And number 1, glowing eyes locked onto targets! Rate 1-10!", "LOCKED IN!", "bright eyes toy black cat", "outro"),
        ]
    elif "chaos" in lower_t or "sneak" in lower_t or ("kitten" in lower_t and "nap" not in lower_t):
        banner_top, banner_hi = "Ranking CHAOTIC", "KITTENS EVER"
        subhook = "(Wait for #1!)"
        entries = [
            (5, "Sofa Spy", "Watch closely! Number 5, ambushing under the sofa.", "AMBUSH!", "under couch playful kitten", "hook"),
            (4, "Balcony Duo", "Number 4, standing tall checking out neighbors.", "LOOKOUT!", "silly balcony standing cats", "intriguing"),
            (3, "Box Ninja", "Number 3, pouncing straight out of a box.", "NINJA!", "cardboard box plays cat", "tension"),
            (2, "Field Duel", "Number 2, chaotic kitten duel — robbed of #1?!", "ROBBED?!", "fighting field kittens", "reveal"),
            (1, "Night Stalker", "And number 1, unstoppable mini panther! Comment yours!", "PANTHER!", "bright eyes toy black cat", "outro"),
        ]
    elif "zoom" in lower_t or "fastest" in lower_t or "corgi" in lower_t:
        banner_top, banner_hi = "Ranking FASTEST", "PET ZOOMIES"
        subhook = "(Full speed ahead!)"
        entries = [
            (5, "Pug Sprint", "Watch this! Number 5, pure pug turbo speed.", "TURBO!", "pug running grassy park", "hook"),
            (4, "Snow Dash", "Number 4, flying right through deep snow.", "SNOW DASH!", "snow running little dog", "intriguing"),
            (3, "Corgi Chase", "Number 3, locking onto that tennis ball.", "LOCKED IN!", "tennis ball chasing corgi", "tension"),
            (2, "River Dive", "Number 2, fearless river splash — robbed?!", "ROBBED?!", "river ball catches dog", "reveal"),
            (1, "Air Jordan", "And number 1, champion mid-air catch! Rate 1-10!", "CHAMPION!", "frisbee mid-air catches dog", "outro"),
        ]
    elif "hungri" in lower_t or "dinner" in lower_t or "snack" in lower_t:
        banner_top, banner_hi = "Ranking HUNGRIEST", "PETS EVER"
        subhook = "(#1 has zero chill!)"
        entries = [
            (5, "Salad Pup", "Watch this! Number 5, snacking straight off lawns.", "SNACK TIME!", "eating grass puppy dog", "hook"),
            (4, "Treat Stare", "Number 4, begging politely for one bite.", "GIMME!", "treat panting border collie", "intriguing"),
            (3, "Bowl Clean", "Number 3, demolishing the entire dinner bowl.", "GONE FAST!", "eating bowl border collie", "tension"),
            (2, "Kitty Feast", "Number 2, zero sharing allowed — robbed?!", "ROBBED?!", "eating two cats", "reveal"),
            (1, "Puppy Squad", "And number 1, pure chaos at dinner! Rate 1-10!", "FEAST MODE!", "eating together hungry puppies", "outro"),
        ]
    elif "stare" in lower_t or "eyes" in lower_t or "dramatic" in lower_t:
        banner_top, banner_hi = "Ranking CUTEST", "PET STARES"
        subhook = "(Which eyes win?)"
        entries = [
            (5, "Blue Gaze", "Watch this! Number 5, mesmerizing ocean eyes.", "WOW!", "blue eyes white cat", "hook"),
            (4, "Yellow Glow", "Number 4, staring straight into your soul.", "HYPNOTIC!", "yellow eyes close up cat", "intriguing"),
            (3, "Shades Drop", "Number 3, checking who just walked in.", "SIDE EYE!", "glasses turning face cat", "tension"),
            (2, "Head Tilt", "Number 2, pure curiosity overload — robbed?!", "ROBBED?!", "curiosity camera looking dog", "reveal"),
            (1, "Laser Focus", "And number 1, cartoon eyes locked tight! Comment!", "MAX FOCUS!", "bright eyes toy black cat", "outro"),
        ]
    elif "toy" in lower_t or "play" in lower_t:
        banner_top, banner_hi = "Ranking HAPPIEST", "TOY OBSESSIONS"
        subhook = "(So wholesome!)"
        entries = [
            (5, "Floor Tug", "Watch this! Number 5, refusing to drop toys.", "MINE!", "playing toy floor dog", "hook"),
            (4, "Ball Focus", "Number 4, guarding that ball nonstop.", "NO SHARE!", "soft ball ground collie", "intriguing"),
            (3, "Corgi Tug", "Number 3, full corgi energy in one toy.", "SO HAPPY!", "toy playing corgi puppy", "tension"),
            (2, "Cloth Battle", "Number 2, adorable victory shake — robbed?!", "ROBBED?!", "cloth toy plays dog", "reveal"),
            (1, "Teddy Hug", "And number 1, cuddling his teddy bear! Rate 1-10!", "PURE LOVE!", "biting teddy bear pitbull", "outro"),
        ]
    else:
        banner_top, banner_hi = "Ranking ADORABLE", "PET MOMENTS"
        subhook = "(Which one healed you?)"
        entries = [
            (5, "Head Tilt", "Watch this! Number 5, sweetest head tilt ever.", "SO CUTE!", "curiosity camera looking dog", "hook"),
            (4, "Car Ride", "Number 4, loving that breezy car window view.", "ROAD TRIP!", "car window cute dog", "intriguing"),
            (3, "Bath Time", "Number 3, wet puppy melting every heart.", "MELTING!", "bathtub wet puppy dog", "tension"),
            (2, "Belly Rubs", "Number 2, pure corgi heaven — robbed?!", "ROBBED?!", "belly rubbed corgi", "reveal"),
            (1, "Puppy Pile", "And number 1, ultimate cozy puppy pile! Comment!", "PURE GOLD!", "sleeping pile puppies group", "outro"),
        ]

    scenes: list[SceneCue] = []
    for idx, (rank, label, narration, reaction_pop, default_q, mood) in enumerate(entries):
        scenes.append(
            SceneCue(
                scene_number=idx + 1,
                rank=rank,
                rank_label=label,
                narration=narration,
                visual_query=default_q,
                visual_caption=reaction_pop,
                mood=mood,
            )
        )

    words = [w for w in re.findall(r"[A-Za-z0-9']+", title_clean) if len(w) > 3]
    script = ShortScript(
        topic=candidate.title,
        title=title_clean[:78],
        description=(
            f"{title_clean}\n\n"
            f"{candidate.summary}\n\n"
            "Was #2 robbed or did #1 deserve it? Rate #1 from 1-10 in the comments!"
        ),
        tags=[
            "pet ranking",
            "funny pets",
            "cute dogs",
            "cute cats",
            "cute puppies",
            "cute kittens",
            "try not to laugh",
            "dog shorts",
            "cat shorts",
            "ranking shorts",
            "viral pets",
        ] + [w.lower() for w in words[:3]],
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
