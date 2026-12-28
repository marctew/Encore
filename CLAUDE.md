# Encore

Finds albums on Usenet, checks every track, and files them where Plex can see them. Artists, albums and track lists come from MusicBrainz, releases from Newznab indexers, downloads through SABnzbd. Read README.md before changing behaviour.

Built to `docs/design/APP-STANDARD.md` and styled to `docs/design/DESIGN-SPEC.md` (from `C:/ClaudeCowork/Design Uniformity`). Follow both; no one-off styles or layouts. Encore is Downloads category (`accent-blue`). Its own styles are in `encore/static/encore.css`; `encore/static/design/`, `encore/templates/macros/`, `encore/templates/partials/`, `encore/du_flask.py`, `encore/du_api.py`, `encore/du_auth.py`, `encore/du_web.py`, `encore/templates/display/base.html`, `scripts/check_api.py` and `docs/design/` are copied in by the design updater, so never edit them here.

## Layout

- `encore/` the Flask package. `web.py` has the app factory (`create_app`), the routes and the guard; `engine.py` the queue and filing; `sources.py` the MusicBrainz, indexer, SABnzbd and Deezer clients; `youtube.py` yt-dlp, run as its own program; `split.py` finding where each track of a whole-album video starts (chapters, track lengths, gaps) and cutting it; `api.py` the outside API (`/api/v1/`, `/display/`, documented in `docs/API.md`), on the shared `du_api.py`; `nightly.py` what Encore does by itself each night (looks for Wanted, reads library artists' album lists, one ntfy push) and the page's **Look now**; `vinyl.py` what you own on vinyl, from Groove Box's `records` feed, matched by name; `screen.py` a new album on a Vital Signs screen; `plex.py`, `store.py` (SQLite), `match.py`, `filing.py`, `auth.py`.
- `encore/templates/` the pages; `encore/static/` the page scripts: `shell.js` (shared), `encore.js` (Find, Library, Wanted, Queue and artist pages as views of one page, each with its own URL; `/?find=<artist and album>` runs an album search, which Groove Box links to) and `settings.js`.
- `wsgi.py` serves it under gunicorn (one worker: the queue runs in-process); `python -m encore` runs it alone for development.
- `encore/static/img/icon.svg` is the app icon; `encore/static/brand/logo.svg` (the same with a square tile) is the source for the home screen PNGs and `favicon.ico`, made by `tools/make_icons.py encore/static` (Design Uniformity PWA-ICONS.md) and committed.
- `scripts/update.sh` deploys a checkout; `install.sh` and `deploy/encore.service` set up a new machine.

## Rules

- Data lives in `/var/lib/encore` (`ENCORE_DATA`): settings, the queue, the database, photos, the password. Never in the repo.
- Every non-GET request needs the header `X-Encore: 1`. That header is the CSRF defence; keep it. The shared Settings cards send `csrf_token()` instead (the Design system card as `X-CSRF-Token`, the API tokens and Webhooks cards as a form field), which is tied to the session.
- `/api/v1/` and `/display/` are the outside API: `du_api` checks their tokens, not the guard. Every route there is marked `@standard` or `@display`, and nothing else may skip the login. Tokens and webhook secrets are shown once; only token hashes are stored.
- With a password set, everything except `/login`, `/api/login`, `/healthz`, `/favicon.ico`, `/static/` and Pocket ID's `/auth/sso` and `/auth/callback` needs the session cookie. If Encore is reachable from the internet, the password is its only protection: never remove or weaken it.
- **Pocket ID:** Encore has optional sign-in with Pocket ID (`du_auth.py`, APP-STANDARD 14), configured by `ENCORE_OIDC_*` in `/etc/encore.env` (`deploy/encore.env.example`). It's a single-password app: linked Pocket ID accounts are the `sso_subs` list in `auth.json`, each signs in as Encore's one user, the password always stays, and Pocket ID only works while a password is set (an open Encore stays open). `encore_session` is still the sign-in; Flask's session (`encore_sso`, keyed by `session-key` in the data folder) only holds du_auth's state.
- Saved API keys, the ntfy token, Groove Box's token and Vital Signs' control token never go back to the page. A blank key field keeps the saved one.
- Wrong passwords are counted by `du_web.Lockout`, checked and counted under one lock. The Content-Security-Policy (`create_app`) allows no inline script but the shared partials', by hash: put page scripts in files.
- A new column goes in `store.py`'s `SCHEMA` or `ADDED`, never by hand on the server.
- Restart with `sudo scripts/update.sh` (`--pull` to pull first). It refuses while an album is being checked or filed; `--if-idle` leaves the new code for the next restart instead.
- This is a public repo: keep personal addresses, paths and keys out of tracked files, and scan staged changes before pushing.

## Tests

`tools/check_usenet.py` (indexers, SABnzbd and the queue against fakes), `tools/check_youtube.py` (YouTube albums against a fake yt-dlp, `tools/fake_ytdlp.py`), `tools/check_api_encore.py` (the outside API against fakes), `tools/check_menus.py` (menus are Design Uniformity's), `tools/check_auth.py` (the password, the guard, and matching Plex artists) `tools/check_nightly.py` (the nightly look, new releases and alerts), `tools/check_vinyl.py` (Groove Box's list, against a fake), `tools/check_screen.py` (a new album on a screen, against a fake Vital Signs) and `tools/check_pwa.py` (the home screen icons and manifest, loading without a sign-in) print PASS lines and exit non-zero on a failure. Run them all at once with `tools/check_all.sh [python]` after any server change; `scripts/update.sh` runs it too, and won't restart if it fails. Try page changes on a throwaway copy of the data on a spare port, never on the live queue.
