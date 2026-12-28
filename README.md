# Encore

A self-hosted web app for finding albums and music videos on your Newznab indexers, downloading them with SABnzbd, and filing them into your music library.

It searches with several spellings, matches release titles on artist, album, size and format, and shows every result it leaves out with the reason why. Nothing reaches your library until it has been checked against a MusicBrainz track list and every track has been decoded.

- Search your library and MusicBrainz from one box
- Browse your Plex library and see which albums you're missing
- A Wanted list that Encore looks for every night, and a queue you can drag to reorder
- New albums by the artists you already have
- Music videos filed so they appear in Plex
- Build an album from YouTube links when Usenet doesn't have it
- Split one YouTube video of a whole album into its tracks, after you've checked where each one starts
- An API for Home Assistant, Docket, displays and scripts, with a ready-made downloads screen
- Optional password, and works on phones

## Install

On Debian or Ubuntu, as root:

```bash
apt-get update && apt-get install -y curl && curl -fsSL https://raw.githubusercontent.com/marctew/Encore/main/install.sh | bash
```

Or from an account that uses sudo:

```bash
sudo bash -c "apt-get update && apt-get install -y curl && curl -fsSL https://raw.githubusercontent.com/marctew/Encore/main/install.sh | bash"
```

That installs everything Encore needs and starts it on port 3346. Run it again to update.

To change the defaults, set `ENCORE_PORT`, `ENCORE_DIR` or `ENCORE_USER` for the final `bash`.

## Set up

Open `http://your-server:3346`, go to **Settings**, and add:

| Setting | What it's for |
|---|---|
| Indexers | The address and API key of each Newznab indexer |
| SABnzbd | Its address and API key. Encore creates its own `encore` category |
| Plex | Optional. Its address, then press **Connect Plex** in the banner that appears |
| Groove Box | Optional. Its address and a read token from its **Settings → API tokens**. Albums you own there get an **On vinyl** badge that opens the record. It's read every 15 minutes, and vinyl never counts as having the album in Plex |
| On a screen | Optional. [Vital Signs](https://github.com/marctew/vital-signs)' address, its control token, and which screen. A new album's cover goes up there for 5 minutes when it reaches your library |
| Music library | Where albums are filed, as `Artist/Album (Year)` |
| Import folder | Albums that need you to decide, such as ones you already own |
| Downloads | Where SABnzbd puts Encore's downloads |
| Every night | What Encore looks for by itself, and whether it gets a good match or waits for you |
| Alerts | Optional. An [ntfy](https://ntfy.sh) server, topic and token |

Press **Save and test** to check everything connects.

- The account Encore runs as (`encore`) needs write access to all three folders.
- SABnzbd and Encore must see the Downloads folder at the same path.
- Plex can see your music at a different path, as long as the folder has the same name.

## Every night

At 03:00 (in `ENCORE_TIME_ZONE`) Encore looks for everything on **Wanted**. Each album then says what turned up: a good match with a **Get** button, a close match to check, or nothing yet and when it last looked. **Look now** does the same at any time. Encore waits for you unless Settings says to get good matches; close ones always wait. If an indexer doesn't answer, the album says so and keeps what was found before.

It also reads the album lists of the artists in your library again, each about once a week. Studio albums and EPs from the last 90 days or the next 60 that you don't have are under **New releases** on the Wanted page, and Library's **Albums missing** counts what you lack. A big library takes a few nights to read the first time.

With an ntfy topic set, one push at 08:00 says what the night turned up. A night with nothing new sends nothing.

## YouTube

When Usenet doesn't have an album, open it and press **Build from YouTube**. Paste a link for each track, or press **Find** (or **Fill all**) to have Encore search YouTube and pick the closest match by length, channel and title. The links are saved as you go.

Each video is downloaded once, at up to 1080p. Its sound is copied out without re-encoding to make the album: AAC at about 128 kbps, so lossy. The album is tagged from MusicBrainz, given its cover, and filed like any other, and the queue and Library show it as `YouTube AAC`. Each video goes in the artist's folder as `Song-video.mp4`, where Plex shows it as a music video. Uploads from YouTube's auto-generated "Artist - Topic" channels are the album audio over a still, so no video is filed for those.

When someone has uploaded the whole album as one video, choose **One video of the whole album** at the top of the builder and paste its link, or press **Find**. Encore shows whether the description has a timestamp for each track. **Queue** downloads only the sound, then works out where each track starts. If the description has one timestamp per track, it uses those. If not, it adds up the MusicBrainz track lengths, starting each track where the last one ended. Either way, each start then moves to the nearest gap in the sound, if there's one within a few seconds. Gaps alone would split gapless albums and quiet passages in the wrong places, so they only fine-tune.

The job then waits in the queue under **Needs you**. **Check the tracks** shows the album's waveform with a marker at each start, and a row for each track: where it starts, how long it comes out against the MusicBrainz length, and how sure Encore is ("Timestamp and gap" is best, "Guess, no gap near" means listen first). The play button plays a few seconds either side of the join. Move a start with the ½ s and 2 s buttons, the arrow keys on its marker, by dragging the marker, or with **Next gap**. The first track's start and the album's end can be moved too, to trim talk or applause. Every change is saved as you go. **File the album** cuts the tracks without re-encoding (AAC as YouTube has it, accurate to about 23 ms), tags them from MusicBrainz, adds the cover and files the album like any other. No music videos are filed for a whole-album upload. If anything fails after the check, **Retry** goes back to the check with your changes kept, without downloading again. **Clear** removes the download.

For a whole-album upload MusicBrainz doesn't have (a busker's album, or an artist it has never heard of), press **Album from YouTube** at the top of Find and paste the link. Encore fills in the album and artist from the video's title, the year from its description ("Recorded in 2000"), and the track names from the description's track list, with or without timestamps, or else from its chapters. Change any of it. Leave the track list empty and Encore decides how many tracks there are from the clear gaps (a second or more). With no track lengths to go by, the starts are the video's chapters if there's one for each track, and otherwise the longest gaps, one fewer than the tracks. If there aren't enough gaps, the rest are put halfway and marked as guesses. The check works as above, and for these albums you can also name each track, **Join with next** to make two tracks one, and **Split here** to start a new track where it's playing (or where you last clicked the waveform). It's filed as `Artist/Album (Year)`, tagged from what you typed, with the video's thumbnail cut square as the cover.

**Album from YouTube** also takes a playlist link, such as a YouTube Music album (`music.youtube.com/playlist?list=OLAK5uy_…`, or a song's link from inside one). Each video is one track, so nothing is split. For a YouTube Music album the artist, album and year come from YouTube itself; for any other playlist, from its name and its videos' titles. There's a row for each video, in order: rename any, or leave out any that aren't part of the album (private and deleted videos are left out already). **Queue** fetches each one's sound, as YouTube has it (AAC), tags and files the album as `Artist/Album (Year)` with the first video's thumbnail as the cover. If one won't download, the others stay downloaded, and **Retry** only fetches what's missing.

For a song MusicBrainz doesn't list yet, like a single out this week, use **From YouTube** under **Videos** on the artist's page. Type the song's name (or paste a link), pick the video, check the song name Encore read from its title, choose the music video, the song or both, and press **Get**. The video is filed as `Artist/Song-video.mp4` beside the artist's other music videos. The song is filed as a one-track single, `Artist/Song (Year)`, tagged with the artist and song, the year it was uploaded, and the video's thumbnail cut square as its cover. There's no MusicBrainz track list to check it against, so only the download's own length and a full decode are checked. When the single reaches MusicBrainz later and you get it properly, Encore sees you have it and sends the new copy to the import folder to compare. Uploads that are only audio over a still picture (YouTube's "Topic" channels) are marked, and for those only the song is ticked. Encore never overwrites a video you already have.

When a Usenet download arrives with tracks missing, its job in the queue offers **Fill from YouTube** beside **Get the rest**. It opens the same builder with only the missing tracks, and **Fill and file** runs the job again on the download Encore kept, adding those tracks from YouTube. The album is filed together, FLAC with a few AAC tracks, and the queue says how many came from YouTube, so you know which albums to upgrade later.

YouTube changes often, and old versions of yt-dlp stop working. `scripts/update.sh` upgrades yt-dlp every time it runs, and **Settings** has an **Update yt-dlp** button.

## API

Encore has the homelab's standard outside API (`docs/design/API-STANDARD.md`), documented in `docs/API.md`: its status, feeds of downloads, arrivals, failures and Wanted, cover images, actions to add or get an album, live events, signed webhooks, and a `/display/downloads` screen for a kiosk or a Vital Signs panel. Make a token for each reader in **Settings → API tokens**. It works on the LAN and through the tunnel, always with a token.

## Password

Encore is open to anyone on your network until you set a password in **Settings**. It runs on plain HTTP, so put it behind HTTPS before exposing it to the internet.

Behind a tunnel or proxy, set `ENCORE_TRUSTED_PROXY` to the proxy's IP address in the service file, so wrong-password locks apply per visitor and the sign-in cookie is HTTPS-only.

If you forget the password, delete `/var/lib/encore/auth.json` and restart Encore:

```bash
systemctl restart encore
```

## Checks

These run against fakes and throwaway folders, so they touch nothing real:

```bash
cd /opt/encore && tools/check_all.sh
```

## Updating and running

`sudo /opt/encore/scripts/update.sh --pull` pulls, installs anything new, checks the code compiles and restarts, waiting if an album is being checked or filed. Running `install.sh` again does the same.

Encore is a Flask app served by gunicorn (`wsgi.py`, one worker), as the `encore` systemd service. Its data (settings, the queue, the database, photos) is in `/var/lib/encore`; set `ENCORE_DATA` to move it. `/healthz` answers without a sign-in, for uptime monitors. For development, `python -m encore` runs it on its own.

The look comes from [Design Uniformity](https://github.com/marctew/design-uniformity), vendored in `encore/static/design`, `encore/templates/partials` and `encore/du_flask.py`. Those files are replaced by its updater, so change them there, not here. Settings has a **Design system** card for it, which only works once the updater is installed on the host.

## Note

Encore is a search and filing tool and includes no content. You're responsible for making sure what you download is legal where you are, and for the terms of the services you use with it, including YouTube's.
