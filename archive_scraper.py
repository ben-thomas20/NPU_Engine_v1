"""
Scrape RECENT-GRAD athletes (already graduated, entering the workforce) from
archived roster snapshots in the Internet Archive's Wayback Machine.

Why archives: a live roster only lists current students, whose graduation years
are still 2+ years out. The people who graduated in 2026 were SENIORS on the
2025-26 roster; 2025 grads were seniors on the 2024-25 roster. Those old roster
pages are the same SIDearm HTML that roster_scraper.parse_roster already reads —
so we fetch the archived snapshot for the right season and keep the seniors.

Grad-year target G  ->  season (G-1)/G  ->  snapshot from fall (G-1).
Seniors (Sr./Gr./5th) on that snapshot graduated in spring G.

Compliance: only public Internet Archive pages are fetched (never LinkedIn).
Be gentle — archive.org rate-limits aggressively (HTTP 429); we back off.

Usage:
    python archive_scraper.py --schools schools.json --out candidates_2026.csv \
        --grad-years 2026 --delay 3
    python archive_scraper.py --schools schools.json --out candidates_recent.csv \
        --grad-years 2025 2026
"""
import argparse
import csv
import json
import sys
import time
from datetime import datetime

import requests

from roster_scraper import parse_roster

UA = "Mozilla/5.0 (compatible; roster-archive-research/1.0)"
GRAD_CLASSES = {"Sr.", "Gr.", "5th"}  # the cohort that graduates that season

# Which part of the academic year a sport's roster is most complete.
SPORT_SEASON = {
    "football": "fall", "field-hockey": "fall",
    "mens-soccer": "fall", "womens-soccer": "fall",
    "womens-volleyball": "fall", "mens-cross-country": "fall",
    "mens-basketball": "winter", "womens-basketball": "winter",
    "wrestling": "winter",
    "baseball": "spring", "softball": "spring",
    "mens-lacrosse": "spring", "womens-lacrosse": "spring",
    "mens-rowing": "spring", "womens-rowing": "spring",
    "lightweight-rowing": "spring", "track-and-field": "spring",
}
SEASON_TARGET_MONTH = {"fall": 11, "winter": 1, "spring": 3}

_session = requests.Session()
_session.headers.update({"User-Agent": UA})
_last_call = [0.0]


def _polite_get(url, min_gap, tries=4):
    """GET with a minimum gap between archive.org calls + backoff on 429/non-200."""
    for i in range(tries):
        wait = min_gap - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()
        try:
            r = _session.get(url, timeout=45)
        except requests.RequestException:
            time.sleep(min_gap * (i + 2))
            continue
        if r.status_code == 200:
            return r
        # 429 / 503 etc -> back off and retry
        time.sleep(min_gap * (i + 2))
    return None


def find_snapshot(page_url, grad_year, season, min_gap):
    """Return the Wayback timestamp closest to the sport's mid-season for the
    season that graduates in `grad_year`, or None."""
    start_year = grad_year - 1
    frm = f"{start_year}0801"
    to = f"{grad_year}0630"
    cdx = (f"http://web.archive.org/cdx/search/cdx?url={page_url}"
           f"&from={frm}&to={to}&output=json&filter=statuscode:200"
           f"&collapse=timestamp:8&fl=timestamp")
    r = _polite_get(cdx, min_gap)
    if not r:
        return None
    try:
        data = r.json()
    except ValueError:
        return None
    stamps = [row[0] for row in data[1:]]
    if not stamps:
        return None
    tgt_month = SEASON_TARGET_MONTH[season]
    tgt_year = start_year if season == "fall" else grad_year
    target = datetime(tgt_year, tgt_month, 15)

    def dist(ts):
        return abs((datetime.strptime(ts[:8], "%Y%m%d") - target).days)

    return min(stamps, key=dist)


def archived_html(page_url, ts, min_gap):
    # `id_` returns the raw archived response without the Wayback toolbar.
    r = _polite_get(f"http://web.archive.org/web/{ts}id_/{page_url}", min_gap)
    return r.text if r else None


def scrape(cfg, grad_years, min_gap, writer_cb):
    rows = []
    for school in cfg["schools"]:
        base = school["base_url"].rstrip("/")
        name = school["name"]
        print(f"\n[{name}]")
        for sport in school["sports"]:
            slug = sport["slug"]
            display = sport.get("display", slug)
            season = SPORT_SEASON.get(slug, "fall")
            page_url = f"{base}/sports/{slug}/roster"
            for g in grad_years:
                ts = find_snapshot(page_url, g, season, min_gap)
                if not ts:
                    print(f"  {display:24s} {g}  no snapshot")
                    continue
                html = archived_html(page_url, ts, min_gap)
                if not html:
                    print(f"  {display:24s} {g}  fetch failed")
                    continue
                players = parse_roster(html, slug)
                grads = [p for p in players if p["class_year"] in GRAD_CLASSES]
                snap = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
                print(f"  {display:24s} {g}  snap {snap}  "
                      f"{len(players):3d} on roster, {len(grads):3d} grads")
                for p in grads:
                    notes = f"{display} {p['class_year']} {p['position']}".strip()
                    if p["hometown"]:
                        notes += f" | from {p['hometown']}"
                    notes += f" | {g} grad (via {snap} archive)"
                    rows.append({
                        "name": p["name"], "linkedin_url": "", "school": name,
                        "sport": display, "grad_year": g, "current_company": "",
                        "current_title": "", "location": "", "notes": notes,
                    })
                writer_cb(rows)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--schools", required=True)
    ap.add_argument("--out", default="candidates_recent.csv")
    ap.add_argument("--grad-years", nargs="+", type=int, default=[2026],
                    help="Graduation years to target (default: 2026)")
    ap.add_argument("--delay", type=float, default=3.0,
                    help="Min seconds between archive.org calls (be gentle)")
    args = ap.parse_args()

    with open(args.schools) as f:
        cfg = json.load(f)

    fieldnames = ["name", "linkedin_url", "school", "sport", "grad_year",
                  "current_company", "current_title", "location", "notes"]
    seen = set()

    def write_out(rows):
        tmp = args.out + ".tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            for r in rows:
                key = (r["name"], r["school"], r["sport"], r["grad_year"])
                if key in seen:
                    continue
                w.writerow(r)
        import os
        os.replace(tmp, args.out)

    rows = scrape(cfg, args.grad_years, args.delay, write_out)

    # final dedupe pass for the printed summary
    uniq, seen2 = [], set()
    for r in rows:
        k = (r["name"], r["school"], r["sport"], r["grad_year"])
        if k in seen2:
            continue
        seen2.add(k)
        uniq.append(r)
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(uniq)

    print(f"\nWrote {len(uniq)} recent-grad candidates -> {args.out}")
    by = {}
    for r in uniq:
        by[r["grad_year"]] = by.get(r["grad_year"], 0) + 1
    for y, n in sorted(by.items()):
        print(f"  {y}: {n}")


if __name__ == "__main__":
    main()
