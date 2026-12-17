# Offline commerce catalogue

With Python 3.11+ and sibling ddon-data, ddon-members and ddon-shop checkouts,
run from ddon-data with the decoded packet JSON available locally.

```powershell
python -X utf8 -I research/03040008/catalogue/extract.py
```

Use `--root` for the directory containing the checkouts and `--out` for a comparison
directory. Compare both JSONL files byte for byte with this snapshot. Source paths
in catalogue.jsonl are relative to packets/decrypted_json. Identical observations
share a source list. Different values for the same ID remain separate. The export
drops per-player box draws and takes only event and reward fields from category info.

| 03040008 response data | Count |
|---|---:|
| GP display records across 112 lineups | 122 |
| Normal lots 266–270 | 5 |
| Finite boxes (93) | 1 |
| Festival event and category | 2 |

pages.jsonl indexes 61 shop lot documents and 360 matching members notices by
repository path, title, keyword and SHA-256 of UTF-8 text with normalized newlines.
It indexes recovered MDX. An announcement alone cannot establish odds, a purchase
ID or availability in 2.3. See the [spec](../../../specs/011-commerce-recovery/spec.md)
and ddon-data-s2/tools/catalogue for the compatibility filter.
