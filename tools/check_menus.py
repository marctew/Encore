"""Checks that every menu is Design Uniformity's (DESIGN-SPEC 7.8): its confirm.js opens, places and closes them."""
import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "encore"
results = []


def expect(name, ok, detail=""):
    print("PASS" if ok else "FAIL", "|", name, "|", detail)
    results.append(bool(ok))


script = (APP / "static/encore.js").read_text(encoding="utf-8")
base = (APP / "templates/base.html").read_text(encoding="utf-8")
menus = re.findall(r"class: 'menu-wrap'[^}]*}", script)
expect("menus take data-du-menu", menus and all("data-du-menu" in m for m in menus), len(menus))
expect("nothing else opens or shuts them", "details.menu-wrap" not in script)
expect("confirm.js is on every page once", base.count("design/confirm.js'") == 1)
expect("confirm.js looks after menus", "data-du-menu" in (APP / "static/design/confirm.js").read_text(encoding="utf-8"))
expect("counts are the design's", "du-nav-count" in base and "stuck" not in (APP / "static/encore.css").read_text(encoding="utf-8"))
sys.exit(0 if all(results) else 1)
