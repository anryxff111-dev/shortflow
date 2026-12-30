import asyncio
from pathlib import Path

from PIL import Image

from app.pipeline.editor import assemble_short_video, inspect_video
from app.pipeline.media import prepare_scene_clips
from app.pipeline.scriptwriter import SceneCue
from app.pipeline.thumbnail import generate_thumbnails
from app.pipeline.voiceover import generate_voiceover


def test_end_to_end_render_produces_valid_1080x1920_short(tmp_path: Path):
    scenes = [
        SceneCue(
            scene_number=1,
            narration="Here is a quick fact about orbital physics.",
            visual_query="planet earth orbit",
            visual_caption="ORBITAL FACT",
            mood="hook",
        ),
        SceneCue(
            scene_number=2,
            narration="Satellites stay in orbit because they fall around Earth nonstop.",
            visual_query="space satellite",
            visual_caption="FREE FALL",
            mood="reveal",
        ),
    ]

    vo = asyncio.run(
        generate_voiceover(
            scenes=scenes,
            output_dir=tmp_path,
            voice="en-US-AndrewNeural",
            caption_style="bold_pop",
        )
    )
    assert vo.audio_path.exists()
    assert vo.ass_path.exists()
    assert vo.total_duration > 2.0

    durations = [s.duration for s in vo.scene_segments]
    clips, _ = asyncio.run(
        prepare_scene_clips(
            scenes=scenes,
            durations=durations,
            output_dir=tmp_path,
            niche="science_space",
            topic="Orbital Physics",
        )
    )
    assert len(clips) == 2

    out_mp4 = tmp_path / "short.mp4"
    assemble_short_video(clips, vo.audio_path, vo.ass_path, out_mp4)
    assert out_mp4.exists() and out_mp4.stat().st_size > 20_000

    probe = inspect_video(out_mp4)
    streams = probe.get("streams", [])
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]
    assert v_streams and v_streams[0]["width"] == 1080 and v_streams[0]["height"] == 1920
    assert a_streams

    thumb, cover = generate_thumbnails(out_mp4, "ORBITAL SECRET", "science_space", tmp_path)
    assert thumb.exists() and cover.exists()
    with Image.open(thumb) as im_t:
        assert im_t.size == (1280, 720)
    with Image.open(cover) as im_c:
        assert im_c.size == (1080, 1920)
