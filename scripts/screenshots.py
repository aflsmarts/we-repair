"""Capture screenshots of every page (used for the README / walkthrough).

    python -m werepair --demo --server-only --port 8765 --token dev   # in another terminal
    python scripts/screenshots.py --url http://127.0.0.1:8765 --out docs/screenshots

Requires Playwright (``pip install playwright && playwright install chromium``) or an installed
Chrome, passed with ``--chrome``.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGES = [("dashboard", "#/"), ("scan", "#/scan"), ("issues", "#/issues"), ("monitor", "#/monitor"),
         ("assistant", "#/assistant"), ("reports", "#/reports"), ("settings", "#/settings")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8765")
    ap.add_argument("--out", default="docs/screenshots")
    ap.add_argument("--chrome", default=None, help="path to a Chrome/Chromium executable")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=820)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome) if args.chrome else p.chromium.launch()
        for scheme in ("light", "dark"):
            page = browser.new_page(viewport={"width": args.width, "height": args.height}, color_scheme=scheme)
            errors: list[str] = []
            page.on("pageerror", lambda e, errs=errors: errs.append(str(e)))
            for name, frag in PAGES if scheme == "light" else PAGES[:3]:
                page.goto(f"{args.url}/{frag}")
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(2500 if name == "monitor" else 700)
                if name == "issues":
                    page.locator('article button[aria-expanded="false"]').first.click()
                    page.wait_for_timeout(300)
                page.screenshot(path=str(out / f"{name}-{scheme}.png"))
            if errors:
                raise SystemExit(f"Page errors: {errors}")
        browser.close()
    print(f"Saved screenshots to {out}")


if __name__ == "__main__":
    main()
