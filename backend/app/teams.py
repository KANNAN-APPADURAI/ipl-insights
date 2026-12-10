"""Team and venue naming shared by the ETL and the API.

Franchises that were renamed are folded into their current name so that a
team's history stays continuous (e.g. Delhi Daredevils -> Delhi Capitals).
"""
import re

TEAM_CANON = {
    "Delhi Daredevils": "Delhi Capitals",
    "Kings XI Punjab": "Punjab Kings",
    "Royal Challengers Bangalore": "Royal Challengers Bengaluru",
    "Rising Pune Supergiants": "Rising Pune Supergiant",
}

# Short codes and chart colours (team colours, nudged apart so lines stay distinguishable)
TEAM_INFO = {
    "Chennai Super Kings": {"short": "CSK", "color": "#D9A400"},
    "Delhi Capitals": {"short": "DC", "color": "#22408C"},
    "Gujarat Titans": {"short": "GT", "color": "#4A6A85"},
    "Kolkata Knight Riders": {"short": "KKR", "color": "#5E3D99"},
    "Lucknow Super Giants": {"short": "LSG", "color": "#139AB8"},
    "Mumbai Indians": {"short": "MI", "color": "#2F7DF6"},
    "Punjab Kings": {"short": "PBKS", "color": "#E2453F"},
    "Rajasthan Royals": {"short": "RR", "color": "#DB3F94"},
    "Royal Challengers Bengaluru": {"short": "RCB", "color": "#8C1C2C"},
    "Sunrisers Hyderabad": {"short": "SRH", "color": "#EE7A1F"},
    # franchises that no longer play
    "Deccan Chargers": {"short": "DCH", "color": "#6C7A89"},
    "Kochi Tuskers Kerala": {"short": "KTK", "color": "#8A5A2B"},
    "Pune Warriors": {"short": "PWI", "color": "#4FA3C7"},
    "Gujarat Lions": {"short": "GL", "color": "#E2702E"},
    "Rising Pune Supergiant": {"short": "RPS", "color": "#7A4AA8"},
}

# Teams that join later get a stable colour from this list (by name), so nothing needs editing.
FALLBACK_COLORS = ["#3D7A6A", "#9B4D6E", "#5A6FB0", "#B07B2E", "#4E8A3E", "#8B5CA8", "#2F8F9D", "#A8553A"]

FORMER_NAMES = {
    "Delhi Capitals": "Delhi Daredevils until 2018",
    "Punjab Kings": "Kings XI Punjab until 2020",
    "Royal Challengers Bengaluru": "Royal Challengers Bangalore until 2023",
}

VENUE_ALIASES = {
    "Feroz Shah Kotla": "Arun Jaitley Stadium",
    "Feroz Shah Kotla Ground": "Arun Jaitley Stadium",
    "Sheikh Zayed Stadium": "Zayed Cricket Stadium",
    "Punjab Cricket Association Stadium": "Punjab Cricket Association IS Bindra Stadium",
    "Sardar Patel Stadium": "Narendra Modi Stadium",
    "Dr Y S Rajasekhara Reddy ACA-VDCA Cricket Stadium": "ACA-VDCA Cricket Stadium",
    "Andhra Cricket Association-Visakhapatnam District Cricket Association Stadium": "ACA-VDCA Cricket Stadium",
    "Bharat Ratna Shri Atal Bihari Vajpayee Ekana Cricket Stadium": "Ekana Cricket Stadium",
    "Maharaja Yadavindra Singh International Cricket Stadium": "Mullanpur Stadium (Maharaja Yadavindra Singh)",
    "Subrata Roy Sahara Stadium": "Maharashtra Cricket Association Stadium",
    "Vidarbha Cricket Association Stadium": "Vidarbha Cricket Association Stadium, Jamtha",
}

CITY_CANON = {"Bangalore": "Bengaluru", "Bombay": "Mumbai", "Madras": "Chennai"}


def canon_team(name):
    if name is None:
        return None
    return TEAM_CANON.get(name, name)


def team_short(name):
    info = TEAM_INFO.get(name)
    if info:
        return info["short"]
    return "".join(w[0] for w in str(name).split() if w[:1].isalpha()).upper()[:4]


def team_color(name):
    info = TEAM_INFO.get(name)
    if info:
        return info["color"]
    return FALLBACK_COLORS[sum(map(ord, str(name))) % len(FALLBACK_COLORS)]


def canon_venue(raw, city=None):
    parts = [p.strip() for p in (raw or "").split(",") if p.strip()]
    base = parts[0] if parts else "Unknown venue"
    base = re.sub(r"\.", " ", base)
    base = re.sub(r"\s+", " ", base).strip()
    base = VENUE_ALIASES.get(base, base)
    if not city and len(parts) > 1:
        city = parts[-1]
    if city:
        city = CITY_CANON.get(city.strip(), city.strip())
    return base, city
