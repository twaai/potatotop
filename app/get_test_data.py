"""Download Potatotop's test questions into app/data/ (they're public datasets, fetched from their source, not bundled).

  ARC-Challenge (allenai/ai2_arc, test)          -> science quiz (first 300 questions are used)
  HumanEval (openai/openai_humaneval, test)      -> coding (every 3rd problem, 50 used)
  MMLU anatomy / college & high-school biology   -> harder biology quiz (cais/mmlu, test)
  WikiText-2 raw test, first 150,000 characters  -> "general text" score

Usage:  python get_test_data.py
"""
import os

os.environ.pop("SSLKEYLOGFILE", None)  # some antivirus web-shields set this to a pipe, which crashes Python HTTPS

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
UA = {"User-Agent": "potatotop/0.1 (+https://github.com/twaai/potatotop)"}
SETS = [  # (file prefix, dataset, config, split, how many rows)
    ("arc", "allenai/ai2_arc", "ARC-Challenge", "test", 500),
    ("humaneval", "openai/openai_humaneval", "openai_humaneval", "test", 164),
    ("bio_anatomy", "cais/mmlu", "anatomy", "test", 400),
    ("bio_college_biology", "cais/mmlu", "college_biology", "test", 400),
    ("bio_high_school_biology", "cais/mmlu", "high_school_biology", "test", 400),
]


def rows(dataset, config, split, offset, length=100):
    q = urllib.parse.urlencode({"dataset": dataset, "config": config, "split": split, "offset": offset, "length": length})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://datasets-server.huggingface.co/rows?{q}", headers=UA), timeout=60) as r:
                time.sleep(0.5)  # be polite to the free service
                return json.load(r)
        except Exception as e:
            if attempt == 5:
                raise
            busy = getattr(e, "code", None) == 429  # "too many requests": wait longer
            print(f"  (Hugging Face is busy, retrying in {(20 if busy else 3) * (attempt + 1)}s)")
            time.sleep((20 if busy else 3) * (attempt + 1))


def main():
    DATA.mkdir(exist_ok=True)
    for prefix, ds, cfg, split, n in SETS:
        for off in range(0, n, 100):
            out = DATA / f"{prefix}_{off}.json"
            if out.exists():
                continue
            page = rows(ds, cfg, split, off)
            if not page.get("rows"):
                break
            out.write_text(json.dumps(page), encoding="utf-8")
            print(f"  {out.name}: {len(page['rows'])} rows")
    gen = DATA / "eval_general.txt"
    if not gen.exists():
        text, off = "", 0
        while len(text) < 150_000:
            page = rows("Salesforce/wikitext", "wikitext-2-raw-v1", "test", off)
            if not page.get("rows"):
                break
            # the original wiki.test.raw has " \n" where the Hugging Face copy stores an empty line
            text += "".join(r["row"]["text"] or " \n" for r in page["rows"])
            off += 100
        # Windows line endings, exactly as the original Potatotop runs used, so scores are comparable
        gen.write_text(text[:150_000], encoding="utf-8", newline="\r\n")
        print(f"  eval_general.txt: {len(text[:150_000]):,} characters")
    print("Test data ready in", DATA)


if __name__ == "__main__":
    main()
