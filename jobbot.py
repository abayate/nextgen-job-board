"""NextGen Cyber job board bot.

Pulls new US internship / new-grad / PhD listings from curated, verified public
feeds (SimplifyJobs and the CS Careers / vanshb03 lists), reads the real posting
on the employer's site for pay, duration, relocation and a short summary, and
posts each job silently into one of three Discord forum channels, tagged by
company tier (Mag 7, Top Cyber, Big 4, ...), field and location. It also writes
docs/jobs.json for the sortable job board website. When a listing closes, its
post is renamed "[CLOSED]" and locked.

Standard library only. Environment:
  DISCORD_BOT_TOKEN   bot token (secret)
  DISCORD_CHANNEL_INTERNSHIPS, DISCORD_CHANNEL_NEW_GRAD, DISCORD_CHANNEL_PHD
                      forum channel IDs (PhD is optional; falls back to the others)
  SITE_URL            public URL of the job board website
  GEMINI_API_KEY / ANTHROPIC_API_KEY   optional, for AI summaries
  RESET=1             delete every post this bot made in the channels and start over
  DRY_RUN=1           print what would be posted instead of posting
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from companies import load_yc, logo_url, norm, tier_of
from enrich import clean_url, duration_from_text, fetch_details
from sources import NOT_TECH, load_company_boards
from summarize import ai_provider, ai_summary, plain_summary

RAW = "https://raw.githubusercontent.com/{}/.github/scripts/listings.json"
FEEDS = [  # (kind, source name, url) - earlier feeds win when the same job is in two lists
    ("Internship", "Simplify", RAW.format("SimplifyJobs/Summer2027-Internships/dev")),
    ("New Grad", "Simplify", RAW.format("SimplifyJobs/New-Grad-Positions/dev")),
    ("Internship", "CS Careers", RAW.format("vanshb03/Summer2027-Internships/dev")),
    ("New Grad", "CS Careers", RAW.format("vanshb03/New-Grad-2027/dev")),
]

HERE = Path(__file__).parent
STATE_FILE = HERE / "state.json"
SITE_DATA = HERE / "docs" / "jobs.json"
SITE_URL = os.environ.get("SITE_URL") or "https://abayate.github.io/nextgen-job-board/"
API = "https://discord.com/api/v10"
SUPPRESS_NOTIFICATIONS = 1 << 12  # Discord "@silent" message flag
PINNED = 1 << 1                    # forum post "pinned" flag

FIRST_RUN_LOOKBACK_DAYS = 2   # first run (or reset): only post listings from the last 2 days
MAX_AGE_DAYS = 30             # never post anything older than this (cyber roles are scarce, so look back a month)
ADJACENT_SHARE = 0.10         # at most ~10% of posts may be IT / network roles; the rest are security roles
MAX_POSTS_PER_RUN = int(os.environ.get("MAX_POSTS_PER_RUN", "40"))
AI_MAX_PER_RUN = int(os.environ.get("AI_MAX_PER_RUN", "20"))
BACKFILL_MIN_PER_TAG = 3     # keep at least this many posts under every tag...
BACKFILL_MAX_AGE_DAYS = 60   # ...using still-open listings up to this old
BACKFILL_PER_RUN = 20
TRACK_DAYS = 45               # how long to watch a post for "closed" updates

# ------------------------------------------------------------------ channels + tags

CHANNEL_ENV = {
    "Internship": "DISCORD_CHANNEL_INTERNSHIPS",
    "New Grad": "DISCORD_CHANNEL_NEW_GRAD",
    "PhD": "DISCORD_CHANNEL_PHD",
}

TAGS = {  # name -> emoji
    "Mag 7": "👑", "Big Tech": "🏢", "Top Cyber": "🔐", "Big 4": "📊", "Gov / Defense": "🏛️",
    "Top Startup": "⭐", "Startup": "🌱",
    "Internship": "🎓", "Full-time": "🚀",
    "SOC / Blue Team": "🛡️", "Offensive / Red Team": "🗡️", "AppSec": "🧩", "Security Engineering": "🔧",
    "GRC / Risk": "📋", "IAM": "🔑", "General Cyber": "💠", "Network / IT": "🌐",
    "NJ / NYC": "🗽", "Remote": "🏠", "Relocation": "🧳", "Off-Season": "🍂",
}
TIER_TAGS = ["Mag 7", "Big Tech", "Top Cyber", "Big 4", "Gov / Defense", "Top Startup", "Startup"]
FIELD_TAGS = ["General Cyber", "SOC / Blue Team", "Offensive / Red Team", "AppSec", "Security Engineering",
              "GRC / Risk", "IAM", "Network / IT"]
_COMMON = TIER_TAGS + FIELD_TAGS + ["NJ / NYC", "Remote", "Relocation"]
CHANNEL_TAGS = {  # order = order in Discord's tag bar; at most 20 per channel
    "Internship": _COMMON + ["Off-Season"],
    "New Grad": _COMMON,
    "PhD": ["Internship", "Full-time"] + _COMMON,
}

COLOR = {  # embed stripe
    "Mag 7": 0x8B5CF6, "Top Cyber": 0xEF4444, "Big 4": 0x0EA5E9, "Big Tech": 0x6366F1,
    "Gov / Defense": 0x64748B, "Top Startup": 0xF59E0B, "Startup": 0x10B981,
    "Internship": 0x3B82F6, "New Grad": 0x22C55E, "PhD": 0xA855F7,
}
TIER_LABEL = {
    "Mag 7": "👑 Mag 7", "Big Tech": "🏢 Big Tech", "Top Cyber": "🔐 Top cyber company", "Big 4": "📊 Big 4",
    "Gov / Defense": "🏛️ Gov / Defense", "Top Startup": "⭐ Top YC startup", "Startup": "🌱 YC startup",
}

CYBER_RE = re.compile(
    r"\bsecurity\b(?! guard| officer)|cyber|infosec|penetration|pen ?test|red team|blue team|purple team"
    r"|incident response|threat|forensic|malware|vulnerab|identity (?:&|and) access|\bGRC\b|appsec|devsecops"
    r"|zero trust|detection engineer|information assurance|\bCISO\b|\bSIEM\b|exploit|reverse engineer"
    r"|background investigator|counterintelligence",
    re.I,
)
CYBER_CASE_RE = re.compile(r"\bSOC\b|\bIAM\b|\bISSO\b|\bISSE\b")  # case-sensitive: "SoC" is a chip
CHIP_RE = re.compile(r"design|verification|silicon|\bRTL\b|\bASIC\b|physical|\bDV\b|wireless|validation|architect"
                     r"|modeling|firmware|hardware|\bIP\b|power|interconnect|\bCPU\b|\bGPU\b", re.I)
ADJACENT_RE = re.compile(
    r"\bnetwork (?:engineer|admin|operations|technician|analyst|intern)|system(?:s)? admin|sysadmin"
    r"|\bIT (?:support|operations|infrastructure|intern|analyst|specialist|technician|engineer)|information technology"
    r"|help ?desk|service desk|(?-i:\bNOC\b)", re.I)
ADJACENT_NOT_RE = re.compile(r"data|software|application|development|developer|\bAI\b|artificial|machine learning|analytics"
                             r"|business|product|digital|finance|\bERP\b|SAP|salesforce", re.I)
SPECIALTY_RULES = [  # first match wins
    ("Offensive / Red Team", r"penetration|pen ?test|red team|offensive|exploit|vulnerability research|reverse engineer|ethical hack|operator"),
    ("SOC / Blue Team", r"\bSOC\b|security operations|incident response|threat|detection|blue team|forensic|malware|\bSIEM\b|monitoring|\bDFIR\b|cyber analyst|security analyst"),
    ("AppSec", r"appsec|application security|product security|software security|secure code|devsecops|security software|software engineer"),
    ("IAM", r"\bIAM\b|identity|access management|\bPAM\b"),
    ("GRC / Risk", r"\bGRC\b|governance|compliance|risk|audit|privacy|assurance|policy|\bISSO\b|investigator|clearance|accreditation"),
    ("Security Engineering", r"engineer|architect|developer|cloud|research"),
]
LOCAL_RE = re.compile(
    r"\bNJ\b|New Jersey|\bNY\b|New York|NYC|Newark|Jersey City|Hoboken|Princeton|Brooklyn|Manhattan", re.I)

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY",
    "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH",
    "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "PR",
}
US_NAMES_RE = re.compile(
    r"^(?:NYC|SF|South SF|LA|Bay Area|Silicon Valley|United States|USA|US|U\.S\.|Remote|Remote in (?:the )?(?:USA|US|United States)"
    r"|Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho"
    r"|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi"
    r"|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota"
    r"|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont"
    r"|Virginia|Washington|West Virginia|Wisconsin|Wyoming)$", re.I)

RELO_YES = re.compile(r"relocation (?:assistance|package|support|benefits?|stipend|bonus|reimbursement|is (?:available|provided|offered))"
                      r"|(?:offer|provide|include)s? relocation|housing (?:stipend|allowance|assistance)|corporate housing"
                      r"|relocation and housing", re.I)
RELO_NO = re.compile(r"no relocation|relocation (?:is )?not (?:available|provided|offered)|(?:does|will) not (?:offer|provide) relocation"
                     r"|without relocation|relocation assistance is not", re.I)


def is_us_location(loc):
    loc = loc.strip()
    if US_NAMES_RE.match(loc):
        return True
    m = re.search(r",\s*([A-Z]{2})(?:,\s*(?:USA|US|United States))?$", loc)
    return bool(m and m.group(1) in US_STATES)


def is_us_job(x):
    return any(is_us_location(l) for l in (x.get("locations") or []))


def relocation_from_text(text):
    if RELO_NO.search(text or ""):
        return "Not offered"
    if RELO_YES.search(text or ""):
        return "Offered"
    return None


# --------------------------------------------------------------------------- data

def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "nextgen-job-board-bot"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def _key(x):
    return re.sub(r"[^a-z0-9]", "", (x["company_name"] + x["title"]).lower())


def load_listings():
    """Return {id: listing} for every visible listing, de-duplicated across feeds."""
    out, seen_urls, seen_keys = {}, set(), set()
    for kind, source, url in FEEDS:
        try:
            feed = fetch_json(url)
        except Exception as e:  # noqa: BLE001 - one dead feed shouldn't stop the others
            print(f"Feed failed ({source} {kind}): {e}")
            continue
        for x in feed:
            if not x.get("is_visible", True) or not x.get("id") or not x.get("url"):
                continue
            u, k = clean_url(x["url"]), _key(x)
            if x["id"] in out or u in seen_urls or (k in seen_keys and x.get("active")):
                continue
            if "terms" not in x and x.get("season"):
                x["terms"] = [x["season"]]
            # Trust the title over the list it came from ("New Grad Intern" is an internship).
            if re.search(r"\bintern(ship)?s?\b|\bco-?op\b", x["title"], re.I):
                x["kind"] = "Internship"
            elif kind == "Internship" and re.search(r"\bnew grad|\bentry[- ]level\b", x["title"], re.I):
                x["kind"] = "New Grad"
            else:
                x["kind"] = kind
            x["source"] = source
            out[x["id"]] = x
            seen_urls.add(u)
            if x.get("active"):
                seen_keys.add(k)
    return out


def specialty_of(x):
    if x.get("adjacent"):
        return "Network / IT"
    if not x.get("cyber"):
        return None
    for name, rx in SPECIALTY_RULES:
        if re.search(rx, x["title"], re.I):
            return name
    return "General Cyber"


def in_scope(x):
    """Only cybersecurity roles, plus a few closely related IT / network roles."""
    return x.get("cyber") or x.get("adjacent")


def classify(x, yc):
    """Attach channel, tier, logo, field and location flags to a listing."""
    degrees = x.get("degrees") or []
    x["channel"] = "PhD" if "PhD" in degrees and "Bachelor's" not in degrees else x["kind"]
    tier, domain = tier_of(x["company_name"])
    logo = logo_url(domain)
    if not tier:
        y = yc.get(norm(x["company_name"]))
        if y:
            tier = "Top Startup" if y["top"] else "Startup"
            logo = y.get("logo") or logo
    x["tier"], x["logo"] = tier, logo
    title = x["title"]
    x["cyber"] = bool(CYBER_RE.search(title) or (CYBER_CASE_RE.search(title) and not CHIP_RE.search(title))
                      or ((x.get("cyber_company") or tier == "Top Cyber") and not NOT_TECH.search(title)))
    x["adjacent"] = (not x["cyber"] and bool(ADJACENT_RE.search(title))
                     and not ADJACENT_NOT_RE.search(title))
    x["field"] = specialty_of(x)
    locs = " ".join(x.get("locations") or [])
    x["local"] = bool(LOCAL_RE.search(locs))
    x["remote"] = bool(re.search(r"remote", locs, re.I))
    terms = x.get("terms") or []
    x["offseason"] = (x["kind"] == "Internship" and bool(terms) and terms != ["N/A"]
                      and not any("Summer" in t for t in terms))
    return x


def tags_for(x, channel, relocation):
    """Tags in priority order (Discord allows 5 per post)."""
    tags = []
    if channel == "PhD":
        tags.append("Internship" if x["kind"] == "Internship" else "Full-time")
    if x["tier"]:
        tags.append(x["tier"])
    if x.get("field"):
        tags.append(x["field"])
    if x["local"]:
        tags.append("NJ / NYC")
    elif x["remote"]:
        tags.append("Remote")
    if relocation == "Offered":
        tags.append("Relocation")
    if channel == "Internship" and x["offseason"]:
        tags.append("Off-Season")
    return [t for t in tags if t in CHANNEL_TAGS[channel]][:5]


def location_text(x, limit=3):
    locs = sorted(x.get("locations") or [], key=lambda l: not is_us_location(l))
    if not locs:
        return None
    return ", ".join(locs[:limit]) + (f" +{len(locs) - limit} more" if len(locs) > limit else "")


def pay_per_hour(pay):
    """Rough hourly number from a pay string, for sorting on the website."""
    if not pay:
        return None
    nums = []
    for n, k in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*([kK])?", pay):
        v = float(n.replace(",", ""))
        nums.append(v * 1000 if k else v)
    nums = [n for n in nums if n >= 10]
    if not nums:
        return None
    lo, p = min(nums), pay.lower()
    if re.search(r"hour|/hr|hr\b", p) or lo < 300:
        return round(lo, 2)
    if re.search(r"month|/mo", p):
        return round(lo / 173, 2)
    if re.search(r"week|/wk", p):
        return round(lo / 40, 2)
    return round(lo / 2080, 2)  # yearly


# ------------------------------------------------------------------------- post

def gather_info(x, use_ai):
    """Real posting -> pay, duration, relocation, summary. Returns (info, ai_used)."""
    info = {"pay": None, "duration": None, "summary": None, "relocation": None}
    d = fetch_details(x["url"])
    text = (d or {}).get("description") or ""
    if d:
        info["pay"] = d.get("pay")
    ai_used = False
    if text and use_ai:
        try:
            ai = ai_summary(x["title"], x["company_name"], text)
            ai_used = ai is not None
            if ai:
                info["summary"] = ai.get("summary")
                info["pay"] = info["pay"] or ai.get("pay")
                info["duration"] = ai.get("duration")
                if ai.get("relocation") in ("Offered", "Not offered"):
                    info["relocation"] = ai["relocation"]
        except Exception as e:  # noqa: BLE001 - fall back to the plain extract
            print(f"AI summary failed for {x['title']}: {e}")
    if text and not info["summary"]:
        info["summary"] = plain_summary(text)
    if not info["duration"]:
        info["duration"] = duration_from_text(text, x.get("terms"))
    info["relocation"] = info["relocation"] or relocation_from_text(text)
    return info, ai_used


def build_post(x, tags, info, channel):
    company, title = x["company_name"].strip(), x["title"].strip()
    name = f"{company} · {title}"
    if len(name) > 100:
        name = name[:99] + "…"
    loc = location_text(x)
    show_duration = x["kind"] == "Internship" and info.get("duration")

    # First line doubles as the preview under the title in the forum list.
    facts = []
    if info.get("pay"):
        facts.append(f"💰 {info['pay']}")
    if loc:
        facts.append(f"📍 {location_text(x, 1)}")
    if show_duration:
        facts.append(f"⏳ {info['duration']}")
    if info.get("relocation") == "Offered":
        facts.append("🧳 Relocation")
    content = " · ".join(facts) or "Open the post for details"

    fields = []
    if info.get("pay"):
        fields.append({"name": "💰 Pay", "value": info["pay"][:1024], "inline": True})
    if loc:
        fields.append({"name": "📍 Location", "value": loc[:1024], "inline": True})
    if show_duration:
        fields.append({"name": "⏳ Duration", "value": info["duration"][:1024], "inline": True})
    if info.get("relocation"):
        fields.append({"name": "🧳 Relocation", "value": info["relocation"], "inline": True})

    kind_label = {"Internship": "Internship", "New Grad": "New grad", "PhD": "PhD / research"}[channel]
    author = company + (f"  ·  {TIER_LABEL[x['tier']]}" if x.get("tier") else "")
    color = COLOR["Top Cyber"] if x["cyber"] else COLOR.get(x.get("tier"), COLOR[channel])
    embed = {
        "author": {"name": author[:256]},
        "title": title[:256],
        "url": x["url"],
        "color": color,
        "fields": fields,
        "footer": {"text": f"{kind_label} · via {x.get('source', 'Simplify')} · posted"},
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(x["date_posted"])),
    }
    if info.get("summary"):
        embed["description"] = info["summary"][:600]
    if x.get("logo"):
        embed["thumbnail"] = {"url": x["logo"]}
    board = SITE_URL + "?q=" + urllib.parse.quote(company)
    components = [{"type": 1, "components": [
        {"type": 2, "style": 5, "label": "Apply", "url": x["url"][:512]},
        {"type": 2, "style": 5, "label": f"All {company[:40]} jobs", "url": board[:512]},
    ]}]
    return name, content, embed, components


GUIDE = {
    "Internship": "internships and co-ops",
    "New Grad": "full-time new-grad and entry-level roles",
    "PhD": "roles that require a Master's or PhD",
}


def guide_message(channel):
    return (
        f"**This channel lists US cybersecurity {GUIDE[channel]}, posted automatically and silently within about 15 minutes of going live.**\n\n"
        "**Filter with the tags at the top.** Pick more than one tag to combine them.\n"
        "👑 Mag 7 · 🏢 Big Tech · 🔐 Top Cyber · 📊 Big 4 · 🏛️ Gov / Defense · ⭐ Top YC startup · 🌱 YC startup\n"
        "💠 General Cyber · 🛡️ SOC / Blue Team · 🗡️ Offensive / Red Team · 🧩 AppSec · 🔧 Security Engineering"
        " · 📋 GRC / Risk · 🔑 IAM · 🌐 Network / IT\n"
        "🗽 NJ / NYC · 🏠 Remote · 🧳 Relocation offered"
        + (" · 🍂 Off-Season (fall/winter/spring)" if channel == "Internship" else "") + "\n\n"
        f"**Want to sort A–Z or by pay, or track what you applied to?** Use the full job board: {SITE_URL}\n\n"
        "Each post shows pay, location and duration when the company lists them, plus a short summary. "
        "`[CLOSED]` means the posting is no longer open. Reply inside a post to ask questions or say you applied.\n\n"
        "Too many unread badges? Right-click 💼 CAREERS → **Mute Category**. You can still browse anytime."
    )


# ------------------------------------------------------------------------ discord

class Discord:
    def __init__(self, token):
        self.token = token

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        for _ in range(6):
            req = urllib.request.Request(API + path, data=data, method=method, headers={
                "Authorization": f"Bot {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "DiscordBot (https://github.com/abayate/nextgen-job-board, 2.0)",
            })
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    if r.headers.get("X-RateLimit-Remaining") == "0":
                        time.sleep(float(r.headers.get("X-RateLimit-Reset-After", "1")))
                    raw = r.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(float(json.loads(e.read() or b"{}").get("retry_after", 2)) + 0.5)
                    continue
                raise RuntimeError(f"{method} {path} -> {e.code}: {e.read().decode(errors='replace')[:300]}") from None
        raise RuntimeError(f"{method} {path}: still rate limited after retries")

    def ensure_tags(self, channel_id, wanted):
        """Make the forum's tags exactly `wanted`, in order (keeping ids of ones that exist)."""
        ch = self.call("GET", f"/channels/{channel_id}")
        if ch.get("type") != 15:
            sys.exit(f"Channel {channel_id} is not a forum channel.")
        current = ch.get("available_tags", [])
        existing = {t["name"]: t for t in current}
        new = []
        for n in wanted:
            t = dict(existing.get(n) or {"name": n})
            t.update({"emoji_name": TAGS[n], "emoji_id": None, "moderated": True})
            new.append(t)
        if [t["name"] for t in current] != wanted:
            ch = self.call("PATCH", f"/channels/{channel_id}", {"available_tags": new[:20]})
            print(f"Updated tags in #{ch.get('name')}")
        return ch, {t["name"]: t["id"] for t in ch.get("available_tags", [])}

    def bot_threads(self, guild_id, channel_ids, me):
        """Every thread (open or archived) this bot started in the given channels."""
        found = []
        for t in self.call("GET", f"/guilds/{guild_id}/threads/active").get("threads", []):
            if t.get("parent_id") in channel_ids and t.get("owner_id") == me:
                found.append(t)
        for cid in channel_ids:
            before = None
            while True:
                q = f"/channels/{cid}/threads/archived/public?limit=100" + (f"&before={before}" if before else "")
                page = self.call("GET", q)
                for t in page.get("threads", []):
                    if t.get("owner_id") == me:
                        found.append(t)
                if not page.get("has_more") or not page.get("threads"):
                    break
                before = page["threads"][-1]["thread_metadata"]["archive_timestamp"]
        return list({t["id"]: t for t in found}.values())


# --------------------------------------------------------------------------- site

def site_row(x, info, thread_url):
    info = info or {}
    return {
        "id": x["id"], "c": x["company_name"].strip(), "t": x["title"].strip(), "k": x["channel"],
        "tier": x.get("tier"), "f": x.get("field"), "cy": x["cyber"],
        "l": location_text(x, 2) or "", "nj": x["local"], "rm": x["remote"],
        "d": int(x["date_posted"]), "u": x["url"], "logo": x.get("logo"),
        "p": info.get("pay"), "ph": pay_per_hour(info.get("pay")), "du": info.get("duration"),
        "r": info.get("relocation"), "s": info.get("summary"), "post": thread_url,
        "off": x["offseason"],
    }


def write_site(listings, posted, guild_id):
    rows = []
    for x in listings.values():
        if not (x.get("active") and is_us_job(x) and in_scope(x)):
            continue
        p = posted.get(x["id"]) or {}
        url = f"https://discord.com/channels/{guild_id}/{p['thread']}" if guild_id and p.get("thread") else None
        rows.append(site_row(x, p.get("info"), url))
    rows.sort(key=lambda r: -r["d"])
    SITE_DATA.parent.mkdir(exist_ok=True)
    SITE_DATA.write_text(json.dumps({"updated": int(time.time()), "jobs": rows}, separators=(",", ":")))
    print(f"Website: {len(rows)} open US cyber jobs")


# --------------------------------------------------------------------------- main

def verify():
    """Read-only: ask Discord for the first message of every post this bot made and report its silent flag."""
    dc = Discord(os.environ["DISCORD_BOT_TOKEN"])
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    me = dc.call("GET", "/users/@me")["id"]
    channels = {c for c in (os.environ.get(v) for v in CHANNEL_ENV.values()) if c}
    threads = dc.bot_threads(state.get("guild"), channels, me)
    ids = [t["id"] for t in threads]
    names = {}
    for cid in channels:
        ch = dc.call("GET", f"/channels/{cid}")
        names[cid] = (ch["name"], {t["id"]: t["name"] for t in ch.get("available_tags", [])})
    for cid, (cname, tagmap) in names.items():
        mine = [t for t in threads if t.get("parent_id") == cid and not t["name"].startswith("📌")]
        counts = {n: 0 for n in tagmap.values()}
        for t in mine:
            for tag in t.get("applied_tags", []):
                if tag in tagmap:
                    counts[tagmap[tag]] += 1
        print(f"#{cname}: {len(mine)} job posts | " + ", ".join(f"{n} {c}" for n, c in counts.items()))
    print()
    silent = loud = 0
    for tid in ids:
        m = dc.call("GET", f"/channels/{tid}/messages/{tid}")  # a forum post's first message has the post's id
        ok = bool(m.get("flags", 0) & SUPPRESS_NOTIFICATIONS)
        pings = m.get("mention_everyone") or m.get("mentions") or m.get("mention_roles")
        silent += ok
        loud += not ok
        print(f"{'SILENT' if ok else 'NOT SILENT'}  flags={m.get('flags', 0):<6} pings={'yes' if pings else 'none'}  {m.get('content', '')[:60]!r}")
        time.sleep(0.3)
    print(f"\nChecked {len(ids)} bot posts: {silent} silent, {loud} not silent")
    if loud:
        sys.exit(1)


def main():
    if os.environ.get("VERIFY") == "1":
        return verify()
    dry = os.environ.get("DRY_RUN") == "1"
    reset = os.environ.get("RESET") in ("1", "true")
    token = os.environ.get("DISCORD_BOT_TOKEN")
    channels = {k: os.environ.get(v) for k, v in CHANNEL_ENV.items()}
    if not dry and not (token and channels["Internship"] and channels["New Grad"]):
        sys.exit("Set DISCORD_BOT_TOKEN, DISCORD_CHANNEL_INTERNSHIPS and DISCORD_CHANNEL_NEW_GRAD (or DRY_RUN=1).")

    now = time.time()
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    dc = None if dry else Discord(token)
    guild_id = state.get("guild")

    tag_ids = {}
    if not dry:
        me = dc.call("GET", "/users/@me")["id"]
        for kind, cid in channels.items():
            if cid:
                ch, tag_ids[kind] = dc.ensure_tags(cid, CHANNEL_TAGS[kind])
                guild_id = ch.get("guild_id")
        if reset:
            ids = [t["id"] for t in dc.bot_threads(guild_id, {c for c in channels.values() if c}, me)]
            print(f"RESET: deleting {len(ids)} bot posts")
            for tid in ids:
                try:
                    dc.call("DELETE", f"/channels/{tid}")
                except RuntimeError as e:
                    print(f"Could not delete {tid}: {e}")
                time.sleep(0.6)
            state = {}

    first_run = "last_run" not in state
    posted = state.get("posted", {})  # listing id -> {"thread", "ts", "closed", "info"}
    guides = state.get("guides", {})

    def save(done=False):
        """Write progress after every change so an interrupted run never double-posts."""
        if dry:
            return
        last = int(now) if (done or not first_run) else state.get("last_run")
        data = {"guild": guild_id, "guides": guides, "posted": posted, "guide_text": state.get("guide_text", {})}
        if last:
            data["last_run"] = last
        STATE_FILE.write_text(json.dumps(data, separators=(",", ":")))

    save()

    # Pinned "start here" post in each channel.
    for kind, cid in channels.items():
        if dry or not cid or guides.get(kind):
            continue
        g = dc.call("POST", f"/channels/{cid}/threads", {
            "name": "📌 Start here: how to use this board",
            "message": {"content": guide_message(kind), "flags": SUPPRESS_NOTIFICATIONS,
                        "allowed_mentions": {"parse": []},
                        "components": [{"type": 1, "components": [
                            {"type": 2, "style": 5, "label": "Open the full job board", "url": SITE_URL}]}]},
        })
        try:
            dc.call("PATCH", f"/channels/{g['id']}", {"flags": PINNED, "locked": True})
        except RuntimeError as e:
            print(f"Could not pin guide in {kind}: {e}")
        guides[kind] = g["id"]
        save()

    listings = load_listings()
    keys = {_key(x) for x in listings.values() if x.get("active")}
    extra = [x for x in load_company_boards(is_us_location) if _key(x) not in keys and x["id"] not in listings]
    listings.update({x["id"]: x for x in extra})
    print(f"Company job boards: {len(extra)} extra early-career listings")
    yc = load_yc()
    for x in listings.values():
        classify(x, yc)
    print(f"Loaded {len(listings)} listings, {len(yc)} YC companies")

    # Keep the pinned guides' text current.
    for kind, gid in guides.items():
        text = guide_message(kind)
        if dry or not gid or state.get("guide_text", {}).get(kind) == text:
            continue
        try:
            dc.call("PATCH", f"/channels/{gid}/messages/{gid}", {"content": text})
            state.setdefault("guide_text", {})[kind] = text
        except RuntimeError as e:
            print(f"Could not update guide in {kind}: {e}")

    # PRUNE=1: delete this bot's posts that are no longer in scope (not cyber), or that it lost track of.
    if os.environ.get("PRUNE") in ("1", "true") and not dry:
        by_thread = {p["thread"]: lid for lid, p in posted.items() if p.get("thread")}
        keep_guides = set(guides.values())
        removed = 0
        for t in dc.bot_threads(guild_id, {c for c in channels.values() if c}, me):
            tid = t["id"]
            if tid in keep_guides:
                continue
            lid = by_thread.get(tid)
            x = listings.get(lid) if lid else None
            if x and in_scope(x):
                continue
            try:
                dc.call("DELETE", f"/channels/{tid}")
                removed += 1
            except RuntimeError as e:
                print(f"Could not delete {tid}: {e}")
            if lid:
                posted.pop(lid, None)
            time.sleep(0.6)
        save()
        print(f"PRUNE: removed {removed} posts that aren't cyber roles")

    lookback = FIRST_RUN_LOOKBACK_DAYS if first_run else MAX_AGE_DAYS
    fresh = sorted(
        (x for x in listings.values()
         if x.get("active") and x["id"] not in posted and is_us_job(x) and in_scope(x)
         and now - x["date_posted"] < lookback * 86400),
        key=lambda x: x["date_posted"],
    )
    if len(fresh) > MAX_POSTS_PER_RUN:
        print(f"{len(fresh)} new listings; posting the newest {MAX_POSTS_PER_RUN}, the rest next run")
        fresh = fresh[-MAX_POSTS_PER_RUN:]

    # Backfill: make sure every tag has a few posts under it, using recent (<30 day) open listings.
    def target(x):
        return x["channel"] if (dry or channels.get(x["channel"])) else x["kind"]

    have = {}
    for lid, p in posted.items():
        x = listings.get(lid)
        if x and x.get("active") and not p.get("closed"):
            for t in tags_for(x, target(x), (p.get("info") or {}).get("relocation")):
                have[(target(x), t)] = have.get((target(x), t), 0) + 1
    for x in fresh:
        for t in tags_for(x, target(x), None):
            have[(target(x), t)] = have.get((target(x), t), 0) + 1
    taken = {x["id"] for x in fresh}
    pool = sorted((x for x in listings.values()
                   if x.get("active") and x["id"] not in posted and x["id"] not in taken and is_us_job(x)
                   and in_scope(x) and now - x["date_posted"] < BACKFILL_MAX_AGE_DAYS * 86400),
                  key=lambda x: -x["date_posted"])
    pool_tags = [(x, target(x), tags_for(x, target(x), None)) for x in pool]
    backfill = []
    # Emptiest tags first, newest matching listing first.
    wanted = sorted({(ch, t) for _, ch, tags in pool_tags for t in tags}, key=lambda k: have.get(k, 0))
    for key in wanted:
        for x, ch, tags in pool_tags:
            if len(backfill) >= BACKFILL_PER_RUN or have.get(key, 0) >= BACKFILL_MIN_PER_TAG:
                break
            if ch == key[0] and key[1] in tags and x["id"] not in taken:
                backfill.append(x)
                taken.add(x["id"])
                for t in tags:
                    have[(ch, t)] = have.get((ch, t), 0) + 1
    if backfill:
        print(f"Backfilling {len(backfill)} older listings so every tag has posts")
    fresh = sorted(backfill, key=lambda x: x["date_posted"]) + fresh  # newest jobs still land on top

    made, ai_left = 0, (AI_MAX_PER_RUN if ai_provider() else 0)
    live = [listings.get(k) for k, p in posted.items() if not p.get("closed")]
    n_all = sum(1 for x in live if x)
    n_adj = sum(1 for x in live if x and x.get("adjacent"))
    for x in fresh:
        if x.get("adjacent"):
            if n_adj + 1 > ADJACENT_SHARE * (n_all + 1):
                continue  # keep IT / network roles to ~10% of the board
            n_adj += 1
        n_all += 1
        channel = x["channel"] if (dry or channels.get(x["channel"])) else x["kind"]
        info, used = gather_info(x, ai_left > 0)
        if used:
            ai_left -= 1
            if ai_provider() == "gemini":
                time.sleep(6.5)  # free tier allows ~10 requests a minute
        tags = tags_for(x, channel, info.get("relocation"))
        name, content, embed, components = build_post(x, tags, info, channel)
        if dry:
            print(f"\n#{channel} [{', '.join(tags)}] {name}\n  {content}\n  {embed['author']['name']}"
                  f"\n  {embed.get('description', '(no summary)')}")
            continue
        ids = tag_ids.get(channel, {})
        try:
            thread = dc.call("POST", f"/channels/{channels[channel]}/threads", {
                "name": name,
                "auto_archive_duration": 10080,
                "applied_tags": [ids[t] for t in tags if t in ids],
                "message": {"content": content, "embeds": [embed], "components": components,
                            "flags": SUPPRESS_NOTIFICATIONS, "allowed_mentions": {"parse": []}},
            })
        except RuntimeError as e:
            print(f"Failed to post {name}: {e}")
            continue
        posted[x["id"]] = {"thread": thread["id"], "ts": int(now), "closed": False, "info": info}
        save()
        made += 1
        time.sleep(1.2)

    # Mark posts whose listing has closed (or vanished) and lock them.
    closed = 0
    for lid, p in posted.items():
        if dry or p.get("closed") or not p.get("thread"):
            continue
        x = listings.get(lid)
        if x and x.get("active"):
            continue
        try:
            th = dc.call("GET", f"/channels/{p['thread']}")
            new_name = th["name"] if th["name"].startswith("[CLOSED]") else ("[CLOSED] " + th["name"])[:100]
            dc.call("PATCH", f"/channels/{p['thread']}", {"name": new_name, "locked": True, "archived": True})
            closed += 1
        except RuntimeError as e:
            print(f"Could not close thread {p['thread']}: {e}")
        p["closed"] = True
        time.sleep(1)

    cutoff = now - max(TRACK_DAYS, MAX_AGE_DAYS + 1) * 86400
    posted = {k: v for k, v in posted.items() if v["ts"] > cutoff}

    write_site(listings, posted, guild_id)
    if dry:
        print(f"DRY RUN: would post {len(fresh)} listings")
        return
    save(done=True)
    print(f"Posted {made}, closed {closed}, tracking {len(posted)}")


if __name__ == "__main__":
    main()
