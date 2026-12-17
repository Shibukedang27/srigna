"""Shared cleanup, input parsing and append-only publication."""
import csv
import json
import os
import re
import tempfile
import unicodedata
from contextlib import contextmanager
from html import unescape
from pathlib import Path

from validate import (BAD_CHAR, FIELDS, MAX_BYTES, MAX_COUNT, TAG, check_keys,
                      lesson_errors, read_json, validate)

# Keep paragraph breaks. Remove formatting without interpreting input as executable HTML.
BLOCKS = re.compile(r"(?is)<!--.*?-->|<(script|style|ref|math|gallery)\b[^>]*>.*?</\1\s*>")
LINES = re.compile(r"(?i)</?(?:p|br|div|ul|ol|li|tr|h[1-6]|section|article|hr)\b[^>]*>")
WIKILINK = re.compile(r"\[\[([^\[\]]+)\]\]")
SPACING = re.compile(r"[^\S\n]+")
MARKERS = re.compile(r"(?m)^[ \t]*(?:```[^\n]*|~~~[^\n]*|[-*_]{3,}\s*$|"
                     r"(?:#{1,6}|[-+*•]|>+)\s+|={2,}\s*)|[ \t]*={2,}$")
BRACKETS = re.compile(r"(?m)^\s*\[(?:\d+|[^\]]{1,40})\]:\s*https?://\S+.*$|"
                      r"\[(?:\d+(?:,\s*\d+)*|citation needed|edit)\]", re.I)
MODEL = re.compile(r"(?i)\b(?:chat[\s-]?gpt\w*|gpt(?:[-\s]?\d\w*)?|claude(?:[-\s]?\d\w*)?|"
                   r"openai|anthropic|(?:as|i am|i['’]m) an? (?:ai|(?:large )?language model)|"
                   r"(?:generated|written|produced) by (?:an? )?(?:ai|llm))\b")
# A first-pass content screen, not an authorship classifier or complete moderation.
EXCLUDE = re.compile(r"(?i)\b(?:porn\w*|erotic\w*|nsfw|xxx|nudes?|masturbat\w*|sexual\w*|"
                     r"suicid\w*|self[- ]harm|methamphetamine|cocaine|heroin|cannabis|marijuana|"
                     r"vaping|vapes?|tobacco|cigarettes?|gambl\w*|casino\w*|poker|bets?|betting|"
                     r"lotter(?:y|ies)|alcohol\w*|beer\w*|wines?|whisk(?:e)?y|vodka|cocktails?|"
                     r"malware|ransomware|phishing|keylogger|exploit code|pipe bomb|explosives?|"
                     r"firearms?|assault rifle|jailbreak\w*)\b|[\w.+-]+@[\w.-]+\.[a-z]{2,}")


def clean(value):
    if not isinstance(value, str):
        raise ValueError("text fields must be strings")
    value = unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n"))
    if "&" in value:
        value = unescape(unescape(value))
    value = BAD_CHAR.sub("", value).replace("\u200b", "").replace("\ufeff", "")
    if "<" in value:
        value = TAG.sub("", LINES.sub("\n", BLOCKS.sub("", value)))
    if "[" in value or "{" in value:
        for _ in range(4):
            value = re.sub(r"\{\{[^{}]*\}\}", "", value)
            value = WIKILINK.sub(lambda m: m[1].split("|")[-1], value)
            if "{{" not in value and "[[" not in value:
                break
        value = re.sub(r"!?\[([^\]\n]*)\]\((?:[^()\n]|\([^()\n]*\))*\)", r"\1", value)
        value = re.sub(r"\[https?://\S+? ([^\]\n]+)\]", r"\1", value)
        value = BRACKETS.sub("", value)
    if any(c in value for c in ("#", "-", "*", "+", ">", "=", "`", "~", "•")):
        value = MARKERS.sub("", value)
    if any(c in value for c in ("*", "_", "~", "`", "''")):
        for mark in ("***", "**", "*", "__", "_", "~~", "'''", "''"):
            if value.count(mark) >= 2:
                token = re.escape(mark)
                value = re.sub(r"(?<!\w)" + token + r"(\S(?:[^\n]*?\S)?)" + token + r"(?!\w)", r"\1", value)
        value = value.replace("`", "")
    value = SPACING.sub(" ", value)
    value = re.sub(r"(?m)^ *(?:[-+*•] +)+", "", value)
    value = re.sub(r" *\n *", "\n", value)
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def load_rows(path):
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if len(set(reader.fieldnames or [])) != len(reader.fieldnames or []):
                raise ValueError("duplicate CSV column")
            rows = list(reader)
    elif path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=check_keys)
        if isinstance(rows, dict):
            rows = rows["lessons"] if set(rows) == {"lessons"} else [rows]
    else:
        raise ValueError("input must be a .json or .csv file")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_COUNT:
        raise ValueError(f"expected 1–{MAX_COUNT} input rows for a single shard")
    return rows


def user_lessons(path, prefix, emails=False):
    rows = []
    errors = []
    for i, item in enumerate(load_rows(path), 1):
        try:
            if not isinstance(item, dict) or None in item:
                raise ValueError("expected an object or a CSV row matching its header")
            kind = item.get("type") or ("task" if emails or "task" in item and item["task"] else "text")
            if not isinstance(kind, str) or kind not in FIELDS or (emails and kind != "task"):
                raise ValueError("invalid lesson type")
            extra = [key for key in item if key not in {"type", "topic", *FIELDS[kind]} and item[key]]
            if extra:
                raise ValueError(f"unexpected fields {extra} (IDs are assigned automatically)")
            lesson = {"id": f"{prefix}-{i:0{6 if emails else 3}d}", "type": kind,
                      "topic": clean(item.get("topic") or ("email" if emails else "general"))}
            for key in FIELDS[kind]:
                lesson[key] = clean(item.get(key, ""))
            problems = lesson_errors(lesson)
            if problems:
                raise ValueError(", ".join(problems))
            if any(MODEL.search(lesson[k]) for k in FIELDS[kind]):
                raise ValueError("model reference detected, check human provenance")
            rows.append(lesson)
        except ValueError as exc:
            errors.append(f"row {i}: {exc}")
    if errors:
        raise ValueError("Invalid input:\n" + "\n".join(errors))
    return rows


def encode(row):
    return json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def shards(rows):
    start, end, sep = b'{"lessons":[\n', b'\n]}\n', b',\n'
    batch = []
    size = len(start) + len(end)
    for row in rows:
        data = encode(row)
        if len(data) + len(start) + len(end) > MAX_BYTES:
            raise ValueError(f"{row['id']} is too large for a shard")
        if batch and (len(batch) >= MAX_COUNT or size + len(sep) + len(data) > MAX_BYTES):
            yield len(batch), start + sep.join(batch) + end
            batch = []
            size = len(start) + len(end)
        size += len(data) + (len(sep) if batch else 0)
        batch.append(data)
    if batch:
        yield len(batch), start + sep.join(batch) + end


@contextmanager
def writer(directory):
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory.parent / f".{directory.name}.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise ValueError(f"writer already active, check {lock}") from None
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


class Batch:
    """Prepare and validate the proposed corpus before changing the visible index."""
    def __init__(self, directory, stage, when):
        self.directory, self.stage, self.when = directory, stage, when
        self.created = []
        for existing in directory.iterdir():
            if existing.name != "index.json":
                os.link(existing, stage / existing.name)
        index = directory / "index.json"
        self.entries = read_json(index)["shards"] if index.exists() else []

    def add(self, source, filename, count, payload):
        path = self.stage / filename
        with path.open("xb") as f:
            f.write(payload)
        self.created.append(filename)
        self.entries.append({"file": filename, "source": source, "count": count, "added": self.when})

    def commit(self):
        index = {"updated": self.when, "total": sum(e["count"] for e in self.entries), "shards": self.entries}
        temp_index = self.stage / "index.json"
        temp_index.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        validate(self.stage)
        installed = []
        try:
            for name in self.created:
                target = self.directory / name
                os.link(self.stage / name, target)  # never replace an existing shard
                installed.append(target)
            os.replace(temp_index, self.directory / "index.json")
        except OSError:
            for target in installed:
                target.unlink()
            raise


@contextmanager
def staging(directory, when):
    with tempfile.TemporaryDirectory(prefix=".srigna-", dir=directory.parent) as temp:
        batch = Batch(directory, Path(temp), when)
        yield batch
        batch.commit()
    print(validate(directory))
