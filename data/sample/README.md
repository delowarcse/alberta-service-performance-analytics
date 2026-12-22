# Bundled sample

Small extracts of public open data, so the demo runs with no download. Each
file has a `.provenance.json` next to it with the source URL, licence,
download time (UTC), row count and a SHA-256 checksum of the raw file.

| File | Source | Licence | Rows | Notes |
|---|---|---|---|---|
| `calgary_311_requests.parquet` | [City of Calgary, 311 Service Requests](https://data.calgary.ca/Services-and-Amenities/311-Service-Requests/iahh-g8bj) | Open Government Licence - City of Calgary | 100,072 | 5% seeded random sample of the 2,009,686 requests made from January 1, 2023 to November 30, 2026. Each row has `sample_weight` 20, so weighted counts estimate the real totals. Addresses and coordinates were never downloaded. |
| `calgary_311_calls.parquet` | [City of Calgary, 311 Call Center Daily Statistics](https://data.calgary.ca/d/rz7i-fryz) | Open Government Licence - City of Calgary (the portal's terms; the dataset lists no licence of its own) | 1,376 | Complete: four queues, November 17, 2025 to December 20, 2026. |
| `alis_web_traffic.parquet` | [Government of Alberta, alis.alberta.ca Web Traffic](https://open.alberta.ca/opendata/alis-alberta-ca-web-traffic) | Open Government Licence - Alberta | 46 | Complete: fiscal 2015-16 Q1 to 2026-27 Q2. |

All three were downloaded on December 22, 2026.

Contains information licensed under the Open Government Licence - City of
Calgary. Contains information licensed under the Open Government Licence -
Alberta.

To rebuild from a fresh download:

```bash
perf download                      # about 30 minutes, writes data/raw/
python scripts/make_sample.py      # writes this folder
```

The synthetic ePermit service is not stored here: `perf synth` regenerates it
from a seed in a few seconds.
