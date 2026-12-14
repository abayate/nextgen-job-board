# NextGen Cyber Job Board Bot

Posts new **US** internships, new-grad roles and PhD/research roles into three Discord **forum channels**, one post per job, tagged so students can filter. Every post is sent **silently** (Discord's `@silent` flag), so nobody gets a ping or a phone notification.

| Channel | What goes there | Volume |
|---|---|---|
| 🎓 `#internships` | Internships and co-ops (any title with "intern" or "co-op") | ~70/day |
| 🚀 `#new-grad` | Full-time new-grad and entry-level roles | ~38/day |
| 🔬 `#phd-research` | Roles that require a Master's or PhD (no Bachelor's) | ~8/day |

Each job goes to exactly one channel. Cybersecurity jobs stay in whichever of these fits them and get the 🛡️ Cybersecurity tag.

**Job board website:** https://abayate.github.io/nextgen-job-board/ lists every open US role from the same sources. Students can sort it A–Z, by pay, or newest first, and filter by company tier, field, location, and relocation. It's rebuilt on every run.

Each Discord post shows:
- **Title:** `Company · Job title`. The preview line under it shows pay, location, and duration (duration on internships), so students can scan without opening the post.
- **Card:** the company and its tier (👑 Mag 7, 🔐 Top cyber company, …), the company logo, a 2–3 sentence summary, and pay, location, duration, and relocation. Fields that aren't known are left out instead of saying "Not listed."
- **Buttons:** **Apply**, plus **All <company> jobs**, which opens the website filtered to that company.

Each channel has a pinned, locked "📌 Start here" post that explains the tags and links to the website. When a job closes, its post is renamed `[CLOSED]` and locked.

## Application tracker

The website has a **My applications** tab. On any job, pick a status with "＋ Track" (Saved, Applied, Interviewing, Offer, Rejected). Clicking Apply also offers a one-click "✓ I applied." The tab lists everything you've marked, with the date you applied and your notes, and can export it to a spreadsheet (CSV).
- It's stored only in your browser on that device. There's no login, and no one else can see it.
- To move it to another device, use **Back up** on one and **Restore** on the other.

## Cyber only

The board posts **cybersecurity roles only**. About 90% are security roles. The other ~10% are closely related IT and network roles (sysadmin, network engineering, IT support), and the bot caps those at 10%.
- A job counts as cyber if its title says so (security, cyber, SOC, pen test, threat, IAM, GRC, …), or if it's a technical role at a security company.
- **Sources:** the SimplifyJobs and CS Careers lists, plus the public job boards of ~40 security companies and defense contractors (Cloudflare, Okta, Zscaler, Wiz, Huntress, Dragos, GuidePoint, 1Password, Snyk, Booz Allen, Northrop Grumman, CACI, …). The company boards live in `sources.py`.
- **Specialty tags:** 💠 General Cyber · 🛡️ SOC / Blue Team · 🗡️ Offensive / Red Team · 🧩 AppSec · 🔧 Security Engineering · 📋 GRC / Risk · 🔑 IAM · 🌐 Network / IT
- To remove old posts that aren't cyber: Actions → Run workflow → tick **prune**.

## Company tiers

These are curated in `companies.py`, so edit them freely:
- 👑 **Mag 7**: Apple, Microsoft, Google, Amazon, Meta, Nvidia, Tesla
- 🏢 **Big Tech**: Netflix, Oracle, Salesforce, IBM, Intel, Cisco, OpenAI, Anthropic, Stripe, …
- 🔐 **Top Cyber**: CrowdStrike, Palo Alto Networks, Fortinet, Zscaler, Cloudflare, Okta, SentinelOne, Wiz, …
- 📊 **Big 4**: Deloitte, PwC, EY, KPMG
- 🏛️ **Gov / Defense**: Lockheed Martin, Northrop Grumman, Booz Allen, MITRE, Leidos, national labs, …
- ⭐ **Top YC startup** / 🌱 **YC startup**: matched against Y Combinator's public company list (the [yc-oss API](https://github.com/yc-oss/api)). "Top" is YC's own Top Companies ranking.

## Where the jobs come from

Only curated lists that check every listing, plus the employer's own posting:

| Source | What it adds |
|---|---|
| [SimplifyJobs Summer 2027 Internships](https://github.com/SimplifyJobs/Summer2027-Internships) | The biggest verified internship list (~5k active) |
| [SimplifyJobs New Grad Positions](https://github.com/SimplifyJobs/New-Grad-Positions) | New-grad / entry-level roles (~3k active) |
| [CS Careers (vanshb03) Summer 2027 Internships](https://github.com/vanshb03/Summer2027-Internships) | A second community-verified list; catches roles Simplify misses |
| [CS Careers (vanshb03) New Grad 2027](https://github.com/vanshb03/New-Grad-2027) | Same, for new grad |
| The employer's posting itself (Greenhouse, Lever, Ashby, Workday, Oracle, SmartRecruiters, or any career page with standard job data) | The description used for the summary, plus pay and duration |

Duplicates across lists get merged. Open job boards like Indeed and LinkedIn are left out on purpose: they're full of reposts and scams, and their terms don't allow scraping.

## Forum tags (students filter by these)

Company: 👑 Mag 7 · 🏢 Big Tech · 🔐 Top Cyber · 📊 Big 4 · 🏛️ Gov / Defense · ⭐ Top Startup · 🌱 Startup


Every channel: 🛡️ Cybersecurity · 💻 Software · 🤖 AI/ML/Data · 🔌 Hardware · 📈 Quant · 🧭 Product · 🗽 NJ / NYC · 🏠 Remote · 🧳 Relocation (offered)
Plus 🍂 Off-Season (fall/winter/spring) in `#internships`, and 🎓 Internship / 🚀 Full-time in `#phd-research`.

Only US jobs are posted (in-person anywhere in the US, or US-remote). NJ / NYC is a shortcut for students who'd rather not move. The bot creates these tags itself the first time it runs.

## Cost: $0

- Runs on **GitHub Actions** every 15 minutes (each run queues the next one, since GitHub's own timer is unreliable) (free).
- The website is hosted free on **GitHub Pages**.
- AI summaries use **Google Gemini's free tier**. Make a key at https://aistudio.google.com/apikey, then run `gh secret set GEMINI_API_KEY --repo abayate/nextgen-job-board` and paste it when asked. That's about 20 summaries per run. Without a key, posts get a plain excerpt from the posting instead.
- Optional: an `ANTHROPIC_API_KEY` secret uses Claude instead (paid, a few dollars a month).

**Starting over:** go to Actions → Post jobs to Discord → Run workflow and tick **reset**. The bot deletes every post it made and reposts from scratch.

## One-time setup

### 1. Discord: make the channels (done 2026-12-13)
1. Create a category **CAREERS** with three **Forum** channels: `internships`, `new-grad`, `phd-research`.
2. Category permissions for `@everyone`: allow View Channel and **Send Messages in Posts** (students can reply "applied!" or ask questions), and deny **Create Posts** (only the bot posts jobs). Sync the three channels to the category.
3. In each forum's settings, set Default Sort Order to **Creation Time** and the layout to **List**.
4. Turn on Developer Mode (User Settings → Advanced), then right-click each channel → **Copy Channel ID**.

### 2. Discord: make the bot
1. Go to https://discord.com/developers/applications → **New Application** → name it `NextGen Job Board`.
2. **Bot** tab → **Reset Token** → copy it. Keep it secret: anyone who has it controls the bot.
3. **OAuth2 → URL Generator**: scope `bot`; permissions: View Channels, Send Messages, Send Messages in Threads, Create Public Threads, Embed Links, Manage Channels, Manage Threads. Open the generated URL and add the bot to the NextGen server.
   (Manage Channels lets the bot create the tags; Manage Threads lets it lock closed jobs. To keep its access tight, grant both only on the CAREERS category.)
4. **Let the bot post in CAREERS.** The category denies Create Posts to `@everyone`, and that deny applies to the bot too. Right-click 💼 CAREERS → Edit Category → Permissions → **+** → pick the bot's role (`NextGen Job Board`) → allow **Send Messages and Create Posts**, **Manage Channels**, and **Manage Threads** → Save.

### 3. GitHub: host it
```powershell
gh repo create nextgen-job-board --public --source . --push
```
```powershell
gh variable set DISCORD_CHANNEL_INTERNSHIPS --body "PASTE_INTERNSHIPS_ID"
```
```powershell
gh variable set DISCORD_CHANNEL_NEW_GRAD --body "PASTE_NEW_GRAD_ID"
```
```powershell
gh variable set DISCORD_CHANNEL_PHD --body "PASTE_PHD_ID"
```
```powershell
gh secret set DISCORD_BOT_TOKEN
```
(The last command asks you to paste the token, so it never appears in your shell history.)

Then go to **Actions → Post jobs to Discord → Run workflow** to do the first run. The first run only posts jobs from the last 2 days, so the channel doesn't get flooded.

## Running it locally

```powershell
$env:DRY_RUN="1"; $env:MAX_POSTS_PER_RUN="5"; python jobbot.py
```
`DRY_RUN=1` prints the posts instead of sending them.

## Tuning (in `jobbot.py`)
- `MAX_POSTS_PER_RUN` (default 30): cap per run
- `AI_MAX_PER_RUN` (default 25): AI summaries per run
- `CYBER_RE` / `LOCAL_RE` / `RELO_YES`: what counts as Cybersecurity, NJ/NYC, or relocation offered
- `is_us_job`: the US-only filter
- `FEEDS`: add another list that uses the same `listings.json` format
- Schedule: `cron` line in `.github/workflows/post-jobs.yml`
