"""Take the dashboard screenshots in docs/img.

Start the dashboard first, then point this script at it:

    perf dashboard --headless --port 8501
    pip install playwright
    python scripts/screenshots.py --url http://localhost:8501

It drives an installed Edge or Chrome (--channel), so Playwright does not
need to download a browser. Each page is captured at its full height, in
light mode, and the pages listed in DARK again in dark mode.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGES = {
    "overview": "",
    "trends": "trends?kpi={kpi}",
    "drill-down": "drill-down?kpi={kpi}",
    "impact": "impact",
    "feedback": "feedback",
    "quality": "quality",
    "kpi-dictionary": "kpis",
}
DARK = ("overview", "impact")
WIDTH = 1400

# Streamlit is done when the page has its title, the "Running..." status
# widget is gone and every chart has drawn its SVG or canvas.
READY = """() => {
  if (!document.querySelector('[data-testid="stMain"] h1')) return false;
  if (document.querySelector('[data-testid="stStatusWidget"]')) return false;
  if (document.querySelector('[data-testid="stSkeleton"]')) return false;
  const charts = [...document.querySelectorAll('[data-testid="stVegaLiteChart"]')];
  return charts.every(c => c.querySelector('svg, canvas'));
}"""
MAIN_HEIGHT = """() => {
  const block = document.querySelector('[data-testid="stMainBlockContainer"]');
  const main = document.querySelector('[data-testid="stMain"]');
  return Math.max(block ? block.scrollHeight : 0, main ? main.scrollHeight : 0);
}"""


def capture(page, url: str, path: Path | None) -> None:
    page.set_viewport_size({"width": WIDTH, "height": 900})
    page.goto(url)
    page.wait_for_selector('[data-testid="stMain"] h1', timeout=120_000)
    page.wait_for_function(READY, timeout=120_000)
    # Check again after a pause: a rerun can start just after the first pass.
    page.wait_for_timeout(1500)
    page.wait_for_function(READY, timeout=120_000)
    # The app scrolls inside its main pane, not the window, so a full-page
    # screenshot would stop at the fold: grow the window to the pane instead.
    height = min(int(page.evaluate(MAIN_HEIGHT)) + 40, 8000)
    page.set_viewport_size({"width": WIDTH, "height": height})
    page.wait_for_timeout(800)
    if path is not None:
        page.screenshot(path=str(path))
        print(f"wrote {path} ({height}px tall)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://localhost:8501")
    ap.add_argument("--out", type=Path, default=Path("docs/img"))
    ap.add_argument("--channel", default="msedge", help="msedge or chrome")
    ap.add_argument("--only", nargs="*", help="page names to capture (default: all)")
    ap.add_argument(
        "--kpi",
        default="requests_closed_30d",
        help="KPI shown on the trends and drill-down pages (default: the demo's 30-day closure)",
    )
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    wanted = args.only or list(PAGES)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel)
        for mode in ("light", "dark"):
            page = browser.new_page(color_scheme=mode)
            # Streamlit loads some components on first use: load once before capturing.
            capture(page, args.url, None)
            for name in wanted:
                if mode == "dark" and name not in DARK:
                    continue
                url = f"{args.url.rstrip('/')}/{PAGES[name].format(kpi=args.kpi)}"
                capture(page, url, args.out / f"{name}-{mode}.png")
            page.close()
        browser.close()


if __name__ == "__main__":
    main()
