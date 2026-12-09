# Set up your own TrendEngine (about 20 minutes)

You'll end up with your own copy: your keys, your Notion database, and your own daily run on GitHub. It costs $0 on free tiers.

## 0. What you need
- A GitHub account. Install [GitHub CLI](https://cli.github.com) and run `gh auth login` once.
- Python 3.11+ and git.
- A Notion workspace where you are the **owner**. On free plans, only owners can create connections.

## 1. Get your copy
On the repo page click **Use this template → Create a new repository** and choose **Private**. Then run:
```powershell
gh repo clone <your-username>/<your-repo>
cd <your-repo>
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\trendengine run-daily --offline --dry-run
```
The last line runs on built-in sample data with no keys. If it prints 5 ideas, your install works.

On macOS/Linux, use `.venv/bin/` instead of `.\.venv\Scripts\`.

## 2. Get your keys
| Key | Where | Needed? |
|---|---|---|
| Gemini | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) → Create API key | yes (AI writer) |
| Groq | [console.groq.com/keys](https://console.groq.com/keys) → Create API key | yes (backup AI) |
| YouTube | [console.cloud.google.com](https://console.cloud.google.com) → new project → *APIs & Services → Library* → enable **YouTube Data API v3** → *Credentials → Create credentials → API key* | yes |
| Notion | see below | yes |
| Apify | [console.apify.com](https://console.apify.com) → *Settings → API & Integrations* | optional backup |
| Reddit | [reddit.com/prefs/apps](https://www.reddit.com/prefs/apps) → *create another app* → type **script**, redirect `http://localhost` | optional |
| Instagram | see section 6 | only for auto-posting |

**Notion.** Notion now calls integrations "connections".
1. In Notion, open **Settings → Connections → + New connection**. If you don't see it, turn on **Developer Mode** in Settings first. Name it `TrendEngine` and pick your workspace.
2. Click **•••** next to the connection and **copy its API token** (`ntn_…`).
3. Create an empty page, for example "TrendEngine". On that page click **••• → Connections**, add **TrendEngine** and confirm.
4. Copy the page's link. You'll paste the whole link into the wizard.

## 3. Run the setup wizard
```powershell
.\.venv\Scripts\trendengine init
```
For each key it shows where to get it. Paste each key and press Enter; the keys stay hidden as you type. The wizard then:
- writes `.env` (git ignores it, so it's never uploaded);
- creates your Notion **Content Ideas** database;
- tests every connection.

You can re-run it at any time to add the optional keys. Existing values are kept when you press Enter.

## 4. Make it yours
Edit `config/settings.yaml`. You don't need to touch any code.
- **Your niche:** `persona` (account, audience, voice, topics to avoid).
- **What to watch:** `seed_queries` (YouTube searches), `subreddits`, and `geos` (Google Trends countries, for example `[US]`, `[IN]`, `[GB]`).
- **Timing:** `timezone` (for example `America/New_York`) and `publishing.slots`.
- **Daily cron:** the run time is set in `.github/workflows/daily.yml`, in **UTC**. The default `0 1 * * *` is 06:30 IST, or 01:00 UTC.

Then preview a real shortlist. Nothing is sent to Notion:
```powershell
.\.venv\Scripts\trendengine run-daily --dry-run
```

## 5. Turn on the daily run
```powershell
gh secret set -f .env
git add -A; git commit -m "My settings"; git push
gh workflow run daily.yml
```
From now on it runs every morning on GitHub, even with your computer off. Ideas appear in Notion with Status **New**.

## 6. Daily use (and optional auto-posting)
1. Open Notion and pick an idea. Its page holds the hooks, script, storyboard, carousel and claims to verify.
2. Record the video. Attach it under **Final media**, or paste a direct file link.
3. Set Status to **Approved**. If you leave **Publish at** empty, it takes the next free slot.

To auto-post, you need an Instagram **Professional (Creator/Business)** account.
1. At [developers.facebook.com](https://developers.facebook.com), create an app and add the **Instagram** product, then open **API setup with Instagram login**.
2. Add your account and generate a token.
3. Run `trendengine init` and paste the token. `trendengine doctor` then prints your `IG_USER_ID`; add it to `.env`.
4. Run `gh secret set -f .env` again.

The hourly job then publishes approved posts. The weekly job pulls their stats and refreshes the token, which needs a `GH_PAT` secret: a fine-grained token for your repo with *Secrets: read & write*.

## Known gotchas
- **Reddit blocks unauthenticated scripts** (403/429). Without the Reddit app, the engine runs on YouTube + Google Trends. The Apify Reddit backup is off by default because it is slow and eats the free credit.
- **Notion's free plan caps uploads at 5 MB.** For larger reels, paste a direct link into Final media, for example a Dropbox link ending in `?dl=1`.
- **AI model names change.** If `doctor` shows Gemini or Groq failing with "model not found", update `llm.gemini_model` / `llm.groq_model` in settings. The provider's error usually names the replacement.
- **Gemini's free daily quota** can run out after a lot of testing. Groq takes over automatically, and the quota resets the next day.
- **Fewer than 5 ideas** on quiet days is normal. Only topics that fit your niche pass. Lower `pipeline.min_niche_fit` to see more.
- **`doctor` is your friend.** It tests every key with a real call and tells you exactly what's wrong.
