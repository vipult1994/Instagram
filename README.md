# Live Light Legends — GitHub cloud autopublisher

A cloud-only GitHub Actions workflow for publishing one six-slide Instagram carousel daily to **@lamplightlegendstv** at 20:00 Europe/Dublin. It does not require your Mac to be on.

## What this version does

- Uses a reviewed editorial queue in `content.json` (seven starter stories included); it does not call a paid AI service.
- Renders six 1080×1350 JPEG carousel slides using Python/Pillow.
- Commits rendered media into this public repository so Meta can fetch the image URLs.
- Publishes via Meta's Instagram API with Instagram Login.
- Records published story IDs to avoid repeats and stops safely when the queue is exhausted.

## Configure secrets before publishing

In **Settings → Secrets and variables → Actions**, add this repository secret:

- `INSTAGRAM_ACCESS_TOKEN`: a valid Instagram Login access token authorised with `instagram_business_basic` and `instagram_business_content_publish`.

The workflow obtains the publishing account's `user_id` from Meta automatically and checks that the authorised username is exactly `lamplightlegendstv`. You do not need an `INSTAGRAM_USER_ID` secret.

Never put tokens in files, commits, issues, or chat messages. The repository is public; its code and generated images are visible to everyone, but Actions secrets are not.

## First run

1. Confirm the Instagram account is Creator or Business.
2. Create/configure a Meta developer app with the Instagram product and Instagram Login. Authorise `@lamplightlegendstv` with `instagram_business_basic` and `instagram_business_content_publish`, then generate the Instagram Login access token.
3. Add the `INSTAGRAM_ACCESS_TOKEN` Actions secret above.
4. Open **Actions → Live Light Legends daily carousel → Run workflow**. Leave **Publish to Instagram now?** set to false for the first run. This validates the token, confirms the handle, renders the six slides, and commits the images without publishing.
5. Review the generated images in the `media/` folder in the repository. When ready for a real public post, run the workflow again and set **Publish to Instagram now?** to true.
6. Scheduled runs publish automatically at the configured daily time.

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

Meta's Instagram Login changelog describes the Instagram-only API and its permission family. Meta's Tech Providers permission list uses the publishing scope name `instagram_business_content_publish`. The workflow checks `GET /me?fields=user_id,username` and aborts unless the authorised account is @lamplightlegendstv.

Official references:
- https://developers.facebook.com/docs/instagram-platform/
- https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/content-publishing/
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
