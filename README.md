# Live Light Legends — GitHub cloud autopublisher

A cloud-only GitHub Actions workflow for publishing one six-slide Instagram carousel daily to **@lamplightlegendstv** at 20:00 Europe/Dublin. It does not require your Mac to be on.

## What this version does

- Uses a reviewed editorial queue in `content.json` (seven starter stories included); it does not call a paid AI service.
- Renders six 1080×1350 JPEG carousel slides using Python/Pillow.
- Commits rendered media into this public repository so Meta can fetch the image URLs.
- Publishes via Meta's Instagram API with Instagram Login.
- Records published story IDs to avoid repeats and stops safely when the queue is exhausted.

## Configure secrets before publishing

In **Settings → Secrets and variables → Actions**, add repository secrets:

- `INSTAGRAM_USER_ID`: the Instagram professional account ID returned for your Creator account in the `user_id` returned by Instagram Login's `GET /me?fields=user_id,username` request; do not use the separate `id` field.
- `INSTAGRAM_ACCESS_TOKEN`: a valid Instagram Login access token authorised with `instagram_business_basic` and `instagram_business_content_publish`.

Never put tokens in files, commits, issues, or chat messages. The repository is public; its code and generated images are visible to everyone, but Actions secrets are not.

## First run

1. Confirm the Instagram account is Creator or Business.
2. Create/configure a Meta developer app with the Instagram product and Instagram Login. Authorise your Creator account with `instagram_business_basic` and `instagram_business_content_publishing`, then retrieve the Instagram professional account ID and access token.
3. Add both Actions secrets above.
4. Open **Actions → Live Light Legends daily carousel → Run workflow** only when ready for a real public Instagram post.
5. Check the Actions run log and Instagram account to verify the post.

The scheduled workflow runs daily at 20:00 Europe/Dublin. GitHub scheduled runs are best-effort and may be delayed; they are not guaranteed to publish at the exact minute. The timezone setting follows Irish daylight-saving changes.

## Files

- `.github/workflows/daily.yml` — schedule and manual trigger.
- `publish.py` — image rendering and Meta carousel publishing.
- `content.json` — seven reviewed starter stories, each with six slides, caption, hashtags, and source note.
- `requirements.txt` — Python dependencies.

## Editorial queue

Add new entries to `content.json` before the queue is exhausted. Each story must have a unique `id`, `theme`, `title`, exactly six `[heading, body]` slide pairs, `caption`, `hashtags` array, and `source_note`. Fact-check historical claims and quotations. The workflow deliberately stops instead of recycling a post.

## Operational notes

- Instagram's API supports professional accounts (Creator/Business), not personal accounts.
- Instagram Login long-lived user tokens typically expire after 60 days. Refresh the token before expiry and replace the `INSTAGRAM_ACCESS_TOKEN` repository secret; the current workflow does not rotate this secret automatically.
- The API version is set to `v27.0` (the latest Graph API version currently listed by Meta) and should be reviewed when Meta releases newer versions.
- Public GitHub repository code/media are visible. Never commit secrets.
- GitHub Actions schedules can be disabled for public repos after 60 days without repository activity; check the Actions tab periodically.

Meta's Instagram Login changelog describes the Instagram-only API and its permission family. Meta's Tech Providers permission list uses the publishing scope name `instagram_business_content_publish`. The workflow also checks `GET /me?fields=user_id,username` and aborts unless the authorised account is @lamplightlegendstv and its `user_id` matches the configured secret.

Official references:
- https://developers.facebook.com/docs/instagram-platform/
- https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/content-publishing/
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
