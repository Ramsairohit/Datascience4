# Data provenance

Kieran Hunt and Hannah Bloomfield (2025). [Daily electricity demand data for Indian states (2014–2024), v1.0](https://doi.org/10.5281/zenodo.14983362). Zenodo. Provided under [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/). No endorsement is implied.

The bundled [corrected_peak_met_MW.csv](https://zenodo.org/api/records/14983362/files/corrected_peak_met_MW.csv/content) is the original file. The date column starts on 1 January 2013 and ends on 28 April 2024, despite the shorter period in the dataset title.

- Source MD5 from Zenodo is `26f1531a7e045f78fb7a7c7f6e008a9d`.
- Pinned SHA-256 is `d2e46e45501d0a77cc13acac42cdd141ada4a8bbadae024897f999ea3d1b44ec`.
- The project reads eight region columns. It removes identical selected values for the same date, quarantines ambiguous dates, checks positive finite MW readings, and builds fixed calendar windows. Predictions, aggregate metrics and charts are derived outputs.
- The corrected archive may contain later revisions. It has no historical publication timestamps. The replay assumes a completed day's reading is available the next morning. A live system would need timestamped vintages and a freshness check.
