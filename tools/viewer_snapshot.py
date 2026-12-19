"""Render structures through the app's own viewer page in headless Chromium and save PNGs.

Used to LOOK at what students will see (QA, not part of the app). The page is the bundled
viewer.html, served from a temporary localhost server; structures are passed as text exactly
as the app does.

usage: python tools/viewer_snapshot.py OUT_DIR FILE[:style:color:seed] ...
"""
from __future__ import annotations

import functools
import http.server
import json
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "App" / "Resources" / "viewer"


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(VIEWER))
    handler.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/viewer.html"
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 520, "height": 420})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(url)
        page.wait_for_function("window.__proteinquizLast && window.__proteinquizLast.event === 'ready'", timeout=60000)
        for spec in sys.argv[2:]:
            parts = spec.split(":")
            f = Path(parts[0])
            style = parts[1] if len(parts) > 1 else "cartoon"
            color = parts[2] if len(parts) > 2 else "secondary-structure"
            seed = int(parts[3]) if len(parts) > 3 else None
            opts = {"text": f.read_text(), "format": "sdf" if f.suffix == ".sdf" else "mmcif",
                    "style": style, "color": color, "background": "light", "orientationSeed": seed}
            page.evaluate("window.__proteinquizLast = null")
            page.evaluate(f"ProteinQuiz.show({json.dumps(opts)})")
            page.wait_for_function("window.__proteinquizLast && window.__proteinquizLast.event !== 'ready'", timeout=60000)
            status = page.evaluate("window.__proteinquizLast")
            page.wait_for_timeout(1200)
            png = out / f"{f.stem}_{style}_{color}_{seed}.png"
            page.screenshot(path=str(png))
            print(status["event"], png.name, status.get("message", ""))
        browser.close()
    srv.shutdown()
    for e in errors:
        print("PAGE ERROR:", e[:300])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
