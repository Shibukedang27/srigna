#!/usr/bin/env python3
"""Add a single new, immutable daily shard from UTF-8 CSV or JSON."""
import argparse
import csv
import sys
from datetime import date
from pathlib import Path

from corpus import shards, staging, user_lessons, writer
from validate import DATA, validate


def add(path, directory=DATA, today=None):
    when = today or date.today()
    name = f"daily-{when.isoformat()}.json"
    with writer(directory):
        if (directory / name).exists():
            raise ValueError(f"{name} already exists. Only one batch per date is allowed.")
        validate(directory)
        rows = user_lessons(path, f"daily-{when:%Y%m%d}")
        parts = list(shards(rows))
        if len(parts) != 1:
            raise ValueError("one daily shard must fit in 5 MB, submit a smaller batch")
        with staging(directory, when.isoformat()) as batch:
            batch.add("daily", name, *parts[0])
    print(f"Added {len(rows)} lessons in {name}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    args = parser.parse_args()
    try:
        add(args.input, args.data_dir)
    except (OSError, ValueError, csv.Error) as error:
        sys.exit(str(error))
