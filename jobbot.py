"""NextGen Cyber job board bot.

Pulls new internship / new-grad / PhD listings from curated, verified public
feeds (SimplifyJobs and the CS Careers / vanshb03 lists), fetches the real
posting from the employer's site for pay + a short summary, and posts each one as a silent post in a Discord forum channel, tagged
so students can filter (Internship, New Grad, PhD, Cybersecurity, NJ/NYC, ...).
When a listing closes, its post is renamed "[CLOSED]" and locked.

Standard library only. Configure with environment variables:
  DISCORD_BOT_TOKEN   bot token (secret)
  DISCORD_CHANNEL_INTERNSHIPS, DISCORD_CHANNEL_NEW_GRAD, DISCORD_CHANNEL_PHD
                      forum channel IDs (PhD is optional; falls back to the others)
  DRY_RUN=1           print what would be posted instead of posting
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from enrich import clean_url, duration_from_text, fetch_details
from summarize import ai_summary, plain_summary

RAW = "https://raw.githubusercontent.com/{}/.github/scripts/listings.json"
FEEDS = [  # (kind, source name, url) - earlier feeds win when the same job is in two lists
    ("Internship", "Simplify", RAW.format("SimplifyJobs/Summer2027-Internships/dev")),
    ("New Grad", "Simplify", RAW.format("SimplifyJobs/New-Grad-Positions/dev")),
    ("Internship", "CS Careers", RAW.format("vanshb03/Summer2027-Internships/dev")),
    ("New Grad", "CS Careers", RAW.format("vanshb03/New-Grad-2027/dev")),
]
AI_MAX_PER_RUN = int(os.environ.get("AI_MAX_PER_RUN", "25"))  # GitHub Models free tier ~150/day

STATE_FILE = Path(__file__).with_name("state.json")
API = "https://discord.com/api/v10"
SUPPRESS_NOTIFICATIONS = 1 << 12  # Discord "@silent" message flag

FIRST_RUN_LOOKBACK_DAYS = 2   # first run: only post listings from the last 2 days
MAX_AGE_DAYS = 7              # never post anything older than this
MAX_POSTS_PER_RUN = int(os.environ.get("MAX_POSTS_PER_RUN", "30"))  # per run; keeps the channel from flooding
TRACK_DAYS = 45               # how long to watch a post for "closed" updates

# One forum channel per audience. Each job goes to exactly one channel:
# PhD/Master's-level roles -> PhD channel, otherwise by the list it came from.
CHANNEL_ENV = {
    "Internship": "DISCORD_CHANNEL_INTERNSHIPS",
    "New Grad": "DISCORD_CHANNEL_NEW_GRAD",
    "PhD": "DISCORD_CHANNEL_PHD",
}

# Tag emojis; the tags each channel gets are listed in CHANNEL_TAGS.
TAGS = {
    "Cybersecurity": "🛡️", "Software": "💻", "AI/ML/Data": "🤖", "Hardware": "🔌",
    "Quant": "📈", "Product": "🧭", "NJ / NYC": "🗽", "Remote": "🏠", "Relocation": "🧳", "Off-Season": "🍂",
    "Internship": "🎓", "Full-time": "🚀",
}
_FIELDS = ["Cybersecurity", "Software", "AI/ML/Data", "Hardware", "Quant", "Product", "NJ / NYC", "Remote", "Relocation"]
CHANNEL_TAGS = {
    "Internship": _FIELDS + ["Off-Season"],
    "New Grad": _FIELDS,
    "PhD": ["Internship", "Full-time"] + _FIELDS,
}
CATEGORY_TAG = {
    "Software": "Software", "Software Engineering": "Software",
    "AI/ML/Data": "AI/ML/Data", "Data Science, AI & Machine Learning": "AI/ML/Data",
    "Hardware": "Hardware", "Quant": "Quant",
    "Product": "Product", "Product Management": "Product",
}
EMBED_COLOR = {"Internship": 0x3B82F6, "New Grad": 0x22C55E, "PhD": 0xA855F7, "Cybersecurity": 0xEF4444}

CYBER_RE = re.compile(
    r"\bsecurity\b|cyber|penetration|pen ?test|red team|blue team|\bSOC\b(?! design| verification)"
    r"|threat|incident response|forensic|malware|vulnerab|\bIAM\b|identity (&|and) access|\bGRC\b|appsec|infosec",
    re.I,
)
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


def is_us_location(loc):
    loc = loc.strip()
    if US_NAMES_RE.match(loc):
        return True
    m = re.search(r",\s*([A-Z]{2})(?:,\s*(?:USA|US|United States))?$", loc)
    return bool(m and m.group(1) in US_STATES)


def is_us_job(x):
    """At least one location is in the US (or US-remote)."""
    return any(is_us_location(l) for l in (x.get("locations") or []))


RELO_YES = re.compile(r"relocation (?:assistance|package|support|benefits?|stipend|bonus|reimbursement|is (?:available|provided|offered))"
                      r"|(?:offer|provide|include)s? relocation|housing (?:stipend|allowance|assistance)|corporate housing"
                      r"|relocation and housing", re.I)
RELO_NO = re.compile(r"no relocation|relocation (?:is )?not (?:available|provided|offered)|(?:does|will) not (?:offer|provide) relocation"
                     r"|without relocation|relocation assistance is not", re.I)


def relocation_from_text(text):
    if RELO_NO.search(text or ""):
        return "Not offered"
    if RELO_YES.search(text or ""):
        return "Offered"
    return None


LOCAL_RE = re.compile(
    r"\bNJ\b|New Jersey|\bNY\b|New York|NYC|Newark|Jersey City|Hoboken|Princeton|Brooklyn|Manhattan",
    re.I,
)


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
                kind_x = "Internship"
            elif kind == "Internship" and re.search(r"\bnew grad|\bentry[- ]level\b", x["title"], re.I):
                kind_x = "New Grad"
            else:
                kind_x = kind
            x["kind"], x["source"] = kind_x, source
            out[x["id"]] = x
            seen_urls.add(u)
            if x.get("active"):
                seen_keys.add(k)
    return out


def channel_for(x):
    degrees = x.get("degrees") or []
    if "PhD" in degrees and "Bachelor's" not in degrees:
        return "PhD"
    return x["kind"]


def tags_for(x, channel):
    """Tags in priority order (Discord allows 5 per post)."""
    tags = []
    if channel == "PhD":
        tags.append("Internship" if x["kind"] == "Internship" else "Full-time")
    if CYBER_RE.search(x["title"]):
        tags.append("Cybersecurity")
    cat = CATEGORY_TAG.get(x.get("category"))
    if cat:
        tags.append(cat)
    locs = " ".join(x.get("locations") or [])
    if LOCAL_RE.search(locs):
        tags.append("NJ / NYC")
    elif re.search(r"remote", locs, re.I):
        tags.append("Remote")
    if x.get("relocation") == "Offered":
        tags.append("Relocation")
    terms = x.get("terms") or []
    if channel == "Internship" and terms and terms != ["N/A"] and not any("Summer" in t for t in terms):
        tags.append("Off-Season")
    return [t for t in tags if t in CHANNEL_TAGS[channel]][:5]


def build_post(x, tags, info, channel):
    company, title = x["company_name"].strip(), x["title"].strip()
    name = f"{company} | {title}"
    if len(name) > 100:
        name = name[:97] + "..."
    locs = sorted(x.get("locations") or ["Not listed"], key=lambda l: not is_us_location(l))
    loc_text = ", ".join(locs[:3]) + (f" +{len(locs) - 3} more" if len(locs) > 3 else "")
    fields = [
        {"name": "💰 Pay", "value": (info.get("pay") or "Not listed")[:1024], "inline": True},
        {"name": "📍 Location", "value": loc_text[:1024], "inline": True},
    ]
    if x["kind"] == "Internship":
        fields.append({"name": "⏳ Duration", "value": (info.get("duration") or "Not listed")[:1024], "inline": True})
    fields.append({"name": "🧳 Relocation", "value": info.get("relocation") or "Not mentioned", "inline": True})
    color = EMBED_COLOR["Cybersecurity"] if "Cybersecurity" in tags else EMBED_COLOR[channel]
    embed = {"title": title[:256], "url": x["url"], "color": color, "fields": fields}
    if info.get("summary"):
        embed["description"] = info["summary"][:600]
    return name, f"**[Apply here]({x['url']})**", embed


def gather_info(x, ai_budget):
    """Real posting -> pay, duration, summary. Returns (info, ai_used)."""
    info = {"pay": None, "duration": None, "summary": None, "relocation": None}
    d = fetch_details(x["url"])
    text = (d or {}).get("description") or ""
    if d:
        info["pay"] = d.get("pay")
    ai_used = False
    if text and ai_budget > 0:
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
    x["relocation"] = info["relocation"]
    return info, ai_used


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
                "User-Agent": "DiscordBot (https://github.com, 1.0) nextgen-job-board",
            })
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    remaining = r.headers.get("X-RateLimit-Remaining")
                    if remaining == "0":
                        time.sleep(float(r.headers.get("X-RateLimit-Reset-After", "1")))
                    raw = r.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    wait = float(json.loads(e.read() or b"{}").get("retry_after", 2))
                    time.sleep(wait + 0.5)
                    continue
                raise RuntimeError(f"{method} {path} -> {e.code}: {e.read().decode(errors='replace')}") from None
        raise RuntimeError(f"{method} {path}: still rate limited after retries")

    def ensure_tags(self, channel_id, wanted):
        """Return {tag name: tag id}, creating any missing tags on the forum."""
        ch = self.call("GET", f"/channels/{channel_id}")
        if ch.get("type") != 15:
            sys.exit(f"Channel {channel_id} is not a forum channel.")
        existing = ch.get("available_tags", [])
        names = {t["name"] for t in existing}
        missing = [n for n in wanted if n not in names]
        if missing:
            new = existing + [{"name": n, "emoji_name": TAGS[n], "moderated": True} for n in missing]
            ch = self.call("PATCH", f"/channels/{channel_id}", {"available_tags": new[:20]})
            print(f"Created forum tags in {ch.get('name')}: {', '.join(missing)}")
        return {t["name"]: t["id"] for t in ch.get("available_tags", [])}


# --------------------------------------------------------------------------- main

def main():
    dry = os.environ.get("DRY_RUN") == "1"
    token = os.environ.get("DISCORD_BOT_TOKEN")
    channels = {k: os.environ.get(v) for k, v in CHANNEL_ENV.items()}
    if not dry and not (token and channels["Internship"] and channels["New Grad"]):
        sys.exit("Set DISCORD_BOT_TOKEN, DISCORD_CHANNEL_INTERNSHIPS and DISCORD_CHANNEL_NEW_GRAD (or DRY_RUN=1).")

    now = time.time()
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    first_run = "last_run" not in state
    posted = state.get("posted", {})  # listing id -> {"thread": id, "ts": posted_at, "closed": bool}

    listings = load_listings()
    print(f"Loaded {len(listings)} listings")

    lookback = FIRST_RUN_LOOKBACK_DAYS if first_run else MAX_AGE_DAYS
    fresh = sorted(
        (x for x in listings.values()
         if x.get("active") and x["id"] not in posted and is_us_job(x)
         and now - x["date_posted"] < lookback * 86400),
        key=lambda x: x["date_posted"],
    )
    if len(fresh) > MAX_POSTS_PER_RUN:
        print(f"{len(fresh)} new listings; posting the newest {MAX_POSTS_PER_RUN}, the rest next run")
        fresh = fresh[-MAX_POSTS_PER_RUN:]

    dc = None if dry else Discord(token)
    tag_ids = {}  # channel kind -> {tag name: id}
    if not dry:
        for kind, cid in channels.items():
            if cid:
                tag_ids[kind] = dc.ensure_tags(cid, CHANNEL_TAGS[kind])

    made, ai_budget = 0, AI_MAX_PER_RUN
    for x in fresh:
        channel = channel_for(x)
        if channel == "PhD" and not channels["PhD"]:
            channel = x["kind"]  # no PhD channel configured: use the regular one
        info, used = gather_info(x, ai_budget)
        ai_budget -= used
        tags = tags_for(x, channel)
        name, content, embed = build_post(x, tags, info, channel)
        if dry:
            print(f"\n#{channel} [{', '.join(tags)}] {name}\n  " + " | ".join(f"{f['name']}: {f['value']}" for f in embed["fields"])
                  + f"\n  {embed.get('description', '(no summary)')}")
            continue
        try:
            ids = tag_ids.get(channel, {})
            thread = dc.call("POST", f"/channels/{channels[channel]}/threads", {
                "name": name,
                "auto_archive_duration": 4320,
                "applied_tags": [ids[t] for t in tags if t in ids],
                "message": {"content": content, "embeds": [embed], "flags": SUPPRESS_NOTIFICATIONS,
                            "allowed_mentions": {"parse": []}},
            })
        except RuntimeError as e:
            print(f"Failed to post {name}: {e}")
            continue
        posted[x["id"]] = {"thread": thread["id"], "ts": int(now), "closed": False}
        made += 1
        time.sleep(1.5)

    # Mark posts whose listing has closed (or vanished) and lock them.
    closed = 0
    for lid, p in posted.items():
        if p.get("closed") or not p.get("thread"):
            continue
        x = listings.get(lid)
        if x and x.get("active"):
            continue
        if dry:
            continue
        try:
            th = dc.call("GET", f"/channels/{p['thread']}")
            new_name = ("[CLOSED] " + th["name"])[:100] if not th["name"].startswith("[CLOSED]") else th["name"]
            dc.call("PATCH", f"/channels/{p['thread']}", {"name": new_name, "locked": True, "archived": True})
            closed += 1
        except RuntimeError as e:
            print(f"Could not close thread {p['thread']}: {e}")
        p["closed"] = True
        time.sleep(1)

    # Forget old posts so the state file stays small. Only drop items that
    # have also fallen outside the posting window, so they can't be re-posted.
    cutoff = now - max(TRACK_DAYS, MAX_AGE_DAYS + 1) * 86400
    posted = {k: v for k, v in posted.items() if v["ts"] > cutoff}

    if dry:
        print(f"DRY RUN: would post {len(fresh)} listings")
        return
    STATE_FILE.write_text(json.dumps({"last_run": int(now), "posted": posted}, indent=0))
    print(f"Posted {made}, closed {closed}, tracking {len(posted)}")


if __name__ == "__main__":
    main()
