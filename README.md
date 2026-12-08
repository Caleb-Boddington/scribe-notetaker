# Scribe

Scribe joins a Google Meet call as a visible notetaker, listens, and leaves you a Markdown file: a short summary, the actions, and the full transcript with who said what and when. It runs as one Docker container on your own machine.

> Scribe joins as a visible participant and announces itself, but the law on recording calls is yours to follow. Tell everyone before the call. Phone dial-in callers never see the chat notice. If anyone objects, remove the bot (host: Remove from call) and delete the file.

## What you get, and what to expect

You give the container a Meet link and a start time. Its bot is a spare Google account that you own and have signed in once. At the start time it opens the link, asks to join (or walks straight in if you invited its address to the meeting), and the host admits it if needed. It records the call audio and reads Meet's captions to learn who is speaking. When the call ends it writes `2026-12-06-1000-meet.md` into a folder on your machine, and can email you the same note if you set that up.

Recordings and notes are made and kept on your machine. Scribe itself sends nothing anywhere except the optional email. The call still runs through Google, and the models download from Hugging Face on first run.

What that costs you:

- Google Meet only. You need a spare Google account for the bot, never your own: Google may lock it (see "The spare Google account"). Invite its address to your meetings, or admit it when it asks; someone has to be in the call to do that.
- Guest mode (`--guest`, no Google account) exists, but Google refused it in testing: Meet answered "You can't join this video call" to a signed-out browser, even with the meeting set to Open. Do not rely on it.
- Names can be wrong when people talk over each other. They come from Meet's captions, which lag and drop words.
- Meet changes its page often, so joining or captions can break until Scribe is updated; every page selector lives in `scribe/meet_selectors.py`. Scribe was tested on one real Google Meet call (06/12/2026, signed-in mode) and on the local imitation page in the test suite. Google refused guest mode in testing.
- It runs on the CPU only. On a 4-core machine a 30-minute call should take roughly 10 to 15 minutes to process afterwards (an estimate: only a short test call has been timed). Summaries come from a small local model (Qwen3.5 4B), so treat them as a first draft.
- The image is about 2 GB, and the models add about 3 GB on first run.

## Install

You need Docker (with Compose) on an x86-64 machine and about 8 GB of free disk. Linux, macOS and Windows with Docker Desktop all work in principle; it was built and tested on Linux.

1. Get the code and build the image. Rebuild at least monthly, because the image carries a real Chrome and Chrome gets security fixes constantly: `docker build --pull -t scribe .`

   ```
   git clone https://github.com/Caleb-Boddington/scribe-notetaker.git
   cd scribe-notetaker
   docker build --pull -t scribe .
   ```

2. Check it starts: `docker run --rm scribe --version` prints the Scribe and Chrome versions.

3. Sign the bot's spare Google account in, once. This starts a throwaway container with a remote screen on your own computer only:

   ```
   docker run --rm -it --init --shm-size 1g --cap-drop ALL --cap-add SYS_CHROOT \
     --security-opt no-new-privileges:true --security-opt seccomp=./seccomp.json \
     -p 127.0.0.1:6080:6080 -v scribe-profile:/data/profile scribe login
   ```

   Keep the `127.0.0.1:` in front of `6080:6080`. Without it Docker publishes the port to your whole network. While `scribe login` runs, other containers on the same Docker network and other users of this machine can reach the sign-in screen, but only with the one-time password. Stop it as soon as you have signed in. The terminal prints a one-time password. Open `http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale` on the same computer, type the password, sign in to the spare account in the Chrome window you see, then press Enter in the terminal. The sign-in is saved in the Docker volume `scribe-profile`.

   On a headless server, use an SSH tunnel: `ssh -L 6080:127.0.0.1:6080 you@server`, then open `http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale` on your laptop. Never publish this port on 0.0.0.0 or your router.

4. Name the spare account so everyone can see it is a recorder. At myaccount.google.com, Personal info, Name, set it to something like `Scribe (recording)`. Scribe reads its own name before every join and refuses to join, recording nothing, if the name does not contain "record", "notetaker" or "transcrib".

## Use

Give it a link and a start time. The time needs a zone (`+00:00`, `Z`, or set `TZ`).

```
mkdir -p notes && sudo chown 10001:10001 notes      # Linux: the container's user needs to write here
docker run --rm --init --shm-size 1g --cap-drop ALL --cap-add SYS_CHROOT \
  --security-opt no-new-privileges:true --security-opt seccomp=./seccomp.json \
  --read-only --tmpfs /tmp:size=512m,mode=1777 --pids-limit 512 --memory 4g \
  -e OWNER_NAME=Kit \
  -v scribe-profile:/data/profile -v scribe-work:/data/work -v scribe-models:/models -v "$PWD/notes:/data/out" \
  scribe join --url https://meet.google.com/abc-defg-hij --start 2026-12-06T10:00:00+00:00
```

Or with Compose: copy `.env.example` to `.env`, fill in `MEET_URL` and `START_AT`, run `mkdir -p notes && sudo chown 10001:10001 notes` (Docker would otherwise create `notes` owned by root, and the container's user could not write to it), then `docker compose up`.

The container waits until a minute before the start, joins with mic and camera off, and waits up to 10 minutes for the host to admit it. Then:

1. It posts a notice in the call chat, naming `OWNER_NAME` as the person running it. If the chat is off or the notice does not appear within 15 seconds, it leaves and records nothing. It posts the notice again, at most every 2 minutes, whenever more people arrive. Set `RECORD_WITHOUT_CHAT_NOTICE=yes` only if you have told everyone another way.
2. It records the call audio and logs the captions.
3. It leaves when it has been alone for 60 seconds, when the call ends, or after `MAX_HOURS` (default 3).
4. It transcribes, matches speakers to caption names by time, summarises, writes the note, and deletes the recording.

To check it worked: a file named like `2026-12-06-1000-meet.md` appears in `notes/`, and `docker volume ls` shows no leftover work folder unless something failed (the exit message says where).

### Email (optional)

Set `SMTP_HOST`, `SMTP_USER` and `SMTP_TO` (one address) to get the note by email, with the file attached. Port 587 (STARTTLS) or 465 (TLS). The server's certificate is always checked; there is no setting to turn that off. Put the password in a file and set `SMTP_PASSWORD_FILE` to its path, for example a bind mount after `chown 10001 smtp-password && chmod 0400 smtp-password` (10001 is the container's user id; a `0400` file owned by you cannot be read by it) or a Docker secret. `SMTP_PASSWORD` in the environment also works but prints a warning, because environment values show up in `docker inspect` and to every process in the container. The email is plain text, the same "machine-written" line, the summary, and the note attached.

### Settings

Everything is an environment variable; `.env.example` lists them with comments. The ones you will touch: `OWNER_NAME`, `GUEST=yes` (see above) with `BOT_NAME` (the name a guest types, default `Scribe (recording)`; it must contain "record", "notetaker" or "transcrib"), `NOTICE_TEXT` (must contain "record", one line, 20 to 300 characters), `KEEP_AUDIO=1`, `MAX_HOURS`, `LANGUAGE`, `KEEP_FAILED_DAYS`.

## The spare Google account

Use an account you can afford to lose, with nothing else in it. Turn on 2-Step Verification. Never use your own account or an employer's Workspace account. Google may lock or suspend it.

The profile volume holds that account's session. Anyone who copies the `scribe-profile` volume is signed in as it. Chrome's password manager, sync, autofill and metrics are switched off by a policy file in the image. To cut it off: Google Account, Security, Your devices, sign out the device, then `docker volume rm scribe-profile`.

## Google's rules

This drives a real Chrome signed in to your spare account. Google does not offer an approved way for personal bots to join Meet, Meet's robots.txt disallows automated access to meeting pages, and Google may block the bot or suspend the account. Use it only in meetings where the host knows it is there.

Scribe does not try to hide that it is automated. It uses no stealth flags and no user-agent changes, and if Google shows a "blocked" or "verify it's you" screen it stops and tells you instead of trying again.

## Your data

Everything Scribe keeps, and how to remove each piece:

| Where | What | How to delete |
|---|---|---|
| `notes/` (your folder) | The notes, mode 0600 | Delete the files |
| `scribe-work` volume, `/data/work/<run>/` | The audio and caption log, only while processing, or for a failed run (kept `KEEP_FAILED_DAYS`, default 7, then removed at the next start). With `KEEP_AUDIO=1` the audio stays | `docker volume rm scribe-work` |
| `scribe-profile` volume | The spare account's session | See "The spare Google account" |
| `scribe-models` volume | The downloaded models | `docker volume rm scribe-models` |
| Your mailbox | The emailed note, if email is on | Delete the message |

Logs never contain caption text, names, the summary, or more than the first 3 letters of the meeting code.

## What is in the image, and how it is locked down

- Chrome is Google's own `google-chrome-stable`, installed from Google's apt repository after the build checks the signing key's fingerprint. Chrome's sandbox is on. Scribe runs as a non-root user (id 10001) with a seccomp profile (`seccomp.json`), all capabilities dropped except `SYS_CHROOT` (Chrome's sandbox cannot start without it), `no-new-privileges`, a read-only root file system, and memory and process limits. The bot cannot send sound or picture: Chrome's policy blocks capture, and the default microphone is a silent device.
- Python packages are pinned with hashes; the base image is pinned by digest; llama.cpp is pinned to a release with its SHA-256.
- The models (`scribe/models.lock`) are pinned to a Hugging Face commit and a SHA-256 in this repo. A file that does not match is deleted and nothing loads, and the transcriber is set to load local files only. A model file is code you run: if you choose another model, you also give its SHA-256 (`WHISPER_MODEL_SHA256`, `SUMMARY_MODEL_SHA256` and `SUMMARY_MODEL_URL`), and Scribe refuses to start without it.
- Words from the call are untrusted. Speaker names, transcript text and the model's summary are escaped before they go in the note, so a name like `![x](https://example.invalid/p)` shows as plain text and fetches nothing. The model is told that the transcript is data, and it has no tools. It can still be steered by what people say, so read the summary with that in mind.

## Limitations

- Google Meet only. No Zoom, no Teams.
- One call per container run. There is no calendar feed.
- Two people with the same display name are one speaker. People talking over each other get the wrong name sometimes, or "Unknown speaker".
- Only one real call has been tested, so a different Meet account type or page layout may need a selector fix, which is small because they sit in one file.
- Screen shares and what is shown on them are not captured, only audio.
- Dial-in callers hear nothing about the bot and never see the chat notice.
- Ubuntu 23.10 and later hosts restrict user namespaces, which Chrome's sandbox needs. If Chrome will not start, see Chromium's guide "AppArmor User Namespace Restrictions" for the trade-off. Never add `--no-sandbox`: the bot renders other people's video.

## Development

The tests run inside the image, because they use real Chrome, Xvfb and PulseAudio:

```
docker build --target test -t scribe-test .
docker run --rm --init --shm-size 1g --cap-drop ALL --cap-add SYS_CHROOT \
  --security-opt no-new-privileges:true --security-opt seccomp=./seccomp.json \
  -v scribe-models:/models scribe-test pytest -p no:cacheprovider -q /app/tests
```

Without the models in the `scribe-models` volume, the one full-call test skips. The join tests run against `tests/fake_meet.html`, a small page that imitates the waiting, chat and caption states of Meet.

Packages are pinned with `pip-compile --generate-hashes` over `faster-whisper` and `playwright` (plus `pytest` for `requirements-test.txt`).

## Licence

MIT, see `LICENSE.md`. Third-party notices are in `NOTICE.md`.
