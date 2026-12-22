# GATI Data Pipeline Documentation

MkDocs Material documentation for GATI's labour market intelligence tools:
the Labour Demand Dashboard (BA main version, StepStone version and the
experimental StepStone version 2), the Indian Global Mobility Dashboard, the
Language & Health Infrastructure Map and the Global Skills Mobility News Tracker.
Each tool on the tools landing page links to its page here.

## Local preview

```bash
pip install -r requirements.txt
mkdocs serve
```

Open http://127.0.0.1:8000

## Build

```bash
mkdocs build      # outputs static site to ./site
```

## Deploy (Vercel)

This repo deploys to Vercel as a separate project from the dashboard.
Vercel reads `vercel.json`:

- Build command: `pip install -r requirements.txt && mkdocs build`
- Output directory: `site`

Push to the connected branch and Vercel builds and serves it.

## Structure

- `mkdocs.yml` — site config, navigation, theme
- `docs/` — all content (Markdown)
- `docs/ba/`: main demand dashboard, BA Jobbörse pipeline (Demand dashboard tab), including `ba_kaggle_pipeline.py`
- `docs/tools/`: the other tools (Other tools tab)
- `docs/stylesheets/gati.css` — GATI brand theme
- `docs/assets/` — logos
