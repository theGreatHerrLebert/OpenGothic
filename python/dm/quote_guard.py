"""Quote guard (docs/plan-knowledge-base.md §9): find our own texts that copy the game's spoken lines.

Scans every authored text in the claim files (text, review, note) and in the sheets (characters/, places/, every
string at any depth) for runs of six or more words in a row that also occur in a spoken line. A review aid: it misses
short and edited quotes, so curation still reads the text. Prints the place and the line key, never the line itself.

    python3 python/dm/quote_guard.py      # exit code 1 when something matches
"""

import json
import pathlib
import sys

import kb_schema

HERE = pathlib.Path(__file__).resolve().parent
CLAIM_FIELDS = ("text", "review", "note")
SHEET_DIRS = ("characters", "places")
SKIP_KEYS = {"key", "keys", "evidence_keys"}  # keys name lines; they are not text


def shingle_index(lines):
    """{shingle: first line key that contains it}."""
    index = {}
    for key, text in lines.items():
        for shingle in kb_schema._shingles(text):
            index.setdefault(shingle, key)
    return index


def strings(node, path=""):
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for key, value in node.items():
            if key not in SKIP_KEYS:
                yield from strings(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for n, value in enumerate(node):
            yield from strings(value, f"{path}[{n}]")


def matches(text, index):
    keys = sorted({index[s] for s in kb_schema._shingles(text) if s in index})
    return keys


def scan(lines, claims_dir=kb_schema.CLAIMS_DIR, sheet_root=HERE):
    """[(where, line keys)] for every authored text that shares six words in a row with a spoken line."""
    index = shingle_index(lines)
    found = []
    for path in sorted(claims_dir.glob("**/*.jsonl")):
        for number, row in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not row.strip():
                continue
            claim = json.loads(row)
            for field in CLAIM_FIELDS:
                keys = matches(claim.get(field) or "", index)
                if keys:
                    found.append((f"{path.parent.name}/{path.name}:{number} {claim.get('id')} {field}", keys))
    for folder in SHEET_DIRS:
        for path in sorted((sheet_root / folder).glob("*.json")):
            sheet = json.loads(path.read_text(encoding="utf-8"))
            for where, text in strings(sheet):
                keys = matches(text, index)
                if keys:
                    found.append((f"{folder}/{path.name} {where}", keys))
    return found


if __name__ == "__main__":
    corpus = kb_schema.load_corpus()
    if corpus is None:
        sys.exit("no dumps: the quote guard needs lines.json")
    hits = scan(corpus.lines)
    for where, keys in hits:
        print(f"{where}: shares six words in a row with {', '.join(keys[:3])}{' …' if len(keys) > 3 else ''}")
    print(f"{len(hits)} texts quote the game")
    sys.exit(1 if hits else 0)
