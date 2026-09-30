# FINsight Methodology

## Company selection

The project will select a manageable set of public companies with:

- sufficient quarterly observations across the targeted period
- a mix of business models
- a mix of AI-exposure and comparison groups
- defensible and transparent classification

The classification will be descriptive and evidence-based rather than causal.

## Data-quality approach

Data quality checks will include:

- duplicate record detection
- missing company IDs or missing dates
- invalid calendar periods
- inconsistent units
- duplicate company-period-concept combinations
- unexpected sign conventions
- early stage reconciliation checks

Any unsupported or ambiguous metric will be marked unavailable instead of approximated.

## Standardized analytics layer

Raw XBRL concepts will be mapped into a normalized table containing:

- company
- cik
- ticker
- industry
- filing_date
- period_end
- fiscal_year
- fiscal_quarter
- concept
- raw_tag
- value
- unit
- source_quarter
- adsh

The next stage will create a metrics layer for KPI calculations such as revenue growth, operating margin, cash flow, and budget variance.

## AI-era analysis

The AI-era analysis will compare the post-2023 period to prior periods without claiming direct causality. The language will remain descriptive and grounded in observed trends.

Examples of valid phrasing:

- "performance changed during the post-2023 AI expansion period"
- "the selected group showed different trajectories"
- "a pattern coincided with the period of AI-related investment activity"

This project will avoid unsupported statements such as "AI caused revenue growth."
