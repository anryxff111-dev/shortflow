from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


NICHE_PRESETS: dict[str, dict[str, Any]] = {
    "pet_ranking": {
        "name": "Viral Pet Ranking Shorts (Top 5)",
        "description": "High-retention 5-to-1 countdown ranking funniest & cutest dogs, puppies, and cats with live leaderboard overlay.",
        "voice": "en-US-AndrewNeural",
        "category_id": "15",  # Pets & Animals
        "hashtags": ["#Shorts", "#Pets", "#DogShorts", "#CutePets", "#PetRanking"],
        "visual_style": "viral ranking countdown with real HD pet clips",
        "accent_hex": "#FACC15",
        "layout_mode": "ranking",
        "seed_keywords": ["funny dog", "cute puppy", "playful kitten", "golden retriever", "cat reaction"],
    },
    "3d_pet_stories": {
        "name": "3D Animated Pet Stories & Rankings",
        "description": "Pixar-style 3D animated cute animal moments and heartwarming mini-stories.",
        "voice": "en-US-AvaNeural",
        "category_id": "15",  # Pets & Animals
        "hashtags": ["#Shorts", "#3DAnimation", "#CutePets", "#AnimatedShort", "#PetStories"],
        "visual_style": "3d pixar style animated pet cinema",
        "accent_hex": "#38BDF8",
        "layout_mode": "ranking",
        "seed_keywords": ["3d cute puppy", "3d animated kitten", "cartoon pet adventure", "3d golden retriever"],
    },
    "tech_ai": {
        "name": "Tech & AI Breakthroughs",
        "description": "Fast-paced global updates on artificial intelligence, robotics, gadgets, and future tech.",
        "voice": "en-US-AndrewNeural",
        "category_id": "28",  # Science & Technology
        "hashtags": ["#Shorts", "#AI", "#TechNews", "#FutureTech", "#Innovation"],
        "visual_style": "futuristic dark cyan and sleek hardware aesthetic",
        "accent_hex": "#22C55E",
        "layout_mode": "standard",
        "seed_keywords": ["artificial intelligence", "quantum computing", "robotics", "semiconductor", "smartphone"],
    },
    "science_space": {
        "name": "Mind-Blowing Science & Space",
        "description": "Captivating cosmic discoveries, physics paradoxes, and deep-ocean/space facts.",
        "voice": "en-US-BrianNeural",
        "category_id": "28",
        "hashtags": ["#Shorts", "#SpaceFacts", "#Science", "#Cosmos", "#DidYouKnow"],
        "visual_style": "deep space cosmos nebula contrast",
        "accent_hex": "#38BDF8",
        "layout_mode": "standard",
        "seed_keywords": ["james webb telescope", "black hole", "exoplanet", "deep ocean", "physics"],
    },
    "psychology_facts": {
        "name": "Human Psychology & Mind Hacks",
        "description": "Relatable behavioral science insights, cognitive biases, and productivity habits.",
        "voice": "en-US-AvaNeural",
        "category_id": "27",  # Education
        "hashtags": ["#Shorts", "#Psychology", "#Mindset", "#HumanBehavior", "#SelfImprovement"],
        "visual_style": "minimalist warm studio focus",
        "accent_hex": "#F59E0B",
        "layout_mode": "standard",
        "seed_keywords": ["psychology trick", "cognitive bias", "memory hack", "habit loop", "focus"],
    },
    "history_mysteries": {
        "name": "Untold History & Mysteries",
        "description": "Surprising 45-second stories from ancient civilizations, inventions, and forgotten events.",
        "voice": "en-GB-RyanNeural",
        "category_id": "27",
        "hashtags": ["#Shorts", "#HistoryFacts", "#UntoldHistory", "#Mystery", "#StoryTime"],
        "visual_style": "cinematic archival amber and slate",
        "accent_hex": "#EF4444",
        "layout_mode": "standard",
        "seed_keywords": ["ancient civilization", "lost invention", "archaeology discovery", "historical mystery"],
    },
    "finance_business": {
        "name": "Global Finance & Business Moves",
        "description": "How billion-dollar brands, markets, and economic shifts actually work in 45 seconds.",
        "voice": "en-US-SteffanNeural",
        "category_id": "22",  # People & Blogs / Business
        "hashtags": ["#Shorts", "#Business", "#Finance", "#Economics", "#Startups"],
        "visual_style": "clean editorial financial slate",
        "accent_hex": "#10B981",
        "layout_mode": "standard",
        "seed_keywords": ["business strategy", "global market", "startup story", "economics", "supply chain"],
    },
}

VOICE_OPTIONS: list[dict[str, str]] = [
    {"id": "en-US-AndrewNeural", "label": "Andrew (US Male - Energetic & Crisp)"},
    {"id": "en-US-BrianNeural", "label": "Brian (US Male - Documentary Deep)"},
    {"id": "en-US-AvaNeural", "label": "Ava (US Female - Expressive & Lively)"},
    {"id": "en-US-EmmaNeural", "label": "Emma (US Female - Modern & Engaging)"},
    {"id": "en-GB-RyanNeural", "label": "Ryan (UK Male - Storytelling)"},
    {"id": "en-AU-WilliamNeural", "label": "William (AU Male - Upbeat)"},
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(BASE_DIR / ".env"), extra="ignore")

    data_dir: Path = Field(default=BASE_DIR / "data")
    llm_provider: str = Field(default="auto")
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-2.5-flash")
    openai_api_key: str = Field(default="")
    openai_base_url: str = Field(default="https://api.openai.com/v1")
    openai_model: str = Field(default="gpt-4o-mini")

    pexels_api_key: str = Field(default="")
    pixabay_api_key: str = Field(default="")

    youtube_client_id: str = Field(default="")
    youtube_client_secret: str = Field(default="")
    youtube_refresh_token: str = Field(default="")
    youtube_client_secrets_file: Path = Field(default=BASE_DIR / "data" / "client_secret.json")
    youtube_token_file: Path = Field(default=BASE_DIR / "data" / "youtube_token.json")

    channel_name: str = Field(default="Shortflow Pets Studio")
    default_niche: str = Field(default="pet_ranking")
    default_voice: str = Field(default="en-US-AndrewNeural")
    default_privacy: str = Field(default="scheduled")
    schedule_enabled: bool = Field(default=False)
    schedule_cron: str = Field(default="0 13,21 * * *")
    schedule_timezone: str = Field(default="UTC")
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000)

    @property
    def output_dir(self) -> Path:
        return self.data_dir / "outputs"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "automator.db"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def effective_gemini_key(self) -> str:
        return os.environ.get("GEMINI_API_KEY", self.gemini_api_key).strip()

    def effective_openai_key(self) -> str:
        return os.environ.get("OPENAI_API_KEY", self.openai_api_key).strip()

    def effective_pexels_key(self) -> str:
        return os.environ.get("PEXELS_API_KEY", self.pexels_api_key).strip()

    def effective_pixabay_key(self) -> str:
        return os.environ.get("PIXABAY_API_KEY", self.pixabay_api_key).strip()

    def has_youtube_oauth(self) -> bool:
        cid = os.environ.get("YOUTUBE_CLIENT_ID", self.youtube_client_id).strip()
        csec = os.environ.get("YOUTUBE_CLIENT_SECRET", self.youtube_client_secret).strip()
        rtok = os.environ.get("YOUTUBE_REFRESH_TOKEN", self.youtube_refresh_token).strip()
        if cid and csec and rtok:
            return True
        return self.youtube_token_file.exists()


settings = Settings()
settings.ensure_dirs()
