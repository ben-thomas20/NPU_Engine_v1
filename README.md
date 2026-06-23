# NPU Engine

Sourcing engine for finding college-athlete candidate leads for recruiting.
Scrapes athlete rosters from SIDearm-based college athletic sites, finds likely
LinkedIn profiles via a search API (never touching LinkedIn directly), and runs
configurable Google boolean searches to discover experienced candidates — with a
no-code web UI for non-technical users.

See [CLAUDE.md](CLAUDE.md) for full design notes, workflows, and failure modes.

## Components

| File | What it does |
|---|---|
| `roster_scraper.py` | Parses SIDearm roster pages (3 template variants) into a candidate CSV. Live-roster mode = current students. |
| `archive_scraper.py` | **Recent-grad mode.** Scrapes archived roster snapshots (Wayback Machine) so the seniors = a given graduating class (e.g. 2026 grads). |
| `linkedin_finder.py` | For a list of named athletes, finds a likely LinkedIn URL via Serper/Google search. Name-matched best guess, not verified. |
| `boolean_search.py` | Discovery tool: runs a Google boolean query (e.g. "former athletes now AEs, 3+ yrs SaaS") and harvests matching LinkedIn profiles. |
| `app.py` | Streamlit web UI over `boolean_search.py` — point-and-click filters, no code. |
| `schools.json` | School + sport-slug config. |
| `queries.json` | Saved named boolean searches (per role). |
| `test_parser.py` | Unit tests for all three roster templates. |

## Setup

```bash
python -m venv .venv
./.venv/bin/pip install -r requirements.txt
./.venv/bin/python test_parser.py            # should print "All assertions pass."
```

Create a `.env` (gitignored) with your search-API key:

```
SERPER_KEY=your_serper_key
# optional, for the Google provider instead of Serper:
# GOOGLE_CSE_KEY=...
# GOOGLE_CSE_CX=...
```

## Quickstart

```bash
# 1) recent grads (2026) from archived rosters
./.venv/bin/python archive_scraper.py --schools schools.json --out candidates_2026.csv --grad-years 2026 --delay 4

# 2) find likely LinkedIn profiles for them
./.venv/bin/python linkedin_finder.py --in candidates_2026.csv --out candidates_2026_li.csv --provider serper --links-out links.txt

# 3) discover experienced candidates by boolean query
./.venv/bin/python boolean_search.py --query-name athlete_ae_3yoe --pages 5 --out leads.csv

# 4) or launch the no-code UI
./.venv/bin/streamlit run app.py
```

## Notes

- **Compliance:** never accesses LinkedIn directly (their ToS forbids automated
  access). Only public search-API results and public archived pages are used.
- LinkedIn matches are **leads to verify**, not confirmed people — common names
  produce namesakes.
- Generated CSVs, link/notes `.txt` files, and `.env` are gitignored.
