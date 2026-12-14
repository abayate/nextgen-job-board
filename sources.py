"""Extra job sources: the public job boards of cybersecurity companies and the big
cyber employers in government and defense. These carry entry-level security roles that
the general new-grad / internship lists miss.

Every board here is the company's own applicant system (Greenhouse, Lever, Ashby or
Workday), so the listings are real and current. Only early-career US roles are kept.
"""

import concurrent.futures as cf
import json
import re
import time
import urllib.error
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (nextgen-job-board-bot)", "Accept": "application/json",
      "Content-Type": "application/json"}

# Board token -> company name as students know it.
GREENHOUSE = {
    "cloudflare": "Cloudflare", "okta": "Okta", "wizinc": "Wiz", "zscaler": "Zscaler", "huntress": "Huntress",
    "tanium": "Tanium", "axonius": "Axonius", "netskope": "Netskope", "orcasecurity": "Orca Security",
    "recordedfuture": "Recorded Future", "guidepointsecurity": "GuidePoint Security", "expel": "Expel",
    "dragos": "Dragos", "nozominetworks": "Nozomi Networks", "sumologic": "Sumo Logic",
    "securityscorecard": "SecurityScorecard", "blackduck": "Black Duck", "veracode": "Veracode",
    "beyondtrust": "BeyondTrust", "bugcrowd": "Bugcrowd", "chainguard": "Chainguard", "island": "Island",
    "torq": "Torq", "bishopfox": "Bishop Fox", "specterops": "SpecterOps", "praetorian": "Praetorian",
    "knowbe4": "KnowBe4",
}
LEVER = {"coalfire": "Coalfire"}
ASHBY = {
    "1password": "1Password", "vanta": "Vanta", "drata": "Drata", "semgrep": "Semgrep", "snyk": "Snyk",
    "horizon3ai": "Horizon3.ai", "oligo": "Oligo Security", "persona": "Persona", "socure": "Socure",
}
# (host, tenant, site, company) - Workday search is fuzzy, so we search a few phrases and filter titles here.
WORKDAY = [
    ("bah.wd1", "bah", "BAH_Jobs", "Booz Allen"),
    ("ngc.wd1", "ngc", "Northrop_Grumman_External_Site", "Northrop Grumman"),
    ("caci.wd1", "caci", "External", "CACI"),
]
WORKDAY_SEARCHES = ["cyber intern", "security intern", "cyber entry level", "cyber analyst", "security analyst"]

EARLY = re.compile(
    r"\bintern(ship)?s?\b|\bco-?op\b|new grad|\bgraduate\b|early[- ]career|university|campus|entry[- ]level|junior|\bjr\b"
    r"|apprentice|\bfellow(ship)?\b|\bassociate\b|\b(analyst|engineer|specialist|consultant|developer|administrator|operator|tester)"
    r" (I|1)\b|\blevel (I|1)\b|\bstudent\b", re.I)
SENIOR = re.compile(r"\bsenior\b|\bsr\b|\bstaff\b|principal|\blead\b|manager|director|\bhead\b|architect|\b(II|III|IV|2|3|4)\b"
                    r"|vice president|\bVP\b|chief|expert|mid[- ]level|experienced", re.I)
NOT_TECH = re.compile(r"\bsales\b|account (executive|manager)|marketing|recruit|talent|finance|accounting|legal|counsel"
                      r"|\bHR\b|human resources|public relations|communications|contract admin|people (ops|partner)|business development|\bSDR\b|\bBDR\b|customer success|paralegal|payroll", re.I)
INTERN = re.compile(r"\bintern(ship)?s?\b|\bco-?op\b|\bstudent\b", re.I)
US_HINT = re.compile(r"United States|\bUSA\b|\bU\.S\.|\bUS\b|\bUS-|-US\b|Remote ?- ?US|North America", re.I)


def _get(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None, headers=UA,
                                 method="POST" if body else "GET")
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r)


def _ts(s):
    """ISO date string or epoch ms -> epoch seconds."""
    if isinstance(s, (int, float)):
        return int(s / 1000)
    try:
        return int(time.mktime(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")))
    except Exception:  # noqa: BLE001
        return int(time.time())


def _workday_age(text):
    t = (text or "").lower()
    if "today" in t:
        return 0
    if "yesterday" in t:
        return 1
    m = re.search(r"(\d+)\+? days", t)
    return int(m.group(1)) if m else 30


def _split_locs(s):
    return [p.strip() for p in re.split(r";|\||/| or |\n", s or "") if p.strip()]


def _listing(source_id, company, title, url, locs, posted):
    return {
        "id": source_id, "company_name": company, "title": title.strip(), "url": url,
        "locations": locs, "date_posted": posted, "active": True, "is_visible": True,
        "source": f"{company} careers", "degrees": [],
        "kind": "Internship" if INTERN.search(title) else "New Grad",
        "terms": [], "category": None, "direct": True, "cyber_company": False,
    }


def _keep(title, locs, is_us_location):
    if not EARLY.search(title) or SENIOR.search(title) or NOT_TECH.search(title):
        return False
    return any(is_us_location(l) or US_HINT.search(l) for l in locs) or not locs


def _greenhouse(token, company):
    out = []
    for j in _get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs").get("jobs", []):
        locs = _split_locs((j.get("location") or {}).get("name"))
        out.append(_listing(f"gh-{token}-{j['id']}", company, j["title"], j["absolute_url"], locs,
                            _ts(j.get("first_published") or j.get("updated_at") or "")))
    return out


def _lever(token, company):
    out = []
    for j in _get(f"https://api.lever.co/v0/postings/{token}?mode=json"):
        c = j.get("categories") or {}
        locs = c.get("allLocations") or _split_locs(c.get("location"))
        out.append(_listing(f"lv-{token}-{j['id']}", company, j["text"], j["hostedUrl"], locs, _ts(j.get("createdAt", 0))))
    return out


def _ashby(token, company):
    out = []
    for j in _get(f"https://api.ashbyhq.com/posting-api/job-board/{token}").get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [(s or {}).get("location") or "" for s in j.get("secondaryLocations") or []]
        if j.get("isRemote") and not any(US_HINT.search(l) for l in locs):
            locs.append((((j.get("address") or {}).get("postalAddress")) or {}).get("addressCountry") or "")
        out.append(_listing(f"ab-{token}-{j['id']}", company, j["title"], j["jobUrl"], [l for l in locs if l],
                            _ts(j.get("publishedAt") or "")))
    return out


def _workday(host, tenant, site, company):
    out, seen, now = [], set(), time.time()
    for q in WORKDAY_SEARCHES:
        try:
            d = _get(f"https://{host}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs",
                     {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": q})
        except urllib.error.HTTPError as e:
            if e.code == 429 and out:
                break  # rate limited: keep what we have
            raise
        for j in d.get("jobPostings", []):
            path = j.get("externalPath")
            if not path or path in seen:
                continue
            seen.add(path)
            loc = j.get("locationsText") or ""
            locs = [] if re.match(r"\d+ Locations", loc) else _split_locs(loc)
            posted = int(now - _workday_age(j.get("postedOn")) * 86400)
            out.append(_listing(f"wd-{tenant}-{path.rsplit('_', 1)[-1]}", company, j["title"],
                                f"https://{host}.myworkdayjobs.com/en-US/{site}{path}", locs, posted))
        time.sleep(1.5)  # Workday rate-limits quickly
    return out


def _mark(jobs):
    for j in jobs:
        j["cyber_company"] = True  # every Greenhouse / Lever / Ashby board above is a security company
    return jobs


def _workday_all():
    """Workday boards one at a time; a rate-limited board is skipped, not fatal."""
    out = []
    for w in WORKDAY:
        try:
            out += _workday(*w)
        except Exception as e:  # noqa: BLE001
            print(f"Board skipped this run ({w[3]}): {e}")
        time.sleep(2)
    return out


def load_company_boards(is_us_location):
    """All early-career US roles from the company boards above."""
    jobs = []
    tasks = ([(lambda t, c: _mark(_greenhouse(t, c)), t, c) for t, c in GREENHOUSE.items()]
             + [(lambda t, c: _mark(_lever(t, c)), t, c) for t, c in LEVER.items()]
             + [(lambda t, c: _mark(_ashby(t, c)), t, c) for t, c in ASHBY.items()])
    with cf.ThreadPoolExecutor(12) as ex:
        futs = {ex.submit(fn, t, c): c for fn, t, c in tasks}
        futs[ex.submit(_workday_all)] = "Workday boards"
        for f in cf.as_completed(futs):
            try:
                jobs += f.result()
            except Exception as e:  # noqa: BLE001 - one dead board shouldn't stop the rest
                print(f"Board failed ({futs[f]}): {e}")
    return [j for j in jobs if _keep(j["title"], j["locations"], is_us_location)]
