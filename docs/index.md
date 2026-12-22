---
hide:
  - navigation
  - toc
---

<div class="gati-hero" markdown="1">
<img class="gati-hero__logo" src="assets/gati-logo-white.svg" alt="GATI">
<p class="gati-hero__tagline">
How GATI's labour market intelligence tools are built: where each tool's data comes from, how it is classified and checked, and how it is kept up to date.
</p>
<span class="gati-hero__sub">Global Access to Talent from India</span>
<div class="gati-hero__cta">
<a class="primary" href="ba/">Labour Demand Dashboard →</a>
<a class="ghost" href="https://landing-page-for-all-tools.vercel.app/" target="_blank">All tools</a>
</div>
</div>

## What this site documents

GATI's tools answer five questions about skills mobility from India: where employers abroad are hiring, who is ready to go from Indian states, where Indian talent already works, where candidates can train at home, and which policy changes are shifting the picture. The [tools page](https://landing-page-for-all-tools.vercel.app/) links to each of them, and each tool links back here to its documentation. The pages explain the sources, the classification and checks, the files each tool reads and how a refresh is done, so that every figure can be traced and every tool can be rebuilt by someone new to it.

## Labour Demand Dashboard

The main [Labour Demand Dashboard](https://beta-job-demand-version.vercel.app/) is built on public employment service data. For Germany it reads every vacancy open on the Federal Employment Agency's Jobbörse in healthcare, hospitality, construction and logistics, codes each one to an ISCO-08 occupation with the agency's own classification, and checks the result against its official vacancy, shortage and approval statistics. For Canada it reads Job Bank's monthly open data, codes each posting from its NOC code to ISCO-08 with the Statistics Canada concordance, and publishes the same four sector dashboards. For Taiwan it reads the Taiwanjobs vacancy list of the Ministry of Labor and codes each posting through the Taiwan Standard Occupational Classification to ISCO-08. Further countries will be added to the same dashboard. The **Demand dashboard** tab documents each country: [Germany](ba/index.md), [Canada](canada/index.md) and [Taiwan](taiwan/index.md).

The [StepStone version](https://job-demand-dashboard.vercel.app/) is kept next to it so the two sources can be compared. It is built from a dated scrape of StepStone Germany in three stages, cleaned and classified in Colab, translated in Kaggle and given employer sectors in an in-dashboard tool. The **StepStone version** tab documents it, starting with [The Full Pipeline](overview/pipeline-overview.md). [StepStone version 2](pipeline/version-2.md) is an experimental rework of that dashboard under review.

## Other tools

The [Indian Global Mobility Dashboard](tools/mobility.md) shows Indians living and working in ten destination countries, as stocks and annual flows, benchmarked against all foreign nationals and drawn from national statistics offices, Eurostat and the OECD.

The [Language & Health Infrastructure Map](tools/infrastructure-map.md) places German language institutes, exam centres, skilling centres, accredited health facilities and medical and nursing colleges across India, as raw counts from official registers.

The [Global Skills Mobility News Tracker](tools/news-tracker.md) rolls up GATI's daily mobility and migration briefing, with each item tagged by whether it helps or hinders India's labour mobility goals.

The Labour Supply Dashboard, starting with Assam, is in development. Its documentation will be added when it launches.

## Principles shared by every tool

Every figure names its source, and figures from different sources are never mixed in one calculation. Occupations follow ISCO-08 and employer sectors follow ISIC Rev.4, validated against the official reference tables, so results compare across countries. Tools show counts as collected, with notes on gaps and estimates, rather than composite scores. Each tool says whether it is a dated snapshot or updated on a schedule, and the data notes inside each tool carry the same definitions as these pages.

---

<small>GATI operates under The Convergence Foundation. This documentation describes the data engineering behind its labour market intelligence tools.</small>
