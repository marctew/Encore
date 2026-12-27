"""What Encore does by itself each night: looks for everything on Wanted, and for new albums by artists you have.

A look for a wanted album asks the indexers, keeps the best release it saw (or that there was nothing), and then either
queues a good match or waits for a person, whichever Settings says. New albums come from re-reading each library
artist's album list about once a week, a share of them each night, at MusicBrainz's one request a second.
"""
import logging
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from . import engine, match
from .sources import NotKnown, SourceError

HOUR, UNTIL = 3, 6                      # starts at 03:00. An Encore that was off then has until 06:00, not all day
TELL_HOUR = 8                           # the alert waits on the ntfy server until people are up
PAUSE = 2                               # seconds between wanted albums
GIVE_UP = 3                             # this many in a row that couldn't be asked, and the rest wait for tomorrow
WEEK = 6 * 86400
FRESH = 3 * 86400                       # a new album's saved track list is read again after this
SHARE = 40                              # artists a night at least, so a new library is read in days and not a week
NEW_DAYS, COMING_DAYS = 90, 60          # how long a release counts as new, and how far ahead one is listed
ORDER = {"good": 0, "maybe": 1, "no": 2}

log = logging.getLogger("encore")


def zone():
    from .api import TIME_ZONE
    return ZoneInfo(TIME_ZONE)


# ---------------------------------------------------------------- looking for one album

def best_release(s, details):
    """(verdict, release) for the best one that isn't ruled out and hasn't failed before, or None; and what went wrong."""
    from .web import failed_offers
    items, problems = s.indexers.search(details["artist"], details["title"])
    failed = failed_offers(s.queue)
    rated = [(match.score(details, item), item) for item in items if item["key"] not in failed]
    usable = sorted((pair for pair in rated if pair[0]["tier"] != "no"),
                    key=lambda pair: (ORDER[pair[0]["tier"]], -pair[0]["score"], -pair[1]["size"]))
    return (usable[0] if usable else None), problems


def queued(s, album_id):
    with s.queue.lock:
        return any(j["album_id"] == album_id and j["state"] in engine.ACTIVE for j in s.queue.jobs)


def look_for(s, album, get):
    """Returns what came of it: "skip", "problem", "none", "maybe", "good" or "queued"."""
    from . import api
    if queued(s, album["id"]):
        return "skip"
    saved = s.store.details(album["id"])
    if saved and time.time() - saved["saved_at"] > FRESH and (album.get("date") or album["year"]) >= day(-NEW_DAYS)[:4]:
        s.brainz.album(album["id"], refresh=True)                # track lists of new albums still change
    details = api.details_of(album["id"])
    best, problems = best_release(s, details)
    if problems and not (best and best[0]["tier"] == "good"):
        s.store.looked(album["id"], problem=problems[0])         # half the answer isn't "nothing out there"
        return "problem"
    if not best:
        s.store.looked(album["id"])
        return "none"
    verdict, item = best
    before = (album.get("found") or {}).get("tier")
    s.store.looked(album["id"], {**{k: item[k] for k in ("indexer", "guid", "title", "size", "key", "posted")},
                                 **{k: verdict[k] for k in ("tier", "quality", "notes")}})
    if verdict["tier"] != "good":
        return "maybe"
    if get and album["id"] in s.store.wanted_ids() and not queued(s, album["id"]):
        s.queue.offers[item["key"]] = item
        s.queue.add(details, item, s.settings.data["album_artist"])
        return "queued"
    if before != "good":
        api.publish("wanted.found", f"Found {details['artist']} – {details['title']}", api.wanted_item(details))
    return "good"


# ---------------------------------------------------------------- the whole list, in its own thread

class Looker:
    """One look through Wanted at a time, whoever asked for it: the night, the page's button or the API."""

    def __init__(self):
        self.taken = threading.Lock()
        self.state = {"running": False, "done": 0, "total": 0}

    def start(self, app, get=None):
        """False if one is already running. get: queue good matches, or leave it to Settings."""
        if not self.taken.acquire(blocking=False):
            return False
        threading.Thread(target=self.run, args=(app, get), name="encore-wanted-look", daemon=True).start()
        return True

    def run(self, app, get=None):
        """Call only when holding `taken`. Returns the albums that turned up: [(what, album)]."""
        s, turned_up = app.extensions["encore"], []
        try:
            with app.app_context(), app.test_request_context(base_url=address(app, s)):
                get = s.settings.data["nightly"]["get"] if get is None else get
                albums = sorted(s.store.wanted(), key=lambda a: a["searched_at"] or 0)      # longest ago first
                self.state, stuck = {"running": True, "done": 0, "total": len(albums)}, 0
                for album in albums:
                    if album["id"] not in s.store.wanted_ids():
                        continue                                                            # taken off meanwhile
                    try:
                        what = look_for(s, album, get)
                    except SourceError as error:
                        s.store.looked(album["id"], problem=str(error))
                        what = "unknown" if isinstance(error, NotKnown) else "problem"
                    except Exception:
                        log.exception("Looking for a wanted album failed")
                        s.store.looked(album["id"], problem="Something went wrong. See the Encore log")
                        what = "problem"
                    if what == "queued" or (what == "good" and (album.get("found") or {}).get("tier") != "good"):
                        turned_up.append((what, album))
                    stuck = stuck + 1 if what == "problem" else 0
                    self.state = {**self.state, "done": self.state["done"] + 1}
                    if stuck >= GIVE_UP:
                        log.warning("Stopped looking for wanted albums: %d in a row couldn't be asked", stuck)
                        break
                    time.sleep(PAUSE)
                s.store.set_fact("looked_at", str(time.time()))
                log.info("Looked for %d wanted album(s): %d turned up", self.state["done"], len(turned_up))
        finally:
            self.state = {**self.state, "running": False}
            self.taken.release()
        return turned_up


# ---------------------------------------------------------------- new albums by artists in the library

def day(offset=0):
    return (datetime.now(zone()) + timedelta(days=offset)).strftime("%Y-%m-%d")


def new_releases(s):
    """What's out lately, or soon, by artists in the library, that isn't owned."""
    library = s.library.fresh()
    return [a for a in s.store.releases(day(-NEW_DAYS), day(COMING_DAYS))
            if not s.owned.find(a) and (library.find(a["artist"], a["title"]) or {}).get("match") != "exact"]


def read_lists(s):
    """Reads tonight's share of the album lists. Returns the new releases that weren't known before."""
    known, stuck, read = {a["id"] for a in new_releases(s)}, 0, 0
    share = max(SHARE, -(-s.store.lists_read()[1] // 6))
    first_time = set()
    for artist in s.store.stale_artists(time.time() - WEEK, share):
        try:
            if not s.store.artist(artist["id"]):
                s.store.save_artist(s.brainz.artist(artist["id"], background=True))
            albums = s.brainz.artist_albums(artist["id"], background=True)
            if not artist["albums_at"]:
                first_time.add(artist["id"])
            s.store.save_albums(artist["id"], albums or s.store.albums_of(artist["id"]))    # an empty answer wipes nothing
            read, stuck = read + 1, 0
        except SourceError as error:
            log.info("Album list not read: %s", error)
            stuck += 1
            if stuck >= GIVE_UP:
                break
    log.info("Read %d artists' album lists", read)
    return [a for a in new_releases(s) if a["id"] not in known and a["artist_id"] not in first_time]


# ---------------------------------------------------------------- telling

def address(app, s):
    return s.settings.data["alerts"]["address"] or getattr(app, "encore_base_url", "http://localhost/")


def tell(s, title, body, at=None):
    """A push through ntfy. Returns None if it was taken, else why not. `at`: when it should arrive."""
    alerts = s.settings.data["alerts"]
    if not (alerts["url"] and alerts["topic"]):
        return "ntfy isn't set up"
    message = {"topic": alerts["topic"], "title": title, "message": body, "tags": ["cd"]}
    if alerts["address"]:
        message["click"] = f"{alerts['address']}/wanted"
        message["actions"] = [{"action": "view", "label": "Open Wanted", "url": message["click"]}]
    if at and at > time.time() + 60:
        message["delay"] = str(int(at))
    headers = {"Authorization": f"Bearer {alerts['token']}"} if alerts["token"] else {}
    try:
        response = requests.post(alerts["url"], json=message, headers=headers, timeout=10, allow_redirects=False)
        return None if response.status_code == 200 else f"ntfy answered HTTP {response.status_code}"
    except requests.RequestException as error:
        return f"Can't reach ntfy ({type(error).__name__})"


def lines(names, most=6):
    names = [f"{a['artist']} – {a['title']}" for a in names]
    return "\n".join(names[:most] + ([f"and {len(names) - most} more"] if len(names) > most else []))


def news(turned_up, releases):
    """(title, body) for the night's alert, or None when there's nothing worth waking a phone for."""
    getting = [a for what, a in turned_up if what == "queued"]
    waiting = [a for what, a in turned_up if what == "good"]
    parts = [(getting, "Getting now"), (waiting, "Found, and waiting for you"), (releases, "New from artists you have")]
    parts = [(albums, label) for albums, label in parts if albums]
    if not parts:
        return None
    found = len(getting) + len(waiting)
    title = f"{found} wanted album{'' if found == 1 else 's'} turned up" if found else \
        f"{len(releases)} new release{'' if len(releases) == 1 else 's'}"
    return title, "\n\n".join(f"{label}:\n{lines(albums)}" for albums, label in parts)


# ---------------------------------------------------------------- the night

def due(s, now):
    return HOUR <= now.hour < UNTIL and s.store.fact("night") != now.strftime("%Y-%m-%d")


def night(app, now=None):
    s, now = app.extensions["encore"], now or datetime.now(zone())
    s.store.set_fact("night", now.strftime("%Y-%m-%d"))      # first, so a restart half way doesn't start it again
    wants, turned_up, releases = s.settings.data["nightly"], [], []
    if wants["wanted"] and s.store.wanted_ids() and s.indexers.active() and s.looker.taken.acquire(blocking=False):
        ready = s.sab.ready and engine.folders_ready()
        turned_up = s.looker.run(app, None if ready else False)
    if wants["releases"]:
        with app.app_context():
            releases = read_lists(s)
    s.indexers.cache.clear()
    said = news(turned_up, releases)
    if said and s.settings.data["alerts"]["topic"]:
        problem = tell(s, *said, at=now.replace(hour=TELL_HOUR, minute=0, second=0, microsecond=0).timestamp())
        if problem:
            log.warning("Alert not sent: %s", problem)


def rhythm(app):
    s = app.extensions["encore"]
    while True:
        try:
            if due(s, datetime.now(zone())):
                night(app)
        except Exception:
            log.exception("The nightly look failed")
        time.sleep(60)
