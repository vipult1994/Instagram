import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
REPO = os.environ["GITHUB_REPOSITORY"]
BRANCH = os.getenv("GITHUB_REF_NAME", "main")
VERSION = os.getenv("META_API_VERSION", "v27.0")
IG_ID = os.getenv("INSTAGRAM_USER_ID", "17841467245768712").strip()
TOKEN = os.environ["INSTAGRAM_ACCESS_TOKEN"]
TZ = ZoneInfo("Europe/Dublin")
today = datetime.now(TZ).date().isoformat()

if not TOKEN.strip():
    raise RuntimeError("Instagram access token is empty. Configure the INSTAGRAM_ACCESS_TOKEN GitHub Actions secret.")
if not IG_ID:
    raise RuntimeError("Instagram asset ID is not configured.")

EXPECTED_USERNAME = os.getenv("INSTAGRAM_USERNAME", "lamplightlegendstv").lstrip("@").lower()
base = f"https://graph.facebook.com/{VERSION}"

# Unified Login issues a System-user access token (SUAT). Verify the known
# Instagram business asset directly before creating any media.
profile_response = requests.get(
    f"{base}/{IG_ID}",
    params={"fields": "id,username", "access_token": TOKEN},
    timeout=30,
)
if not profile_response.ok:
    raise RuntimeError(
        f"Could not validate Instagram asset (HTTP {profile_response.status_code}): "
        f"{profile_response.text[:800]}. Check the SUAT, instagram_basic and "
        "instagram_content_publish permissions, and asset assignment."
    )
profile = profile_response.json()
actual_user_id = str(profile.get("id", ""))
actual_username = str(profile.get("username", "")).lstrip("@").lower()
if actual_user_id != IG_ID:
    raise RuntimeError("Meta returned an Instagram asset ID that does not match the configured account.")
if actual_username != EXPECTED_USERNAME:
    raise RuntimeError(
        f"Wrong Instagram account authorised: @{actual_username}. "
        f"This workflow is locked to @{EXPECTED_USERNAME}; no post was created."
    )
print(f"Verified Instagram account @{actual_username} (asset ID {actual_user_id}) using Unified Login.")

state_path = ROOT / "state.json"
state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"published_ids": []}
items = json.loads((ROOT / "content.json").read_text(encoding="utf-8"))
used = set(state.get("published_ids", []))
available = [item for item in items if item["id"] not in used]
if not available:
    raise SystemExit("Content library exhausted. Add more reviewed stories to content.json; refusing to repeat a post.")
story = available[0]

if len(story.get("slides", [])) != 6:
    raise ValueError(f"Story {story.get('id')} must contain exactly six slides.")

W, H = 1080, 1350
outdir = ROOT / "media" / today
outdir.mkdir(parents=True, exist_ok=True)
font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
bold_path = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"


def font(size: int, bold: bool = False):
    path = bold_path if bold else font_path
    return ImageFont.truetype(path, size) if Path(path).exists() else ImageFont.load_default()


def wrap(draw, text, selected_font, max_width):
    lines, line = [], ""
    for word in text.split():
        trial = (line + " " + word).strip()
        if draw.textbbox((0, 0), trial, font=selected_font)[2] <= max_width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


image_urls = []
for index, slide in enumerate(story["slides"], 1):
    heading, body = slide
    image = Image.new("RGB", (W, H), (238, 226, 202))
    draw = ImageDraw.Draw(image)
    draw.rectangle((34, 34, W - 34, H - 34), outline=(119, 91, 54), width=3)
    draw.rectangle((50, 50, W - 50, H - 50), outline=(184, 151, 94), width=1)

    ink, gold, muted = (43, 39, 32), (139, 103, 48), (103, 87, 65)
    draw.text((82, 88), "LIVE LIGHT LEGENDS", font=font(27, True), fill=gold)
    draw.text((W - 82, 91), f"{index:02d} / 06", font=font(24), fill=muted, anchor="ra")
    draw.line((82, 145, W - 82, 145), fill=gold, width=2)

    y = 235
    for line in wrap(draw, heading, font(62, True), 880)[:3]:
        draw.text((82, y), line, font=font(62, True), fill=ink)
        y += 78
    draw.line((82, y + 20, 220, y + 20), fill=gold, width=5)
    y += 95

    body_font = font(39)
    body_lines = wrap(draw, body, body_font, 880)
    if len(body_lines) > 11:
        body_font = font(34)
        body_lines = wrap(draw, body, body_font, 880)
    line_height = 58 if body_font.size >= 39 else 51
    for line in body_lines[:13]:
        draw.text((82, y), line, font=body_font, fill=ink)
        y += line_height

    draw.line((82, 1190, W - 82, 1190), fill=gold, width=2)
    draw.text((82, 1218), today, font=font(22), fill=muted)
    draw.text((W - 82, 1218), "STORIES • WISDOM • WONDER", font=font(20, True), fill=gold, anchor="ra")

    image_path = outdir / f"slide-{index}.jpg"
    image.save(image_path, "JPEG", quality=92, optimize=True)
    image_urls.append(
        f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/media/{today}/slide-{index}.jpg"
    )

# Commit public images first so Meta can retrieve the image URLs.
subprocess.run(["git", "add", "media"], cwd=ROOT, check=True)
subprocess.run(
    [
        "git", "-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "-m", f"Add carousel media for {today}",
    ],
    cwd=ROOT,
    check=False,
)
subprocess.run(["git", "push"], cwd=ROOT, check=True)

if os.getenv("PUBLISH_ENABLED", "true").strip().lower() not in ("1", "true", "yes"):
    print("DRY RUN COMPLETE: images were rendered and committed; no Instagram post was created.")
    raise SystemExit(0)

def api_post(endpoint, data):
    response = requests.post(
        f"{base}/{endpoint}",
        data={**data, "access_token": TOKEN},
        timeout=90,
    )
    if not response.ok:
        raise RuntimeError(f"Meta API {response.status_code}: {response.text[:1200]}")
    return response.json()


# Create the six child image containers, then the carousel container.
child_ids = []
for image_url in image_urls:
    child = api_post(
        f"{IG_ID}/media",
        {"image_url": image_url, "is_carousel_item": "true"},
    )
    child_ids.append(child["id"])

caption = story["caption"] + "\n\n" + " ".join(story["hashtags"])
parent = api_post(
    f"{IG_ID}/media",
    {
        "media_type": "CAROUSEL",
        "children": ",".join(child_ids),
        "caption": caption,
    },
)
creation_id = parent["id"]

# Wait until Instagram has finished processing the carousel container.
for _ in range(36):
    status_response = requests.get(
        f"{base}/{creation_id}",
        params={"fields": "status_code", "access_token": TOKEN},
        timeout=30,
    )
    if not status_response.ok:
        raise RuntimeError(
            f"Could not check Instagram container status: "
            f"{status_response.status_code}: {status_response.text[:800]}"
        )
    status = status_response.json().get("status_code")
    if status == "FINISHED":
        break
    if status == "ERROR":
        raise RuntimeError("Instagram media container processing failed.")
    time.sleep(5)
else:
    raise TimeoutError("Instagram carousel processing did not finish within three minutes.")

published = api_post(f"{IG_ID}/media_publish", {"creation_id": creation_id})

# Mark the story as used only after Instagram confirms publication.
state.setdefault("published_ids", []).append(story["id"])
state["last_published"] = {
    "date": today,
    "story_id": story["id"],
    "instagram_media_id": published.get("id"),
}
state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
subprocess.run(["git", "add", "state.json"], cwd=ROOT, check=True)
subprocess.run(
    [
        "git", "-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "-m", f"Record Instagram publication {today}",
    ],
    cwd=ROOT,
    check=False,
)
subprocess.run(["git", "push"], cwd=ROOT, check=True)

print(f"Published {story['title']} — Instagram media ID {published.get('id')}")
print("Editorial source note:", story["source_note"])
