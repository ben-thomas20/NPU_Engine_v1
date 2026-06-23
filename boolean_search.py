"""
Boolean LinkedIn sourcing via Serper (Google SERP API).

Unlike linkedin_finder.py (which verifies a SPECIFIC named athlete), this is a
DISCOVERY tool: you give it a Google boolean query — e.g. for "former athletes
who are now Account Executives with 3+ years in SaaS" — and it paginates the
search results and harvests the matching LinkedIn profiles. Queries are
swappable per role (see queries.json), so you can retarget without code changes.

Never accesses LinkedIn directly — only Serper's search results (titles +
snippets), which is what surfaces the public profile name/headline.

Usage:
    # run a named query from queries.json, 5 pages deep
    python boolean_search.py --query-name athlete_ae_3yoe --pages 5 \
        --out leads_ae.csv --links-out leads_ae_links.txt

    # run every query in the config
    python boolean_search.py --all --pages 5 --out leads_all.csv

    # ad-hoc raw query
    python boolean_search.py --query 'site:linkedin.com/in ("NCAA") ("SDR")' \
        --pages 3 --out leads.csv

Output CSV columns:
    query_name, name, headline, linkedin_url, snippet, rank
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from urllib.request import urlopen, Request
from urllib.error import HTTPError

from linkedin_finder import load_env  # reuse the .env loader

LI_PROFILE = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/[^/?#\s\"']+", re.I)


def build_query(groups, site="linkedin.com/in"):
    """Turn groups of terms into a Google boolean query. Each non-empty group
    becomes ("a" OR "b" ...); groups are joined by spaces (= AND). So a profile
    must match >=1 term from EVERY non-empty group."""
    parts = [f"site:{site}"] if site else []
    for terms in groups:
        terms = [t.strip() for t in terms if t and t.strip()]
        if terms:
            parts.append("(" + " OR ".join(f'"{t}"' for t in terms) + ")")
    return " ".join(parts)


def serper_page(query, num, page, key):
    body = json.dumps({"q": query, "num": num, "page": page,
                       "gl": "us", "hl": "en"}).encode()
    req = Request("https://google.serper.dev/search", data=body,
                  headers={"X-API-KEY": key, "Content-Type": "application/json"})
    with urlopen(req, timeout=25) as r:
        return json.load(r)


def split_title(title):
    """LinkedIn result titles look like 'Jane Doe - AE at Acme | LinkedIn'.
    Return (name, headline)."""
    t = re.sub(r"\s*[|\-–]\s*LinkedIn.*$", "", title or "").strip()
    for sep in (" - ", " – ", " | "):
        if sep in t:
            name, headline = t.split(sep, 1)
            return name.strip(), headline.strip()
    return t, ""


def run_query(name, query, pages, num, delay, key, only_linkedin, on_row):
    """Paginate one query; call on_row(record) for each new unique profile."""
    seen = set()
    kept = 0
    for page in range(1, pages + 1):
        try:
            data = serper_page(query, num, page, key)
        except HTTPError as e:
            detail = e.read().decode()[:160]
            print(f"  [{name}] page {page}: HTTP {e.code} {detail}")
            if e.code in (400, 402, 403, 429):  # creds/rate — stop this query
                break
            continue
        except Exception as e:
            print(f"  [{name}] page {page}: {type(e).__name__}")
            continue

        organic = data.get("organic", [])
        if not organic:
            break  # ran out of results
        new_this_page = 0
        for res in organic:
            link = res.get("link", "")
            m = LI_PROFILE.search(link)
            if only_linkedin and not m:
                continue
            url = m.group(0) if m else link
            if url in seen:
                continue
            seen.add(url)
            new_this_page += 1
            kept += 1
            nm, headline = split_title(res.get("title", ""))
            on_row({
                "query_name": name,
                "name": nm,
                "headline": headline,
                "linkedin_url": url,
                "snippet": (res.get("snippet") or "").replace("\n", " "),
                "rank": res.get("position", ""),
            })
        print(f"  [{name}] page {page}: +{new_this_page} new ({kept} total)")
        if new_this_page == 0:
            break
        time.sleep(delay)
    return kept


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--query", help="Raw boolean query to run")
    src.add_argument("--query-name", help="Name of a query in the queries file")
    src.add_argument("--all", action="store_true", help="Run every named query")
    ap.add_argument("--queries-file", default="queries.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--links-out", default=None,
                    help="Also write just the LinkedIn URLs, one per line")
    ap.add_argument("--pages", type=int, default=5,
                    help="Result pages per query (Google caps ~10). Each page "
                         "is one Serper credit.")
    ap.add_argument("--num", type=int, default=10, help="Results per page")
    ap.add_argument("--delay", type=float, default=0.5)
    ap.add_argument("--any-domain", action="store_true",
                    help="Keep all result URLs, not just linkedin.com/in")
    args = ap.parse_args()

    load_env()
    key = os.environ.get("SERPER_KEY")
    if not key:
        sys.exit("SERPER_KEY not set (put it in .env).")

    # Resolve which queries to run
    queries = {}
    if args.query:
        queries["adhoc"] = args.query
    else:
        with open(args.queries_file) as f:
            cfg = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
        if args.all:
            queries = cfg
        else:
            if args.query_name not in cfg:
                sys.exit(f"'{args.query_name}' not in {args.queries_file}. "
                         f"Available: {', '.join(cfg)}")
            queries[args.query_name] = cfg[args.query_name]

    fieldnames = ["query_name", "name", "headline", "linkedin_url", "snippet", "rank"]
    rows = []
    seen_global = set()

    def flush():
        tmp = args.out + ".tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, args.out)
        if args.links_out:
            ltmp = args.links_out + ".tmp"
            with open(ltmp, "w") as f:
                for r in rows:
                    f.write(r["linkedin_url"] + "\n")
            os.replace(ltmp, args.links_out)

    def on_row(rec):
        # dedupe across all queries by URL
        if rec["linkedin_url"] in seen_global:
            return
        seen_global.add(rec["linkedin_url"])
        rows.append(rec)
        if len(rows) % 20 == 0:
            flush()

    for name, q in queries.items():
        print(f"\n=== {name} ===")
        run_query(name, q, args.pages, args.num, args.delay, key,
                  not args.any_domain, on_row)
    flush()

    print(f"\nWrote {len(rows)} unique LinkedIn leads -> {args.out}")
    from collections import Counter
    for qn, n in Counter(r["query_name"] for r in rows).items():
        print(f"  {qn}: {n}")


if __name__ == "__main__":
    main()
