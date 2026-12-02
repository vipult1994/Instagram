#!/usr/bin/env python3
"""Build a narrated, sound-designed YouTube Short preview. Never uploads it."""
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from textwrap import dedent

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent
RUN_ID = os.getenv("GITHUB_RUN_ID", "").strip()
if not RUN_ID:
    raise SystemExit("GITHUB_RUN_ID is required to locate the six-slide source artwork.")

candidates = sorted(
    ROOT.glob(f"media/*/*{RUN_ID}*"),
    key=lambda path: path.stat().st_mtime if path.exists() else 0,
    reverse=True,
)
media_dir = next(
    (
        path for path in candidates
        if path.is_dir()
        and all((path / f"slide-{i}.jpg").is_file() for i in range(1, 7))
    ),
    None,
)
if media_dir is None:
    raise SystemExit(f"No six-slide carousel archive was found for workflow run {RUN_ID}.")

ffmpeg = shutil.which("ffmpeg")
ffprobe = shutil.which("ffprobe")
if not ffmpeg or not ffprobe:
    raise RuntimeError("FFmpeg and ffprobe are required to build the video preview.")

WIDTH, HEIGHT, FPS = 1080, 1920, 30
VOICE = os.getenv("NARRATION_VOICE", "en-GB-RyanNeural")
RATE = "-4%"
PITCH = "-2Hz"
PAD = 0.9
TRANSITION = 0.45

PERSEPHONE_SCENES = [
    {
        "title": "WHAT IF WINTER BEGAN WITH A MOTHER'S GRIEF?",
        "voice": "Imagine winter beginning with a mother's refusal. In an ancient Greek hymn, one daughter's disappearance brings the whole earth close to famine.",
        "caption": "Imagine winter beginning with a mother's refusal. One disappearance brings the earth close to famine.",
        "motion": "push",
    },
    {
        "title": "A MOTHER SEARCHES THE WORLD",
        "voice": "Persephone, daughter of Demeter, is gathering flowers when Hades carries her into the underworld. Her mother searches everywhere, and refuses to let the crops grow.",
        "caption": "Persephone vanishes. Demeter searches everywhere—and the harvest fails.",
        "motion": "drift-left",
    },
    {
        "title": "THE POMEGRANATE BARGAIN",
        "voice": "At last, the gods arrange her return. But before she leaves the world below, Persephone has eaten pomegranate seeds—and the bargain changes.",
        "caption": "A few pomegranate seeds change the terms of her return.",
        "motion": "push",
    },
    {
        "title": "ONE YEAR, TWO WORLDS",
        "voice": "In the Homeric Hymn, she must spend one third of the year below, and the remaining two thirds with her mother. A reunion, but not a full escape.",
        "caption": "One third below. Two thirds with her mother. A life divided between worlds.",
        "motion": "drift-right",
    },
    {
        "title": "THE EARTH BLOOMS AGAIN",
        "voice": "When the two are together, the earth blossoms again. Their story is also bound to the Eleusinian Mysteries, ancient rites centred on Demeter and Persephone.",
        "caption": "Their reunion restores the earth—and echoes through the sacred rites at Eleusis.",
        "motion": "push",
    },
    {
        "title": "THE STORY BENEATH THE SEASONS",
        "voice": "So this is more than a story about seasons. It is a story about grief, endurance, and return. This is Live Light Legends—where the past still speaks.",
        "caption": "Beyond the seasons: grief, endurance, and return. Live Light Legends—where the past still speaks.",
        "motion": "drift-up",
    },
]

def run(command, timeout=600):
    subprocess.run(command, cwd=ROOT, check=True, timeout=timeout)

def probe_duration(path):
    result = subprocess.run(
        [
            ffprobe, "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True, text=True, check=True, timeout=30,
    )
    duration = float(result.stdout.strip())
    if duration <= 0:
        raise RuntimeError(f"Could not determine a valid duration for {path.name}.")
    return duration

async def make_narration(text, output_path):
    import edge_tts

    last_error = None
    for attempt in range(1, 4):
        try:
            communicate = edge_tts.Communicate(
                text=text,
                voice=VOICE,
                rate=RATE,
                pitch=PITCH,
                volume="+0%",
            )
            await asyncio.wait_for(communicate.save(str(output_path)), timeout=120)
            if output_path.exists() and output_path.stat().st_size > 1000:
                return
            raise RuntimeError("The voice service returned an empty audio file.")
        except Exception as exc:
            last_error = exc
            if output_path.exists():
                output_path.unlink()
            if attempt < 3:
                await asyncio.sleep(attempt * 2)
    raise RuntimeError(
        f"Neural narration failed after three attempts ({last_error}). "
        "No silent or text-only preview will be substituted."
    )

def get_font(size, bold=False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            pass
    return ImageFont.load_default()

def wrap_text(draw, text, font, max_width):
    words = text.split()
    lines, current = [], ""
    for word in words:
        trial = f"{current} {word}".strip()
        if current and draw.textbbox((0, 0), trial, font=font)[2] > max_width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines

def build_scene_still(slide_path, scene, scene_index, output_path):
    art = Image.open(slide_path).convert("RGB")
    background = ImageOps.fit(
        art, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS
    ).filter(ImageFilter.GaussianBlur(radius=42))
    background = ImageEnhance.Color(background).enhance(0.58)
    background = ImageEnhance.Brightness(background).enhance(0.39)
    background = Image.blend(
        background,
        Image.new("RGB", (WIDTH, HEIGHT), (13, 17, 31)),
        0.28,
    )

    foreground = ImageOps.contain(
        art, (WIDTH - 36, 1350), method=Image.Resampling.LANCZOS
    )
    foreground = ImageEnhance.Contrast(foreground).enhance(1.05)
    x = (WIDTH - foreground.width) // 2
    y = 286 + (1350 - foreground.height) // 2
    background.paste(foreground, (x, y))

    canvas = background.convert("RGBA")
    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Refined chapter header and warm-gold framing.
    draw.rounded_rectangle(
        (32, 32, WIDTH - 32, 258),
        radius=28,
        fill=(7, 11, 22, 185),
        outline=(204, 164, 100, 145),
        width=2,
    )
    brand_font = get_font(25, bold=True)
    title_font = get_font(39 if scene_index == 0 else 37, bold=True)
    draw.text((68, 61), "LIVE LIGHT LEGENDS  •  ANCIENT STORIES",
              font=brand_font, fill=(224, 194, 143, 255))
    title_lines = wrap_text(draw, scene["title"], title_font, WIDTH - 132)
    title_y = 112 if len(title_lines) < 2 else 105
    for line in title_lines[:2]:
        draw.text((68, title_y), line, font=title_font,
                  fill=(255, 246, 224, 255),
                  stroke_width=1, stroke_fill=(10, 10, 16, 200))
        title_y += 52

    # Six-part progress motif.
    bar_y = 277
    gap = 9
    bar_width = (WIDTH - 136 - gap * 5) // 6
    for idx in range(6):
        left = 68 + idx * (bar_width + gap)
        fill = (222, 181, 111, 240) if idx <= scene_index else (235, 226, 205, 65)
        draw.rounded_rectangle((left, bar_y, left + bar_width, bar_y + 5),
                               radius=3, fill=fill)

    # Timed, readable narration captions in a safe area below the artwork.
    panel_top = 1660
    draw.rounded_rectangle(
        (38, panel_top, WIDTH - 38, 1888),
        radius=30,
        fill=(6, 9, 18, 220),
        outline=(205, 165, 104, 170),
        width=2,
    )
    caption_font = get_font(34, bold=True)
    lines = wrap_text(draw, scene["caption"], caption_font, WIDTH - 140)
    line_height = 43
    block_height = len(lines[:4]) * line_height
    text_y = panel_top + (1888 - panel_top - block_height) // 2 - 2
    for line in lines[:4]:
        bbox = draw.textbbox((0, 0), line, font=caption_font)
        line_x = (WIDTH - (bbox[2] - bbox[0])) // 2
        draw.text((line_x, text_y), line, font=caption_font,
                  fill=(255, 248, 233, 255))
        text_y += line_height

    # A few restrained drifting ember-like flecks add depth to the still artwork.
    for n in range(22):
        px = 55 + ((n * 173 + scene_index * 47) % (WIDTH - 110))
        py = 330 + ((n * 239 + scene_index * 83) % 1260)
        radius = 2 if n % 3 else 3
        draw.ellipse(
            (px - radius, py - radius, px + radius, py + radius),
            fill=(245, 207, 142, 65 if n % 2 else 95),
        )

    canvas = Image.alpha_composite(canvas, overlay).convert("RGB")
    canvas.save(output_path, "JPEG", quality=94, optimize=True)

def main():
    story_id = next(
        (known for known in ("persephone-seasons", "gita-chariot",
                             "alexandria-library", "indus-seals",
                             "stoic-control", "roman-concrete", "flood-stories")
         if media_dir.name.endswith(known)),
        "persephone-seasons",
    )
    scenes = PERSEPHONE_SCENES
    if story_id != "persephone-seasons":
        # Keep future queue entries narratable without inventing historical claims.
        scenes = []
        for i in range(1, 7):
            slide = Image.open(media_dir / f"slide-{i}.jpg").convert("RGB")
            # The image itself carries the reviewed carousel copy; generic fallback
            # is intentionally avoided in this first story-led video release.
            raise RuntimeError(
                f"No reviewed narration script exists yet for {story_id}. "
                "Add a six-scene narration before making its Short."
            )

    with tempfile.TemporaryDirectory(prefix="live-light-legends-short-") as temp:
        temp_dir = Path(temp)
        voice_paths, scene_paths, scene_durations = [], [], []

        for index, scene in enumerate(scenes, start=1):
            voice_path = temp_dir / f"voice-{index:02d}.mp3"
            asyncio.run(make_narration(scene["voice"], voice_path))
            voice_duration = probe_duration(voice_path)
            voice_paths.append(voice_path)

            still_path = temp_dir / f"scene-{index:02d}.jpg"
            build_scene_still(
                media_dir / f"slide-{index}.jpg",
                scene,
                index - 1,
                still_path,
            )
            scene_paths.append(still_path)
            # Leave a short breathing space after each line. The crossfade overlaps
            # the end of one image with the beginning of the next.
            scene_durations.append(voice_duration + PAD + TRANSITION
                                   if index < len(scenes)
                                   else voice_duration + PAD)

        video_parts = []
        for index, (still, duration) in enumerate(zip(scene_paths, scene_durations), start=1):
            part = temp_dir / f"visual-{index:02d}.mp4"
            motion = scenes[index - 1]["motion"]
            if motion == "drift-left":
                x_expr = "iw/2-(iw/zoom/2)+18*sin(on/115)"
                y_expr = "ih/2-(ih/zoom/2)"
            elif motion == "drift-right":
                x_expr = "iw/2-(iw/zoom/2)-18*sin(on/115)"
                y_expr = "ih/2-(ih/zoom/2)"
            elif motion == "drift-up":
                x_expr = "iw/2-(iw/zoom/2)"
                y_expr = "ih/2-(ih/zoom/2)+14*sin(on/120)"
            else:
                x_expr = "iw/2-(iw/zoom/2)"
                y_expr = "ih/2-(ih/zoom/2)"
            vf = (
                f"zoompan=z='min(zoom+0.00013,1.038)':"
                f"x='{x_expr}':y='{y_expr}':d=1:"
                f"s={WIDTH}x{HEIGHT}:fps={FPS},"
                "eq=saturation=1.04:contrast=1.02,"
                "setsar=1,format=yuv420p"
            )
            run([
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-loop", "1", "-framerate", str(FPS), "-t", f"{duration:.3f}",
                "-i", str(still),
                "-vf", vf,
                "-an", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "20", "-r", str(FPS), "-pix_fmt", "yuv420p",
                str(part),
            ])
            video_parts.append(part)

        total_duration = sum(durations for durations in scene_durations) - TRANSITION * (len(scenes) - 1)
        filter_parts = []
        for index in range(len(video_parts)):
            filter_parts.append(
                f"[{index}:v]settb=AVTB,setpts=PTS-STARTPTS,fps={FPS},"
                f"format=yuv420p[v{index}]"
            )
        current_label = "[v0]"
        elapsed = scene_durations[0]
        transitions = ["fade", "smoothleft", "fadeblack", "slideright", "fade"]
        for index in range(1, len(video_parts)):
            offset = elapsed - TRANSITION * index
            next_label = f"[x{index}]"
            transition = transitions[index - 1]
            filter_parts.append(
                f"{current_label}[v{index}]"
                f"xfade=transition={transition}:duration={TRANSITION}:"
                f"offset={offset:.3f}{next_label}"
            )
            current_label = next_label
            elapsed += scene_durations[index]
        filter_parts.append(
            f"{current_label}fade=t=out:st={max(total_duration - 0.65, 0):.3f}:"
            "d=0.65,format=yuv420p[vout]"
        )

        voice_base = len(video_parts)
        voice_labels = []
        for index, scene in enumerate(scenes):
            duration = scene_durations[index] - (TRANSITION if index < len(scenes) - 1 else 0)
            label = f"voice{index}"
            voice_labels.append(f"[{label}]")
            filter_parts.append(
                f"[{voice_base + index}:a]aresample=48000,"
                f"aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"apad=pad_dur={PAD},atrim=duration={duration:.3f},"
                f"asetpts=PTS-STARTPTS[{label}]"
            )
        filter_parts.append(
            "".join(voice_labels) +
            f"concat=n={len(voice_paths)}:v=0:a=1,volume=1.12[vocal]"
        )

        # Original, royalty-free ambient bed: low A-minor drone plus soft filtered air.
        music_expression = (
            "0.060*sin(2*PI*55*t)+0.026*sin(2*PI*82.41*t)+"
            "0.012*sin(2*PI*110*t)*(0.7+0.3*sin(2*PI*0.18*t))"
        )
        filter_parts.append(
            f"aevalsrc={music_expression}:s=48000:d={total_duration:.3f},"
            "aformat=sample_fmts=fltp:channel_layouts=stereo[drone]"
        )
        filter_parts.append(
            f"anoisesrc=color=pink:amplitude=0.12:sample_rate=48000:"
            f"duration={total_duration:.3f},highpass=f=120,lowpass=f=1100,"
            "volume=0.11,aformat=sample_fmts=fltp:channel_layouts=stereo[air]"
        )
        filter_parts.append(
            f"[drone][air]amix=inputs=2:duration=longest:dropout_transition=0,"
            f"volume=0.72,afade=t=out:st={max(total_duration - 2.0, 0):.3f}:"
            f"d=2[music]"
        )

        effect_labels = []
        elapsed = 0.0
        for index in range(len(scenes) - 1):
            elapsed += scene_durations[index] - TRANSITION
            whoosh_label = f"whoosh{index}"
            hit_label = f"hit{index}"
            delay = max(int(elapsed * 1000), 0)
            filter_parts.append(
                "anoisesrc=color=white:amplitude=0.20:sample_rate=48000:duration=0.62,"
                "highpass=f=450,lowpass=f=5200,"
                "afade=t=in:st=0:d=0.06,afade=t=out:st=0.12:d=0.50,"
                f"volume=0.50,adelay={delay}|{delay}[{whoosh_label}]"
            )
            filter_parts.append(
                "sine=frequency=72:sample_rate=48000:duration=0.30,"
                "volume=0.42,afade=t=out:st=0.015:d=0.285,"
                f"adelay={delay}|{delay}[{hit_label}]"
            )
            effect_labels.extend([f"[{whoosh_label}]", f"[{hit_label}]"])

        mix_inputs = ["[vocal]", "[music]"] + effect_labels
        filter_parts.append(
            "".join(mix_inputs) +
            f"amix=inputs={len(mix_inputs)}:duration=longest:"
            "dropout_transition=0:normalize=0,"
            "loudnorm=I=-14:TP=-1.5:LRA=10,"
            f"afade=t=out:st={max(total_duration - 0.8, 0):.3f}:d=0.8[aout]"
        )

        output_path = ROOT / "youtube-short-preview.mp4"
        command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        for part in video_parts:
            command.extend(["-i", str(part)])
        for voice in voice_paths:
            command.extend(["-i", str(voice)])
        command.extend([
            "-filter_complex", ";".join(filter_parts),
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-r", str(FPS), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", "-shortest",
            str(output_path),
        ])
        run(command, timeout=900)

        script_path = ROOT / "youtube-short-preview-notes.txt"
        narration = "\n\n".join(
            f"{i + 1}. {scene['voice']}" for i, scene in enumerate(scenes)
        )
        script_path.write_text(
            "LIVE LIGHT LEGENDS — YOUTUBE SHORT PREVIEW\n"
            "Story: The myth of Persephone and Demeter\n"
            f"Voice: {VOICE} (neural English narration)\n"
            "Audio: original synthesized atmospheric drone, airy ambience, "
            "transition whooshes and low cinematic impacts\n"
            "Visuals: licensed carousel artwork, slow camera moves, warm framing, "
            "chapter titles, narration captions and crossfades\n\n"
            "NARRATION SCRIPT\n" + narration +
            "\n\nHISTORICAL SOURCE\n"
            "Homeric Hymn to Demeter, especially lines 401–403 and 445–470; "
            "Center for Hellenic Studies, Harvard University:\n"
            "https://chs.harvard.edu/primary-source/homeric-hymn-to-demeter-sb/\n",
            encoding="utf-8",
        )

    print(f"Preview built from: {media_dir.relative_to(ROOT)}")
    print(f"Video: {output_path.name}")
    print(f"Format: {WIDTH}x{HEIGHT}, {FPS} fps, {total_duration:.1f} seconds.")
    print(f"Narration: {VOICE}; six narrated scenes.")
    print("Audio: original atmospheric bed, wind texture, transition whooshes and low impacts.")
    print("Visuals: animated push/pan, chapter cards, captions and cinematic crossfades.")
    print(f"File size: {output_path.stat().st_size:,} bytes")
    print("Preview only: no YouTube upload was attempted.")

if __name__ == "__main__":
    main()
