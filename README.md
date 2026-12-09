# TrendEngine

A daily, automated shortlist of pre-validated content ideas for an AI + careers Instagram account. Every idea arrives with a hook, a script and a storyboard attached.

```
 YouTube ─┐                                                          ┌─> Notion "Content Ideas" (you review)
 Reddit  ─┼─> collect ─> cluster ─> score ─> draft ─> digest/Notion ─┤        │ Status = Approved
 Trends  ─┘   (fallback    (embeddings   (velocity, convergence,     │        v
               chains)      or fuzzy)     lifecycle, LLM niche +     │   hourly publisher ─> Instagram
                                          emotion, novelty)          │        │
                                                                     └── weekly insights ─> re-weight scoring
```

> **Setting up your own copy?** Follow [SETUP.md](SETUP.md). It takes about 20 minutes, and `trendengine init` walks you through every key.

It runs at **$0** on free tiers: GitHub Actions, YouTube Data API, Reddit API, the Google Trends RSS feed, Apify's free credit, Gemini/Groq, Notion and the Instagram API.

## How a day works
1. **06:30 IST.** The `daily` workflow:
   - pulls rising items from YouTube, Reddit and Google Trends;
   - clusters them into topics and scores their virality;
   - drafts the top 5 (8 hooks ranked by an LLM judge, a 35-50s script, a shot-by-shot storyboard, a caption, and a carousel version);
   - adds them to Notion as `New`.
2. **You** open Notion, pick what you like and edit freely. Then you record the reel, attach it to **Final media**, and set Status to **Approved**. Setting **Publish at** is optional; if you leave it empty, the next free slot (13:00 / 19:00 / 21:00) is used.
3. **Every hour** the `publish` workflow moves Approved items to `Scheduled`, publishes anything due, and writes the permalink back to Notion.
4. **Sundays** the `feedback` workflow:
   - pulls views, reach, saves, shares, likes and comments into Notion;
   - measures which score factors actually predicted engagement and suggests new weights;
   - refreshes the 60-day Instagram token.

Nothing is published unless you set it to Approved.

## Virality score (0-100)
| factor | what it measures |
|---|---|
| velocity | growth per hour as a z-score against each subreddit's/channel's own 30-day baseline. Plus a YouTube *outlier ratio* (views far above channel size). |
| convergence | the same topic rising on 1, 2 or 3 platforms (×1.0 / ×1.4 / ×1.8). The strongest signal. |
| lifecycle | `early` (<48h, not falling) is boosted. `peaked` (old, or Trends slope negative) is penalised. |
| emotion | LLM rating of fear (job security), money, status, curiosity and controversy |
| niche fit | LLM rating against the persona in `config/settings.yaml`. Off-niche topics are dropped. |
| format fit | can it be shown in a 30-45s reel? |
| novelty | similarity to anything shortlisted in the last 30 days. Near-duplicates are skipped. |

Every idea carries a one-line *why it scored* explanation. The weights live in `config/settings.yaml`, and the feedback loop tunes them.

## Quick start (local)
```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\trendengine run-daily --offline --dry-run   # sample data + fake LLM, no keys needed
.\.venv\Scripts\python -m pytest
```
Then copy `.env.example` to `.env`, fill in keys, and run:
```powershell
.\.venv\Scripts\trendengine doctor             # checks every key/connection
.\.venv\Scripts\trendengine shortlist          # live data, scored, no drafts
.\.venv\Scripts\trendengine run-daily --dry-run  # live data + drafts, nothing sent to Notion
.\.venv\Scripts\trendengine notion-init        # creates the database once; put the id in .env
.\.venv\Scripts\trendengine run-daily          # the real thing
.\.venv\Scripts\trendengine publish-due --dry-run
```
Digests are written to `state/reports/YYYY-MM-DD.md`, with one storyboard file per idea in `state/reports/storyboards/`. The storyboard shot lists use the format your Kallaway / documentary-style editing skills take as input.

## One-time setup (all free)
1. **YouTube** – In console.cloud.google.com, create a project, enable *YouTube Data API v3*, and create an API key. Set it as `YOUTUBE_API_KEY`.
2. **Reddit** – At reddit.com/prefs/apps, create an app of type *script* and set `REDDIT_CLIENT_ID` and `REDDIT_CLIENT_SECRET`. Reddit may require approval for new API apps. Reddit blocks every unauthenticated route (JSON, RSS) from scripts, so this app is the only free, reliable way to get Reddit data. An Apify Reddit backup exists (`apify.reddit_fallback: true`), but it is off by default: in testing it took 7+ minutes and $0.14 for 11 posts.
3. **Gemini** – Get a key at aistudio.google.com/apikey (`GEMINI_API_KEY`). It is also used for embeddings.
4. **Groq** – Get a key at console.groq.com/keys (`GROQ_API_KEY`). It is the fallback LLM.
5. **Apify** – Copy your token from console.apify.com → Settings → Integrations (`APIFY_TOKEN`). The free $5/month credit covers the fallbacks and the Trends 7-day slopes.
6. **Notion**
   1. Go to notion.so/profile/integrations → *New internal integration* (`NOTION_TOKEN`).
   2. Create a page, then open ••• → *Connections* → add your integration.
   3. Copy the page id (`NOTION_PARENT_PAGE_ID`).
   4. Run `trendengine notion-init` and save the printed `NOTION_DATABASE_ID`.
7. **Instagram** – This needs an Instagram *Business or Creator* account.
   1. At developers.facebook.com, create an app and add the *Instagram* product → *API setup with Instagram login*.
   2. Add your account and generate a token with `instagram_business_basic`, `instagram_business_content_publish` and `instagram_business_manage_insights`.
   3. Set the token as `IG_ACCESS_TOKEN`.
   4. `trendengine doctor` prints your `user_id`. Set it as `IG_USER_ID`.
   5. Development mode is fine for your own account.
8. **GitHub**
   1. Create a **private** repo and push this folder.
   2. Add every key above as an Actions secret.
   3. Add a `GH_PAT` secret: a fine-grained token for this repo with *Secrets: read & write*. The weekly job uses it to store the refreshed Instagram token.
   4. Run the `daily` workflow once from the Actions tab.

### Media for publishing
Instagram downloads the file from a public URL. A file uploaded to Notion's **Final media** works, because the engine fetches a fresh signed link just before publishing. However, Notion's free plan caps uploads at 5 MB. For bigger reels, paste an **external link** into Final media instead, from any host that serves the raw file directly (for example a Dropbox link ending in `?dl=1`, or Cloudinary's free tier). Use MP4 (H.264/AAC) at 9:16.

Set **Format** to `Reel`, `Carousel` (attach 2-10 images/videos in order) or `Image`.

## Reliability design
- **Fallback chains.** YouTube API → Apify. Reddit OAuth → public JSON (→ Apify, opt-in). Trends RSS → Apify. A failing source marks the run *degraded* in the digest, and the run continues.
- **LLM router.** Gemini → Groq, with:
  - JSON validated against typed models, and a retry that feeds the error back;
  - a daily call budget (`llm.max_calls_per_day`) and request pacing for free-tier limits;
  - responses cached in SQLite, so a rerun costs no quota;
  - a keyword fallback if no LLM is reachable.
- **Hallucination guard.** Scripts may only cite URLs the engine actually collected. Anything else is flagged `[UNSOURCED - verify manually]` in *Claims to verify*.
- **Idempotent.** Ideas are keyed by a topic hash, so a rerun updates the score and never duplicates a Notion page or overwrites your edits.
- **State.** The SQLite database (baselines, history, caches) and the reports live on an orphan `state` branch (`scripts/state.sh`). They hold only public trend data, never secrets.

GitHub minutes: hourly publisher ~750 + daily ~150 + weekly ~20, which is under the 2,000 free minutes per month for private repos.

## Layout
```
config/settings.yaml        persona, seeds, subreddits, weights, slots, budgets
src/trendengine/
  sources/   youtube.py reddit.py trends.py apify.py base.py(fallback chain) collect.py
  pipeline/  cluster.py score.py generate.py
  llm/       providers.py(Gemini, Groq) router.py fake.py(offline)
  prompts/   system.md rate_clusters.md ideate.md judge_hooks.md write.md   <- edit freely
  sinks/     notion.py digest.py
  publish/   instagram.py
  feedback/  reweight.py
  engine.py  cli.py
.github/workflows/  daily.yml publish.yml feedback.yml ci.yml
```

## Tuning
- **Niche.** Edit `persona`, `sources.youtube.seed_queries` and `sources.reddit.subreddits`.
- **More or fewer ideas.** Change `pipeline.shortlist_size`. Each idea costs 3 LLM calls.
- **Stricter filter.** Raise `pipeline.min_niche_fit`.
- **Voice and structure.** Edit the markdown prompts in `src/trendengine/prompts/`.
- **Let the feedback loop apply weights on its own.** Set `feedback.auto_apply: true`. It only acts after `feedback.min_posts` posts have metrics.
