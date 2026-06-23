"""
Detect whether each athlete in a candidates CSV has a LinkedIn profile, WITHOUT
touching LinkedIn directly (LinkedIn's User Agreement prohibits automated access
of any kind, including existence checks). Instead we ask a search provider —
which is allowed to return results — for a `linkedin.com/in/...` URL matching the
athlete, and record the URL + a confidence flag. No LinkedIn page is ever
fetched or parsed.

Providers (pluggable):
  * google   — Google Programmable Search / Custom Search JSON API (default;
               cheapest official option: 100 queries/day free, then $5/1k).
               Needs env GOOGLE_CSE_KEY and GOOGLE_CSE_CX.
  * serper   — Serper.dev Google SERP API. Needs env SERPER_KEY.
  * dry      — no network; logs the query it WOULD run. Use to sanity-check the
               query/matching logic for free before wiring a key.

Usage:
    # free sanity check, no key needed
    python linkedin_finder.py --in candidates_rosters.csv --out candidates_li.csv \
        --provider dry --limit 20

    # real run (Google), resumable — rerun to continue where it left off
    export GOOGLE_CSE_KEY=...   GOOGLE_CSE_CX=...
    python linkedin_finder.py --in candidates_rosters.csv --out candidates_li.csv \
        --provider google --delay 0.3

Adds/fills two columns:
    linkedin_url    best-matching https://www.linkedin.com/in/... (blank if none)
    linkedin_match  high | low | none | error   (name-token confidence)
"""
import argparse
import csv
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen, Request
import json


def load_env(path=".env"):
    """Load KEY=VALUE lines from a .env file next to this script into the
    environment (without overriding anything already set in the shell)."""
    p = Path(__file__).resolve().parent / path
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

LI_PROFILE = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/[^/?#\s\"']+", re.I)


def name_tokens(name: str) -> set[str]:
    """Lowercased alphabetic name tokens, suffixes/initials dropped."""
    drop = {"jr", "sr", "ii", "iii", "iv", "v"}
    toks = re.findall(r"[a-z]+", name.lower())
    return {t for t in toks if len(t) > 1 and t not in drop}


def score_match(name: str, url: str, snippet: str) -> str:
    """Confidence that a result belongs to this athlete, from name overlap
    between the athlete and the profile slug/snippet. Conservative: a result
    only counts as 'high' if first AND last name appear."""
    want = name_tokens(name)
    if not want:
        return "none"
    hay = f"{url} {snippet}".lower()
    hit = {t for t in want if t in hay}
    if len(hit) >= 2 and len(hit) >= len(want) - 0:  # all (>=2) tokens present
        return "high"
    if hit:
        return "low"
    return "none"


def build_query(row: dict) -> str:
    school = row.get("school", "")
    return f'"{row["name"]}" {school} site:linkedin.com/in'


# --- providers ---------------------------------------------------------------

def search_google(query: str) -> list[dict]:
    key, cx = os.environ.get("GOOGLE_CSE_KEY"), os.environ.get("GOOGLE_CSE_CX")
    if not key or not cx:
        sys.exit("google provider needs GOOGLE_CSE_KEY and GOOGLE_CSE_CX env vars.")
    url = "https://www.googleapis.com/customsearch/v1?" + urlencode(
        {"key": key, "cx": cx, "q": query, "num": 5})
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=15) as r:
        data = json.load(r)
    return [{"link": it.get("link", ""), "snippet": it.get("snippet", "")}
            for it in data.get("items", [])]


def search_serper(query: str) -> list[dict]:
    key = os.environ.get("SERPER_KEY")
    if not key:
        sys.exit("serper provider needs SERPER_KEY env var.")
    body = json.dumps({"q": query, "num": 5}).encode()
    req = Request("https://google.serper.dev/search", data=body,
                  headers={"X-API-KEY": key, "Content-Type": "application/json"})
    with urlopen(req, timeout=15) as r:
        data = json.load(r)
    return [{"link": it.get("link", ""), "snippet": it.get("snippet", "")}
            for it in data.get("organic", [])]


def search_dry(query: str) -> list[dict]:
    print(f"    [dry] would search: {query}")
    return []


PROVIDERS = {"google": search_google, "serper": search_serper, "dry": search_dry}


def find_profile(row: dict, provider) -> tuple[str, str]:
    """Return (linkedin_url, match_flag) for one athlete."""
    try:
        results = provider(build_query(row))
    except Exception as e:
        print(f"    ERROR {row['name']}: {e}")
        return "", "error"

    best_url, best_flag = "", "none"
    rank = {"none": 0, "low": 1, "high": 2}
    for res in results:
        m = LI_PROFILE.search(res["link"])
        if not m:
            continue
        flag = score_match(row["name"], m.group(0), res["snippet"])
        if rank[flag] > rank[best_flag]:
            best_url, best_flag = m.group(0), flag
            if flag == "high":
                break
    return best_url, best_flag


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--provider", choices=PROVIDERS, default="google")
    ap.add_argument("--delay", type=float, default=0.3,
                    help="Seconds between search calls")
    ap.add_argument("--limit", type=int, default=0,
                    help="Stop after N lookups this run (0 = all). Handy for the "
                         "free 100/day Google tier.")
    ap.add_argument("--links-out", default=None,
                    help="Also write just the found LinkedIn URLs (one per line) "
                         "to this text file, updated as the run progresses.")
    args = ap.parse_args()

    load_env()  # pull GOOGLE_CSE_KEY / GOOGLE_CSE_CX from .env if present

    with open(args.inp, newline="") as f:
        rows = list(csv.DictReader(f))
    fieldnames = list(rows[0].keys())
    for col in ("linkedin_url", "linkedin_match"):
        if col not in fieldnames:
            fieldnames.append(col)

    # Resume: carry over already-resolved rows from a prior run's output.
    done: dict[str, dict] = {}
    if os.path.exists(args.out):
        with open(args.out, newline="") as f:
            for r in csv.DictReader(f):
                if r.get("linkedin_match"):
                    done[(r["name"], r["school"], r["sport"])] = r
        print(f"Resuming: {len(done)} rows already resolved in {args.out}")

    provider = PROVIDERS[args.provider]
    def write_out():
        # Atomic-ish: write to a temp file then replace, so a kill mid-write
        # can't corrupt the existing results.
        tmp = args.out + ".tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            for row in rows:
                w.writerow({k: row.get(k, "") for k in fieldnames})
        os.replace(tmp, args.out)

        if args.links_out:
            ltmp = args.links_out + ".tmp"
            with open(ltmp, "w") as f:
                for row in rows:
                    url = row.get("linkedin_url", "")
                    if url:
                        f.write(url + "\n")
            os.replace(ltmp, args.links_out)

    looked_up = 0
    try:
        for row in rows:
            key = (row["name"], row.get("school", ""), row.get("sport", ""))
            prior = done.get(key)
            if prior and prior.get("linkedin_match") not in ("", "error", None):
                row["linkedin_url"] = prior.get("linkedin_url", "")
                row["linkedin_match"] = prior.get("linkedin_match", "")
                continue
            if args.limit and looked_up >= args.limit:
                row.setdefault("linkedin_url", "")
                row.setdefault("linkedin_match", "")
                continue

            url, flag = find_profile(row, provider)
            row["linkedin_url"], row["linkedin_match"] = url, flag
            looked_up += 1
            mark = {"high": "✓", "low": "?", "none": "·", "error": "!"}[flag]
            print(f"  {mark} {row['name']:24s} {row.get('school',''):16s} {url}")
            # Persist every 25 lookups so a stop/crash never loses spent calls.
            if looked_up % 25 == 0:
                write_out()
            time.sleep(args.delay)
    except KeyboardInterrupt:
        print("\nInterrupted — saving progress so far...")
    finally:
        write_out()

    found = sum(1 for r in rows if r.get("linkedin_match") == "high")
    maybe = sum(1 for r in rows if r.get("linkedin_match") == "low")
    print(f"\nLooked up {looked_up} this run. "
          f"High-confidence matches: {found}, low: {maybe}. Wrote {args.out}")


if __name__ == "__main__":
    main()
