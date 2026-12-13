"""Company tiers used for tags, badges and website filters.

Each tier maps a company name (as job lists spell it) to its main website
domain, which is used for the logo. Matching ignores case, punctuation and
suffixes like "Inc", and also accepts names that start with the entry
("Amazon Web Services" matches "Amazon").

Edit these lists freely; the bot picks up changes on the next run.
"""

import json
import re
import urllib.request

MAG7 = {
    "Apple": "apple.com", "Microsoft": "microsoft.com", "Google": "google.com", "Alphabet": "abc.xyz",
    "Amazon": "amazon.com", "AWS": "aws.amazon.com", "Meta": "meta.com", "Nvidia": "nvidia.com",
    "Tesla": "tesla.com",
}

BIG_TECH = {
    "Netflix": "netflix.com", "Oracle": "oracle.com", "Salesforce": "salesforce.com", "Adobe": "adobe.com",
    "IBM": "ibm.com", "Intel": "intel.com", "Cisco": "cisco.com", "AMD": "amd.com", "Qualcomm": "qualcomm.com",
    "Broadcom": "broadcom.com", "Uber": "uber.com", "Airbnb": "airbnb.com", "LinkedIn": "linkedin.com",
    "Dell": "dell.com", "HP": "hp.com", "Hewlett Packard Enterprise": "hpe.com", "ServiceNow": "servicenow.com",
    "Workday": "workday.com", "Intuit": "intuit.com", "PayPal": "paypal.com", "Snowflake": "snowflake.com",
    "Databricks": "databricks.com", "Stripe": "stripe.com", "OpenAI": "openai.com", "Anthropic": "anthropic.com",
    "Bloomberg": "bloomberg.com", "Samsung": "samsung.com", "ByteDance": "bytedance.com", "TikTok": "tiktok.com",
    "Spotify": "spotify.com", "Shopify": "shopify.com", "Palantir": "palantir.com", "Datadog": "datadoghq.com",
    "Atlassian": "atlassian.com", "VMware": "vmware.com", "Pinterest": "pinterest.com", "Snap": "snap.com",
    "DoorDash": "doordash.com", "Block": "block.xyz", "Coinbase": "coinbase.com", "Roblox": "roblox.com",
    "Micron": "micron.com", "Texas Instruments": "ti.com", "Siemens": "siemens.com",
}

TOP_CYBER = {
    "CrowdStrike": "crowdstrike.com", "Palo Alto Networks": "paloaltonetworks.com", "Fortinet": "fortinet.com",
    "Zscaler": "zscaler.com", "Cloudflare": "cloudflare.com", "Okta": "okta.com", "SentinelOne": "sentinelone.com",
    "Rapid7": "rapid7.com", "Tenable": "tenable.com", "Check Point": "checkpoint.com", "Proofpoint": "proofpoint.com",
    "Mandiant": "mandiant.com", "Wiz": "wiz.io", "Snyk": "snyk.io", "Arctic Wolf": "arcticwolf.com",
    "Darktrace": "darktrace.com", "Splunk": "splunk.com", "Trellix": "trellix.com", "Sophos": "sophos.com",
    "Qualys": "qualys.com", "CyberArk": "cyberark.com", "Varonis": "varonis.com", "Abnormal Security": "abnormalsecurity.com",
    "1Password": "1password.com", "Chainguard": "chainguard.dev", "Huntress": "huntress.com", "Red Canary": "redcanary.com",
    "Trail of Bits": "trailofbits.com", "NCC Group": "nccgroup.com", "Bishop Fox": "bishopfox.com",
    "Recorded Future": "recordedfuture.com", "Akamai": "akamai.com", "F5": "f5.com", "Netskope": "netskope.com",
    "Illumio": "illumio.com", "Vanta": "vanta.com", "Drata": "drata.com", "Tanium": "tanium.com",
    "Expel": "expel.com", "Cisco Talos": "talosintelligence.com", "Gen Digital": "gendigital.com",
    "Trend Micro": "trendmicro.com", "Kaspersky": "kaspersky.com", "Imperva": "imperva.com", "Securonix": "securonix.com",
    "Cribl": "cribl.io", "Axonius": "axonius.com", "Semgrep": "semgrep.dev", "Socket": "socket.dev",
    "Coalfire": "coalfire.com", "Optiv": "optiv.com", "Secureworks": "secureworks.com", "BlackBerry": "blackberry.com",
}

BIG_4 = {
    "Deloitte": "deloitte.com", "PwC": "pwc.com", "PricewaterhouseCoopers": "pwc.com", "EY": "ey.com",
    "Ernst & Young": "ey.com", "KPMG": "kpmg.com",
}

GOV_DEFENSE = {
    "Lockheed Martin": "lockheedmartin.com", "Northrop Grumman": "northropgrumman.com", "RTX": "rtx.com",
    "Raytheon": "rtx.com", "General Dynamics": "gd.com", "Boeing": "boeing.com", "BAE Systems": "baesystems.com",
    "Leidos": "leidos.com", "Booz Allen Hamilton": "boozallen.com", "SAIC": "saic.com", "CACI": "caci.com",
    "MITRE": "mitre.org", "The Aerospace Corporation": "aerospace.org", "Aerospace Corporation": "aerospace.org",
    "Anduril": "anduril.com", "L3Harris": "l3harris.com", "Johns Hopkins Applied Physics Laboratory": "jhuapl.edu",
    "Johns Hopkins APL": "jhuapl.edu", "Sandia National Laboratories": "sandia.gov",
    "Lawrence Livermore National Laboratory": "llnl.gov", "Los Alamos National Laboratory": "lanl.gov",
    "Oak Ridge National Laboratory": "ornl.gov", "MIT Lincoln Laboratory": "ll.mit.edu", "Peraton": "peraton.com",
    "ManTech": "mantech.com", "Parsons": "parsons.com", "Shield AI": "shield.ai", "SpaceX": "spacex.com",
    "Blue Origin": "blueorigin.com", "General Atomics": "ga.com", "Huntington Ingalls Industries": "hii.com",
    "Battelle": "battelle.org", "NASA": "nasa.gov", "Jet Propulsion Laboratory": "jpl.nasa.gov",
    "Lawrence Berkeley National Laboratory": "lbl.gov", "Argonne National Laboratory": "anl.gov",
    "Brookhaven National Laboratory": "bnl.gov", "Fermilab": "fnal.gov", "Fermi National Accelerator Laboratory": "fnal.gov",
    "Pacific Northwest National Laboratory": "pnnl.gov", "National Renewable Energy Laboratory": "nrel.gov",
    "Idaho National Laboratory": "inl.gov", "SLAC National Accelerator Laboratory": "slac.stanford.edu",
}

# Tier name -> companies. Order = priority when a company is in more than one.
TIERS = {
    "Mag 7": MAG7,
    "Top Cyber": TOP_CYBER,
    "Big 4": BIG_4,
    "Big Tech": BIG_TECH,
    "Gov / Defense": GOV_DEFENSE,
}

_SUFFIX = re.compile(r"\b(inc|llc|ltd|corp|corporation|co|company|plc|group|holdings|technologies|lp|llp|us|usa)\b")


def norm(name):
    s = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower().replace("&", " and "))
    s = _SUFFIX.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


_INDEX = []  # (normalized alias, tier, domain), longest first
for _tier, _cos in TIERS.items():
    for _name, _dom in _cos.items():
        _INDEX.append((norm(_name), _tier, _dom))
_INDEX.sort(key=lambda t: -len(t[0]))


# Names that start like a tiered company but aren't it.
NOT_TIERED = {"apple bank", "apple leisure", "meta financial", "intel471", "block island"}


def tier_of(company):
    """Return (tier, domain) or (None, None)."""
    n = norm(company)
    if any(n == x or n.startswith(x + " ") for x in NOT_TIERED):
        return None, None
    for alias, tier, dom in _INDEX:
        if n == alias or n.startswith(alias + " "):
            return tier, dom
    return None, None


# ------------------------------------------------------------- YC startups

YC_URL = "https://yc-oss.github.io/api/companies/all.json"


def load_yc():
    """{normalized name: {"top": bool, "logo": url, "site": url, "batch": str}} for live YC companies."""
    try:
        req = urllib.request.Request(YC_URL, headers={"User-Agent": "nextgen-job-board-bot"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
    except Exception as e:  # noqa: BLE001 - startup tags are a bonus, not required
        print(f"YC list unavailable: {e}")
        return {}
    out = {}
    for c in data:
        if c.get("status") not in ("Active", "Public"):
            continue
        out[norm(c.get("name"))] = {
            "top": bool(c.get("top_company")),
            "logo": c["small_logo_thumb_url"] if str(c.get("small_logo_thumb_url") or "").startswith("https://")
                    and "missing" not in str(c.get("small_logo_thumb_url")) else None,
            "site": c.get("website"),
            "batch": c.get("batch"),
        }
    return out


def logo_url(domain):
    return f"https://www.google.com/s2/favicons?domain={domain}&sz=128" if domain else None
