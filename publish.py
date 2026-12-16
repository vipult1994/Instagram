import hashlib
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
run_at = datetime.now(TZ)
today = run_at.date().isoformat()
run_stamp = run_at.strftime("%H%M")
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
used_story_ids = set(state.get("published_ids", []))
published_fact_ids = set(state.get("published_fact_ids", []))
published_content_hashes = set(state.get("published_content_hashes", []))
published_image_titles = set(state.get("published_image_titles", []))


def normalized_text(value):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(value or "").lower())).strip()


def story_content_fingerprint(item):
    payload = {
        "title": normalized_text(item.get("title", "")),
        "slides": [
            [normalized_text(pair[0]), normalized_text(pair[1])]
            for pair in item.get("slides", [])
        ],
        "caption": normalized_text(item.get("caption", "")),
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


# Editorial fact IDs are unique claim labels. A previously published ID blocks a
# later story from reusing that claim. Exact text fingerprints and story IDs are
# also persisted as independent duplicate guards.
seen_story_ids = set()
seen_titles = {}
seen_fingerprints = {}
seen_fact_ids = {}
for item in items:
    story_id = item.get("id")
    if not story_id or story_id in seen_story_ids:
        raise ValueError(f"Editorial queue contains a missing or duplicate story ID: {story_id!r}")
    seen_story_ids.add(story_id)
    if len(item.get("slides", [])) != 6:
        raise ValueError(f"Story {story_id} must contain exactly six slides.")
    title_key = normalized_text(item.get("title", ""))
    if not title_key:
        raise ValueError(f"Story {story_id} has no title.")
    if title_key in seen_titles:
        raise ValueError(f"Duplicate story title in editorial queue: {item.get('title')!r}")
    seen_titles[title_key] = story_id
    fingerprint = story_content_fingerprint(item)
    if fingerprint in seen_fingerprints:
        raise ValueError(f"Duplicate carousel text in editorial queue: {story_id}")
    seen_fingerprints[fingerprint] = story_id

    fact_ids = item.get("fact_ids", [])
    if not isinstance(fact_ids, list) or not fact_ids:
        raise ValueError(f"Story {story_id} must declare unique fact_ids before it can be published.")
    if any(not isinstance(fact_id, str) or not fact_id.strip() for fact_id in fact_ids):
        raise ValueError(f"Story {story_id} has an invalid fact_id.")
    if len(fact_ids) != len(set(fact_ids)):
        raise ValueError(f"Story {story_id} repeats a fact_id internally.")
    for fact_id in fact_ids:
        if fact_id in seen_fact_ids:
            raise ValueError(
                f"Fact ID {fact_id!r} is assigned to both {seen_fact_ids[fact_id]} and {story_id}. "
                "Refusing to publish overlapping editorial claims."
            )
        seen_fact_ids[fact_id] = story_id

available = []
for item in items:
    if item["id"] in used_story_ids:
        continue
    repeated_facts = sorted(set(item["fact_ids"]) & published_fact_ids)
    fingerprint = story_content_fingerprint(item)
    if repeated_facts:
        print(f"Skipping {item['id']}: previously published fact IDs: {', '.join(repeated_facts)}")
        continue
    if fingerprint in published_content_hashes:
        print(f"Skipping {item['id']}: exact carousel text already published.")
        continue
    available.append(item)

if not available:
    print(
        "No unused stories remain. All queued stories were published or overlap previously published "
        "fact IDs/content. Refusing to repeat; the YouTube step may still upload an older pending Short."
    )
    raise SystemExit(0)

story = available[0]
story_fingerprint = story_content_fingerprint(story)
story_slug = re.sub(r"[^a-z0-9-]+", "-", story["id"].lower()).strip("-")
run_id = os.getenv("GITHUB_RUN_ID", "manual")
media_folder = f"media/{today}/{run_stamp}-{run_id}-{story_slug}"

W, H = 1080, 1350
outdir = ROOT / media_folder
outdir.mkdir(parents=True, exist_ok=True)
font_regular = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
font_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
font_serif = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
ACCENT = (230, 178, 86)
INK = (247, 241, 228)
PALE = (220, 214, 201)
LABELS = ["THE OPENING HOOK", "THE FIRST CLUE", "THE TWIST", "WHAT THE EVIDENCE SAYS", "WHY IT MATTERS", "YOUR TAKE"]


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


def commons_title_key(title):
    """Normalize Commons titles so 'File:' prefixes and spacing cannot bypass deduplication."""
    value = str(title or "").strip().replace("_", " ")
    value = re.sub(r"^File:", "", value, flags=re.IGNORECASE)
    return re.sub(r"\\s+", " ", value).casefold()


def commons_artwork(query, excluded_titles=None):
    """Fetch a licensed Commons image and reject document thumbnails or unrelated titles."""
    excluded_titles = {commons_title_key(title) for title in (excluded_titles or set())}
    stop_words = {
        "the", "and", "for", "with", "from", "into", "that", "this", "ancient",
        "painting", "sculpture", "artifact", "artefact", "image", "illustration",
        "photo", "photograph", "view", "scene", "museum", "history", "historical",
        "mythology", "civilization", "civilisation", "ruins", "statue"
    }
    query_tokens = {
        word for word in re.findall(r"[a-z0-9]+", query.lower())
        if len(word) > 2 and word not in stop_words
    }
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
        titles = [title for title in titles if commons_title_key(title) not in excluded_titles]
        if not titles:
            return None

        metadata_response = SESSION.get(
            COMMONS_API,
            params={
                "action": "query", "prop": "imageinfo", "titles": "|".join(titles),
                "iiprop": "url|size|extmetadata", "iiurlwidth": 2000, "format": "json"
            },
            timeout=30,
        )
        metadata_response.raise_for_status()
        pages = metadata_response.json().get("query", {}).get("pages", {})
        ranked_candidates = []
        for page in pages.values():
            title = page.get("title", "")
            suffix = Path(title).suffix.lower()
            if suffix in {".pdf", ".djvu", ".mp3", ".mp4", ".webm", ".ogg"}:
                print(f"Skipping {title}: document or media file is not a suitable carousel image")
                continue

            title_words = set(re.findall(r"[a-z0-9]+", title.lower()))
            relevance = 0
            for token in query_tokens:
                if token in title_words:
                    relevance += 4
                elif any(
                    len(word) >= 5 and (token in word or word in token)
                    for word in title_words
                ):
                    relevance += 1
            if query_tokens and relevance == 0:
                print(f"Skipping {title}: filename does not match search subject {query!r}")
                continue
            original_order = titles.index(title) if title in titles else len(titles)
            ranked_candidates.append((relevance, -original_order, page))

        ranked_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        for relevance, _, page in ranked_candidates:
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
            print(f"Selected relevant Commons image {page.get('title')} (match score {relevance})")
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
    # Keep headlines elegant and compact; readability comes from contrast and spacing,
    # not oversized type.
    for size in (58, 56, 54, 52, 50, 48, 46, 44):
        fnt = get_font(size, bold=True, serif=True)
        lines = wrap_lines(draw, heading, fnt, max_width)
        if len(lines) <= max_lines and all(draw.textbbox((0, 0), line, font=fnt)[2] <= max_width for line in lines):
            return fnt, lines
    fnt = get_font(44, bold=True, serif=True)
    return fnt, wrap_lines(draw, heading, fnt, max_width)[:max_lines]


def render_slide(index, story, slide, artwork, credit):
    heading, body = slide[0], slide[1]
    if not artwork:
        raise RuntimeError(f"Slide {index} has no verified animal/wildlife image. Refusing to publish a text-only/fallback slide.")

    # Artwork occupies the complete canvas. Keep it visible and do not bury it
    # beneath a large opaque text card.
    focus = (0.5, 0.38 if index in (1, 3) else 0.48)
    background = ImageOps.fit(
        artwork["image"], (W, H),
        method=Image.Resampling.LANCZOS,
        centering=focus
    )
    background = ImageEnhance.Contrast(background).enhance(1.08)
    background = ImageEnhance.Color(background).enhance(1.08)
    canvas = background.convert("RGBA")

    # Restrained top/bottom gradients retain legibility while preserving the art.
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    for y in range(H):
        top_alpha = int(95 * max(0, 1 - y / 330))
        bottom_alpha = int(205 * max(0, (y - 650) / (H - 650)) ** 1.15)
        alpha = min(222, top_alpha + bottom_alpha)
        sd.line((0, y, W, y), fill=(3, 8, 15, alpha))
    canvas = Image.alpha_composite(canvas, shade)
    draw = ImageDraw.Draw(canvas, "RGBA")

    # Compact brand signature: image first, brand second.
    draw.text((64, 58), "LIVE LIGHT LEGENDS", font=get_font(25, bold=True), fill=ACCENT,
              stroke_width=1, stroke_fill=(0, 0, 0, 120))
    draw.text((1010, 58), f"{index:02d} / 06", font=get_font(24, bold=True), fill=INK,
              anchor="ra", stroke_width=1, stroke_fill=(0, 0, 0, 150))
    draw.line((64, 105, 240, 105), fill=(*ACCENT, 230), width=4)

    # A clean, consistent reading surface separates copy from busy photography.
    # This fixes contrast without making the headline oversized.
    panel_top, panel_bottom = 680, 1230
    draw.rounded_rectangle(
        (38, panel_top, 1042, panel_bottom),
        radius=30,
        fill=(5, 10, 18, 226),
        outline=(*ACCENT, 170),
        width=2,
    )

    labels = story.get("slide_labels", LABELS)
    label_text = str(labels[index - 1] if len(labels) >= index else LABELS[index - 1]).upper()
    label_font = get_font(18, bold=True)
    label_width = draw.textbbox((0, 0), label_text, font=label_font)[2] + 42
    label_width = min(max(label_width, 175), 620)
    draw.rounded_rectangle(
        (64, 716, 64 + label_width, 762),
        radius=18,
        fill=(173, 105, 42, 255),
    )
    draw.text(
        (64 + label_width // 2, 739), label_text,
        font=label_font, fill=(255, 255, 255, 255), anchor="mm"
    )

    # Balanced headline size, with a clear gap before the supporting explanation.
    title_width = 910
    heading_font, heading_lines = fit_heading(draw, heading.upper(), title_width, max_lines=2)
    y = 790
    for line in heading_lines:
        draw.text(
            (64, y), line, font=heading_font, fill=(255, 255, 255, 255),
            stroke_width=0,
        )
        y += int(heading_font.size * 1.16)

    body_font = get_font(34, bold=False)
    body_lines = wrap_lines(draw, body, body_font, title_width)
    body_y = max(965, y + 20)
    while (
        (len(body_lines) > 5 or body_y + len(body_lines) * int(body_font.size * 1.25) > 1210)
        and body_font.size > 28
    ):
        body_font = get_font(body_font.size - 2)
        body_lines = wrap_lines(draw, body, body_font, title_width)
    if len(body_lines) > 5 or body_y + len(body_lines) * int(body_font.size * 1.25) > 1210:
        body_font = get_font(26, bold=False)
        body_lines = wrap_lines(draw, body, body_font, title_width)
    y = body_y
    line_height = int(body_font.size * 1.25)
    for line in body_lines:
        draw.text(
            (64, y), line, font=body_font, fill=(255, 255, 255, 255),
            stroke_width=0,
        )
        y += line_height

    if y > 1210:
        raise ValueError(
            f"Slide {index} text does not fit the readable text panel ({y}px). "
            "Shorten the slide copy before publishing."
        )

    # Gold progress marks, not a boxed card.
    for i in range(6):
        x1 = 64 + i * 31
        color = (*ACCENT, 255) if i < index else (255, 255, 255, 95)
        draw.rounded_rectangle((x1, 1260, x1 + 23, 1267), radius=4, fill=color)

    # Attribution is repeated in the caption and subtly visible on-slide.
    credit_text = f"{credit['artist']} • {credit['license']}"
    credit_font = get_font(14, bold=True)
    while draw.textbbox((0, 0), credit_text, font=credit_font)[2] > 820 and credit_font.size > 10:
        credit_font = get_font(credit_font.size - 1, bold=True)
    draw.text((64, 1300), credit_text[:130], font=credit_font, fill=(255, 255, 255, 220),
              stroke_width=1, stroke_fill=(0, 0, 0, 140))
    footer_text = "SWIPE →" if index == 1 else ("TELL US ↓" if index == 6 else "SAVE • SHARE")
    draw.text((1010, 1300), footer_text, font=get_font(16, bold=True), fill=ACCENT,
              anchor="ra", stroke_width=1, stroke_fill=(0, 0, 0, 120))
    return canvas.convert("RGB")


# Obtain six distinct, correctly licensed animal/wildlife images, one per slide.
image_queries = story.get("image_queries", [])
artworks = []
credits = []
used_titles = set(published_image_titles)
for index, slide in enumerate(story["slides"], 1):
    query = image_queries[index - 1] if len(image_queries) >= index else f"{story['title']} {slide[0]}"
    candidates = (
        [
            query,
            query.replace("File:", "").replace(".jpg", "").replace(".JPG", ""),
            f"{story['theme']} painting sculpture artefact",
        ] if query.startswith("File:") else [
            query,
            " ".join(query.split()[:2]),
            f"{story['theme']} painting sculpture artefact",
        ]
    )
    art = None
    for candidate in candidates:
        art = commons_artwork(candidate, excluded_titles=used_titles)
        if art:
            break
    if art:
        used_titles.add(art["title"])
        print(f"Slide {index}: selected Commons artwork {art['title']} ({art['license']})")
    else:
        raise RuntimeError(
            f"No suitably licensed historical image found for slide {index} ({query!r}). "
            "No carousel was posted. Add a verified public-domain or CC BY/CC BY-SA Commons image for this slide."
        )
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
    image_urls.append(f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{media_folder}/slide-{index}.jpg")

credits_path = outdir / "credits.json"
credits_path.write_text(json.dumps(credits, indent=2, ensure_ascii=False), encoding="utf-8")

def git_commit_and_push(paths, message):
    """Commit files, rebasing once if another GitHub workflow/editor pushed first."""
    subprocess.run(["git", "add", *paths], cwd=ROOT, check=True)
    commit = subprocess.run(
        [
            "git", "-c", "user.name=github-actions[bot]",
            "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "commit", "-m", message,
        ],
        cwd=ROOT, capture_output=True, text=True,
    )
    if commit.returncode != 0:
        details = (commit.stdout + commit.stderr).lower()
        if "nothing to commit" not in details:
            raise RuntimeError("Git commit failed: " + (commit.stdout + commit.stderr)[-1500:])
        return
    for attempt in range(1, 4):
        push = subprocess.run(["git", "push"], cwd=ROOT, capture_output=True, text=True)
        if push.returncode == 0:
            return
        print(f"Git push attempt {attempt} did not complete; fetching latest {BRANCH} and rebasing.")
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


# Commit generated images and their source credits before using the public image URLs.
git_commit_and_push(
    ["media"],
    f"Add carousel media for {today} {run_stamp} ({story['id']})",
)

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
state.setdefault("published_fact_ids", [])
state["published_fact_ids"].extend(
    fact_id for fact_id in story["fact_ids"] if fact_id not in set(state["published_fact_ids"])
)
state.setdefault("published_content_hashes", [])
if story_fingerprint not in state["published_content_hashes"]:
    state["published_content_hashes"].append(story_fingerprint)
state.setdefault("published_image_titles", [])
state["published_image_titles"].extend(
    art["title"] for art in artworks if art["title"] not in set(state["published_image_titles"])
)
published_record = {
    "date": today,
    "time": run_stamp,
    "published_at": run_at.isoformat(),
    "story_id": story["id"],
    "title": story["title"],
    "caption": story["caption"],
    "hashtags": story.get("hashtags", []),
    "source_note": story.get("source_note", ""),
    "media_folder": media_folder,
    "instagram_media_id": published.get("id"),
}
state["last_published"] = published_record
state.setdefault("published_history", []).append(published_record)
state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
git_commit_and_push(
    ["state.json"],
    f"Record Instagram publication {today} {run_stamp} ({story['id']})",
)

print(f"Published {story['title']} — Instagram media ID {published.get('id')}")
print("Editorial source note:", story["source_note"])
