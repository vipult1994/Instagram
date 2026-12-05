# Live Light Legends — Instagram cloud autopublisher

A cloud-only GitHub Actions workflow configured to publish one six-slide Instagram carousel each hour in **Europe/Dublin**. It publishes only to Instagram **@lamplightlegendstv**. No Mac needs to stay on, and this repository no longer runs video creation or YouTube publishing.

## What it does

- Uses the reviewed editorial queue in `content.json`; it does not call a paid AI service.
- Finds six distinct, topic-matched wildlife and nature photographs from Wikimedia Commons for each carousel.
- Designs six 1080×1350 slides with edge-to-edge artwork, cinematic gradients, varied layouts, clear hooks, concise copy and progress indicators.
- Adds creator/licence credits on each slide and full source links in the caption.
- Refuses to publish if it cannot find six verified, reusable images.
- Commits rendered media into this public repository so Meta can fetch the image URLs.
- Publishes through Meta's Instagram API with Unified Login (`graph.facebook.com`, `instagram_basic` and `instagram_content_publish`).
- Checks that the authorised asset is exactly `@lamplightlegendstv` before rendering or publishing.
- Records published story IDs, fact IDs, content fingerprints and used Commons artwork titles to prevent repeats.
- Stores every run's media under a unique date/time/story folder.

## Configure the Instagram secret

In **Settings → Secrets and variables → Actions**, configure this repository secret:

- `INSTAGRAM_ACCESS_TOKEN`: the System-user access token (SUAT) from the app's **Instagram API with Unified Login** setup. It must have `instagram_basic` and `instagram_content_publish` and access to the Instagram asset `@lamplightlegendstv`.

The Instagram asset ID is configured in the workflow as `17841467245768712`; it is not a secret. The script checks that Meta returns this ID and username `lamplightlegendstv` before proceeding.

Never put tokens in files, commits, issues, or chat messages. The repository is public; code and generated images are visible, but Actions secrets are not.

## Run and schedule

- The hourly schedule is set to minute **42** in the `Europe/Dublin` timezone.
- Scheduled runs are configured to publish to Instagram automatically.
- A push that changes `publish.py`, `content.json`, this README, `requirements.txt`, or the workflow runs a safe dry run unless the commit message contains `[publish-now]`.
- To test safely, use **Actions → Live Light Legends Instagram → Run workflow** and leave **Publish to Instagram immediately?** set to false.
- To publish immediately from a manual run, set **Publish to Instagram immediately?** to true.

GitHub scheduled runs are best-effort and may be delayed or skipped; the schedule configuration is not a guarantee of an exact posting time. Check the Actions tab and the Instagram account to confirm each actual publication.

## Duplicate protection and editorial queue

The starter library contains ten animal and wildlife stories spanning mammals, birds, insects and marine life. Each story must have a unique `id`, `theme`, `title`, exactly six [heading, body] slide pairs, `caption`, `hashtags`, a `source_note`, and unique `fact_ids`. The workflow skips stories already published or reusing registered fact IDs, exact carousel text or previously used Commons artwork. It stops rather than recycling a post.

Add genuinely new, fact-checked animal, bird, insect and nature stories to `content.json` before the queue is exhausted. Each story should use engaging hooks, clear explanations, audience questions and reputable fact sources. This is an editorial duplicate guard, not an automatic fact-checker; animal behaviour, scientific claims and quotations still need careful research.

An hourly cadence could mean up to 24 feed carousels a day. That is a high posting frequency, so monitor account status, audience response and Instagram's rules on repetitive or excessive activity.

## Files

- `.github/workflows/daily.yml` — Instagram-only schedule and manual trigger.
- `publish.py` — image rendering, Meta carousel publishing and publication-history tracking.
- `content.json` — reviewed stories, captions, hashtags and source notes.
- `state.json` — published story and duplicate-protection history.
- `requirements.txt` — Python dependencies for Instagram carousel generation.

## Operational notes

- The Instagram API requires a professional account (Creator or Business), not a personal account.
- Meta can revoke access or change app/asset permissions; if API calls stop working, generate a replacement SUAT and update the repository secret.
- The API version is set to `v27.0` and should be reviewed when Meta releases newer versions.
- Wikimedia Commons images are selected only when metadata reports Public Domain, CC0, CC BY or CC BY-SA with no NonCommercial or NoDerivatives restriction. Attribution is printed on the slide and included with source links in the caption.
- Public GitHub repository code/media are visible. Never commit secrets.
- GitHub Actions schedules can be disabled for public repos after 60 days without repository activity; check the Actions tab periodically.

Meta's Unified Login uses a system-user token on `graph.facebook.com`; the workflow checks `GET /17841467245768712?fields=id,username` and aborts unless Meta returns the expected asset ID and username `@lamplightlegendstv`.

Official references:
- https://developers.facebook.com/docs/instagram-platform/
- https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/content-publishing/
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
