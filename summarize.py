"""Short, student-friendly job summaries.

Provider order (first one configured wins):
  1. GEMINI_API_KEY     -> Google Gemini free tier ($0; key from aistudio.google.com)
  2. ANTHROPIC_API_KEY  -> Claude (paid, a few dollars a month)
  3. nothing            -> plain extract of the first sentences of the posting
Returns {"summary": str, "pay": str|None, "duration": str|None}.
"""

import json
import os
import re
import urllib.request

PROMPT = """You write job blurbs for a college cybersecurity/tech club's Discord job board.
Read the posting and reply with ONLY a JSON object, no code fence:
{{"summary": "2-3 plain-English sentences (max 60 words) on what the person will actually do and the main skills wanted. No hype, no company boilerplate.",
 "pay": "pay as written, e.g. \\"$30-$40/hr\\" or \\"$120,000-$150,000/yr\\", or null if not stated",
 "duration": "internship length, e.g. \\"12 weeks\\" or \\"May-Aug 2027\\", or null if not stated",
 "relocation": "\\"Offered\\" if relocation help or intern housing/stipend is mentioned, \\"Not offered\\" if the posting says no relocation, otherwise null"}}

Job title: {title}
Company: {company}
Posting:
{text}"""


def _post(url, headers, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode("utf-8", errors="replace")
        try:
            return json.loads(raw)
        except ValueError:
            raise RuntimeError(f"non-JSON reply (HTTP {r.status}, {r.headers.get('Content-Type')}): {raw[:200]!r}") from None


def _parse(raw):
    m = re.search(r"\{.*\}", raw, re.S)
    data = json.loads(m.group(0)) if m else {}
    out = {k: (data.get(k) or None) for k in ("summary", "pay", "duration", "relocation")}
    for k in ("pay", "duration", "relocation"):
        if isinstance(out[k], str) and out[k].strip().lower() in ("null", "none", "n/a", "not stated"):
            out[k] = None
    return out


def ai_provider():
    """Which AI service is configured, if any."""
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude"
    return None


def ai_summary(title, company, text):
    prompt = PROMPT.format(title=title, company=company, text=text[:6000])
    provider = ai_provider()
    if provider == "gemini":
        model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {
            "x-goog-api-key": os.environ["GEMINI_API_KEY"],
            "Content-Type": "application/json",
        }, {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 400,
                                 "responseMimeType": "application/json"}})
        parts = r["candidates"][0]["content"]["parts"]
        return _parse("".join(p.get("text", "") for p in parts))
    if provider == "claude":
        r = _post("https://api.anthropic.com/v1/messages", {
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }, {"model": os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5"), "max_tokens": 300,
            "messages": [{"role": "user", "content": prompt}]})
        return _parse("".join(b.get("text", "") for b in r.get("content", [])))
    return None


def plain_summary(text):
    """No-AI fallback: first couple of real sentences from the posting."""
    text = text or ""
    # Jump to the part that describes the work, past company boilerplate.
    m = re.search(r"what you('|’)ll do|what you will do|responsibilities|in this role|the role|you will|"
                  r"the opportunity|job description|position summary|key duties", text, re.I)
    if m:
        text = text[m.start():]
    skip = re.compile(r"equal opportunity|about us|who we are|our mission|apply|benefits|©|location:|salary|"
                      r"\$\d|acquired|nasdaq|nyse|career should|\d{5}", re.I)
    sents = [re.sub(r"^(what you('|’)ll do|responsibilities|key duties)\s*:?\s*", "", s.strip(), flags=re.I)
             for s in re.split(r"(?<=[.!?])\s+|\n", text) if len(s.split()) >= 8 and not skip.search(s)]
    out = ""
    for s in sents:
        if len(out) + len(s) > 280:
            break
        out += s + " "
    out = out.strip()
    return (out[0].upper() + out[1:]) if out else None
