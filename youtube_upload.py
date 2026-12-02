#!/usr/bin/env python3
"""Upload the oldest published carousel that has not yet been sent to YouTube."""
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent
EXPECTED_CHANNEL_ID = os.getenv("YOUTUBE_CHANNEL_ID", "UC8V5edY-YK1KGGmQBHTnvRg").strip()
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
STATE_PATH = ROOT / "state.json"
YT_STATE_PATH = ROOT / "youtube_state.json"
BRANCH = os.getenv("GITHUB_REF_NAME", "main")

def enabled(value):
    return str(value or "").strip().lower() in {"1", "true", "yes"}

# Safety gate: preview approval is separate from Instagram's publishing switch.
if not enabled(os.getenv("YOUTUBE_PUBLISH_APPROVED")):
    print("YouTube upload locked: waiting for explicit approval of the narrated preview.")
    raise SystemExit(0)

if not enabled(os.getenv("PUBLISH_ENABLED")):
    print("YouTube upload skipped: this workflow run is a preview, not a live publishing run.")
    raise SystemExit(0)

client_id = os.getenv("YOUTUBE_CLIENT_ID", "").strip()
client_secret = os.getenv("YOUTUBE_CLIENT_SECRET", "").strip()
refresh_token = os.getenv("YOUTUBE_REFRESH_TOKEN", "").strip()
if not all((client_id, client_secret, refresh_token)):
    print(
        "YouTube upload skipped: configure YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, "
        "and YOUTUBE_REFRESH_TOKEN in GitHub Actions Secrets after completing Google OAuth."
    )
    raise SystemExit(0)

if not STATE_PATH.exists():
    print("No Instagram publication history exists yet; nothing to send to YouTube.")
    raise SystemExit(0)

state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
youtube_state = (
    json.loads(YT_STATE_PATH.read_text(encoding="utf-8"))
    if YT_STATE_PATH.exists()
    else {"uploaded_story_ids": [], "uploads": []}
)
uploaded_ids = set(youtube_state.get("uploaded_story_ids", []))
history = state.get("published_history", [])
pending = [item for item in history if item.get("story_id") not in uploaded_ids]
if not pending:
    print("No pending YouTube Shorts. All recorded Instagram posts have been uploaded or the queue is empty.")
    raise SystemExit(0)

item = pending[0]
story_id = item["story_id"]
media_folder = item["media_folder"]
story_title = item["title"]
slide_paths = [ROOT / media_folder / f"slide-{i}.jpg" for i in range(1, 7)]
missing = [str(path) for path in slide_paths if not path.is_file()]
if missing:
    raise FileNotFoundError("Cannot build YouTube Short; missing archived carousel images: " + ", ".join(missing))

credentials = Credentials(
    token=None,
    refresh_token=refresh_token,
    token_uri="https://oauth2.googleapis.com/token",
    client_id=client_id,
    client_secret=client_secret,
    scopes=SCOPES,
)
credentials.refresh(Request())
youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)

# Verify the OAuth account is authorised for the exact channel supplied by the user.
channel_response = youtube.channels().list(part="id,snippet", mine=True).execute()
channels = channel_response.get("items", [])
matching = [channel for channel in channels if channel.get("id") == EXPECTED_CHANNEL_ID]
if not matching:
    authorised = ", ".join(
        f"{c.get('snippet', {}).get('title', 'Unknown')} ({c.get('id', 'no ID')})"
        for c in channels
    ) or "none returned"
    raise RuntimeError(
        f"Google OAuth is connected to the wrong YouTube channel. Expected {EXPECTED_CHANNEL_ID}; "
        f"Google returned: {authorised}. Re-authorise with an account that manages the target channel."
    )
channel_title = matching[0].get("snippet", {}).get("title", "Live Light Legends")
print(f"Verified YouTube channel: {channel_title} ({EXPECTED_CHANNEL_ID})")

def make_vertical_video(paths, output_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg is missing from this runner; install FFmpeg before video creation.")

    width, height = 1080, 1920
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    try:
        font = ImageFont.truetype(font_path, 28)
    except OSError:
        font = ImageFont.load_default()

    with tempfile.TemporaryDirectory(prefix="live-light-legend-frames-") as temp_dir:
        frame_paths = []
        for index, slide_path in enumerate(paths, start=1):
            slide = Image.open(slide_path).convert("RGB")
            background = ImageOps.fit(
                slide, (width, height), method=Image.Resampling.LANCZOS
            ).filter(ImageFilter.GaussianBlur(radius=30))
            background = ImageEnhance.Brightness(background).enhance(0.52)
            foreground = ImageOps.fit(
                slide, (width, 1350), method=Image.Resampling.LANCZOS
            )
            background.paste(foreground, (0, (height - 1350) // 2))
            draw = ImageDraw.Draw(background)
            draw.text((64, 112), "ANCIENT STORIES • TIMELESS WISDOM", font=font,
                      fill=(247, 224, 179), stroke_width=2, stroke_fill=(0, 0, 0))
            draw.text((64, 1770), "@lamplightlegendstv", font=font,
                      fill=(247, 224, 179), stroke_width=2, stroke_fill=(0, 0, 0))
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
        filters.append(
            "".join(labels) + f"concat=n={len(frame_paths)}:v=1:a=0[outv]"
        )
        command.extend([
            "-filter_complex", ";".join(filters),
            "-map", "[outv]", "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-r", "30", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(output_path),
        ])
        subprocess.run(command, check=True, timeout=600)

def git_commit_and_push(path, message):
    subprocess.run(["git", "add", path], cwd=ROOT, check=True)
    commit = subprocess.run(
        [
            "git", "-c", "user.name=github-actions[bot]",
            "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit", "-m", message,
        ],
        cwd=ROOT, capture_output=True, text=True,
    )
    if commit.returncode != 0 and "nothing to commit" not in (commit.stdout + commit.stderr).lower():
        raise RuntimeError("Could not commit YouTube upload state: " + (commit.stdout + commit.stderr)[-1500:])
    if commit.returncode == 0:
        for attempt in range(1, 4):
            push = subprocess.run(["git", "push"], cwd=ROOT, capture_output=True, text=True)
            if push.returncode == 0:
                return
            fetch = subprocess.run(
                ["git", "fetch", "origin", BRANCH], cwd=ROOT, capture_output=True, text=True
            )
            if fetch.returncode != 0:
                raise RuntimeError("Git fetch failed: " + (fetch.stdout + fetch.stderr)[-1500:])
            rebase = subprocess.run(
                ["git", "rebase", f"origin/{BRANCH}"], cwd=ROOT, capture_output=True, text=True
            )
            if rebase.returncode != 0:
                subprocess.run(["git", "rebase", "--abort"], cwd=ROOT, check=False)
                raise RuntimeError("Git rebase failed: " + (rebase.stdout + rebase.stderr)[-2000:])
        raise RuntimeError("Git push failed after three fetch/rebase retries.")

story_caption = item.get("caption", "")
source_note = item.get("source_note", "")
hashtags = item.get("hashtags", [])
credits_path = ROOT / media_folder / "credits.json"
credits = json.loads(credits_path.read_text(encoding="utf-8")) if credits_path.exists() else []
credit_lines = [
    f"Slide {credit.get('slide')}: {credit.get('artist')} — {credit.get('title')} "
    f"({credit.get('license')}) {credit.get('source')}"
    for credit in credits
]
description_parts = [
    story_caption,
    "Historical context: " + source_note if source_note else "",
    "Artwork credits:\n" + "\n".join(credit_lines) if credit_lines else "",
    " ".join(hashtags),
    "Follow Live Light Legends for more ancient stories and timeless wisdom.",
]
description = "\n\n".join(part for part in description_parts if part)[:4900]
tags = [tag.lstrip("#") for tag in hashtags if tag.strip("#")]
tags.append("Shorts")
video_title = (story_title + " #Shorts")[:100]

with tempfile.TemporaryDirectory(prefix="live-light-legends-short-") as temp_dir:
    video_path = Path(temp_dir) / "live-light-legends-short.mp4"
    make_vertical_video(slide_paths, video_path)
    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True,
    )
    request = youtube.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": video_title,
                "description": description,
                "tags": tags[:20],
                "categoryId": "27",
                "defaultLanguage": "en",
            },
            "status": {
                "privacyStatus": "public",
                "selfDeclaredMadeForKids": False,
            },
        },
        media_body=media,
    )
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"YouTube upload progress: {int(status.progress() * 100)}%")

video_id = response.get("id")
if not video_id:
    raise RuntimeError("YouTube did not return a video ID after upload.")

youtube_state.setdefault("uploaded_story_ids", []).append(story_id)
youtube_state.setdefault("uploads", []).append({
    "story_id": story_id,
    "video_id": video_id,
    "channel_id": EXPECTED_CHANNEL_ID,
    "uploaded_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "privacy_status": "public",
})
YT_STATE_PATH.write_text(json.dumps(youtube_state, indent=2), encoding="utf-8")
git_commit_and_push("youtube_state.json", f"Record YouTube Short upload {story_id} ({video_id})")
print(f"Published YouTube Short: https://www.youtube.com/shorts/{video_id}")
