"""Checks what Encore reads from Groove Box on a throwaway copy of the app, against a local fake of Groove Box's
`records` feed: the token, paging, matching by name, and keeping the last list when Groove Box is off.
"""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="encore-check-vinyl-"))
os.environ["ENCORE_DATA"] = str(ROOT / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from flask import Flask, jsonify, redirect, request  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from encore import web as server  # noqa: E402
from encore.sources import SourceError  # noqa: E402

results = []
HEAD = {"X-Encore": "1"}
BAND = "aaaaaaaa-0000-0000-0000-000000000001"
TOKEN = "gb_read_token"
RECORDS = [("Test Band", "Good One"), ("Beatles, The", "Unmatched"), ("The Quiet Tide", "Salt & Water (Remastered)"), ("Various", "Now 44"),
           ("Test Band", "Good One"), ("Björk", "Début")]


def expect(name, ok, detail=""):
    print("PASS" if ok else "FAIL", "|", name, "|", detail if not ok else "")
    results.append(bool(ok))


def album(number, title, artist="Test Band"):
    return {"id": f"33333333-3333-3333-3333-{number:012d}", "title": title, "artist": artist, "artist_id": BAND, "year": "1999",
            "date": "1999-05-01", "kind": "Album", "cover": ""}


def groove_box(asked, mode):
    app = Flask("groovebox")

    @app.get("/api/v1/feeds/records")
    def records():
        asked.append((request.headers.get("Authorization"), dict(request.args)))
        if mode["now"] == "redirect":
            return redirect("http://127.0.0.1:18999/elsewhere")
        if mode["now"] == "html":
            return "<html>sign in</html>"
        if mode["now"] == "old":
            return jsonify(error="No feed called that.", code="not_found"), 404
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return jsonify(error="Unknown token.", code="unauthorised"), 401
        after = int(request.args.get("cursor") or 0)
        rows = RECORDS[after:after + 4]
        return jsonify(feed="records", items=[{"id": str(after + n + 1), "artist": a, "title": t, "url": f"https://gb.example/record/{after + n + 1}"
                                               if t != "Now 44" else "javascript:alert(1)"} for n, (a, t) in enumerate(rows)],
                       next_cursor=str(after + 4) if len(RECORDS) > after + 4 else None)

    @app.get("/elsewhere")
    def elsewhere():
        asked.append("followed")
        return ""

    return app


def refused(work):
    try:
        work()
    except SourceError as error:
        return str(error)
    return ""


def main():
    asked, mode, here = [], {"now": "fine"}, "http://127.0.0.1:18999"
    runner = make_server("127.0.0.1", 18999, groove_box(asked, mode), threaded=True)
    threading.Thread(target=runner.serve_forever, daemon=True).start()
    app = server.create_app()
    s, client = app.extensions["encore"], app.test_client()
    save = lambda **vinyl: client.post("/api/settings", headers=HEAD, json={"vinyl": vinyl})  # noqa: E731
    shown = lambda: client.get("/api/settings").get_json()["vinyl"]  # noqa: E731

    expect("nothing set up, nothing asked", not s.vinyl.ready and not s.vinyl.find(album(1, "Good One")))
    expect("an address has to be one", save(url="groovebox:8080").status_code == 503)
    save(url=here)
    checks = client.post("/api/settings/test", headers=HEAD).get_json()["results"]
    expect("an address without a token says so", any(r["name"] == "Groove Box" and "read token" in r["text"] for r in checks) and not asked, checks)
    save(url=here, token="wrong")
    expect("a wrong token says so", "doesn't know that token" in refused(s.vinyl.read) and "token" in shown()["problem"], shown())
    save(url=here + "/", token=TOKEN)
    s.vinyl.read()
    expect("the whole list is read, a page at a time", s.vinyl.count == 6 and asked[-1] == (f"Bearer {TOKEN}", {"limit": "500", "cursor": "4"}), asked[-2:])
    expect("the token never comes back", shown()["has_token"] and TOKEN not in json.dumps(client.get("/api/settings").get_json()), shown())
    expect("Save and test says how many", any(r["name"] == "Groove Box" and r["text"] == "Connected, 6 records"
                                              for r in client.post("/api/settings/test", headers=HEAD).get_json()["results"]))

    find = lambda title, artist="Test Band": s.vinyl.find(album(1, title, artist))  # noqa: E731
    expect("an album you own links to its record", find("Good One") == "https://gb.example/record/1", find("Good One"))
    expect("a remaster, & and The are the same album", find("Salt and Water", "Quiet Tide") == "https://gb.example/record/3")
    expect("accents don't matter", find("Debut", "Bjork") != "")
    expect("Discogs' Various is MusicBrainz's Various Artists", find("Now 44", "Various Artists") == here)
    expect("only web links reach the page", "javascript" not in json.dumps(list(s.vinyl.found.values())))
    expect("another artist's album of that name isn't yours", find("Good One", "Someone Else") == "" and find("Other") == "")

    s.brainz.search = lambda q: [album(1, "Good One"), album(2, "Other")]
    found = client.get("/api/search?q=good").get_json()["albums"]
    expect("a search marks them", [bool(a["vinyl"]) for a in found] == [True, False], found)
    expect("vinyl isn't a copy Plex can play", found[0]["owned"] is None)
    s.store.want(album(1, "Good One"))
    expect("so does Wanted", client.get("/api/wanted").get_json()["albums"][0]["vinyl"] == "https://gb.example/record/1")

    for now, says in (("old", "0.2 or later"), ("html", "without a list"), ("redirect", "HTTP 302")):
        mode["now"] = now
        expect(f"{now}: it says what's wrong, and keeps the list", says in refused(s.vinyl.read) and s.vinyl.count == 6, shown())
    expect("the token never follows a redirect", "followed" not in asked)
    runner.shutdown()
    runner.server_close()
    expect("Groove Box off keeps the list too", "Can't reach" in refused(s.vinyl.read) and find("Good One"), shown())
    again = server.create_app().extensions["encore"]
    expect("and it's there after a restart", again.vinyl.count == 6 and again.vinyl.find(album(1, "Good One")))

    client.post("/api/settings", headers=HEAD, json={"album_artist": True})
    expect("saving something else leaves it", s.vinyl.ready and find("Good One"))
    save(url="http://other.invalid")
    expect("another address gets neither the token nor the old list", not s.vinyl.ready and not find("Good One"), shown())
    save(url="", token="")
    expect("a blank address turns it off", shown()["url"] == "" and not shown()["has_token"] and shown()["records"] == 0, shown())

    print(f"\n{sum(results)} of {len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
