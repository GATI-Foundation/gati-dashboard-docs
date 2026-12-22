# StepStone Version 2

<span class="env jsx">Experimental · static site</span>

**Live:** [job-demand-version-v2.vercel.app](https://job-demand-version-v2.vercel.app/germany.html) · **Repo:** `GATI-Foundation/job-demand-version-v2`

Version 2 is a reworked StepStone dashboard, published next to the current StepStone version so the changes can be reviewed before they replace it. It reads the same StepStone postings, produced by the same three-stage pipeline described in this tab. What changes is how the postings are prepared for publication and how the dashboard counts and explains them. The landing page lists it as an experimental version of the Labour Demand Dashboard.

## What changes from the StepStone version

**Counting.** Every figure is counted only within the sector's own occupations. A posting whose ISCO-08 code falls outside the sector's occupational groups is left out of that sector's totals instead of appearing as a stray occupation. The same publication rules also leave out duplicates, postings without an occupation code and postings whose employer sector is unclear, and the dashboard states how many each rule removed.

**What is published.** The public data files carry totals and codes only. A build step (`scripts/build-public-data.mjs`) drops the posting text, company names, links and salary text, replaces job and employer identifiers with one-way hashes, removes email addresses and phone numbers from job titles, and pre-computes the visa and job requirement tags. The full files stay in a git-ignored `data-private/` folder and never reach the site.

**Explanations.** Each tab carries a Data notes panel with the source, dates, counts, exclusions and limitations behind it. Each chart has a small "i" next to its title that opens a short explanation of what the chart shows and how to read it.

These changes were also proposed on the current StepStone dashboard as pull requests #1 to #6 on `GATI-Foundation/job-demand-dashboard`. The BA main dashboard uses the same build step, publication rules and notes, which are described in [Schema & Publishing](../ba/publishing.md).

## Status

Version 2 is experimental and under review. Its figures can differ from the current StepStone version because of the stricter counting.
