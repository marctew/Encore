"""What you own on vinyl, read from Groove Box's `records` feed (its docs/API.md) with a read token.

Discogs and MusicBrainz share no ids, so albums match on artist and title, as Plex's do. The last list read is kept in the
database, so a restart, or Groove Box being off, doesn't lose the badges.
"""
import json
import logging
import threading
import time

import requests

from .engine import album_key
from .filing import norm
from .sources import ADDRESS, AGENT, SourceError

EVERY = 900                                       # Groove Box says its feed is worth reading this often
PAGES = 100                                       # of 500: a stop for a server that never ends its list
TIMEOUT = 15
VARIOUS = {"various", "various artists", "va"}    # Discogs says Various, MusicBrainz Various Artists

log = logging.getLogger("encore")


def artist_key(name):
    key = norm(name)
    return "various" if key in VARIOUS else key


class Vinyl:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store
        self.problem = ""
        self.wake = threading.Event()
        self.lock = threading.Lock()
        try:
            self.keep(json.loads(store.fact("vinyl") or "{}"))
        except ValueError:
            self.keep({})

    def keep(self, saved):
        """The list as find() wants it. One read for another address is no use any more."""
        if saved.get("from") != self.address:
            saved = {}
        found = {}
        for artist, title, url in saved.get("records", []):
            found.setdefault((artist_key(artist), album_key(title)), url)
        self.found, self.count, self.at = found, len(saved.get("records", [])), saved.get("at", 0)

    @property
    def address(self):
        return self.settings.data["vinyl"]["url"]

    @property
    def ready(self):
        return bool(self.address and self.settings.data["vinyl"]["token"])

    def find(self, album):
        """The record's page in Groove Box, or ""."""
        return self.found.get((artist_key(album["artist"]), album_key(album["title"])), "")

    def state(self):
        return {"records": self.count, "read_at": self.at, "problem": self.problem}

    def changed(self):
        """Settings were saved: forget another server's list, and read the new one straight away."""
        self.problem = ""
        self.keep(json.loads(self.store.fact("vinyl") or "{}"))
        self.wake.set()

    def page(self, address, token, cursor):
        try:
            # No redirects: the token must not follow one to another server.
            answer = requests.get(f"{address}/api/v1/feeds/records", params={"limit": 500, **({"cursor": cursor} if cursor else {})},
                                  headers={"Authorization": f"Bearer {token}", "User-Agent": AGENT}, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as error:
            raise SourceError(f"Can't reach Groove Box ({type(error).__name__})")
        if answer.status_code == 401:
            raise SourceError("Groove Box doesn't know that token. Make a read token in its Settings, under API tokens")
        if answer.status_code == 404:
            raise SourceError("There's no list of records at that address. Check it, and that Groove Box is 0.2 or later")
        try:
            data = answer.json() if answer.status_code == 200 else None
            return [(str(i["artist"]), str(i["title"]), str(i.get("url") or "")) for i in data["items"]], data.get("next_cursor")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise SourceError(f"Groove Box answered HTTP {answer.status_code}, without a list of records")

    def read(self):
        """The whole list, or a SourceError and the list stays as it was."""
        with self.lock:
            address, token = self.address, self.settings.data["vinyl"]["token"]
            try:
                records, cursor = [], None
                for _ in range(PAGES):
                    items, cursor = self.page(address, token, cursor)
                    records += items
                    if not cursor:
                        break
            except SourceError as error:
                if address == self.address:
                    self.problem = str(error)
                raise
            if address != self.address:
                return                             # Settings changed meanwhile, and that woke the next read
            # Its link goes on the page, so it has to be one: nothing but http(s), else Groove Box's own address.
            saved = {"from": address, "at": time.time(),
                     "records": [(artist, title, url if ADDRESS.match(url) else address) for artist, title, url in records]}
            self.store.set_fact("vinyl", json.dumps(saved))
            self.keep(saved)
            self.problem = ""

    def rhythm(self):
        while True:
            self.wake.clear()
            if self.ready:
                try:
                    self.read()
                except SourceError as error:
                    log.warning("Groove Box: %s", error)
                except Exception:
                    log.exception("Reading Groove Box failed")
            self.wake.wait(EVERY)
