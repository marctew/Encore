"""Checks the password, Pocket ID sign-in and queue order on a throwaway copy of the app. Touches nothing real."""
import base64
import hashlib
import html
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="encore-check-"))
os.environ["ENCORE_DATA"] = str(ROOT)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from encore import engine  # noqa: E402
from encore import web as server  # noqa: E402

results = []
HEAD = {"X-Encore": "1"}


def expect(name, ok, detail=""):
    print("PASS" if ok else "FAIL", "|", name, "|", detail)
    results.append(bool(ok))


def post(client, path, body=None, headers=HEAD):
    response = client.post(path, json=body or {}, headers=headers)
    return response.status_code, response.get_json(silent=True)


def clear_lockout(app):
    app.extensions["encore"].lockout.clear()


def main():
    engine.JOBS_FILE = ROOT / "jobs.json"
    engine.MUSIC, engine.IMPORT, engine.DOWNLOADS = ROOT / "Music", ROOT / "Import", ROOT / "Encore"
    for folder in (engine.MUSIC, engine.IMPORT, engine.DOWNLOADS):
        folder.mkdir()
    app = server.create_app()                       # no start_workers: nothing runs in the background
    client = app.test_client()
    auth = app.extensions["encore"].auth

    expect("open by default", client.get("/api/queue").status_code == 200)
    expect("login page skipped when off", client.get("/login").status_code == 302)
    status, _ = post(client, "/api/password", {"new": "short"})
    expect("short password refused", status == 400)
    status, _ = post(client, "/api/password", {"new": "correct horse"})
    expect("password turned on", status == 200 and auth.enabled)
    stored = (ROOT / "auth.json").read_text()
    expect("password not stored plain", "correct horse" not in stored)
    expect("auth file private", oct((ROOT / "auth.json").stat().st_mode)[-3:] == "600")
    expect("stays signed in after turning on", client.get("/api/queue").status_code == 200)

    client.delete_cookie(server.COOKIE)
    album = "/api/album/22222222-2222-2222-2222-222222222222"
    for path in ("/api/queue", "/api/settings", "/api/status", "/api/library", "/api/plex/thumb/1", "/api/youtube", f"{album}/youtube"):
        status = client.get(path).status_code
        expect(f"blocked {path}", status == 401, status)
    response = client.get("/")
    expect("page goes to login", response.status_code == 302 and response.headers["Location"] == "/login")
    response = client.get("/queue")
    expect("login remembers the page asked for", response.headers["Location"] == "/login?next=%2Fqueue", response.headers["Location"])
    status, body = client.get("/api/queue").status_code, client.get("/api/queue").get_json()
    expect("API says to log in again, as JSON", status == 401 and body == {"error": "Log in again."}, body)
    status, _ = post(client, "/api/settings/test")
    expect("posts blocked", status == 401)
    for path in ("/api/youtube/update", "/api/queue/youtube", "/api/queue/abc123/fill", f"{album}/youtube/link", f"{album}/youtube/find", f"{album}/youtube/edition"):
        status, _ = post(client, path, {"album_id": album[-36:], "key": "1-1", "url": "aaaaaaaaaa1"})
        expect(f"blocked POST {path}", status == 401, status)
        status, _ = post(client, path, {}, headers={})
        expect(f"POST {path} needs the page's header", status == 403, status)
    status, _ = post(client, "/api/password", {"new": "taken over 123"})
    expect("password can't be changed signed out", status == 401)
    response = client.get("/login")
    expect("login page shows", response.status_code == 200 and "Sign in" in response.get_data(as_text=True))
    expect("health needs no sign-in", client.get("/healthz").get_json() == {"ok": True, "busy": []})
    status, _ = post(client, "/api/login", {"password": "x"}, headers={})
    expect("posts without the page's header refused", status == 403)

    # A shared cache in front of Encore (the Cloudflare tunnel) must never keep a signed-in answer
    response = client.post("/api/login", json={"password": "correct horse"}, headers=HEAD)
    for path in ("/api/queue", "/api/status", "/api/settings", "/api/wanted", "/api/library", "/"):
        cache = client.get(path).headers.get("Cache-Control", "")
        expect(f"{path} can't be kept by a shared cache", "no-store" in cache, cache)
    client.delete_cookie(server.COOKIE)

    client.set_cookie(server.COOKIE, "9999999999.deadbeef")
    expect("forged session refused", client.get("/api/queue").status_code == 401)
    client.set_cookie(server.COOKIE, "1." + auth.sign(1))
    expect("expired session refused", client.get("/api/queue").status_code == 401)
    client.delete_cookie(server.COOKIE)

    status, _ = post(client, "/api/login", {"password": "wrong"})
    expect("wrong password refused", status == 401)
    response = client.post("/api/login", json={"password": "correct horse"}, headers=HEAD)
    expect("right password works", response.status_code == 200)
    expect("session works", client.get("/api/queue").status_code == 200)
    for asked, lands in (("/queue", "/queue"), ("//evil.example/x", "/"), ("/\\evil.example", "/"), ("https://evil.example", "/")):
        where = client.get("/login", query_string={"next": asked}).headers.get("Location")
        expect(f"after login, next={asked} goes to {lands}", where == lands, where)
    refused = client.get("/api/plex/artist/999999/match")
    expect("refusals are JSON errors", refused.status_code == 404 and refused.get_json() == {"error": "Not Found"}, refused.get_data(as_text=True))
    set_cookie = response.headers["Set-Cookie"]
    expect("cookie hidden from scripts", "HttpOnly" in set_cookie and "SameSite=Lax" in set_cookie, set_cookie)

    status, _ = post(client, "/api/password", {"current": "nope", "new": "another pass"})
    expect("change needs current password", status == 403)
    old_cookie = client.get_cookie(server.COOKIE).value
    status, _ = post(client, "/api/password", {"current": "correct horse", "new": "another pass"})
    expect("change works", status == 200 and auth.check("another pass") and not auth.check("correct horse"))
    expect("old sessions end", not auth.valid(old_cookie))

    post(client, "/api/logout")
    for _ in range(5):
        post(client, "/api/login", {"password": "guess"})
    status, body = post(client, "/api/login", {"password": "another pass"})
    expect("locked after five wrong tries", status == 429, body)
    clear_lockout(app)
    status, _ = post(client, "/api/login", {"password": "another pass"})
    expect("back in after the wait", status == 200)

    # Twenty guesses at once: each password takes a while to check, so a count kept only after a wrong one
    # would let them all through before the first is counted.
    post(client, "/api/login", {"password": "another pass"})
    checked, real = [], auth.check
    auth.check = lambda password: (checked.append(1), time.sleep(0.2), real(password))[2]
    for path, field, headers in (("/api/login", "password", HEAD), ("/api/password", "current", HEAD)):
        checked.clear()
        clear_lockout(app)
        cookie = client.get_cookie(server.COOKIE).value

        def guess(number):
            each = app.test_client()
            each.set_cookie(server.COOKIE, cookie)
            post(each, path, {field: f"guess {number}", "new": "taken over 123"}, headers)

        tries = [threading.Thread(target=guess, args=(n,)) for n in range(20)]
        [t.start() for t in tries]
        [t.join() for t in tries]
        expect(f"twenty guesses at once on {path}: only five are checked", len(checked) <= 5, len(checked))
    auth.check = real
    clear_lockout(app)

    queue = app.extensions["encore"].queue
    make = lambda name, state: {"id": name, "state": state, "title": name, "added": 1}
    queue.jobs = [make("done1", "done"), make("now", "downloading"), make("a", "queued"), make("b", "queued"), make("c", "queued")]
    post(client, "/api/queue/order", {"ids": ["c", "a", "b"]})
    expect("queue reordered", [j["id"] for j in queue.jobs] == ["done1", "now", "c", "a", "b"], [j["id"] for j in queue.jobs])
    post(client, "/api/queue/order", {"ids": ["b", "now", "c"]})
    order = [j["id"] for j in queue.jobs]
    expect("running job can't move", order == ["done1", "now", "b", "c", "a"], order)
    next_up = next(j for j in queue.jobs if j["state"] == "queued")
    expect("worker takes the new first", next_up["id"] == "b")

    server.TRUSTED_PROXY = "127.0.0.1"
    outside = {**HEAD, "CF-Connecting-IP": "203.0.113.9", "X-Forwarded-Proto": "https"}
    for _ in range(5):
        post(client, "/api/login", {"password": "guess"}, outside)
    status, _ = post(client, "/api/login", {"password": "another pass"}, outside)
    expect("attacker behind the tunnel is locked", status == 429)
    status, _ = post(client, "/api/login", {"password": "another pass"}, {**outside, "CF-Connecting-IP": "203.0.113.10"})
    expect("someone else can still sign in", status == 200)
    response = client.post("/api/login", json={"password": "another pass"}, headers={**outside, "CF-Connecting-IP": "203.0.113.11"})
    expect("cookie is HTTPS-only through the tunnel", "Secure" in response.headers["Set-Cookie"])
    expect("page can't be framed", response.headers["X-Frame-Options"] == "DENY")
    server.TRUSTED_PROXY = ""
    clear_lockout(app)
    for _ in range(5):
        post(client, "/api/login", {"password": "guess"}, {**HEAD, "CF-Connecting-IP": "203.0.113.12"})
    status, _ = post(client, "/api/login", {"password": "another pass"}, {**HEAD, "CF-Connecting-IP": "203.0.113.13"})
    expect("header ignored without a trusted proxy", status == 429)
    clear_lockout(app)
    post(client, "/api/login", {"password": "another pass"})

    status, _ = post(client, "/api/password", {"current": "wrong", "new": ""})
    expect("removing needs current password", status == 403 and auth.enabled)
    status, _ = post(client, "/api/password", {"current": "another pass", "new": ""})
    expect("password removed", status == 200 and not auth.enabled and not (ROOT / "auth.json").exists())
    client.delete_cookie(server.COOKIE)
    expect("open again", client.get("/api/queue").status_code == 200)

    # APP-STANDARD 4 (design v1.26): ProxyFix with x_for=0. The scheme and host still come from the
    # proxy's headers, but the address never comes from X-Forwarded-For, which anyone can send.
    from flask import request
    seen = {}
    endpoint = next(e for e, f in app.view_functions.items() if f is server.healthz)
    app.view_functions[endpoint] = lambda: seen.update(addr=request.remote_addr, scheme=request.scheme, host=request.host) or "ok"
    client.get("/healthz", environ_base={"REMOTE_ADDR": "10.0.0.20"},
               headers={"X-Forwarded-For": "8.8.8.8", "X-Forwarded-Proto": "https", "X-Forwarded-Host": "encore.example.com"})
    app.view_functions[endpoint] = server.healthz
    expect("X-Forwarded-For doesn't change the address", seen == {"addr": "10.0.0.20", "scheme": "https", "host": "encore.example.com"}, seen)
    server.TRUSTED_PROXY = "10.0.0.2"
    post(client, "/api/password", {"new": "correct horse"})
    client.delete_cookie(server.COOKIE)
    clear_lockout(app)
    for n in range(6):
        status = client.post("/api/login", json={"password": "guess"}, environ_base={"REMOTE_ADDR": "10.0.0.50"},
                             headers={**HEAD, "X-Forwarded-For": "10.0.0.2", "CF-Connecting-IP": f"203.0.113.{20 + n}"}).status_code
    expect("X-Forwarded-For can't pose as the tunnel to dodge the lock", status == 429, status)
    status = client.post("/api/login", json={"password": "guess"}, environ_base={"REMOTE_ADDR": "10.0.0.2"},
                         headers={**HEAD, "CF-Connecting-IP": "203.0.113.40"}).status_code
    expect("a tunnel visitor isn't locked by someone else", status == 401, status)
    server.TRUSTED_PROXY = ""
    clear_lockout(app)
    post(client, "/api/login", {"password": "correct horse"})
    post(client, "/api/password", {"current": "correct horse", "new": ""})
    client.delete_cookie(server.COOKIE)

    # Plex artists Plex hasn't matched to MusicBrainz
    s = app.extensions["encore"]
    one, two, three = ("11111111-0000-0000-0000-00000000000" + n for n in "123")
    s.store.replace_plex([{"rating": "1", "name": "Feeder", "mbid": "", "thumb": ""},
                          {"rating": "2", "name": "Rainbow", "mbid": "", "thumb": ""},
                          {"rating": "3", "name": "Nobody Known", "mbid": "", "thumb": ""}],
                         [{"rating": "10", "artist_rating": "2", "artist": "Rainbow", "title": "Rising (Deluxe)", "year": 1976, "thumb": ""}])
    people = {"Feeder": [{"id": one, "name": "Feeder"}, {"id": "x", "name": "Coffin Feeder"}],
              "Rainbow": [{"id": two, "name": "Rainbow"}, {"id": three, "name": "Rainbow"}], "Nobody Known": []}
    asked = []
    s.brainz.artists = lambda name: [server.artist_card({"id": a["id"], "name": a["name"]}, set()) for a in people[name]]
    s.brainz.artist_albums = lambda artist_id: asked.append(artist_id) or (
        [{"id": "r1", "title": "Rising", "artist": "Rainbow", "artist_id": artist_id, "year": "1976", "kind": "Album", "cover": ""}]
        if artist_id == three else [{"id": "r2", "title": "Something Else", "artist": "Rainbow", "artist_id": artist_id, "year": "1990", "kind": "Album", "cover": ""}])
    match = lambda rating: client.get(f"/api/plex/artist/{rating}/match").get_json()["id"]
    expect("one artist of that name is taken", match(1) == one)
    expect("the match is kept", [a["id"] for a in client.get("/api/library").get_json()["artists"] if a["name"] == "Feeder"] == [one])
    expect("and counts as in your library", one in s.owned.artists)
    expect("several of that name: the one with your albums", match(2) == three, asked)
    expect("nobody found falls back to a search", match(3) is None)
    s.store.replace_plex([{"rating": "1", "name": "Somebody Else", "mbid": "", "thumb": ""}], [])
    expect("a reused rating doesn't inherit the match", client.get("/api/library").get_json()["artists"][0]["id"] == "")

    # Links to Plex's web app
    s.settings.data["plex"]["url"] = "http://plex.invalid:32400"
    s.plex.state.update(machine="abc123", machine_for="http://plex.invalid:32400")
    url = s.plex.web_url("120025")
    expect("a Plex link opens the item in Plex's web app",
           url == "https://app.plex.tv/desktop/#!/server/abc123/details?key=%2Flibrary%2Fmetadata%2F120025", url)
    expect("no link without an item", s.plex.web_url("") == "")
    s.plex.state["machine_for"] = "http://an-older-address:32400"
    s.plex.identity_failed = time.time()
    expect("no link while the server can't be asked", s.plex.web_url("120025") == "")
    check_sso(app)
    check_csrf(app)


# ---------------------------------------------------------------- Sign in with Pocket ID (du_auth, APP-STANDARD 14)
# Pocket ID itself is a stub: design-uniformity's tools/check_du_auth.py runs du_auth against a fake provider. These
# check Encore's side: sso_subs in auth.json, encore_session set on the callback's redirect, the guard, Unlink,
# the password change and removal, the lockout and sign-out, over LAN http and through the tunnel.

ISSUER = "https://auth.marctew.co.uk"
END = ISSUER + "/api/oidc/end-session"
LAN_CB = "http://192.0.2.71:3346/auth/callback"
TUNNEL_CB = "https://encore.example.com/auth/callback"
SSO_SETTINGS = {"ENCORE_OIDC_ISSUER": ISSUER, "ENCORE_OIDC_CLIENT_ID": "encore", "ENCORE_OIDC_CLIENT_SECRET": "secret",
                "ENCORE_OIDC_REDIRECTS": f"{TUNNEL_CB} {LAN_CB}"}


class StubPocketID:
    """Stands in for Authlib's client: whoever 'signs in' at Pocket ID is self.sub."""

    def __init__(self):
        self.sub, self.fail, self.redirect_uri = None, None, None

    def authorize_redirect(self, redirect_uri):
        from flask import redirect
        self.redirect_uri = redirect_uri
        return redirect(ISSUER + "/authorize?state=s")

    def authorize_access_token(self):
        if self.fail:
            raise self.fail
        return {"userinfo": {"sub": self.sub}}

    def load_server_metadata(self):
        return {"end_session_endpoint": END}


class Way:
    """A browser on one way in: the LAN address over http, or the tunnel (the trusted proxy, HTTPS, the public host)."""

    def __init__(self, app, tunnel=False):
        self.c = app.test_client()
        self.tunnel = tunnel
        if tunnel:
            self.k = {"base_url": "http://127.0.0.1:3346", "environ_base": {"REMOTE_ADDR": "127.0.0.1"},
                      "headers": {"X-Forwarded-Proto": "https", "X-Forwarded-Host": "encore.example.com",
                                  "CF-Connecting-IP": "203.0.113.7"}}
        else:
            self.k = {"base_url": "http://192.0.2.71:3346", "environ_base": {"REMOTE_ADDR": "192.0.2.9"}, "headers": {}}

    def get(self, url):
        return self.c.get(url, **self.k)

    def post(self, url, data=None, csrf=None, json=None, headers=None):
        k = {**self.k, "headers": {**self.k["headers"], **(headers or {})}}
        if json is not None:
            return self.c.post(url, json=json, **{**k, "headers": {**k["headers"], **HEAD}})
        data = dict(data or {})
        if csrf is not None:
            data["csrf_token"] = csrf
        return self.c.post(url, data=data, **k)

    def token(self, page):
        found = re.search(r'name="csrf_token" value="([^"]+)"', self.get(page).get_data(as_text=True))
        return found.group(1) if found else ""

    def password(self, password):
        return self.post("/api/login", json={"password": password})

    def signed_in(self):
        return self.get("/api/queue").status_code == 200


def cookies_set(response):
    return {c.split("=", 1)[0]: c for c in response.headers.getlist("Set-Cookie")}


def check_sso(app):
    from encore import du_auth
    pocket = StubPocketID()
    du_auth._SSO.client = lambda self: pocket
    auth = app.extensions["encore"].auth
    server.TRUSTED_PROXY = "127.0.0.1"
    lan = Way(app)

    # Off: no settings, no password
    page = lan.get("/login")
    expect("SSO off, no password: login page skipped as before", page.status_code == 302)
    expect("SSO off: guard open as before", lan.signed_in())
    settings = lan.get("/settings").get_data(as_text=True)
    expect("SSO off: no Pocket ID card", "data-sso-card" not in settings)

    # On, but no password: Encore stays open, and Pocket ID never signs anyone in
    app.config.update(SSO_SETTINGS)
    expect("no password: login page still skipped (no button)", lan.get("/login").status_code == 302)
    expect("no password: still open", lan.signed_in())
    expect("no password: no Pocket ID card in Settings", "data-sso-card" not in lan.get("/settings").get_data(as_text=True))
    auth.link_sso("sub-marc")
    expect("no password: nothing to link to", auth.sso_subs == [] and not (ROOT / "auth.json").exists())
    with app.test_request_context():
        expect("no password: find is None", server.find("sub-marc") is None)
    response = lan.post("/auth/sso", {"next": "/"}, csrf=lan.token("/settings"))
    pocket.sub = "sub-marc"
    callback = lan.get("/auth/callback?code=c&state=s")
    expect("no password: a Pocket ID answer signs no one in", server.COOKIE not in cookies_set(callback), callback.headers.get("Location"))

    for path in ("/", "/settings", "/about"):
        response = lan.get(path)
        policy, page = response.headers["Content-Security-Policy"], response.get_data(as_text=True)
        inline = re.findall(r"<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>", page, re.S) + [html.unescape(h) for h in re.findall(r'\son[a-z]+="([^"]*)"', page)]
        left_out = [code[:80] for code in inline if base64.b64encode(hashlib.sha256(code.encode()).digest()).decode() not in policy]
        expect(f"{path}: the policy lets every inline script and handler on the page run", inline and not left_out, left_out)

    # A password, and SSO off: the login page as before
    app.config.update({k: "" for k in SSO_SETTINGS})
    lan.post("/api/password", json={"new": "correct horse"})
    lan.post("/logout")
    page = lan.get("/login").get_data(as_text=True)
    expect("SSO off: no button", "Pocket ID" not in page and 'class="btn btn-primary" id="submit"' in page)
    response = lan.post("/auth/sso", {"next": "/"}, csrf=lan.token("/login"))
    expect("SSO off: /auth/sso refuses", response.status_code == 302 and not response.headers["Location"].startswith(ISSUER),
           response.headers.get("Location"))
    lan.password("correct horse")
    expect("SSO off: no card in Settings", "data-sso-card" not in lan.get("/settings").get_data(as_text=True))
    lan.post("/logout")

    # On, with a password
    app.config.update(SSO_SETTINGS)
    page = lan.get("/login").get_data(as_text=True)
    expect("SSO on: the button shows", "Sign in with Pocket ID" in page and 'action="/auth/sso"' in page)
    expect("SSO on: Sign in is btn-ghost", 'class="btn btn-ghost" id="submit"' in page)
    expect("SSO on: button above the password form", page.index("Sign in with Pocket ID") < page.index('id="login"'))
    policy = lan.get("/login").headers.get("Content-Security-Policy", "")
    expect("the policy lets the form reach Pocket ID, and allows no other inline script",
           re.search(r"form-action 'self' https?://", policy) and "script-src 'self' 'sha256-" in policy and "'unsafe-inline'" not in policy.split("style-src")[0], policy)
    expect("/auth/sso/link needs a session", lan.post("/auth/sso/link", {"next": "/settings#sso"}, csrf=lan.token("/login")).status_code == 302
           and auth.sso_subs == [])

    # Link from Settings
    lan.password("correct horse")
    settings = lan.get("/settings").get_data(as_text=True)
    expect("Settings shows the card, not linked", "data-sso-card" in settings and "Link Pocket ID" in settings)
    expect("the card sits under the password card", settings.index('id="password"') < settings.index("data-sso-card"))
    expect("linking needs the CSRF token", lan.post("/auth/sso/link", {"next": "/settings#sso"}).status_code == 403)
    expect("a non-ASCII CSRF token is refused, not a 500",
           lan.post("/auth/sso/link", {"next": "/settings#sso"}, csrf="\u00e9t\u00e9").status_code == 403)
    pocket.sub = "sub-marc"
    response = lan.post("/auth/sso/link", {"next": "/settings#sso"}, csrf=lan.token("/settings"))
    expect("link goes to Pocket ID", response.status_code == 302 and response.headers["Location"].startswith(ISSUER))
    expect("the LAN address calls back to the LAN address", pocket.redirect_uri == LAN_CB, pocket.redirect_uri)
    response = lan.get("/auth/callback?code=c&state=s")
    expect("linked, back to Settings", response.headers.get("Location") == "/settings#sso" and auth.sso_subs == ["sub-marc"],
           (response.headers.get("Location"), auth.sso_subs))
    stored = __import__("json").loads((ROOT / "auth.json").read_text())
    expect("sso_subs kept in auth.json beside the hash", stored.get("sso_subs") == ["sub-marc"] and "hash" in stored)
    settings = lan.get("/settings").get_data(as_text=True)
    expect("Settings says linked, with Unlink", "Linked to Pocket ID." in settings and 'action="/settings/sso/unlink"' in settings
           and "Only sign in with Pocket ID" not in settings)
    expect("Linked. message shown once", "Linked. Next time" in settings and "Linked. Next time" not in lan.get("/settings").get_data(as_text=True))

    # Sign out after linking: through Pocket ID's end-session page
    response = lan.post("/logout")
    where = response.headers.get("Location", "")
    expect("Sign out goes to Pocket ID's end-session page", where.startswith(END + "?") and "post_logout_redirect_uri=http%3A%2F%2F192.0.2.71%3A3346%2Flogin" in where, where)
    expect("Sign out ends Encore's session", not lan.signed_in())

    # Sign in with Pocket ID, on the LAN
    lockout = app.extensions["encore"].lockout
    fails = dict(lockout._failed)
    before = lan.token("/login")
    response = lan.post("/auth/sso", {"next": "/queue"}, csrf=before)
    expect("the button goes to Pocket ID", response.status_code == 302 and response.headers["Location"].startswith(ISSUER))
    response = lan.get("/auth/callback?code=c&state=s")
    made = cookies_set(response)
    session_cookie = made.get(server.COOKIE, "")
    token = session_cookie.split("=", 1)[1].split(";", 1)[0] if session_cookie else ""
    expect("the callback's redirect sets a valid encore_session", response.headers.get("Location") == "/queue" and auth.valid(token),
           response.headers.get("Location"))
    expect("not Secure on the LAN address over http", "Secure" not in session_cookie and "Secure" not in made.get("encore_sso", "x"),
           list(made.values()))
    expect("HttpOnly and Lax", "HttpOnly" in session_cookie and "SameSite=Lax" in session_cookie)
    expect("signed in as Encore's one user", lan.signed_in())
    expect("a fresh CSRF token after signing in", lan.token("/settings") not in ("", before))
    with lan.c.session_transaction(**{k: v for k, v in lan.k.items() if k != "headers"}) as flask_session:
        expect("a fresh Flask session, marked as through Pocket ID", flask_session.get("du_sso_via") is True
               and "du_sso" not in flask_session, dict(flask_session))
    with app.test_request_context():
        expect("find is the owner for a linked sub", server.find("sub-marc") == server.OWNER and server.find("nobody") is None)

    response = lan.post("/api/logout", json={})
    expect("/api/logout gives Pocket ID's end-session URL after a Pocket ID sign-in",
           response.get_json().get("ok") is True and response.get_json().get("go", "").startswith(END + "?"), response.get_json())
    expect("/api/logout ends Encore's session", not lan.signed_in())
    lan.password("correct horse")
    response = lan.post("/api/logout", json={})
    expect("/api/logout after a password sign-in: the login page", response.get_json() == {"ok": True, "go": "/login"}, response.get_json())
    lan.password("correct horse")
    expect("Sign out after a password sign-in: the login page", lan.post("/logout").headers.get("Location") == "/login")

    # Through the tunnel
    tunnel = Way(app, tunnel=True)
    pocket.sub = "sub-marc"
    tunnel.post("/auth/sso", {"next": "/"}, csrf=tunnel.token("/login"))
    expect("the tunnel calls back to the public address", pocket.redirect_uri == TUNNEL_CB, pocket.redirect_uri)
    response = tunnel.get("/auth/callback?code=c&state=s")
    made = cookies_set(response)
    expect("through the tunnel the cookies are Secure", "Secure" in made.get(server.COOKIE, "") and "Secure" in made.get("encore_sso", ""),
           list(made.values()))
    expect("signed in through the tunnel", tunnel.signed_in())

    # A sub nobody has, a refusal, a cancel: no session, and the password lockout untouched
    for name, sub, fail, query in (("an unlinked sub", "sub-stranger", None, "code=c&state=s"),
                                   ("a refused answer", "sub-marc", ValueError("bad signature"), "code=c&state=s"),
                                   ("a cancel", "sub-marc", None, "error=access_denied&state=s")):
        way = Way(app)
        pocket.sub, pocket.fail = sub, fail
        way.post("/auth/sso", {"next": "/"}, csrf=way.token("/login"))
        response = way.get(f"/auth/callback?{query}")
        expect(f"{name}: no session", server.COOKIE not in cookies_set(response) and not way.signed_in(), response.headers.get("Location"))
        expect(f"{name}: the lockout count unchanged", lockout._failed == fails, lockout._failed)
        if sub == "sub-stranger":
            page = way.get("/login").get_data(as_text=True)
            expect("an unlinked sub: the login page says so", "isn&#39;t linked to anyone in Encore yet" in page)
    pocket.fail = None

    # Expired forms and unsafe next
    way = Way(app)
    response = way.post("/auth/sso", {"next": "/"}, csrf="\u00e9t\u00e9")
    expect("a non-ASCII CSRF token gets the form-expired answer", response.status_code == 302
           and "That form had expired" in way.get("/login").get_data(as_text=True))
    expect("no CSRF token, no sign-in", way.post("/auth/sso", {"next": "/"}).headers.get("Location") == "/login")
    for asked in ("/\t/evil.example", "/\n/x", "//evil", "https://evil", "/\\evil"):
        with app.test_request_context():
            expect(f"safe_next({asked!r}) is /", server.safe_next(asked) == "/")
        pocket.sub = "sub-marc"
        way = Way(app)
        way.post("/auth/sso", {"next": asked}, csrf=way.token("/login"))
        expect(f"after Pocket ID, next={asked!r} goes home", way.get("/auth/callback?code=c&state=s").headers.get("Location") == "/")
    page = Way(app).get("/login?next=%2F%09%2Fevil.example").get_data(as_text=True)
    expect("the password form's next is checked by the server too", 'data-next="/"' in page)
    page = Way(app).get("/login?next=%2Fqueue").get_data(as_text=True)
    expect("the password form keeps a good next", 'data-next="/queue"' in page and 'name="next" value="/queue"' in page)

    # Two subjects, then Unlink
    lan = Way(app)
    lan.password("correct horse")
    pocket.sub = "sub-sarah"
    lan.post("/auth/sso/link", {"next": "/settings#sso"}, csrf=lan.token("/settings"))
    lan.get("/auth/callback?code=c&state=s")
    expect("a second account linked", auth.sso_subs == ["sub-marc", "sub-sarah"], auth.sso_subs)
    pocket.sub = "sub-marc"
    lan.post("/auth/sso/link", {"next": "/settings#sso"}, csrf=lan.token("/settings"))
    lan.get("/auth/callback?code=c&state=s")
    expect("linking twice is fine", auth.sso_subs == ["sub-marc", "sub-sarah"], auth.sso_subs)
    for sub in ("sub-marc", "sub-sarah"):
        way = Way(app)
        pocket.sub = sub
        way.post("/auth/sso", {"next": "/"}, csrf=way.token("/login"))
        way.get("/auth/callback?code=c&state=s")
        expect(f"{sub} signs in", way.signed_in())
    expect("Unlink needs the CSRF token", lan.post("/settings/sso/unlink").status_code == 403 and len(auth.sso_subs) == 2)
    response = lan.post("/settings/sso/unlink", csrf=lan.token("/settings"))
    expect("Unlink empties the list", response.status_code == 303 and auth.sso_subs == [], auth.sso_subs)
    way = Way(app)
    pocket.sub = "sub-marc"
    way.post("/auth/sso", {"next": "/"}, csrf=way.token("/login"))
    way.get("/auth/callback?code=c&state=s")
    expect("after Unlink that sub no longer signs in", not way.signed_in())

    # A password change keeps the links and signs Pocket ID sessions out
    auth.link_sso("sub-marc")
    way = Way(app)
    way.post("/auth/sso", {"next": "/"}, csrf=way.token("/login"))
    way.get("/auth/callback?code=c&state=s")
    expect("signed in with Pocket ID before the change", way.signed_in())
    lan.post("/api/password", json={"current": "correct horse", "new": "another pass"})
    expect("Auth.set keeps sso_subs", auth.sso_subs == ["sub-marc"], auth.sso_subs)
    expect("a password change signs out a Pocket ID session", not way.signed_in())
    expect("the one who changed it stays signed in", lan.signed_in())

    # Removing the password (deleting auth.json) forgets the links
    lan.post("/api/password", json={"current": "another pass", "new": ""})
    expect("Auth.clear drops sso_subs with the file", auth.sso_subs == [] and not (ROOT / "auth.json").exists())
    lan.post("/api/password", json={"new": "correct horse"})
    with app.test_request_context():
        expect("a new password starts with nothing linked", auth.sso_subs == [] and server.find("sub-marc") is None)
    lan.post("/api/password", json={"current": "correct horse", "new": ""})

    expect("Flask's session key is private", oct((ROOT / "session-key").stat().st_mode)[-3:] == "600")
    app.config.update({k: "" for k in SSO_SETTINGS})
    server.TRUSTED_PROXY = ""


# ---------------------------------------------------------------- CSRF tokens (the guard, the outside API's session writes)
def check_csrf(app):
    auth = app.extensions["encore"].auth
    one, two = Way(app), Way(app)
    first, again, other = one.token("/settings"), one.token("/settings"), two.token("/settings")
    expect("a signed-out browser gets a CSRF token", bool(first) and len(first) == 32, first)
    expect("it stays the same for that browser", first == again)
    expect("two signed-out browsers get different tokens", first != other)
    expect("the guard takes a browser's own token", one.post("/api/nothing-here", headers={"X-CSRF-Token": first}).status_code != 403)
    expect("the guard refuses another browser's token", one.post("/api/nothing-here", headers={"X-CSRF-Token": other}).status_code == 403)
    expect("the guard refuses no token", one.post("/api/nothing-here").status_code == 403)
    response = one.post("/api/nothing-here", headers={"X-CSRF-Token": "\u00e9t\u00e9"})
    expect("a non-ASCII token at the guard is refused, not a 500", response.status_code == 403, response.status_code)
    response = one.post("/settings/nothing-here", {"csrf_token": "\u00e9t\u00e9"})
    expect("a non-ASCII form token at the guard is refused, not a 500", response.status_code == 403, response.status_code)

    # The outside API's session writes (du_api calls api.csrf_ok)
    one.post("/api/password", json={"new": "correct horse"})
    expect("signed in for the API check", auth.enabled and one.signed_in())
    response = one.post("/api/v1/actions/nothing", headers={"X-CSRF-Token": "\u00e9t\u00e9"})
    expect("a non-ASCII token on an /api/v1/ session write is refused (du_api: 400), not a 500", response.status_code == 400, response.status_code)
    token = one.token("/settings")
    response = one.post("/api/v1/actions/nothing", headers={"X-CSRF-Token": token})
    expect("the session's own token gets past the CSRF check", response.status_code not in (400, 403, 500), response.status_code)
    one.post("/api/password", json={"current": "correct horse", "new": ""})
    expect("password off again", not auth.enabled)


main()
sys.exit(0 if all(results) else 1)
