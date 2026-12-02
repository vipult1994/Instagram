#!/usr/bin/env python3
"""Build a downloadable preview of the YouTube Short without Google OAuth or uploading."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent
RUN_ID = os.getenv("GITHUB_RUN_ID", "").strip()
if not RUN_ID:
    raise SystemExit("GITHUB_RUN_ID is required to identify the six preview slides.")

candidates = sorted(
    ROOT.glob(f"media/*/*{RUN_ID}*"),
    key=lambda path: path.stat().st_mtime if path.exists() else 0,
    reverse=True,
)
media_dir = next(
    (path for path in candidates if path.is_dir() and all((path / f"slide-{i}.jpg").is_file() for i in range(1, 7))),
    None,
)
if media_dir is None:
    raise SystemExit(f"No six-slide carousel archive was found for workflow run {RUN_ID}.")

slide_paths = [media_dir / f"slide-{i}.jpg" for i in range(1, 7)]
output_path = ROOT / "youtube-short-preview.mp4"
ffmpeg = shutil.which("ffmpeg")
if not ffmpeg:
    raise RuntimeError("FFmpeg is missing from this runner.")

width, height = 1080, 1920
font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
try:
    font = ImageFont.truetype(font_path, 28)
except OSError:
    font = ImageFont.load_default()

with tempfile.TemporaryDirectory(prefix="live-light-legend-frames-") as temp_dir:
    frame_paths = []
    for index, slide_path in enumerate(slide_paths, start=1):
        slide = Image.open(slide_path).convert("RGB")
        background = ImageOps.fit(
            slide, (width, height), method=Image.Resampling.LANCZOS
        ).filter(ImageFilter.GaussianBlur(radius=30))
        background = ImageEnhance.Brightness(background).enhance(0.52)
        foreground = ImageOps.fit(slide, (width, 1350), method=Image.Resampling.LANCZOS)
        background.paste(foreground, (0, (height - 1350) // 2))
        draw = ImageDraw.Draw(background)
        draw.text(
            (64, 112), "ANCIENT STORIES • TIMELESS WISDOM", font=font,
            fill=(247, 224, 179), stroke_width=2, stroke_fill=(0, 0, 0)
        )
        draw.text(
            (64, 1770), "@lamplightlegendstv", font=font,
            fill=(247, 224, 179), stroke_width=2, stroke_fill=(0, 0, 0)
        )
        frame_path = Path(temp_dir) / f"frame-{index:02d}.jpg"
        background.save(frame_path, "JPEG", quality=92, optimize=True)
        frame_paths.append(frame_path)

    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    for frame_path in frame_paths:
        command.extend(["-loop", "1", "-framerate", "30", "-t", "5", "-i", str(frame_path)])

    filters = []
    labels = []
    for index in range(len(frame_paths)):
        label = f"v{index}"
        labels.append(f"[{label}]")
        filters.append(
            f"[{index}:v]zoompan=z='min(zoom+0.00015,1.025)':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d=1:s={width}x{height}:fps=30,trim=duration=5,"
            f"setpts=PTS-STARTPTS,setsar=1,format=yuv420p[{label}]"
        )
    filters.append("".join(labels) + f"concat=n={len(frame_paths)}:v=1:a=0[outv]")
    command.extend([
        "-filter_complex", ";".join(filters),
        "-map", "[outv]", "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-r", "30", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(output_path),
    ])
    subprocess.run(command, check=True, timeout=600)

print(f"Preview built from: {media_dir.relative_to(ROOT)}")
print(f"Video: {output_path.name}")
print("Format: 1080x1920, 30 seconds, six 5-second scenes, silent, subtle zoom.")
print(f"File size: {output_path.stat().st_size:,} bytes")
