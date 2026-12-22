# Global Skills Mobility News Tracker

<span class="env colab">Live · updated every weekday</span>

**Live:** [gsm-news-tracker.vercel.app](https://gsm-news-tracker.vercel.app/)

The tracker shows which way the daily news on global mobility and migration is turning for India's labour mobility goals. It rolls up GATI's Daily Mobility & Migration Briefing, item by item, and updates automatically each weekday morning.

## Where the items come from

The briefing is produced by a scheduled Claude task. Each morning it searches the news, ranks items by how directly they bear on Indian worker mobility (India-specific news first, then destination countries, competitor sending countries and demographic trends), writes a headline and one-line summary for each, tags it, and posts the briefing to Slack. The tracker counts those tags. It is a curated top-line read of the most relevant items, not a census of all mobility news published.

## How items are tagged

**Type of development** is positive, neutral or negative, judged against GATI's core thesis that India's workforce is a solution to labour shortages in developed economies. It is not the tone of the article. A stricter US H-1B rule is negative even when the reporting is neutral, and a new bilateral mobility agreement is positive.

Each item also carries a **theme** (its main topic), a **focus** (the briefing bucket it was filed under, which can be more than one) and the **countries** it concerns. "India" alone means an India-only development.

## Pages

**Dashboard.** The mix of positive, neutral and negative items for a chosen window (7 days, 30 days, 90 days, a year or everything), and the number of items in each daily briefing. Gaps are days with no briefing on file.

**Daily feed.** Every item logged, day by day, with its headline, summary, source and tags. Clicking a tag filters by it, and the feed can be grouped by date, country or theme. An item that concerns several countries appears under each when grouped by country.

**Analysis.** The full log sliced by country, theme, type of development, focus, source or period, with weekly trends, a country by theme heatmap and the publishers behind the items. Everything on the page recalculates from the filters.

## Reading the numbers

**Net developments balance** is the share of positive items minus the share of negative items, in percentage points. The analysis page counts every item logged, so its figures can differ slightly from the dashboard when the same story was logged more than once. The "Hide repeated headlines" option removes those repeats. Publishers on the briefing's exclusion list are marked on the sources chart.
