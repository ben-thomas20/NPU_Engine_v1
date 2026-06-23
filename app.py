"""
Point-and-click UI for boolean_search.py — lets a non-technical user source
LinkedIn leads by filling in filter boxes instead of writing boolean queries.

Run it:
    ./.venv/bin/streamlit run app.py
(opens http://localhost:8501 in your browser)
"""
import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from boolean_search import build_query, serper_page, split_title, LI_PROFILE
from linkedin_finder import load_env

QUERIES_FILE = Path(__file__).parent / "queries.json"

st.set_page_config(page_title="Candidate Sourcing", page_icon="🎯", layout="wide")
load_env()
KEY = os.environ.get("SERPER_KEY")


def lines(text):
    return [x.strip() for x in text.splitlines() if x.strip()]


st.title("🎯 Candidate Sourcing")
st.caption("Find LinkedIn profiles matching a role + background — no code or "
           "boolean syntax needed. Fill in the boxes, hit Run.")

if not KEY:
    st.error("No Serper API key found. Add `SERPER_KEY=...` to the `.env` file "
             "in this folder, then reload the page.")

# ── 1. Filters ───────────────────────────────────────────────────────────────
st.subheader("1 · Who are you looking for?")
st.markdown("Put one term per line. A profile must match **at least one term "
            "from every box you fill in** (empty boxes are ignored). Add synonyms "
            "to cast a wider net.")

c1, c2 = st.columns(2)
with c1:
    athlete = st.text_area(
        "🏅 Athletic background (any of)",
        "former athlete\nstudent-athlete\ncollege athlete\nNCAA\nDivision I",
        height=150,
        help="Signals that the person was a college/pro athlete.")
    titles = st.text_area(
        "💼 Job title (any of)",
        "Account Executive\nAE",
        height=120)
    industry = st.text_area(
        "🏢 Industry / skills (any of) — optional",
        "SaaS\nB2B\nSaaS sales",
        height=120)
with c2:
    yoe = st.text_area(
        "📈 Years of experience (any of) — optional",
        "3 years\n3+ years\n4 years\n5 years",
        height=150)
    location = st.text_area(
        "📍 Location (any of) — optional",
        "",
        height=120,
        help="e.g. New York, NYC, Boston, New Jersey")
    schools = st.text_area(
        "🎓 Schools (any of) — optional",
        "",
        height=120)

groups = [lines(athlete), lines(titles), lines(yoe),
          lines(industry), lines(location), lines(schools)]
auto_query = build_query(groups)

# ── 2. Review / tweak ────────────────────────────────────────────────────────
st.subheader("2 · Review the search")
query = st.text_area(
    "This is the exact Google search that will run (advanced users can edit it):",
    auto_query, height=110)
colp, cols = st.columns([3, 1])
with colp:
    pages = st.slider("Search depth — pages (~10 results each; 1 Serper credit per page)",
                      1, 10, 5)
with cols:
    st.metric("Est. credits", pages)

with st.expander("💾 Save this search for reuse"):
    qn = st.text_input("Name it (e.g. 'ae_3yoe_nyc')")
    if st.button("Save") and qn:
        data = json.loads(QUERIES_FILE.read_text()) if QUERIES_FILE.exists() else {}
        data[qn] = query
        QUERIES_FILE.write_text(json.dumps(data, indent=2))
        st.success(f"Saved '{qn}' to queries.json")

# ── 3. Run ───────────────────────────────────────────────────────────────────
st.subheader("3 · Run it")
if st.button("🔎 Run search", type="primary", disabled=not KEY):
    rows, seen, err = [], set(), None
    bar = st.progress(0.0, text="Searching…")
    for p in range(1, pages + 1):
        bar.progress(p / pages, text=f"Fetching page {p} of {pages}…")
        try:
            data = serper_page(query, 10, p, KEY)
        except Exception as e:
            err = str(e)
            break
        organic = data.get("organic", [])
        if not organic:
            break
        new = 0
        for res in organic:
            m = LI_PROFILE.search(res.get("link", ""))
            if not m or m.group(0) in seen:
                continue
            seen.add(m.group(0))
            name, headline = split_title(res.get("title", ""))
            rows.append({
                "name": name,
                "headline": headline,
                "linkedin_url": m.group(0),
                "snippet": (res.get("snippet") or "").replace("\n", " "),
                "page": p,
            })
            new += 1
        if new == 0:
            break
    bar.empty()
    if err:
        st.error(f"Search stopped — often this means you're out of Serper "
                 f"credits or the key is invalid.\n\nDetails: {err}")
    st.session_state["results"] = pd.DataFrame(rows)
    st.session_state["ran_query"] = query

# ── 4. Results ───────────────────────────────────────────────────────────────
if "results" in st.session_state:
    df = st.session_state["results"]
    st.subheader(f"4 · Results — {len(df)} unique profiles")
    if df.empty:
        st.warning("No matches. Try removing a filter box, adding more synonyms, "
                   "or broadening years/location.")
    else:
        st.dataframe(
            df,
            use_container_width=True,
            column_config={
                "linkedin_url": st.column_config.LinkColumn("LinkedIn", width="medium"),
                "snippet": st.column_config.TextColumn("Snippet", width="large"),
            },
            hide_index=True,
        )
        d1, d2 = st.columns(2)
        d1.download_button("⬇ Download all (CSV)", df.to_csv(index=False),
                           "leads.csv", "text/csv", use_container_width=True)
        d2.download_button("⬇ Download links only (.txt)",
                           "\n".join(df["linkedin_url"]), "leads_links.txt",
                           "text/plain", use_container_width=True)
        st.caption("⚠️ These are search matches, not verified people — skim the "
                   "headline/snippet and confirm before any outreach.")
