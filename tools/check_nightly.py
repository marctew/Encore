"""Checks what Encore does by itself on a throwaway copy of the app: the nightly look for wanted albums, new releases by
artists in the library, the alert, and the counts and lists the pages show from them. Touches nothing real and sends
nothing anywhere: the indexers, MusicBrainz and ntfy are local fakes.
"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="encore-check-nightly-"))
os.environ["ENCORE_DATA"] = str(ROOT / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from flask import Flask, request as push  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from encore import engine, nightly  # noqa: E402
from encore import web as server  # noqa: E402
from encore.sources import NotKnown, SourceError  # noqa: E402

results = []
HEAD = {"X-Encore": "1"}
BAND, OTHERS = "aaaaaaaa-0000-0000-0000-000000000001", "aaaaaaaa-0000-0000-0000-000000000002"


def expect(name, ok, detail=""):
    print("PASS" if ok else "FAIL", "|", name, "|", detail if not ok else "")
    results.append(bool(ok))


def album_id(number):
    return f"33333333-3333-3333-3333-{number:012d}"


def summary(number, title, artist="Test Band", artist_id=BAND, date="1999-05-01", kind="Album"):
    return {"id": album_id(number), "title": title, "artist": artist, "artist_id": artist_id, "year": date[:4], "date": date,
            "kind": kind, "cover": ""}


def old_database(path):
    """A database as Encore 2.0.0 made it, with something on Wanted."""
    path.parent.mkdir(parents=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE wanted (album_id TEXT PRIMARY KEY, artist_id TEXT, data TEXT, added REAL, searched_at REAL DEFAULT 0)")
    db.execute("CREATE TABLE plex_albums (rating TEXT PRIMARY KEY, artist_rating TEXT, artist TEXT, title TEXT, year INTEGER, thumb TEXT)")
    db.execute("INSERT INTO wanted VALUES (?, ?, ?, 5, 0)", (album_id(1), BAND, json.dumps(summary(1, "Good One"))))
    db.commit()
    db.close()


def main():
    old_database(ROOT / "data" / "encore.db")
    for name in ("Music", "Import", "Encore"):
        (ROOT / name).mkdir()
    engine.JOBS_FILE = ROOT / "data" / "jobs.json"
    nightly.PAUSE = 0
    app = server.create_app()                       # no start_workers: the night only comes when it's called
    s, client = app.extensions["encore"], app.test_client()
    expect("a database from 2.0.0 keeps its Wanted", [a["title"] for a in s.store.wanted()] == ["Good One"])

    save = lambda **changes: client.post("/api/settings", headers=HEAD, json=changes)  # noqa: E731
    expect("Look now says what's missing", client.post("/api/wanted/look", headers=HEAD).status_code == 409)
    save(folders={"music": str(ROOT / "Music"), "imports": str(ROOT / "Import"), "downloads": str(ROOT / "Encore")},
         sab={"url": "http://sab.invalid", "key": "k"}, indexers=[{"name": "Fake", "url": "http://idx.invalid", "key": "secret"}])
    before = json.loads((ROOT / "data" / "settings.json").read_text())
    save(nightly={"get": False})
    expect("saving one part of Settings leaves the rest", json.loads((ROOT / "data" / "settings.json").read_text()) == before)

    # Three wanted albums: one with a good release, one with a doubtful one, one that isn't out there
    names = {1: "Good One", 2: "Doubtful", 3: "Nowhere", 52: "Fresh"}
    for number in (2, 3):
        s.store.want(summary(number, names[number]))
    track = {"disc": 1, "number": 1, "title": "One", "seconds": 200, "artist": "Test Band"}
    s.brainz.album = lambda wanted, *_, **__: {**summary(int(wanted[-12:]), names[int(wanted[-12:])]), "tracks": 1, "tracks_list": [track], "seconds": 200}
    release = lambda title, key: {"title": title, "size": 3 * 10**7, "key": key, "indexer": "Fake", "guid": f"guid-{key}", "posted": 0, "grabs": 5}  # noqa: E731
    out_there = {"Good One": [release("Test Band - Good One (1999) FLAC", "good1"), release("Test Band - Good One 1999 MP3 320", "mp3")],
                 "Doubtful": [release("Test Band Doubtful lots of other words here", "maybe1")]}
    asked, down = [], []

    def search(artist, title):
        asked.append(title)
        return ([], ["Fake isn't answering"]) if down else (out_there.get(title, []), [])

    s.indexers.search = search

    def look(**kwargs):
        s.looker.taken.acquire()
        asked.clear()
        return s.looker.run(app, **kwargs)

    def rows():
        return {a["title"]: a for a in client.get("/api/wanted").get_json()["albums"]}

    turned_up = look()
    now = rows()
    expect("a good release is found, and it waits", now["Good One"]["found"]["tier"] == "good" and not s.queue.jobs, now["Good One"])
    expect("the MP3 isn't", now["Good One"]["found"]["key"] == "good1")
    expect("a doubtful one says why", now["Doubtful"]["found"]["tier"] == "maybe" and now["Doubtful"]["found"]["notes"], now["Doubtful"])
    expect("and nothing says nothing", now["Nowhere"]["found"] is None and now["Nowhere"]["searched_at"] > time.time() - 60)
    expect("only the good one turned up", [(w, a["title"]) for w, a in turned_up] == [("good", "Good One")], turned_up)
    expect("the page never gets the indexer's id for it", "guid" not in json.dumps(now))
    expect("an event says so", s.store.one("SELECT COUNT(*) AS n FROM events WHERE type = 'wanted.found'")["n"] == 1)
    expect("the next look isn't news", look() == [] and s.store.one("SELECT COUNT(*) AS n FROM events WHERE type = 'wanted.found'")["n"] == 1)

    down.append(1)
    look()
    now = rows()
    expect("indexers down: what was found stays, and the row says why",
           now["Good One"]["found"]["key"] == "good1" and "isn't answering" in now["Good One"]["problem"], now["Good One"])
    expect("and it isn't taken for nothing out there", "isn't answering" in now["Nowhere"]["problem"])
    for number in range(4, 10):
        names[number] = f"Extra {number}"
        s.store.want(summary(number, names[number]))
    look()
    expect("it gives up after three in a row", len(asked) == nightly.GIVE_UP, asked)
    down.clear()
    look()
    expect("the longest unlooked go first", asked[:6] and set(asked[:6]) == {f"Extra {n}" for n in range(4, 10)}, asked)
    expect("the problem clears", not any(a["problem"] for a in rows().values()))
    fetched = s.brainz.album

    def unknown(*_, **__):
        raise NotKnown("MusicBrainz has no track list for this album yet")

    s.brainz.album = unknown
    s.looker.taken.acquire()
    s.looker.run(app)
    expect("no track list yet isn't a reason to give up", s.looker.state["done"] == 9 and "no track list" in rows()["Nowhere"]["problem"], s.looker.state)
    s.brainz.album = fetched
    look()
    s.looker.taken.acquire()
    expect("one look at a time", client.post("/api/wanted/look", headers=HEAD).status_code == 409)
    s.looker.taken.release()

    # Get, Undo, and getting good ones without asking
    got = client.post(f"/api/wanted/{album_id(1)}/get", headers=HEAD)
    expect("Get queues what was found", got.status_code == 200 and s.queue.jobs[0]["source"]["guid"] == "guid-good1"
           and s.queue.jobs[0]["fix_artist"] is True, got.get_json())
    expect("Get twice doesn't", client.post(f"/api/wanted/{album_id(1)}/get", headers=HEAD).status_code == 409)
    look()
    expect("what's in the queue isn't looked for", "Good One" not in asked)
    s.queue.jobs[0].update(state="failed", message="Bad", kept=False)
    look()
    expect("a release that failed isn't offered again", rows()["Good One"]["found"] is None, rows()["Good One"])
    s.queue.jobs.clear()
    save(nightly={"get": True}, album_artist=False)
    turned_up = look()
    expect("set to get them, it queues the good one only", [w for w, _ in turned_up] == ["queued"] and [j["title"] for j in s.queue.jobs] == ["Good One"]
           and s.queue.jobs[0]["fix_artist"] is False, s.queue.jobs)
    s.queue.jobs.clear()
    was = rows()["Doubtful"]
    client.delete(f"/api/wanted/{album_id(2)}", headers=HEAD)
    expect("Remove takes it off", "Doubtful" not in rows())
    client.post(f"/api/wanted/{album_id(2)}/restore", headers=HEAD)
    expect("Undo puts it back as it was", rows().get("Doubtful") == was, rows().get("Doubtful"))

    # New releases: two artists in Plex, one whose list was read long ago and one never
    today = datetime.now(nightly.zone())
    date = lambda days: (today + timedelta(days=days)).strftime("%Y-%m-%d")  # noqa: E731
    s.store.replace_plex([{"rating": "1", "name": "Test Band", "mbid": BAND, "thumb": ""}, {"rating": "2", "name": "Others", "mbid": OTHERS, "thumb": ""},
                          {"rating": "3", "name": "Unmatched", "mbid": "", "thumb": ""}],
                         [{"rating": "10", "artist_rating": "1", "artist": "Test Band", "title": "Owned", "year": 1990, "thumb": "", "added": 500},
                          {"rating": "11", "artist_rating": "1", "artist": "Test Band", "title": "Brand New and Owned", "year": 2026, "thumb": "", "added": 900}])
    s.owned.load(s.store)
    s.store.save_artist({"id": BAND, "name": "Test Band"})
    old_list = [summary(50, "Owned", date="1990"), summary(51, "Missing", date="1995-01-01")]
    s.store.save_albums(BAND, old_list)
    s.store.db.execute("UPDATE artists SET albums_at = 1")
    lists = {BAND: old_list + [summary(52, "Fresh", date=date(-5)), summary(53, "Soon", date=date(20), kind="EP"), summary(54, "Far off", date=date(300)),
                               summary(55, "Live at Home", date=date(-5), kind="Live Album"), summary(56, "Only a Year", date=date(-1)[:4]),
                               summary(57, "Brand New and Owned", date=date(-9)), summary(58, "Old", date=date(-200))],
             OTHERS: [summary(60, "First Seen", "Others", OTHERS, date(-3))]}
    s.brainz.artist = lambda wanted, background=False: {"id": wanted, "name": "Others"}
    reads = []
    s.brainz.artist_albums = lambda wanted, background=False: reads.append((wanted, background)) or lists[wanted]
    fresh = nightly.read_lists(s)
    listed = client.get("/api/releases").get_json()
    expect("studio albums and EPs out lately or soon, newest first", [a["title"] for a in listed["albums"]] == ["Soon", "First Seen", "Fresh"], listed)
    expect("an artist read for the first time isn't news", {a["title"] for a in fresh} == {"Fresh", "Soon"}, fresh)
    expect("both artists read, never-read first, in the background", reads == [(OTHERS, True), (BAND, True)] and (listed["read"], listed["artists"]) == (2, 2), reads)
    reads.clear()
    nightly.read_lists(s)
    expect("and not again for a week", reads == [], reads)
    client.post(f"/api/releases/{album_id(52)}/pass", headers=HEAD)
    expect("waving one away keeps it away", "Fresh" not in [a["title"] for a in client.get("/api/releases").get_json()["albums"]])
    client.delete(f"/api/releases/{album_id(52)}/pass", headers=HEAD)
    expect("Undo brings it back", "Fresh" in [a["title"] for a in client.get("/api/releases").get_json()["albums"]])
    client.post("/api/wanted", headers=HEAD, json={"album_ids": [album_id(52)]})
    expect("one tap to Wanted", "Fresh" in rows() and next(a for a in client.get("/api/releases").get_json()["albums"] if a["title"] == "Fresh")["wanted"])
    s.store.db.execute("UPDATE artists SET albums_at = 1 WHERE id = ?", (BAND,))
    kept, lists[BAND] = len(s.store.albums_of(BAND)), []
    nightly.read_lists(s)
    expect("an empty answer wipes nothing", len(s.store.albums_of(BAND)) == kept)

    library = {a["name"]: a for a in client.get("/api/library").get_json()["artists"]}
    expect("Library counts studio albums that are out and missing", library["Test Band"]["missing"] == 4 and library["Others"]["missing"] == 1
           and library["Unmatched"]["missing"] is None, library)          # Missing, Fresh, Old and Only a Year; not Soon or the live one
    expect("and knows when an artist last grew", library["Test Band"]["added"] == 900, library)
    s.store.replace_plex([{"rating": "1", "name": "Test Band", "mbid": BAND, "thumb": ""}],
                         [{"rating": "10", "artist_rating": "1", "artist": "Test Band", "title": t, "year": 1990, "thumb": ""} for t in ("Missing",)])
    s.owned.load(s.store)
    expect("a Plex sync changes the count", client.get("/api/library").get_json()["artists"][0]["missing"] == 5, client.get("/api/library").get_json())

    # The night itself, and what it says
    got_push, ntfy = [], Flask("ntfy")

    @ntfy.post("/")
    def take():
        got_push.append((push.get_json(), push.headers.get("Authorization")))
        return "{}"

    runner = make_server("127.0.0.1", 18997, ntfy, threaded=True)
    threading.Thread(target=runner.serve_forever, daemon=True).start()
    expect("no topic, no test alert", client.post("/api/settings/alert", headers=HEAD).status_code == 409)
    save(alerts={"url": "http://127.0.0.1:18997", "topic": "encore-test", "token": "tk_secret", "address": "https://encore.example/"}, nightly={"get": False})
    settings = client.get("/api/settings").get_json()
    expect("the ntfy token never comes back", settings["alerts"]["has_token"] and "tk_secret" not in json.dumps(settings), settings["alerts"])
    expect("the test alert arrives", client.post("/api/settings/alert", headers=HEAD).status_code == 200 and got_push.pop()[1] == "Bearer tk_secret")
    clock = lambda hour, days=0: (datetime.now(nightly.zone()) + timedelta(days=days)).replace(hour=hour, minute=10, second=0)  # noqa: E731
    expect("due at 03:10, not at 02:10 or 14:10", [nightly.due(s, clock(h)) for h in (2, 3, 14)] == [False, True, False])
    s.store.db.execute("UPDATE wanted SET found = ''")
    lists[BAND] = old_list + [summary(52, "Fresh", date=date(-5)), summary(59, "Surprise", date=date(-1))]
    s.store.db.execute("UPDATE artists SET albums_at = 1 WHERE id = ?", (BAND,))
    nightly.night(app, clock(3, days=1))
    message, token = got_push[-1] if got_push else ({}, "")
    expect("one alert for the night", len(got_push) == 1 and message["title"] == "1 wanted album turned up"
           and "Test Band – Good One" in message["message"] and "Surprise" in message["message"], message)
    expect("held until the morning, with a link", abs(int(message["delay"]) - clock(8, days=1).replace(minute=0).timestamp()) < 2
           and message["click"] == "https://encore.example/wanted", message)
    expect("once a night", not nightly.due(s, clock(4, days=1)) and nightly.due(s, clock(3, days=2)))
    s.store.db.execute("UPDATE artists SET albums_at = 1")
    nightly.night(app, clock(3, days=2))
    expect("a night with nothing new says nothing", len(got_push) == 1, got_push[1:])
    save(alerts={"url": "http://127.0.0.1:18996"})
    expect("a new ntfy address doesn't get the old token", not client.get("/api/settings").get_json()["alerts"]["has_token"])
    asked.clear()
    save(nightly={"wanted": False, "releases": False})
    reads.clear()
    nightly.night(app, clock(3, days=3))
    expect("turned off, it does nothing", not asked and not reads)

    def broken(*_, **__):
        raise SourceError("MusicBrainz is busy right now")

    s.brainz.artist_albums = broken
    s.store.db.execute("UPDATE artists SET albums_at = 1")
    expect("MusicBrainz down: nothing lost", nightly.read_lists(s) == [] and len(s.store.albums_of(BAND)) == 4, len(s.store.albums_of(BAND)))

    # Arrivals, for Find
    base = {"artist": "Test Band", "cover": "", "quality": "16/44.1"}
    for n, (title, where) in enumerate((("Missing", "library"), ("Elsewhere", "import"))):
        s.store.db.execute("INSERT INTO arrivals VALUES (?, ?, ?)", (f"j{n}", n, json.dumps({**base, "title": title, "where": where, "album_id": album_id(51 + n)})))
    s.plex.web_url = lambda rating: f"plex:{rating}"
    shown = client.get("/api/arrivals").get_json()["arrivals"]
    expect("arrivals: newest first, in Plex or in the import folder", [(a["title"], a["plex_url"], a["library"]) for a in shown]
           == [("Elsewhere", "", False), ("Missing", "plex:10", True)], shown)

    print(f"\n{sum(results)} of {len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
