#!/usr/bin/env python3
"""Check the complete UTF-8 manifest and corpus without any dependencies."""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "public" / "data"
MAX_COUNT = 2000
MAX_BYTES = 5_000_000
FOLDER_LIMIT = 150_000_000
FIELDS = {"task": ("task", "answer"), "text": ("title", "text")}
MINIMUM = {"task": 8, "answer": 4, "title": 1, "text": 40}
TAG = re.compile(r"<\s*(?:/?[a-zA-Z][\w:.-]*(?:\s+[^<>]*?)?/?|![^<>]*|\?[^<>]*)\s*>")
MARKUP = re.compile(r"\[\[|\{\{|\[[^\]\n]*\]\(https?[^\n)]*\)|"
                    r"^\s{0,3}(?:#{1,6}\s+|```|~~~\s*$)|\*\*[^*\n]+\*\*", re.M)
BAD_CHAR = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")
NAME = re.compile(r"[a-z0-9][a-z0-9_-]*\.json")
SOURCE = re.compile(r"[a-z][a-z0-9_-]*")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def check_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=check_keys)


def real_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def plain_error(value):
    if not isinstance(value, str) or not value.strip():
        return "expected a nonempty string"
    if BAD_CHAR.search(value):
        return "invalid control or Unicode character"
    if "<" in value and TAG.search(value):
        return "HTML tag found"
    if any(c in value for c in ("[", "{", "#", "`", "*", "~")) and MARKUP.search(value):
        return "markup found"
    return None


def lesson_errors(row, source=None):
    if not isinstance(row, dict):
        return ["lesson must be an object"]
    errors = []
    kind = row.get("type")
    if not isinstance(kind, str) or kind not in FIELDS:
        return ["type must be 'task' or 'text'"]
    fields = {"id", "type", "topic", *FIELDS[kind]}
    for key in sorted(row.keys() - fields):
        errors.append(f"unexpected field {key!r}")
    for key in sorted(fields):
        value = row.get(key)
        issue = plain_error(value)
        if issue:
            errors.append(f"{key}: {issue}")
        elif key == "id" and not ID.fullmatch(value):
            errors.append("id: invalid format")
        elif len(value.strip()) < MINIMUM.get(key, 1):
            errors.append(f"{key}: shorter than {MINIMUM[key]} characters")
        elif key == "text" and source == "simplewiki" and len(value) > 4000:
            errors.append("text: over 4,000 characters")
    if source in ("dolly", "oasst1", "emails") and kind != "task":
        errors.append(f"{source} requires task lessons")
    if source == "simplewiki" and kind != "text":
        errors.append("simplewiki requires text lessons")
    return errors


def validate(directory=DATA):
    directory = Path(directory)
    errors = []
    seen, entries = {}, {}
    def load(path):
        try:
            if path.is_symlink():
                raise ValueError("symbolic links are not allowed")
            return read_json(path)
        except (ValueError, OSError, RecursionError) as exc:
            errors.append(f"{path.name}: {exc}")
            return None

    index = load(directory / "index.json")
    if not isinstance(index, dict) or set(index) != {"updated", "total", "shards"}:
        errors.append("index.json: expected exactly updated, total, shards")
        if not isinstance(index, dict):
            index = {}
    updated = index.get("updated")
    if not real_date(updated):
        errors.append("index.json: updated must be a real YYYY-MM-DD date")
    shards = index.get("shards")
    if not isinstance(shards, list) or not shards:
        errors.append("index.json: shards must be a nonempty list")
        shards = []
    for i, entry in enumerate(shards):
        where = f"index.json: shards[{i}]"
        if not isinstance(entry, dict) or set(entry) != {"file", "source", "count", "added"}:
            errors.append(f"{where}: expected exactly file, source, count, added")
            continue
        filename, source, count, added = (entry[k] for k in ("file", "source", "count", "added"))
        if not isinstance(filename, str) or not NAME.fullmatch(filename) or filename == "index.json":
            errors.append(f"{where}: invalid shard filename")
            continue
        if filename in entries:
            errors.append(f"{where}: duplicate shard {filename}")
        entries[filename] = entry
        if not isinstance(source, str) or not SOURCE.fullmatch(source) or not filename.startswith(source + "-"):
            errors.append(f"{where}: invalid or mismatched source for {filename}")
        if type(count) is not int or not 1 <= count <= MAX_COUNT:
            errors.append(f"{where}: count must be an integer from 1 to {MAX_COUNT}")
        if not real_date(added) or (real_date(updated) and added > updated):
            errors.append(f"{where}: invalid added date or later than updated")
        if source == "daily" and filename != f"daily-{added}.json":
            errors.append(f"{where}: daily filename and date differ")

    files = {p.name: p for p in directory.glob("*") if p.name != "index.json"}
    for missing in sorted(entries.keys() - files.keys()):
        errors.append(f"{missing}: missing indexed file")
    total = 0
    for filename, path in sorted(files.items()):
        entry = entries.get(filename, {})
        source = entry.get("source")
        if not entry:
            errors.append(f"{filename}: not listed in index.json")
        if not path.is_file() or path.is_symlink():
            errors.append(f"{filename}: expected a regular file")
            continue
        if path.stat().st_size > MAX_BYTES:
            errors.append(f"{filename}: exceeds {MAX_BYTES:,} bytes")
        shard = load(path)
        if not isinstance(shard, dict) or set(shard) != {"lessons"} or not isinstance(shard["lessons"], list):
            errors.append(f"{filename}: expected an object containing only a lessons array")
            continue
        rows = shard["lessons"]
        total += len(rows)
        if len(rows) != entry.get("count"):
            errors.append(f"{filename}: expected {entry.get('count')} lessons, found {len(rows)}")
        if not 1 <= len(rows) <= MAX_COUNT:
            errors.append(f"{filename}: expected 1–{MAX_COUNT} lessons")
        for n, row in enumerate(rows, 1):
            where = f"{filename} lesson {n}"
            for issue in lesson_errors(row, source):
                errors.append(f"{where}: {issue}")
            uid = row.get("id") if isinstance(row, dict) else None
            if isinstance(uid, str):
                if uid in seen:
                    errors.append(f"{where}: duplicate id {uid!r}, first in {seen[uid]}")
                seen[uid] = where
                if source == "daily" and real_date(entry["added"]):
                    expected = f"daily-{entry['added'].replace('-', '')}-{n:03d}"
                    if uid != expected:
                        errors.append(f"{where}: expected id {expected}")
    if type(index.get("total")) is not int or index.get("total") != total:
        errors.append(f"index.json: total {index.get('total')!r} does not match {total} lessons")
    size = sum(p.stat().st_size for p in directory.rglob("*") if p.is_file() and not p.is_symlink())
    if size >= FOLDER_LIMIT:
        errors.append(f"data folder: {size:,} bytes, must be under {FOLDER_LIMIT:,}")
    if errors:
        raise ValueError("Validation failed:\n  - " + "\n  - ".join(errors))
    return f"Validated {total:,} lessons in {len(entries)} shards ({size:,} bytes)."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    try:
        print(validate(parser.parse_args().data_dir))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
