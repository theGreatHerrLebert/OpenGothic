# Knowledge base claims

Curated claims, one JSON object per line, one file per area or subject (`taverne_kreuzung.jsonl`, …). The format,
the vocabulary and the rules are in `docs/plan-knowledge-base.md` and `kb_vocabulary.json`; `kb_schema.py` checks
every file here (`python3 python/dm/kb_schema.py`) and `test_kb_schema.py` fails if one does not pass. Our own words
only: no claim text may share six words in a row with a spoken line, and raw script guards stay in `dm_runtime/`.
