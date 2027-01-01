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
    if preset.get("layout_mode") != "ranking" and "#shorts" not in title.lower() and len(title) <= 85:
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

    if "sleep" in lower_t or "nap" in lower_t:
        banner_top, banner_hi = "Ranking SLEEPIEST", "PUPPIES EVER"
        subhook = "(Wait for #1 😂)"
        entries = [
            (5, "Nap Pile", "Wait till the end! Number 5, sleeping in a giant puppy pile!", "SO COZY!", "sleeping puppies", "hook"),
            (4, "Out Cold", "Number 4, completely knocked out without a single care in the world!", "OUT COLD!", "sleeping kitten", "intriguing"),
            (3, "Grass Nap", "Number 3, literally fell asleep right on top of the lawn!", "NAP TIME!", "dog resting grass", "tension"),
            (2, "Couch Potato", "Number 2 is pure mood, honestly got robbed of number 1!", "ROBBED?!", "little cats lying", "reveal"),
            (1, "Deep Sleep", "And number 1, sleeping harder than a full-time worker! Rate 1 to 10!", "RATE 1-10!", "puppy sleeping", "outro"),
        ]
    elif "boss" in lower_t or "tiny" in lower_t:
        banner_top, banner_hi = "Ranking TINY", "BIG BOSSES"
        subhook = "(Last one runs the house!)"
        entries = [
            (5, "Cool Shades", "Watch till the end! Number 5, wearing shades like he pays the rent!", "LIKE A BOSS!", "cat glasses", "hook"),
            (4, "Tiny Rebel", "Number 4, tiny body with ten times the attitude of a lion!", "TINY ROAR!", "kittens fighting", "intriguing"),
            (3, "Sneak Ambush", "Number 3, hiding outside ready to ambush anything that moves!", "AMBUSH!", "kitten hiding", "tension"),
            (2, "Mini Guard", "Number 2 stands on business! How is this only number 2?!", "SO TOUGH!", "corgi puppy", "reveal"),
            (1, "The CEO", "And number 1, the real CEO of the house! Comment your favorite!", "THE CEO!", "cute puppy", "outro"),
        ]
    elif "attitude" in lower_t or "dramatic" in lower_t:
        banner_top, banner_hi = "Ranking PURE", "PET ATTITUDE"
        subhook = "(#2 had ZERO chill!)"
        entries = [
            (5, "Shades On", "Watch till the end! Number 5, ignoring everybody in dark sunglasses!", "TOO COOL!", "cat glasses", "hook"),
            (4, "Eye Roll", "Number 4, staring like you just ruined his entire afternoon!", "SIDE EYE!", "white cat", "intriguing"),
            (3, "Zero Chill", "Number 3, panting loudly until somebody gives nonstop belly rubs!", "BELLY RUBS!", "panting dog", "tension"),
            (2, "Main Character", "Number 2 has main character syndrome, lowkey robbed of number 1!", "ROBBED?!", "dog petted", "reveal"),
            (1, "Drama King", "And number 1, undefeated drama royalty! Was number 2 better? Comment!", "DRAMA KING!", "playful black cat", "outro"),
        ]
    elif "sneak" in lower_t or "red-handed" in lower_t:
        banner_top, banner_hi = "Ranking SNEAKIEST", "KITTENS EVER"
        subhook = "(Caught in 4K 📸)"
        entries = [
            (5, "Bush Spy", "Watch till the end! Number 5, hiding in the bushes like a ninja!", "NINJA CAT!", "kitten hiding", "hook"),
            (4, "Toy Hunter", "Number 4, eyes locked onto the target with zero blinking!", "LOCKED IN!", "playful black cat", "intriguing"),
            (3, "Play Fight", "Number 3, sneaking up on siblings in broad daylight!", "CAUGHT!", "kittens fighting", "tension"),
            (2, "Innocent Look", "Number 2 pretending nothing happened — definitely robbed of number 1!", "INNOCENT?!", "kitten lying", "reveal"),
            (1, "Mastermind", "And number 1, caught in 4K! Which rank wins? Drop a comment!", "IN 4K 📸", "cute kitten", "outro"),
        ]
    elif "hungry" in lower_t or "snack" in lower_t:
        banner_top, banner_hi = "Ranking HUNGRIEST", "SNACK BEGGARS"
        subhook = "(Wait for #1 😂)"
        entries = [
            (5, "Snack Squad", "Watch till the end! Number 5, whole puppy squad racing for dinner!", "SNACK TIME!", "hungry puppies", "hook"),
            (4, "Bowl Patrol", "Number 4, checking the empty bowl every thirty seconds!", "MORE FOOD!", "border collie bowl", "intriguing"),
            (3, "Grass Eater", "Number 3, got impatient and started snacking on the grass!", "NO WAY!", "puppy eating grass", "tension"),
            (2, "Tiny Feast", "Number 2, defending every crumb — honestly should be number 1!", "ROBBED?!", "homeless kittens eating", "reveal"),
            (1, "Feed Me Now", "And number 1, zero shame begging for treats! Rate 1 to 10 below!", "FEED ME!", "happy dog", "outro"),
        ]
    elif "smile" in lower_t or "happy" in lower_t:
        banner_top, banner_hi = "Ranking PUREST", "HAPPY SMILES"
        subhook = "(Guaranteed smile ❤️)"
        entries = [
            (5, "Big Smile", "Watch till the end! Number 5, happiest tongue-out smile ever!", "SO HAPPY!", "panting dog", "hook"),
            (4, "Park Sprint", "Number 4, sprinting across the park just loving life!", "ZOOMIES!", "corgi running", "intriguing"),
            (3, "Head Pats", "Number 3, melting instantly from five seconds of head pats!", "PURE JOY!", "dog petted", "tension"),
            (2, "Toy Joy", "Number 2, happiest wiggle ever — how was this not number 1?!", "SO CUTE!", "corgi puppy playing", "reveal"),
            (1, "Sunshine", "And number 1, pure sunshine in fur! Which one made you smile?", "PURE GOLD!", "happy dog", "outro"),
        ]
    elif "smart" in lower_t or "outsmart" in lower_t:
        banner_top, banner_hi = "Ranking SMARTEST", "GENIUS PETS"
        subhook = "(200 IQ pets 🧠)"
        entries = [
            (5, "200 IQ Look", "Watch till the end! Number 5, looking cooler and smarter than us!", "200 IQ!", "cat glasses", "hook"),
            (4, "Listening Pro", "Number 4, sitting politely like he understands every single word!", "GENIUS!", "puppy sitting", "intriguing"),
            (3, "Toy Tracker", "Number 3, predicting every move before it even happens!", "FAST BRAIN!", "playful black cat", "tension"),
            (2, "Food Tactician", "Number 2 outsmarted the whole bowl routine — robbed of number 1!", "OUTSMARTED!", "border collie bowl", "reveal"),
            (1, "Einstein Pet", "And number 1, actual furry genius! Comment which rank was smartest!", "EINSTEIN!", "corgi puppy", "outro"),
        ]
    elif "polite" in lower_t:
        banner_top, banner_hi = "Ranking BEST", "POLITE PETS"
        subhook = "(So respectful 🐾)"
        entries = [
            (5, "Gentle Sit", "Watch till the end! Number 5, sitting like a true little gentleman!", "SO POLITE!", "puppy sitting", "hook"),
            (4, "Soft Pats", "Number 4, politely waiting for gentle chin scratches!", "GENTLE!", "dog petted", "intriguing"),
            (3, "Quiet Kitty", "Number 3, relaxing calmly like royalty in the armchair!", "ROYALTY!", "little cats lying", "tension"),
            (2, "Good Boy", "Number 2 waited with zero barking — lowkey robbed of number 1!", "GOOD BOY!", "corgi puppy", "reveal"),
            (1, "Pure Angel", "And number 1, sweetest angel ever! Rate this pup 1 to 10!", "PURE ANGEL!", "cute kitten", "outro"),
        ]
    elif "cuddle" in lower_t:
        banner_top, banner_hi = "Ranking CUTEST", "CUDDLE PETS"
        subhook = "(Won't let go! 🥺)"
        entries = [
            (5, "Armchair Nap", "Watch till the end! Number 5, curling up right next to you!", "CUDDLE ME!", "little cats lying", "hook"),
            (4, "Belly Rubs", "Number 4, leaning in for nonstop lawn cuddles!", "SO SWEET!", "dog petted", "intriguing"),
            (3, "Pile Hugs", "Number 3, maximum puppy pile snuggle mode activated!", "PUPPY PILE!", "sleeping puppies", "tension"),
            (2, "Zero Space", "Number 2 refuses personal space — honestly deserved number 1!", "SO CLINGY!", "pet owner cat", "reveal"),
            (1, "Forever Hug", "And number 1, hugging you nonstop! Comment your top pick!", "HUG ME!", "happy cat", "outro"),
        ]
    elif "angry" in lower_t:
        banner_top, banner_hi = "Ranking ANGRY", "BUT CUTE PETS"
        subhook = "(Zero real damage 😂)"
        entries = [
            (5, "Tough Guy", "Watch till the end! Number 5, acting tough in tiny sunglasses!", "NO TOUCH!", "cat glasses", "hook"),
            (4, "Tiny Battle", "Number 4, fierce kitten showdown with zero actual damage!", "TINY ROAR!", "kittens fighting", "intriguing"),
            (3, "Ambush Mode", "Number 3, plotting an attack from behind the chair!", "SIDE EYE!", "kitten hiding", "tension"),
            (2, "Mean Mug", "Number 2 is giving pure grumpy boss energy — robbed of #1!", "SO EVIL!", "playful black cat", "reveal"),
            (1, "Furious Cutie", "And number 1, way too cute to ever scare anyone! Agree or nah?", "TINY BOSS!", "cute puppy", "outro"),
        ]
    elif "fall" in lower_t or "fail" in lower_t:
        banner_top, banner_hi = "Ranking FUNNIEST", "PET FAILS"
        subhook = "(#2 made me cry laughing 💀)"
        entries = [
            (5, "Grass Wipeout", "Watch till the end! Number 5, tripping full speed in the grass!", "WHOOPS!", "corgi running", "hook"),
            (4, "Clumsy Scrap", "Number 4, tumbling headfirst during a dramatic kitten duel!", "TUMBLED!", "kittens fighting", "intriguing"),
            (3, "Snack Fail", "Number 3, trying to eat grass instead of real food!", "WRONG SNACK!", "puppy grass", "tension"),
            (2, "Ball Miss", "Number 2 completely mistimed that sprint — should be #1!", "ROBBED?!", "corgi chasing ball", "reveal"),
            (1, "Gravity Won", "And number 1, gravity staying undefeated! Rate that fail 1 to 10!", "GRAVITY WON!", "playful black cat", "outro"),
        ]
    elif "soccer" in lower_t or "zoom" in lower_t or "corgi" in lower_t or "chill" in lower_t:
        banner_top, banner_hi = "Ranking FASTEST", "PET ZOOMIES"
        subhook = "(Full speed chaos ⚡)"
        entries = [
            (5, "Ball Chaser", "Watch till the end! Number 5, corgi locked onto that tennis ball!", "TURBO!", "corgi chasing ball", "hook"),
            (4, "Park Sprint", "Number 4, maximum overdrive across the entire green field!", "FULL SPEED!", "corgi running", "intriguing"),
            (3, "Toy Reflex", "Number 3, cat-like goalie reflexes locking onto every bounce!", "WHAT A SAVE!", "playful black cat", "tension"),
            (2, "Zoom Tackle", "Number 2 brought pure chaos — lowkey robbed of number 1!", "ZERO CHILL!", "corgi puppy playing", "reveal"),
            (1, "Champion", "And number 1, undefeated zoomies world champion! Comment yours!", "CHAMPION!", "happy dog", "outro"),
        ]
    else:
        banner_top, banner_hi = "Ranking BEST", "PET MOMENTS"
        subhook = "(Was #2 robbed?!)"
        entries = [
            (5, "Cool Shades", "Watch till the end! Number 5, pure superstar energy from second one!", "SUPERSTAR!", "cat glasses", "hook"),
            (4, "Ball Sprint", "Number 4, full turbo chase across the grass!", "TURBO!", "corgi chasing ball", "intriguing"),
            (3, "Ninja Eyes", "Number 3, stalking that toy like a tiny furry panther!", "ZERO CHILL!", "playful black cat", "tension"),
            (2, "Nap Squad", "Number 2 is pure serotonin — how was this not number 1?!", "ROBBED?!", "sleeping puppies", "reveal"),
            (1, "Pure Chaos", "And number 1, stealing the entire crown! Rate 1 to 10 below!", "PURE GOLD!", "happy dog", "outro"),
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

    words = [w for w in re.findall(r"[A-Za-z0-9']+", title_clean) if len(w) > 2]
    script = ShortScript(
        topic=candidate.title,
        title=title_clean[:78],
        description=(
            f"{title_clean}\n\n"
            f"{candidate.summary}\n\n"
            "Was #2 robbed or did #1 deserve it? Rate #1 from 1-10 in the comments!"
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
