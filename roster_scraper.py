"""
Roster scraper for NYC-area college athletic sites.

Most NCAA schools run on the SIDearm Sports platform with a consistent URL
pattern: {base_url}/sports/{sport_slug}/roster. Each player card includes
position, academic year (Fr./So./Jr./Sr./Gr.), and hometown — enough to filter
to upperclassmen and produce a candidates.csv that feeds straight into
generate_outreach.py.

Usage:
    python roster_scraper.py --schools schools.json --out candidates_rosters.csv
    python roster_scraper.py --schools schools.json --out candidates.csv \
        --classes Jr Sr Gr --season-year 2026

Output schema matches candidates_sample.csv:
    name,linkedin_url,school,sport,grad_year,current_company,current_title,location,notes

linkedin_url / current_company / current_title / location are left blank
(you fill those in via LinkedIn lookup or Apollo enrichment afterwards).
"""
import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup


CLASS_YEARS = {"Fr.", "So.", "Jr.", "Sr.", "Gr.", "5th"}
UPPER = {"Jr.", "Sr.", "Gr.", "5th"}

# Maps the many ways a class year is written (old + new SIDearm templates,
# full words, redshirt prefixes) onto the canonical CLASS_YEARS tokens.
YEAR_TOKENS = {
    "fr": "Fr.", "fr.": "Fr.", "freshman": "Fr.",
    "so": "So.", "so.": "So.", "sophomore": "So.",
    "jr": "Jr.", "jr.": "Jr.", "junior": "Jr.",
    "sr": "Sr.", "sr.": "Sr.", "senior": "Sr.",
    "gr": "Gr.", "gr.": "Gr.", "grad": "Gr.", "graduate": "Gr.",
    "5th": "5th",
}


def normalize_year(raw: str) -> str | None:
    """Map a raw class-year cell ('Gr.', 'R-Jr.', 'Senior', '5th') to a
    canonical CLASS_YEARS token, or None if it isn't a class year."""
    if not raw:
        return None
    # Drop redshirt markers: "R-Jr.", "RS Jr.", "R Jr.", "RS-So."
    s = re.sub(r"^(R-|RS-|RS\s+|R\s+)", "", raw.strip(), flags=re.I).strip()
    key = s.lower()
    if key in YEAR_TOKENS:
        return YEAR_TOKENS[key]
    first = key.split()[0] if key.split() else ""
    return YEAR_TOKENS.get(first)

# How many years until graduation, given current academic year.
# Senior on a 2026 roster (Fall 2026 season) graduates Spring 2027.
GRAD_OFFSET = {"Fr.": 4, "So.": 3, "Jr.": 2, "Sr.": 1, "Gr.": 1, "5th": 1}

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


def fetch(url: str) -> str:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=15)
    resp.raise_for_status()
    return resp.text


def parse_roster(html: str, sport_slug: str) -> list[dict]:
    """Extract player records from a SIDearm roster page.

    SIDearm runs two roster templates in the wild:
      * the older card template, with inline "Academic Year" / "Hometown"
        label text (parsed by _parse_cards), and
      * the newer responsive-table template, where each player is a <table>
        row with Yr./Pos./"Hometown / High School" columns (_parse_table).
    We try cards first (cheap, unchanged behaviour) and fall back to the
    table parser only when cards find nothing.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Player profile links match /sports/{sport}/roster/{slug}/{id}
    href_pat = re.compile(
        rf"/sports/{re.escape(sport_slug)}/roster/[^/]+/\d+$"
    )

    players = _parse_cards(soup, href_pat, sport_slug)
    if players:
        return players
    players = _parse_table(soup, href_pat, sport_slug)
    if players:
        return players
    return _parse_card_classes(soup, href_pat, sport_slug)


def _parse_cards(soup, href_pat, sport_slug: str) -> list[dict]:
    """Old SIDearm template: anchor + nearby 'Academic Year'/'Hometown' text."""
    seen_urls: set[str] = set()
    players: list[dict] = []

    for a in soup.find_all("a", href=href_pat):
        href = a["href"]
        if href in seen_urls:
            continue

        name = a.get_text(strip=True)
        # Skip "Full Bio for X" links and the duplicate card-view jersey links.
        if not name or name.startswith("Full Bio") or name.startswith("Jersey"):
            continue
        # Skip if the link text is just the jersey number + name garbled together
        if name.startswith("Jersey Number") or len(name) > 60:
            continue

        # Walk up to find a container with the player metadata.
        container = a
        text = ""
        for _ in range(6):
            container = container.parent
            if container is None:
                break
            text = container.get_text(" ", strip=True)
            if "Academic Year" in text and "Hometown" in text:
                break
        else:
            continue
        if not container or "Academic Year" not in text:
            continue

        pos_m = re.search(r"Position\s+([A-Za-z/]+)", text)
        year_m = re.search(r"Academic Year\s+(Fr\.|So\.|Jr\.|Sr\.|Gr\.|5th)", text)
        # "Hometown City, ST" — stop at "Last School" or end of line.
        home_m = re.search(
            r"Hometown\s+(.+?)(?:\s*Last School|\s*Full Bio|\s*Expand|$)",
            text,
        )

        if not year_m:
            continue

        seen_urls.add(href)
        players.append({
            "name": name,
            "sport_slug": sport_slug,
            "position": pos_m.group(1) if pos_m else "",
            "class_year": year_m.group(1),
            "hometown": (home_m.group(1).strip() if home_m else "")[:80],
            "profile_url": href,
        })

    return players


def _parse_table(soup, href_pat, sport_slug: str) -> list[dict]:
    """New SIDearm template: each player is a row in a roster <table> with
    columns Name / Yr. / Pos. / 'Hometown / High School'."""
    seen: set[str] = set()
    players: list[dict] = []

    for table in soup.find_all("table"):
        # Header cells come from <thead> (fall back to the first row).
        head = table.find("thead")
        header_cells = (head.find_all(["th", "td"]) if head
                        else (table.find("tr").find_all(["th", "td"])
                              if table.find("tr") else []))
        headers = [c.get_text(" ", strip=True).lower() for c in header_cells]

        def col(match):
            for i, h in enumerate(headers):
                if match(h):
                    return i
            return None

        name_i = col(lambda h: h == "name")
        year_i = col(lambda h: h in ("yr.", "yr", "cl.", "cl", "class", "year"))
        if name_i is None or year_i is None:
            continue  # not a roster table
        pos_i = col(lambda h: h.startswith("pos"))
        home_i = col(lambda h: "hometown" in h)

        body = table.find("tbody") or table
        for tr in body.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            if len(cells) <= max(name_i, year_i):
                continue

            name_cell = cells[name_i]
            a = name_cell.find("a", href=href_pat)
            href = a["href"] if a else ""
            name = (a.get_text(strip=True) if a
                    else name_cell.get_text(" ", strip=True)).strip()
            if not name or name.startswith("Full Bio"):
                continue

            year = normalize_year(cells[year_i].get_text(" ", strip=True))
            if not year:
                continue

            key = href or name
            if key in seen:
                continue
            seen.add(key)

            position = (cells[pos_i].get_text(" ", strip=True)
                        if pos_i is not None and pos_i < len(cells) else "")
            # "Hometown / High School" — keep the hometown half.
            hometown = ""
            if home_i is not None and home_i < len(cells):
                hometown = cells[home_i].get_text(" ", strip=True).split(" / ")[0].strip()

            players.append({
                "name": name,
                "sport_slug": sport_slug,
                "position": position,
                "class_year": year,
                "hometown": hometown[:80],
                "profile_url": href,
            })

    return players


def _parse_card_classes(soup, href_pat, sport_slug: str) -> list[dict]:
    """Newer SIDearm card template: no label text or table, player metadata
    lives in semantic spans (sidearm-roster-player-academic-year / -hometown
    / -position) inside each player card."""
    seen: set[str] = set()
    players: list[dict] = []

    for a in soup.find_all("a", href=href_pat):
        href = a["href"]
        if href in seen:
            continue
        name = a.get_text(strip=True)
        if not name or name.startswith("Full Bio") or len(name) > 60:
            continue

        # Climb to this player's card root so metadata lookups stay scoped to
        # the single player (not the container holding every card).
        card = a
        for _ in range(10):
            card = card.parent
            if card is None:
                break
            if "sidearm-roster-player" in (card.get("class") or []):
                break
        if card is None:
            continue

        yr_el = card.find(class_=re.compile(r"sidearm-roster-player-academic-year"))
        year = normalize_year(yr_el.get_text(" ", strip=True)) if yr_el else None
        if not year:
            continue

        home_el = card.find(class_=re.compile(r"sidearm-roster-player-hometown"))
        hometown = home_el.get_text(" ", strip=True) if home_el else ""
        pos_el = card.find(class_=re.compile(r"sidearm-roster-player-position-long-short"))
        position = pos_el.get_text(" ", strip=True) if pos_el else ""

        seen.add(href)
        players.append({
            "name": name,
            "sport_slug": sport_slug,
            "position": position,
            "class_year": year,
            "hometown": hometown[:80],
            "profile_url": href,
        })

    return players


def compute_grad_year(class_year: str, season_year: int) -> int | None:
    offset = GRAD_OFFSET.get(class_year)
    if offset is None:
        return None
    return season_year + offset


def scrape_school(school: dict, season_year: int, classes: set[str], delay: float) -> list[dict]:
    base = school["base_url"].rstrip("/")
    school_name = school["name"]
    results = []
    for sport in school["sports"]:
        slug = sport["slug"]
        display = sport.get("display", slug)
        url = f"{base}/sports/{slug}/roster"
        print(f"  {school_name} / {display:<26} {url}", end=" ", flush=True)
        try:
            html = fetch(url)
            roster = parse_roster(html, slug)
        except Exception as e:
            print(f"FAIL: {e}")
            continue

        kept = [p for p in roster if p["class_year"] in classes]
        print(f"-> {len(roster):3d} total, {len(kept):3d} upperclassmen")

        for p in kept:
            grad_year = compute_grad_year(p["class_year"], season_year)
            notes = f"{display} {p['class_year']} {p['position']}".strip()
            if p["hometown"]:
                notes += f" | from {p['hometown']}"
            results.append({
                "name":            p["name"],
                "linkedin_url":    "",
                "school":          school_name,
                "sport":           display,
                "grad_year":       grad_year or "",
                "current_company": "",
                "current_title":   "",
                "location":        "",
                "notes":           notes,
            })

        time.sleep(delay)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--schools", required=True, help="schools.json config")
    ap.add_argument("--out", default="candidates_rosters.csv")
    ap.add_argument("--classes", nargs="+", default=["Jr.", "Sr.", "Gr.", "5th"],
                    choices=sorted(CLASS_YEARS),
                    help="Academic years to include (default: upperclassmen)")
    ap.add_argument("--season-year", type=int, default=2026,
                    help="Roster season year — used to compute grad_year. "
                         "Default 2026 (Fall 2026 / 2026-27 season).")
    ap.add_argument("--delay", type=float, default=0.5,
                    help="Seconds to sleep between roster requests (be polite)")
    args = ap.parse_args()

    with open(args.schools) as f:
        cfg = json.load(f)

    classes = set(args.classes)
    all_rows: list[dict] = []
    for school in cfg["schools"]:
        print(f"\n[{school['name']}]")
        all_rows.extend(scrape_school(school, args.season_year, classes, args.delay))

    if not all_rows:
        sys.exit("\nNo rows scraped.")

    fieldnames = ["name", "linkedin_url", "school", "sport", "grad_year",
                  "current_company", "current_title", "location", "notes"]
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(all_rows)

    print(f"\nWrote {len(all_rows)} candidates -> {args.out}")
    # Quick summary
    by_school: dict[str, int] = {}
    for r in all_rows:
        by_school[r["school"]] = by_school.get(r["school"], 0) + 1
    for s, n in sorted(by_school.items(), key=lambda x: -x[1]):
        print(f"  {s:30s} {n:4d}")


if __name__ == "__main__":
    main()
