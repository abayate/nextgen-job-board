"""Fetch the real job description + pay straight from the employer's posting.

Supports the applicant-tracking systems most listings use (Greenhouse, Lever,
Ashby, Workday, SmartRecruiters) through their public JSON endpoints, and falls
back to the schema.org JobPosting data most other career pages embed.
Every function returns {"description": str, "pay": str|None} or None.
"""

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (compatible; nextgen-job-board-bot)"


def _get(url, data=None, accept="application/json"):
    headers = {"User-Agent": UA, "Accept": accept}
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read(3_000_000).decode("utf-8", errors="replace")
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
    return json.loads(raw) if accept == "application/json" else raw


def html_to_text(s):
    s = html.unescape(s or "")
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def _money(n):
    n = float(n)
    return f"${n:,.0f}" if n >= 1000 else f"${n:,.2f}".replace(".00", "")


def _range(lo, hi, unit=""):
    if not lo and not hi:
        return None
    unit = {"YEAR": "/yr", "ANNUAL": "/yr", "HOUR": "/hr", "HOURLY": "/hr", "MONTH": "/mo",
            "WEEK": "/wk"}.get(str(unit).upper(), unit)
    if lo and hi and float(lo) != float(hi):
        return f"{_money(lo)} – {_money(hi)}{unit}"
    return f"{_money(lo or hi)}{unit}"


# ------------------------------------------------------------------ per-ATS

def greenhouse(u):
    m = re.search(r"greenhouse\.io/(?:embed/job_app\?for=)?([\w-]+)/jobs/(\d+)", u) or \
        re.search(r"[?&]for=([\w-]+).*?[?&]token=(\d+)", u)
    if not m:
        return None
    j = _get(f"https://boards-api.greenhouse.io/v1/boards/{m[1]}/jobs/{m[2]}?pay_transparency=true")
    pay = None
    for r in j.get("pay_input_ranges") or []:
        lo, hi = r.get("min_cents"), r.get("max_cents")
        pay = _range(lo and lo / 100, hi and hi / 100, "")
        break
    return {"description": html_to_text(j.get("content")), "pay": pay}


def lever(u):
    m = re.search(r"jobs\.lever\.co/([\w.-]+)/([0-9a-f-]{36})", u)
    if not m:
        return None
    j = _get(f"https://api.lever.co/v0/postings/{m[1]}/{m[2]}")
    parts = [j.get("descriptionPlain", "")] + [
        f"{l.get('text')}:\n{html_to_text(l.get('content'))}" for l in j.get("lists", [])]
    s = j.get("salaryRange") or {}
    pay = _range(s.get("min"), s.get("max"), {"per-year-salary": "/yr", "per-hour-wage": "/hr",
                                             "per-month-salary": "/mo"}.get(s.get("interval"), ""))
    return {"description": "\n".join(parts), "pay": pay}


def ashby(u):
    m = re.search(r"jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})", u)
    if not m:
        return None
    board = _get(f"https://api.ashbyhq.com/posting-api/job-board/{m[1]}?includeCompensation=true")
    for j in board.get("jobs", []):
        if j.get("id") == m[2]:
            comp = (j.get("compensation") or {})
            return {"description": j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                    "pay": comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary")}
    return None


def workday(u):
    m = re.search(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/(job/.+?)(?:/apply.*)?(?:[?#].*)?$", u)
    if not m:
        return None
    tenant, wd, site, path = m.groups()
    j = _get(f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/{path}")
    info = j.get("jobPostingInfo", {})
    return {"description": html_to_text(info.get("jobDescription")), "pay": None}


def oracle(u):
    m = re.search(r"https://([\w.-]+oraclecloud\.com)/hcmUI/CandidateExperience/[a-z-]+/sites/([\w-]+)/(?:requisitions/preview|job)/(\d+)", u)
    if not m:
        return None
    host, site, jid = m.groups()
    j = _get(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
             f"?expand=all&onlyData=true&finder=ById;Id=%22{jid}%22,siteNumber={site}")
    it = (j.get("items") or [{}])[0]
    text = "\n".join(html_to_text(it.get(k)) for k in
                     ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr") if it.get(k))
    return {"description": text, "pay": None}


def smartrecruiters(u):
    m = re.search(r"smartrecruiters\.com/([\w-]+)/(\d+)", u)
    if not m:
        return None
    j = _get(f"https://api.smartrecruiters.com/v1/companies/{m[1]}/postings/{m[2]}")
    secs = (j.get("jobAd") or {}).get("sections", {})
    text = "\n".join(html_to_text(v.get("text")) for v in secs.values() if isinstance(v, dict))
    return {"description": text, "pay": None}


def json_ld(u):
    page = _get(u, accept="text/html")
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for it in items:
            if isinstance(it, dict) and it.get("@type") == "JobPosting":
                pay = None
                bs = it.get("baseSalary") or {}
                if isinstance(bs, dict):
                    v = bs.get("value") or {}
                    if isinstance(v, dict):
                        pay = _range(v.get("minValue") or v.get("value"), v.get("maxValue"), v.get("unitText", ""))
                return {"description": html_to_text(it.get("description")), "pay": pay}
    return None


def clean_url(u):
    """Strip tracking params and '/apply' tails so the API lookups match."""
    p = urllib.parse.urlsplit(u)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if not k.lower().startswith(("utm_", "ref", "source", "embed"))]
    path = re.sub(r"/(application|apply)/?$", "", p.path)
    return urllib.parse.urlunsplit((p.scheme, p.netloc, path, urllib.parse.urlencode(q), ""))


SHORTENERS = ("go.vansh.nyc", "bit.ly", "tinyurl.com", "lnkd.in")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def resolve(url):
    """Follow short links to the real posting URL (reads the redirect, doesn't load the page)."""
    for _ in range(4):
        if urllib.parse.urlsplit(url).netloc not in SHORTENERS:
            return url
        try:
            opener = urllib.request.build_opener(_NoRedirect)
            opener.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=15)
            return url
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
            if e.code in (301, 302, 303, 307, 308) and loc:
                url = urllib.parse.urljoin(url, loc)
                continue
            return url
        except Exception:  # noqa: BLE001
            return url
    return url


def fetch_details(url):
    u = clean_url(resolve(url))
    host = urllib.parse.urlsplit(u).netloc
    order = []
    if "greenhouse.io" in host or "gh_jid" in u:
        order.append(greenhouse)
    if "lever.co" in host:
        order.append(lever)
    if "ashbyhq.com" in host:
        order.append(ashby)
    if "myworkdayjobs.com" in host:
        order.append(workday)
    if "oraclecloud.com" in host:
        order.append(oracle)
    if "smartrecruiters.com" in host:
        order.append(smartrecruiters)
    order.append(json_ld)
    for fn in order:
        try:
            d = fn(u)
        except Exception:  # noqa: BLE001 - any site failure just means no details
            d = None
        if d and len(d.get("description") or "") > 200:
            if not d.get("pay"):
                d["pay"] = pay_from_text(d["description"])
            return d
    return None


# ------------------------------------------------------- text heuristics

_PAY_RE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?\s?[kK]?(?:\s?(?:-|–|—|to)\s?\$?\s?\d[\d,]*(?:\.\d+)?\s?[kK]?)?"
    r"(?:\s?(?:USD|CAD))?(?:\s?(?:per|/|an?)\s?(?:hour|hr|year|yr|annum|month|week))?", re.I)


def pay_from_text(text):
    for m in _PAY_RE.finditer(text or ""):
        s = m.group(0).strip()
        nums = [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", s)]
        if not nums or max(nums) < 15:  # skip "$5 lunch credit" style noise
            continue
        ctx = text[max(0, m.start() - 160): m.end() + 40].lower()
        if any(w in ctx for w in ("salary", "pay", "compensation", "wage", "hourly", "base", "range", "rate")):
            return s
    return None


_DUR_RE = re.compile(
    r"\b(\d{1,2}|ten|eleven|twelve|ten|eight|nine|six|five|four|three)\s?(?:-|to|–)?\s?(\d{1,2})?[- ]?(week|month)s?\b", re.I)


def duration_from_text(text, terms=None):
    m = _DUR_RE.search(text or "")
    if m:
        a, b, unit = m.groups()
        return f"{a}–{b} {unit}s" if b else f"{a} {unit}s"
    if terms and terms != ["N/A"]:
        return ", ".join(terms)
    return None
