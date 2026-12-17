#!/usr/bin/env python3
"""Build Srigna School once from pinned, checksum-verified public snapshots."""
import argparse
import csv
import gzip
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

from corpus import EXCLUDE, MODEL, clean, shards, staging, user_lessons, writer
from validate import DATA, ROOT, lesson_errors, read_json, validate

SOURCES = {
    "dolly": (
        "databricks-dolly-15k.jsonl",
        "databricks/databricks-dolly-15k/resolve/bdd27f4d94b9c1f951818a7da7fd7aeea5dbff1a/databricks-dolly-15k.jsonl",
        "2df9083338b4abd6bceb5635764dab5d833b393b55759dffb0959b6fcbf794ec"),
    "oasst1": (
        "2023-04-12_oasst_ready.messages.jsonl.gz",
        "OpenAssistant/oasst1/resolve/fdf72ae0827c1cda404aff25b6603abec9e3399b/2023-04-12_oasst_ready.messages.jsonl.gz",
        "286a6e9a5a413b3272ae9c0b5a20d327983dea1c24342ae28cb244a6da65185c"),
    "simplewiki": (
        "simple-20220301.parquet",
        "legacy-datasets/wikipedia/resolve/97a0b052c326b45fb68593a14972d9eed884cd17/data/20220301.simple/train-00000-of-00001.parquet",
        "3e31369bc377665291427b7a1398408b040d1a07852664e645af3c1e5170cdae")
}
# Reserve three real human-authored Dolly rows as replaceable initial email examples.
EMAIL_LINES = {1194, 11643, 13360}
WIKI_COUNT = 30_000


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(source, cache):
    name, url, sha = SOURCES[source]
    path = cache / name
    cache.mkdir(exist_ok=True, parents=True)
    if path.exists() and digest(path) == sha:
        return path
    print(f"Downloading {source}…", flush=True)
    request = Request("https://huggingface.co/datasets/" + url,
                      headers={"User-Agent": "Srigna-School-data/1.0"})
    for attempt in range(3):
        try:
            with tempfile.TemporaryDirectory(dir=cache) as folder:
                temp = Path(folder) / name
                with urlopen(request, timeout=120) as stream, temp.open("wb") as output:
                    shutil.copyfileobj(stream, output)
                if digest(temp) != sha:
                    raise OSError(f"{name}: SHA-256 mismatch")
                os.replace(temp, path)
                return path
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def acceptable(text):
    return not (MODEL.search(text) or EXCLUDE.search(text))


def dolly(path, emails):
    with path.open(encoding="utf-8") as stream:
        for i, line in enumerate(stream, 1):
            row = json.loads(line)
            context, task, answer = (clean(row[key]) for key in ("context", "instruction", "response"))
            if len(task) < 8 or (row["context"].strip() and not context):
                continue
            if context:
                task = context + "\n\n" + task
            if not acceptable(task + "\n" + answer):
                continue
            if i in EMAIL_LINES:
                emails.append({"id": f"emails-{len(emails)+1:06d}", "type": "task",
                               "topic": "email", "task": task, "answer": answer})
            else:
                yield {"type": "task", "topic": row["category"], "task": task, "answer": answer}


def reviewed(row):
    if (row["lang"] != "en" or row.get("deleted") or row.get("synthetic") is not False
            or row.get("review_result") is not True or not row.get("text")):
        return False
    labels = row.get("labels") or {}
    for name in ("spam", "lang_mismatch", "pii", "not_appropriate", "hate_speech", "sexual_content", "fails_task"):
        if labels.get(name, {}).get("value", 0) > 0:
            return False
    return acceptable(row["text"])


def oasst(path):
    prompts, replies = {}, {}
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            msg = json.loads(line)
            if msg.get("role") == "prompter" and reviewed(msg):
                prompts[msg["message_id"]] = msg["text"]
            elif msg.get("role") == "assistant" and msg.get("rank") == 0 and reviewed(msg):
                replies.setdefault(msg["parent_id"], msg["text"])
    # File order need not put the parent before its reply. Never promote a lower rank.
    for key, prompt in prompts.items():
        if key in replies:
            yield {"type": "task", "topic": "general", "task": clean(prompt), "answer": clean(replies[key])}


END = re.compile(r"(?im)^[ \t]*(?:references|other websites|external links|related pages|see also|"
                 r"further reading|notes and references|sources|bibliography|footnotes)[ \t]*$")
CATEGORIES = [
    ("science", "astronom|planet|physic|biolog|chemic|chemistr|geolog|science|mammal|plant|animal|species|dinosaur|bird|insect|mathematic|disease|anatom|medicin"),
    ("technology", "software|comput|internet|technology|electronics|programming|engineer|aircraft"),
    ("geography", "geograph|cities|villages|province|island|towns|countr|ocean|mountain|river|capitals|municipalities|continents|lakes"),
    ("sports", "sport|football|baseball|soccer|basketball|cricket|athlete|olympic|tennis|racing|wrestl"),
    ("arts", "film|television|music|actors|bands|art |artists|movies|literature|novels|poets|paint|singers|books|songs|comics"),
    ("history", "history|century|ancient|historical|wars|empires|battles|revolutions|medieval"),
    ("language", "languages|linguistic|grammar|alphabets|vowels"),
    ("people", "births|deaths|people from|politicians|living people|presidents|monarchs")
]
TOPICS = [(topic, re.compile(r"\b(?:" + words + ")", re.I)) for topic, words in CATEGORIES]


def article(raw):
    # The plain-text dump often leaves bare category names after the last paragraph.
    body, _, tail = raw.strip().rpartition("\n\n")
    tags = ""
    if body and all(len(x) < 100 and not x.endswith((".", "?", "!")) for x in tail.splitlines()):
        tags, raw = tail, body
    topic = next((label for label, pattern in TOPICS if pattern.search(tags)), "general")
    body = END.split(raw, 1)[0].strip()
    text = clean(body[:5000])
    if len(text) > 4000:
        cutoff = max(text.rfind(end, 2800, 4000) for end in (". ", ".\n", "! ", "? "))
        text = text[:cutoff+1] if cutoff != -1 else text[:4000].rsplit(" ", 1)[0]
    return topic, text.strip()


def wikipedia(path):
    try:
        import pyarrow.parquet as pq
    except ImportError:
        raise ValueError("Install the build dependency with python3 -m pip install -r requirements.txt") from None
    for group in pq.ParquetFile(path).iter_batches(batch_size=512, columns=["title", "text"]):
        for item in group.to_pylist():
            title = item["title"].strip()
            if not title or title.lower().startswith(("list of ", "lists of ", "index of ")) or clean(title) != title:
                continue
            topic, text = article(item["text"])
            if len(text) < 180 or "may refer to:" in text[:180] or not acceptable(title + "\n" + text):
                continue
            yield {"type": "text", "topic": topic, "title": title, "text": text}


def numbered(source, records):
    count = 0
    for item in records:
        row = {"id": f"{source}-{count + 1:06d}", **item}
        if lesson_errors(row, source):
            continue
        count += 1
        yield row
        if source == "simplewiki" and count == WIKI_COUNT:
            break
    if not count or (source == "simplewiki" and count != WIKI_COUNT):
        raise ValueError(f"{source}: insufficient usable records ({count})")


def build(directory, cache, email_file=None, when=None):
    when = when or date.today()
    with writer(directory):
        if any(directory.iterdir()):
            message = validate(directory)
            existing = {entry["source"] for entry in read_json(directory / "index.json")["shards"]}
            if email_file or not existing.issuperset({*SOURCES, "emails"}):
                raise ValueError("Use an empty --data-dir for a new initial build. Existing shards cannot be replaced.")
            print("Keeping existing immutable data.", message)
            return
        emails = []
        with staging(directory, when.isoformat()) as batch:
            for source, reader in (("dolly", lambda p: dolly(p, emails)), ("oasst1", oasst), ("simplewiki", wikipedia)):
                rows = numbered(source, reader(fetch(source, cache)))
                total = 0
                for part, (count, data) in enumerate(shards(rows), 1):
                    batch.add(source, f"{source}-{part:03d}.json", count, data)
                    total += count
                print(f"{source}: {total:,} lessons", flush=True)
            if email_file:
                emails = user_lessons(email_file, "emails", emails=True)
            elif len(emails) != len(EMAIL_LINES):
                raise ValueError("Missing email examples")
            parts = list(shards(emails))
            if len(parts) != 1:
                raise ValueError("emails must fit in one 5 MB shard")
            batch.add("emails", "emails-001.json", *parts[0])
            print(f"emails: {len(emails)} lessons", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / ".cache")
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--emails", type=Path, help="your own human-authored CSV or JSON for a new initial build")
    parser.add_argument("--date", type=date.fromisoformat, help="reproduce the original build date (YYYY-MM-DD)")
    args = parser.parse_args()
    try:
        build(args.data_dir, args.cache_dir, args.emails, args.date)
    except (OSError, ValueError, csv.Error) as error:
        sys.exit(str(error))
