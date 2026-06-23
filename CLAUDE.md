# NPU Roster Scraper

Scrapes college athletes from NYC-area / Northeast college athletic sites for
use as candidate sourcing leads. Most NCAA schools run on the SIDearm Sports
platform with a predictable roster URL pattern, which is what the parser
targets. Schools span NY/NJ/CT/MA/MD/DE across D1/D2/D3 (see `schools.json`).

There are two scraping modes:

- **Current roster** (`roster_scraper.py`) — live rosters = current students,
  whose graduation years are 2+ years out (e.g. current seniors → 2027). Good
  for *future* leads.
- **Recent grads** (`archive_scraper.py`) — to source people who have ALREADY
  graduated (in the workforce now), we scrape *archived* roster snapshots from
  the Wayback Machine. The seniors on the 2025–26 roster graduated in spring
  2026, so an archived 2025–26 snapshot yields verified 2026 grads. This is the
  primary workflow (verified via an aging cross-check — see below).

## Project files

- `roster_scraper.py` — Core parser + live-roster scraper. Iterates
  schools/sports from config, fetches each roster page, parses player cards,
  filters to upperclassmen, writes CSV. `parse_roster()` here is reused by the
  archive scraper.
- `archive_scraper.py` — Recent-grad scraper. For each school/sport, finds a
  Wayback snapshot of the target season, parses it with `parse_roster`, keeps
  the seniors (= that season's graduating class), writes CSV. **Primary tool.**
- `linkedin_finder.py` — For each athlete, finds a likely LinkedIn profile URL
  via a search API (Serper/Google) — WITHOUT accessing LinkedIn directly.
  Results are name-matched best guesses (namesakes possible), not verified.
- `boolean_search.py` — DISCOVERY tool (not roster-based). Runs a Google boolean
  query (e.g. "former athletes who are now AEs with 3+ yrs SaaS") through Serper,
  paginates, and harvests matching LinkedIn profiles. Queries live in
  `queries.json` (swappable per role); also accepts a raw `--query`.
- `app.py` — Streamlit web UI over `boolean_search.py` so a non-technical user
  can adjust filters (athlete background / title / YOE / location / schools) in
  a browser form. Launch via `./.venv/bin/streamlit run app.py` or double-click
  `Launch Sourcing Tool.command`.
- `queries.json` — Saved named boolean searches for the discovery tool / UI.
- `schools.json` — Config: list of schools with base URLs + sport slugs.
- `schools_regional.json` — Subset run-list (used for targeted scrapes).
- `test_parser.py` — Unit tests for all three SIDearm roster templates the
  parser handles. Run before live testing; prints "All assertions pass."
- `.env` — API credentials (`SERPER_KEY`, optional `GOOGLE_CSE_*`). Gitignored.
- `old_cohort_2027-2028/` — Archived superseded data (current-student cohort).

## Setup

```bash
pip install requests beautifulsoup4
python test_parser.py        # should print "All assertions pass."
```

## First live run

Start small to validate that URL slugs are correct before fanning out across
every school × sport combination. Recommended sequence:

1. Trim `schools.json` down to **one school, one sport** (Columbia + football
   is the most reliable starting point — verified working).
2. Run:
   ```bash
   python roster_scraper.py --schools schools.json --out test.csv
   ```
3. Expected: Columbia football returns ~50–60 upperclassmen with names,
   positions, hometowns, and computed grad years.
4. If that works, restore the full `schools.json` and run again.

## CLI reference

```bash
python roster_scraper.py \
    --schools schools.json \
    --out candidates_rosters.csv \
    --season-year 2026 \
    --classes Jr. Sr. Gr. 5th \
    --delay 0.5
```

| Flag | Default | Notes |
|---|---|---|
| `--schools` | (required) | Path to schools config JSON |
| `--out` | `candidates_rosters.csv` | Output CSV path |
| `--season-year` | `2026` | Used to compute `grad_year` from class year |
| `--classes` | `Jr. Sr. Gr. 5th` | Academic years to include |
| `--delay` | `0.5` | Seconds between requests — be polite |

Output CSV schema:
`name, linkedin_url, school, sport, grad_year, current_company, current_title, location, notes`

The empty columns (linkedin_url, current_company, current_title, location) are
filled in downstream via LinkedIn lookup or Apollo enrichment.

## How the parser works

SIDearm player profile URLs follow this convention:

```
{base_url}/sports/{sport_slug}/roster/{name-slug}/{numeric-id}
```

Example: `https://gocolumbialions.com/sports/football/roster/hutch-crow/22513`

All player links match `/sports/{sport}/roster/[^/]+/\d+$`; coach URLs include
`/coaches/` so they're naturally excluded, and results are deduped by URL.

SIDearm runs **three** roster templates in the wild, so `parse_roster()` tries
them in order and returns the first that yields players (see `test_parser.py`
for a synthetic example of each):

1. `_parse_cards` — older template with inline `Academic Year` / `Hometown`
   label text near each player link.
2. `_parse_table` — newer responsive `<table>` (columns Name / Yr. / Pos. /
   `Hometown / High School`).
3. `_parse_card_classes` — semantic-class cards (`sidearm-roster-player-
   academic-year` / `-hometown` / `-position` spans, no label text).

`normalize_year()` maps class-year variants (`R-Jr.`, `Junior`, `Gr`) to the
canonical `Fr./So./Jr./Sr./Gr./5th` tokens.

Grad year is computed as `season_year + offset`, where:
- Fr. → +4, So. → +3, Jr. → +2, Sr. → +1, Gr. → +1, 5th → +1

So a Senior on the **2025–26** roster (`season_year=2025`) graduates in 2026.
For the live `roster_scraper.py`, `season_year` is the current season; for the
archive scraper, it's derived from the snapshot's season automatically.

## Recent-grad workflow (archive_scraper.py)

This is the primary tool for sourcing people already in the workforce.

```bash
python archive_scraper.py --schools schools.json --out candidates_2026.csv \
    --grad-years 2026 --delay 4
```

- Grad-year target `G` → season `(G-1)/G` → Wayback snapshot from fall `(G-1)`.
  It picks the snapshot closest to each sport's mid-season (fall/winter/spring).
- Keeps only seniors (`Sr./Gr./5th`) = that season's graduating class.
- Writes incrementally (safe to stop). **Be gentle** — archive.org rate-limits
  hard (HTTP 429 / ~9s/call); a full run can take 1–2 hours.

**Why this is trustworthy:** verified by an aging cross-check — a 2025–26 senior
was a 2024–25 junior and is absent from the current live roster (i.e. they
graduated). Don't use the live scraper's `--season-year` hack to relabel current
students as past grads; it produces wrong years (they haven't graduated).

## LinkedIn lookup (linkedin_finder.py)

```bash
python linkedin_finder.py --in candidates_2026.csv --out candidates_2026_li.csv \
    --provider serper --links-out candidates_2026_links.txt
```

- Queries a search API (`serper` default, or `google`) for `"Name" School
  site:linkedin.com/in` and records the best name-matching profile URL. **Never
  fetches LinkedIn** (their ToS forbids automated access, even existence checks).
- Reads keys from `.env`. Resumable + writes every 25 lookups.
- `linkedin_match` = high/low/none. **Caveat:** "high" means the *name* matched
  the profile slug — for common names that's often a namesake, not the athlete.
  Treat URLs as leads to verify, not confirmed matches.

## Common failure modes

### Sport returns 0 players

The sport slug in `schools.json` doesn't match the actual URL on that school's
site. Sport slugs vary — Columbia uses `mens-rowing` and `lightweight-rowing`;
another school might use `rowing`, `mens-crew`, or `msoc`.

**Fix:** Visit the school's athletic site, navigate to the sport's roster page,
copy the URL slug from the actual URL, and update `schools.json`. Example:

```
URL:  https://gocolumbialions.com/sports/mens-soccer/roster
Slug: "mens-soccer"
```

### School returns 403 Forbidden

The school is using bot protection (Cloudflare is common). Try in order:

1. Bump `--delay` to 2.0 or higher.
2. Add stronger browser headers — open `roster_scraper.py`, find the `fetch()`
   function, and add `Accept`, `Accept-Language`, `Referer`, `Sec-Fetch-*`
   headers matching a real browser.
3. Use `cloudscraper` as a drop-in replacement for `requests`:
   ```bash
   pip install cloudscraper
   ```
   In `roster_scraper.py`:
   ```python
   import cloudscraper
   _session = cloudscraper.create_scraper()
   def fetch(url):
       resp = _session.get(url, timeout=15)
       resp.raise_for_status()
       return resp.text
   ```

### School returns 0 players across all sports

The school isn't on SIDearm — they're using a custom CMS or a different
platform (Presto Sports, WMT Digital, etc.). Options:

- Skip the school (most NYC-area D1 are SIDearm, this is rare).
- Inspect the roster HTML, find the actual player link pattern, and write a
  school-specific parser variant.

### Hometown field contains "Last School ..."

The hometown regex isn't stopping cleanly. Check whether the school's roster
template uses different label text (e.g., "Previous School" instead of "Last
School"). Update the stop pattern in `parse_roster()` accordingly:

```python
home_m = re.search(
    r"Hometown\s+(.+?)(?:\s*Last School|\s*Previous School|\s*Full Bio|\s*Expand|$)",
    text,
)
```

## Adding schools

Append to `schools.json`:

```json
{
  "name": "Penn",
  "base_url": "https://pennathletics.com",
  "sports": [
    {"slug": "football",        "display": "Football"},
    {"slug": "mens-lacrosse",   "display": "Men's Lacrosse"},
    {"slug": "womens-lacrosse", "display": "Women's Lacrosse"}
  ]
}
```

Verify the base URL by visiting the athletic site's homepage — it's whatever
domain you land on. Verify each sport slug by opening that sport's roster page
and copying the URL slug.

## Polite scraping reminders

- Default `--delay` is 0.5s between requests. Don't set it to 0 — school IT
  will rate-limit or IP-block.
- Roster pages change rarely (once a year for most rosters). Running this
  weekly is more than enough; daily is wasteful.
- Cache results locally if iterating on the parser to avoid re-fetching the
  same pages.

## What the output CSV looks like

```csv
name,linkedin_url,school,sport,grad_year,current_company,current_title,location,notes
Hutch Crow,,Columbia,Football,2028,,,,Football Jr. WR | from Dallas, Texas
Hugo Merry,,Columbia,Football,2027,,,,Football Sr. PK | from Frederick, Md.
Will Rubalcava,,Columbia,Football,2027,,,,Football Sr. DB | from Frisco, Texas
```

The blank columns are intentional — they're filled in by the LinkedIn lookup
step that happens after scraping. The notes field carries sport, class year,
position, and hometown so they're available for the downstream personalization
prompt without needing extra columns.
