import html
import json
import os
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent
REPO = os.environ["GITHUB_REPOSITORY"]
BRANCH = os.getenv("GITHUB_REF_NAME", "main")
VERSION = os.getenv("META_API_VERSION", "v27.0")
IG_ID = os.getenv("INSTAGRAM_USER_ID", "17841467245768712").strip()
TOKEN = os.environ["INSTAGRAM_ACCESS_TOKEN"]
EXPECTED_USERNAME = os.getenv("INSTAGRAM_USERNAME", "lamplightlegendstv").lstrip("@").lower()
TZ = ZoneInfo("Europe/Dublin")
today = datetime.now(TZ).date().isoformat()
GRAPH = f"https://graph.facebook.com/{VERSION}"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {
    "User-Agent": "LiveLightLegendsCarousel/2.0 (https://github.com/vipult1994/Instagram; educational Instagram carousel)"
}
SESSION = requests.Session()
SESSION.headers.update(HEADERS)

if not TOKEN.strip():
    raise RuntimeError("Instagram access token is empty. Configure the INSTAGRAM_ACCESS_TOKEN GitHub Actions secret.")
if not IG_ID:
    raise RuntimeError("Instagram asset ID is not configured.")

# Unified Login / system-user token: verify the known Instagram business asset.
profile_response = SESSION.get(
    f"{GRAPH}/{IG_ID}",
    params={"fields": "id,username", "access_token": TOKEN},
    timeout=30,
)
if not profile_response.ok:
    raise RuntimeError(
        f"Could not validate Instagram asset (HTTP {profile_response.status_code}): "
        f"{profile_response.text[:800]}. Check the SUAT, permissions and asset assignment."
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
font_regular = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
font_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
font_serif = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
ACCENT = (230, 178, 86)
INK = (247, 241, 228)
PALE = (220, 214, 201)
LABELS = ["THE HOOK", "THE BACKSTORY", "THE TURNING POINT", "THE EVIDENCE", "WHY IT MATTERS", "YOUR TURN"]


def get_font(size, bold=False, serif=False):
    path = font_serif if serif else (font_bold if bold else font_regular)
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def clean_meta(value):
    if isinstance(value, dict):
        value = value.get("value", "")
    value = html.unescape(str(value or ""))
    value = re.sub(r"<[^>]+>", "", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def allowed_license(name):
    value = (name or "").lower()
    if any(term in value for term in ("noncommercial", "non-commercial", "no derivatives", "cc by-nd", "cc by-nc")):
        return False
    return (
        "public domain" in value
        or "cc0" in value
        or "cc by " in value
        or "cc by-" in value
        or "creative commons attribution" in value
    )


def commons_artwork(query, excluded_titles=None):
    """Fetch one Commons file (exact File: title) or find a reusable image by search."""
    excluded_titles = excluded_titles or set()
    try:
        if query.startswith("File:"):
            titles = [query]
        else:
            search = SESSION.get(
                COMMONS_API,
                params={
                    "action": "query", "list": "search", "srnamespace": 6,
                    "srsearch": query, "srlimit": 30, "format": "json"
                },
                timeout=30,
            )
            search.raise_for_status()
            hits = search.json().get("query", {}).get("search", [])
            titles = [hit.get("title") for hit in hits if hit.get("title")]
            print(f"Commons search {query!r}: {len(titles)} file candidates")
        titles = [title for title in titles if title not in excluded_titles]
        if not titles:
            return None

        metadata_response = SESSION.get(
            COMMONS_API,
            params={
                "action": "query", "prop": "imageinfo", "titles": "|".join(titles),
                "iiprop": "url|extmetadata", "iiurlwidth": 2000, "format": "json"
            },
            timeout=30,
        )
        metadata_response.raise_for_status()
        pages = metadata_response.json().get("query", {}).get("pages", {})
        candidates = sorted(
            pages.values(),
            key=lambda page: titles.index(page.get("title")) if page.get("title") in titles else len(titles)
        )
        for page in candidates:
            info_list = page.get("imageinfo", [])
            if not info_list:
                continue
            info = info_list[0]
            meta = info.get("extmetadata", {})
            licence = clean_meta(meta.get("LicenseShortName")) or clean_meta(meta.get("UsageTerms"))
            if not allowed_license(licence):
                print(f"Skipping {page.get('title')}: licence not accepted ({licence or 'not supplied'})")
                continue
            width, height = int(info.get("width", 0)), int(info.get("height", 0))
            if width < 400 or height < 400 or width * height < 300000:
                print(f"Skipping {page.get('title')}: insufficient resolution {width}x{height}")
                continue
            image_url = info.get("thumburl") or info.get("url")
            if not image_url or not image_url.startswith("https://"):
                continue
            image_response = SESSION.get(image_url, timeout=45)
            image_response.raise_for_status()
            image = ImageOps.exif_transpose(Image.open(__import__("io").BytesIO(image_response.content))).convert("RGB")
            artist = clean_meta(meta.get("Artist")) or clean_meta(meta.get("Credit")) or "Author not stated"
            page_url = info.get("descriptionurl") or ("https://commons.wikimedia.org/wiki/" + quote(page.get("title", "").replace(" ", "_")))
            return {
                "image": image,
                "title": page.get("title", "").replace("File:", ""),
                "artist": artist[:120],
                "license": licence or "Public domain",
                "page_url": page_url,
            }
    except Exception as exc:
        print(f"Wikimedia Commons fetch failed for {query!r}: {type(exc).__name__}: {exc}")
    return None


def draw_fallback_art(index, story_id):
    """Stylised illustrated background when Commons has no suitable reusable artwork."""
    palettes = [
        ((12, 24, 39), (120, 47, 42), (221, 165, 82)),
        ((19, 34, 46), (33, 91, 94), (220, 184, 104)),
        ((25, 22, 38), (88, 55, 96), (224, 172, 91)),
    ]
    n = sum(ord(c) for c in story_id) % len(palettes)
    base, secondary, highlight = palettes[n]
    image = Image.new("RGB", (W, H), base)
    draw = ImageDraw.Draw(image, "RGBA")
    draw.ellipse((450, 110, 1250, 910), fill=(*secondary, 190))
    draw.ellipse((565, 225, 1135, 795), outline=(*highlight, 210), width=12)
    draw.ellipse((630, 290, 1070, 730), outline=(246, 225, 190, 110), width=4)
    for x in (120, 260, 820):
        draw.line((x, 240, x, 920), fill=(*highlight, 130), width=8)
        draw.arc((x - 55, 190, x + 55, 300), 180, 360, fill=(*highlight, 150), width=8)
    for y in range(220, 1000, 90):
        draw.line((70, y, 1010, y), fill=(255, 255, 255, 22), width=2)
    draw.polygon([(0, 1000), (1080, 780), (1080, 1350), (0, 1350)], fill=(8, 13, 23, 100))
    return image


def wrap_lines(draw, text, font, max_width):
    words = str(text).split()
    lines, line = [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textbbox((0, 0), trial, font=font)[2] <= max_width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def fit_heading(draw, heading, max_width, max_lines=2):
    for size in (68, 64, 60, 56, 52, 48, 44):
        fnt = get_font(size, bold=True, serif=True)
        lines = wrap_lines(draw, heading, fnt, max_width)
        if len(lines) <= max_lines and all(draw.textbbox((0, 0), line, font=fnt)[2] <= max_width for line in lines):
            return fnt, lines
    fnt = get_font(46, bold=True, serif=True)
    return fnt, wrap_lines(draw, heading, fnt, max_width)[:max_lines]


def render_slide(index, story, slide, artwork, credit):
    heading, body = slide[0], slide[1]
    if artwork:
        background = ImageOps.fit(artwork["image"], (W, H), method=Image.Resampling.LANCZOS, centering=(0.5, 0.42))
        background = ImageEnhance.Contrast(background).enhance(1.12)
        background = ImageEnhance.Color(background).enhance(0.90)
    else:
        background = draw_fallback_art(index, story["id"])

    canvas = background.convert("RGBA")
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shade_draw = ImageDraw.Draw(shade)
    for y in range(H):
        if y < 320:
            alpha = int(30 + 70 * y / 320)
        else:
            alpha = int(100 + 105 * ((y - 320) / (H - 320)) ** 1.15)
        shade_draw.line((0, y, W, y), fill=(5, 10, 19, min(alpha, 210)))
    canvas = Image.alpha_composite(canvas, shade)
    draw = ImageDraw.Draw(canvas, "RGBA")

    # Brand strip and compact story metadata.
    draw.rounded_rectangle((54, 54, 1026, 164), radius=28, fill=(4, 9, 17, 155), outline=(235, 190, 111, 130), width=2)
    draw.text((86, 82), "LIVE LIGHT LEGENDS", font=get_font(27, bold=True), fill=ACCENT)
    draw.text((86, 122), story.get("theme", "ANCIENT STORIES").upper(), font=get_font(18, bold=True), fill=(232, 224, 208, 235))
    draw.text((984, 91), f"{index:02d}/06", font=get_font(28, bold=True), fill=INK, anchor="ra")

    # Lower editorial panel lets the art do the stopping-power work.
    draw.rounded_rectangle((54, 650, 1026, 1218), radius=38, fill=(5, 10, 19, 212), outline=(230, 178, 86, 175), width=2)
    draw.rounded_rectangle((86, 694, 282, 738), radius=18, fill=(177, 108, 48, 225))
    draw.text((184, 716), LABELS[index - 1], font=get_font(18, bold=True), fill=(255, 247, 226), anchor="mm")

    heading_font, heading_lines = fit_heading(draw, heading.upper(), 880, max_lines=2)
    y = 775
    for line in heading_lines:
        draw.text((88, y), line, font=heading_font, fill=INK, stroke_width=1, stroke_fill=(0, 0, 0, 80))
        y += int(heading_font.size * 1.20)

    y += 14
    body_font = get_font(32, bold=False)
    body_lines = wrap_lines(draw, body, body_font, 875)
    while len(body_lines) > 4 and body_font.size > 25:
        body_font = get_font(body_font.size - 2)
        body_lines = wrap_lines(draw, body, body_font, 875)
    if len(body_lines) > 4:
        body_lines = body_lines[:4]
        body_lines[-1] = body_lines[-1].rstrip(" .") + "…"
    for line in body_lines:
        draw.text((90, y), line, font=body_font, fill=(239, 234, 224, 245))
        y += int(body_font.size * 1.34)

    # A thin progress bar gives the carousel a coherent sequence.
    bar_y = 1165
    draw.rounded_rectangle((88, bar_y, 992, bar_y + 7), radius=4, fill=(255, 255, 255, 72))
    draw.rounded_rectangle((88, bar_y, 88 + int(904 * index / 6), bar_y + 7), radius=4, fill=(*ACCENT, 255))

    credit_text = f"IMAGE: {credit['artist']} • {credit['license']}" if credit else "ORIGINAL GRAPHIC • LIVE LIGHT LEGENDS"
    credit_font = get_font(15, bold=True)
    while draw.textbbox((0, 0), credit_text, font=credit_font)[2] > 900 and credit_font.size > 11:
        credit_font = get_font(credit_font.size - 1, bold=True)
    draw.text((88, 1260), credit_text[:150], font=credit_font, fill=(255, 255, 255, 210))
    draw.text((992, 1294), "SAVE • SHARE • DISCOVER", font=get_font(17, bold=True), fill=ACCENT, anchor="ra")
    return canvas.convert("RGB")


# Obtain six distinct historical images (or six illustrated fallbacks), one per slide.
image_queries = story.get("image_queries", [])
artworks = []
credits = []
used_titles = set()
for index, slide in enumerate(story["slides"], 1):
    query = image_queries[index - 1] if len(image_queries) >= index else f"{story['title']} {slide[0]}"
    candidates = [
        query,
        f"{story['theme']} ancient art artefact museum",
        f"{story['title']} historical painting sculpture",
    ]
    art = None
    for candidate in candidates:
        art = commons_artwork(candidate, excluded_titles=used_titles)
        if art:
            break
    if art:
        used_titles.add(art["title"])
        print(f"Slide {index}: selected Commons artwork {art['title']} ({art['license']})")
    else:
        print(f"Slide {index}: using original illustrated fallback; no suitable open image found for {query!r}")
    artworks.append(art)
    if art:
        credits.append({
            "slide": index, "title": art["title"], "artist": art["artist"],
            "license": art["license"], "source": art["page_url"]
        })

image_urls = []
for index, slide in enumerate(story["slides"], 1):
    image = render_slide(index, story, slide, artworks[index - 1], artworks[index - 1])
    image_path = outdir / f"slide-{index}.jpg"
    image.save(image_path, "JPEG", quality=94, optimize=True)
    image_urls.append(f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/media/{today}/slide-{index}.jpg")

credits_path = outdir / "credits.json"
credits_path.write_text(json.dumps(credits, indent=2, ensure_ascii=False), encoding="utf-8")

# Commit generated images and their source credits before using the public image URLs.
subprocess.run(["git", "add", "media"], cwd=ROOT, check=True)
subprocess.run(
    [
        "git", "-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "-m", f"Add illustrated carousel media for {today}",
    ],
    cwd=ROOT,
    check=False,
)
subprocess.run(["git", "push"], cwd=ROOT, check=True)

if os.getenv("PUBLISH_ENABLED", "true").strip().lower() not in ("1", "true", "yes"):
    print("DRY RUN COMPLETE: six visual slides and image credits were committed; no Instagram post was created.")
    raise SystemExit(0)


def api_post(endpoint, data):
    response = SESSION.post(
        f"{GRAPH}/{endpoint}",
        data={**data, "access_token": TOKEN},
        timeout=90,
    )
    if not response.ok:
        raise RuntimeError(f"Meta API {response.status_code}: {response.text[:1200]}")
    return response.json()


# Six image containers form the Instagram carousel.
child_ids = []
for image_url in image_urls:
    child = api_post(
        f"{IG_ID}/media",
        {"image_url": image_url, "is_carousel_item": "true"},
    )
    child_ids.append(child["id"])

caption = story["caption"] + "\n\n" + " ".join(story["hashtags"])
source_note = story.get("source_note", "")
if source_note:
    caption += "\n\nHistorical source note: " + source_note
credit_lines = [
    f"S{c['slide']}: {c['artist'][:45]} — {c['title'][:55]} ({c['license'][:18]}) {c['source']}"
    for c in credits
]
if credit_lines:
    credit_block = "\n\nArtwork credits (Wikimedia Commons):\n" + "\n".join(credit_lines)
    caption = (caption + credit_block)[:2180]

parent = api_post(
    f"{IG_ID}/media",
    {
        "media_type": "CAROUSEL",
        "children": ",".join(child_ids),
        "caption": caption,
    },
)
creation_id = parent["id"]

for _ in range(36):
    status_response = SESSION.get(
        f"{GRAPH}/{creation_id}",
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
