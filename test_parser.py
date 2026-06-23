"""
Validate parse_roster() against synthetic HTML that mirrors the SIDearm structure
seen on gocolumbialions.com. Run locally to confirm before deploying.
"""
from roster_scraper import parse_roster

SAMPLE_HTML = """
<html><body>
<div class="sidearm-roster-player">
  <a href="/sports/football/roster/hutch-crow/22513">Hutch Crow</a>
  <div class="sidearm-roster-player-position">
    Position WR
    Academic Year Jr.
    Height 6' 1''
    Weight 195 lbs
  </div>
  <div class="sidearm-roster-player-hometown">
    Hometown Dallas, Texas
    Last School Parish Episcopal School
  </div>
  <a href="/sports/football/roster/hutch-crow/22513">Full Bio for Hutch Crow</a>
</div>

<div class="sidearm-roster-player">
  <a href="/sports/football/roster/keller-patterson/22555">Keller Patterson</a>
  <div>
    Position DL
    Academic Year Jr.
    Height 6' 1''
    Weight 285 lbs
    Hometown Keller, Texas
    Last School Justin Ford Kimball
  </div>
</div>

<div class="sidearm-roster-player">
  <a href="/sports/football/roster/hugo-merry/22549">Hugo Merry</a>
  <div>
    Position PK
    Academic Year Sr.
    Height 6' 3''
    Weight 195 lbs
    Hometown Frederick, Md.
    Last School Frederick
  </div>
</div>

<div class="sidearm-roster-player">
  <a href="/sports/football/roster/xander-eschelman/22518">Xander Eschelman</a>
  <div>
    Position QB
    Academic Year So.
    Height 6' 3''
    Weight 195 lbs
    Hometown Menlo Park, Calif.
    Last School Menlo Atherton
  </div>
</div>

<!-- This duplicate (card view at bottom of page) should be deduped -->
<div class="card-view-dup">
  <a href="/sports/football/roster/hutch-crow/22513">Hutch Crow</a>
  <div>Position WR Academic Year Jr. Hometown Dallas, Texas Last School Parish Episcopal School</div>
</div>

<!-- Coach link - should NOT be picked up because URL doesn't match player pattern -->
<a href="/sports/football/roster/coaches/jon-poppe/3423">Jon Poppe</a>

</body></html>
"""

# Newer SIDearm "responsive table" template (Iona, Adelphi, NYU, CUNY, etc.).
# No "Academic Year"/"Hometown" label text — data lives in a roster <table>.
TABLE_HTML = """
<html><body>
<table>
  <thead><tr>
    <th>#</th><th>Name</th><th>Yr.</th><th>Pos.</th><th>Ht.</th>
    <th>Wt.</th><th>Hometown / High School</th><th>Previous School</th><th>Major</th>
  </tr></thead>
  <tbody>
    <tr>
      <td>7</td>
      <td><a href="/sports/mens-basketball/roster/luke-jungers/8871">Luke Jungers</a></td>
      <td>Gr.</td><td>F</td><td>6-9</td><td>220</td>
      <td>Omaha, NE / Creighton Prep</td><td>Nebraska-Omaha</td><td>Business MBA</td>
    </tr>
    <tr>
      <td>12</td>
      <td><a href="/sports/mens-basketball/roster/oscar-hourruitiner-jr-/8870">Oscar Hourruitiner Jr.</a></td>
      <td>So.</td><td>G</td><td>6-0</td><td>165</td>
      <td>Gurabo, Puerto Rico / DME Academy</td><td></td><td>Business Administration</td>
    </tr>
    <tr>
      <td>3</td>
      <td><a href="/sports/mens-basketball/roster/jane-redshirt/8899">Jane Redshirt</a></td>
      <td>R-Sr.</td><td>G</td><td>5-10</td><td>150</td>
      <td>Yonkers, NY / Saunders</td><td></td><td>Nursing</td>
    </tr>
    <!-- duplicate row (card view) — should dedupe by URL -->
    <tr>
      <td>7</td>
      <td><a href="/sports/mens-basketball/roster/luke-jungers/8871">Luke Jungers</a></td>
      <td>Gr.</td><td>F</td><td>6-9</td><td>220</td>
      <td>Omaha, NE / Creighton Prep</td><td>Nebraska-Omaha</td><td>Business MBA</td>
    </tr>
  </tbody>
</table>
<!-- a stats table that must NOT be mistaken for the roster -->
<table>
  <thead><tr><th>Statistic</th><th>Value</th></tr></thead>
  <tbody><tr><td>Points</td><td>1234</td></tr></tbody>
</table>
</body></html>
"""


def test_table_template():
    players = parse_roster(TABLE_HTML, "mens-basketball")
    print(f"\n[table template] Parsed {len(players)} players (expect 3)")
    for p in players:
        print(f"  {p['name']:25s} pos={p['position']:3s} year={p['class_year']:4s} "
              f"home={p['hometown']}")
    names = [p["name"] for p in players]
    assert len(players) == 3, f"expected 3, got {len(players)}"
    assert names.count("Luke Jungers") == 1, "should dedupe by URL"

    luke = next(p for p in players if p["name"] == "Luke Jungers")
    assert luke["class_year"] == "Gr.", luke["class_year"]
    assert luke["position"] == "F", luke["position"]
    assert luke["hometown"] == "Omaha, NE", luke["hometown"]
    assert "Creighton" not in luke["hometown"], "HS must be stripped from hometown"

    jane = next(p for p in players if p["name"] == "Jane Redshirt")
    assert jane["class_year"] == "Sr.", f"redshirt should normalize to Sr.: {jane['class_year']}"

    upper = [p for p in players if p["class_year"] in {"Jr.", "Sr.", "Gr.", "5th"}]
    assert len(upper) == 2, f"expected 2 upperclassmen (drops So.), got {len(upper)}"
    print("[table template] assertions pass.")


# Newer SIDearm "semantic card" template (Manhattan, Stony Brook, Adelphi,
# Hofstra, ...). No label text, no roster <table> — metadata lives in spans
# with sidearm-roster-player-* classes inside each player card.
CARD_CLASS_HTML = """
<html><body>
<ul class="sidearm-roster-players">
  <li class="sidearm-roster-player">
    <a href="/sports/mens-basketball/roster/devin-dinkins/9001">Devin Dinkins</a>
    <div class="sidearm-roster-player-position">
      <span class="sidearm-roster-player-position-long-short hide-on-small-down">Guard</span>
      <span class="sidearm-roster-player-position-long-short hide-on-medium">G</span>
    </div>
    <span class="sidearm-roster-player-academic-year hide-on-large">R-Jr.</span>
    <span class="sidearm-roster-player-hometown">Washington, DC</span>
    <span class="sidearm-roster-player-academic-year">Redshirt Junior</span>
  </li>
  <li class="sidearm-roster-player">
    <a href="/sports/mens-basketball/roster/sam-soph/9002">Sam Soph</a>
    <div class="sidearm-roster-player-position">
      <span class="sidearm-roster-player-position-long-short hide-on-small-down">Forward</span>
    </div>
    <span class="sidearm-roster-player-academic-year">So.</span>
    <span class="sidearm-roster-player-hometown">Brooklyn, NY</span>
  </li>
  <!-- duplicate (card view) — dedupe by URL -->
  <li class="sidearm-roster-player">
    <a href="/sports/mens-basketball/roster/devin-dinkins/9001">Devin Dinkins</a>
    <span class="sidearm-roster-player-academic-year">Jr.</span>
    <span class="sidearm-roster-player-hometown">Washington, DC</span>
  </li>
</ul>
</body></html>
"""


def test_card_class_template():
    players = parse_roster(CARD_CLASS_HTML, "mens-basketball")
    print(f"\n[card-class template] Parsed {len(players)} players (expect 2)")
    for p in players:
        print(f"  {p['name']:18s} pos={p['position']:8s} year={p['class_year']:4s} "
              f"home={p['hometown']}")
    names = [p["name"] for p in players]
    assert len(players) == 2, f"expected 2, got {len(players)}"
    assert names.count("Devin Dinkins") == 1, "should dedupe by URL"

    devin = next(p for p in players if p["name"] == "Devin Dinkins")
    assert devin["class_year"] == "Jr.", f"R-Jr. should normalize to Jr.: {devin['class_year']}"
    assert devin["hometown"] == "Washington, DC", devin["hometown"]
    assert devin["position"] == "Guard", devin["position"]

    upper = [p for p in players if p["class_year"] in {"Jr.", "Sr.", "Gr.", "5th"}]
    assert len(upper) == 1, f"expected 1 upperclassman (drops So.), got {len(upper)}"
    print("[card-class template] assertions pass.")


def main():
    players = parse_roster(SAMPLE_HTML, "football")
    print(f"Parsed {len(players)} unique players (expect 4)\n")

    for p in players:
        print(f"  {p['name']:25s} pos={p['position']:4s} year={p['class_year']:4s} "
              f"home={p['hometown']}")

    # Assertions
    names = [p["name"] for p in players]
    assert "Hutch Crow" in names, "Should find Hutch Crow"
    assert "Keller Patterson" in names
    assert "Hugo Merry" in names
    assert "Xander Eschelman" in names
    assert "Jon Poppe" not in names, "Coach link must be excluded"

    # Dedup check: Hutch appears in 2 anchors, should only count once
    assert names.count("Hutch Crow") == 1, "Dedup by URL should give 1 Hutch Crow"

    # Field extraction
    hutch = next(p for p in players if p["name"] == "Hutch Crow")
    assert hutch["position"] == "WR", f"position={hutch['position']}"
    assert hutch["class_year"] == "Jr.", f"class_year={hutch['class_year']}"
    assert "Dallas" in hutch["hometown"], f"hometown={hutch['hometown']}"
    assert "Last School" not in hutch["hometown"], "hometown should not include Last School"

    hugo = next(p for p in players if p["name"] == "Hugo Merry")
    assert hugo["class_year"] == "Sr."

    print("\nAll assertions pass.")

    # Filter to upperclassmen
    upper = [p for p in players if p["class_year"] in {"Jr.", "Sr.", "Gr.", "5th"}]
    print(f"\nUpperclassmen filter: {len(upper)} of {len(players)} (expect 3 — drops So.)")
    assert len(upper) == 3

    test_table_template()
    test_card_class_template()
    print("\nAll assertions pass.")


if __name__ == "__main__":
    main()
