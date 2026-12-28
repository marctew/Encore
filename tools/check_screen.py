"""Checks a new album going up on a Vital Signs screen, on a throwaway copy of the app against a local fake of its control API."""
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="encore-check-screen-"))
os.environ["ENCORE_DATA"] = str(ROOT / "data")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from flask import Flask, jsonify, redirect, request  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from encore import web as server  # noqa: E402

results = []
HEAD, TOKEN = {"X-Encore": "1"}, "control-token"
COVER = "https://coverartarchive.org/release-group/x/front-250"


def expect(name, ok, detail=""):
    print("PASS" if ok else "FAIL", "|", name, "|", detail if not ok else "")
    results.append(bool(ok))


def vital_signs(got, mode):
    app = Flask("vitalsigns")

    @app.before_request
    def check():
        got.append((request.method, request.path, request.get_json(silent=True)))
        if mode["now"] == "redirect" and request.path != "/elsewhere":
            return redirect("/elsewhere")
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return jsonify(error="A control token is needed"), 401

    @app.get("/api/v1/displays")
    def displays():
        return "<html>" if mode["now"] == "html" else jsonify(displays=[{"ref": "pi-one:kitchen", "name": "kitchen"}, {"ref": "pi-two:hall", "name": "hall"}])

    @app.post("/api/v1/displays/<ref>/override")
    def override(ref):
        return jsonify(ref=ref) if ref == "pi-one:kitchen" else (jsonify(error="No such display"), 404)

    return app


def main():
    got, mode, here = [], {"now": "fine"}, "http://127.0.0.1:18996"
    runner = make_server("127.0.0.1", 18996, vital_signs(got, mode), threaded=True)
    threading.Thread(target=runner.serve_forever, daemon=True).start()
    app = server.create_app()
    s, client = app.extensions["encore"], app.test_client()
    save = lambda **screen: client.post("/api/settings", headers=HEAD, json={"screen": screen})  # noqa: E731
    shown = lambda: client.get("/api/settings").get_json()["screen"]  # noqa: E731
    screens = lambda: client.get("/api/settings/screens").get_json()  # noqa: E731
    test = lambda: client.post("/api/settings/screen", headers=HEAD)  # noqa: E731
    job = {"title": "Good One", "artist": "Test Band", "cover": COVER, "kind": "album", "id": "1", "folder": "Test Band/Good One", "tracks": []}

    s.screen.landed(job)
    expect("nothing set up, nothing sent", not got and screens() == {"displays": [], "problem": ""})
    expect("an address has to be one", save(url="vitalsigns:8080").status_code == 503)
    save(url=here, token="wrong")
    expect("a wrong token says so", "control token" in screens()["problem"], screens())
    save(url=here + "/", token=TOKEN)
    expect("the screens to pick from", [d["ref"] for d in screens()["displays"]] == ["pi-one:kitchen", "pi-two:hall"], screens())
    expect("the token never comes back", shown()["has_token"] and TOKEN not in json.dumps(client.get("/api/settings").get_json()))
    got.clear()
    s.screen.landed(job)
    expect("no screen picked, nothing sent", not got and test().status_code == 409)
    save(display="pi-one:kitchen")

    s.plex.scan, s.plex.confirm, s.queue.update, s.queue.forget = (lambda *a: None), (lambda *a: True), (lambda *a, **k: None), (lambda *a: None)
    s.queue.result = lambda job, message: message
    s.queue.announce(job)
    expect("an album that's filed goes up with its cover", got and got[-1] == ("POST", "/api/v1/displays/pi-one:kitchen/override", {
        "title": "Good One", "text": "Test Band\nNew in your library", "icon": "music", "minutes": 5, "image": COVER}), got)
    got.clear()
    s.screen.landed({**job, "kind": "video", "cover": "/api/artist/x/photo"})
    expect("a music video doesn't", not got)
    s.screen.landed({**job, "cover": ""})
    expect("no cover, just the words", "image" not in got[-1][2], got)
    expect("a test", test().status_code == 200 and got[-1][2]["title"] == "Encore can reach this screen", got[-1])
    expect("Save and test counts the screens", any(r["name"] == "Vital Signs" and r["text"] == "Connected, 2 screens"
                                                   for r in client.post("/api/settings/test", headers=HEAD).get_json()["results"]))

    save(display="pi-two:gone")
    s.screen.landed(job)
    expect("a screen that's gone is said in Settings", "no longer has" in shown()["problem"], shown())
    save(display="pi-one:kitchen")
    for now in ("html", "redirect"):
        mode["now"] = now
        expect(f"{now}: says so", "unexpected answer" in screens()["problem"], screens())
    expect("the token never follows a redirect", not any(path == "/elsewhere" for _, path, _ in got))
    runner.shutdown()
    runner.server_close()
    s.screen.landed(job)
    expect("Vital Signs off never breaks the queue", "Can't reach" in shown()["problem"], shown())
    client.post("/api/settings", headers=HEAD, json={"album_artist": True})
    expect("saving something else leaves it", shown()["has_token"] and shown()["display"] == "pi-one:kitchen", shown())
    save(url="http://other.invalid")
    expect("another address gets neither the token nor the screen", not shown()["has_token"] and shown()["display"] == "", shown())

    print(f"\n{sum(results)} of {len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
