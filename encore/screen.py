"""The album that just landed, on a Vital Signs screen: its cover, name and artist for a few minutes.

Vital Signs' control API takes the words and the cover's address (its shared/API.md, "Words on a screen") with its control
token, and takes them down again itself.
"""
import logging
from urllib.parse import quote

import requests

from .sources import AGENT, SourceError

MINUTES = 5
TIMEOUT = 8

log = logging.getLogger("encore")


class Screen:
    def __init__(self, settings):
        self.settings, self.problem = settings, ""

    @property
    def connected(self):
        return bool(self.settings.data["screen"]["url"] and self.settings.data["screen"]["token"])

    def ask(self, path, body=None):
        saved = self.settings.data["screen"]
        if not self.connected:
            raise SourceError("Needs Vital Signs' address and control token")
        try:
            # A redirect would take the token with it, so none is followed.
            answer = requests.request("POST" if body else "GET", saved["url"] + "/api/v1/" + path, json=body, timeout=TIMEOUT,
                                      allow_redirects=False, headers={"Authorization": f"Bearer {saved['token']}", "User-Agent": AGENT})
        except requests.RequestException:
            raise SourceError("Can't reach Vital Signs") from None
        if answer.status_code in (401, 403):
            raise SourceError("Vital Signs doesn't know that control token")
        if answer.status_code == 404 and body:
            raise SourceError("Vital Signs no longer has that screen")
        try:
            if answer.status_code == 200 and isinstance(answer.json(), dict):
                return answer.json()
        except ValueError:
            pass
        raise SourceError(f"Vital Signs gave an unexpected answer (HTTP {answer.status_code})")

    def displays(self):
        rows = self.ask("displays").get("displays")
        if not isinstance(rows, list):
            raise SourceError("That address answered, but not as Vital Signs does")
        return [{"ref": str(d["ref"]), "name": str(d.get("name") or d["ref"])} for d in rows if isinstance(d, dict) and d.get("ref")]

    def show(self, title, text, image=""):
        self.ask(f"displays/{quote(self.settings.data['screen']['display'], safe=':')}/override",
                 {"title": title[:200], "text": text[:400], "icon": "music", "minutes": MINUTES,
                  **({"image": image} if image.startswith(("https://", "http://")) else {})})

    def landed(self, job):
        """An album is in the library. A screen that's off or gone never matters to the queue."""
        if not (self.connected and self.settings.data["screen"]["display"]) or job.get("kind") == "video":
            return
        try:
            self.show(job["title"], f"{job['artist']}\nNew in your library", job.get("cover") or "")
            self.problem = ""
        except SourceError as error:
            self.problem = str(error)
            log.warning("New album not shown on the screen: %s", error)
