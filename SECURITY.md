# Security

## Reporting a problem

Use GitHub's "Report a vulnerability" button on the Security tab of this repository, so the report stays private until
it is fixed. Please remove call content (names, words, recordings) from any logs you attach.

## What Scribe can reach

- Google Meet, through Chrome signed in as the spare account you set up.
- Hugging Face and GitHub, on first run, to download the pinned models (each checked against a SHA-256 in `scribe/models.lock`).
- Your mail server, only if you set `SMTP_HOST`, `SMTP_USER` and `SMTP_TO`. The certificate is always verified.

Nothing else leaves the container. `scribe join` opens no network port; `scribe login` serves a remote screen on port
6080 of the container, which you must publish on `127.0.0.1` only (see the README).

## What it keeps

The spare account's session (the `scribe-profile` volume), your notes, and for a failed run the recording until
`KEEP_FAILED_DAYS` has passed. The README's "Your data" table lists each place and how to delete it.

## Known limits

- Anyone on a call can say things that end up in the transcript and steer the small summary model. The note says so at
  the top. Names and words are escaped so they cannot become links, images, tags or headings.
- Rebuild the image at least monthly (`docker build --pull`): it carries a real Chrome that renders other people's media.
- Meet's page changes can break joining. Scribe stops on a "blocked" or "verify it's you" screen and does not retry.
