"""Compare tracked shards with a previous Git commit, usually the base of a PR."""
import argparse
import json
import subprocess
import sys

from validate import DATA, ROOT, read_json


def git(*args):
    return subprocess.check_output(["git",*args],cwd=ROOT)


def check(base):
    ref = git("rev-parse","--verify","--end-of-options",base + "^{commit}").decode().strip()
    if not git("ls-tree","--name-only",ref,"--","public/data/index.json").strip():
        return  # first import
    old = json.loads(git("show", ref + ":public/data/index.json"))
    current = read_json(DATA / "index.json")
    if current["shards"][:len(old["shards"])] != old["shards"] or current["updated"] < old["updated"]:
        sys.exit("Earlier index entries must remain unchanged and in order. Only append new shards.")
    changes = git("diff","--no-renames","--name-only","--diff-filter=DMRT",ref,"--",
                  "public/data",":(exclude)public/data/index.json").decode().strip()
    if changes:
        sys.exit("These existing shards changed or disappeared:\n" + changes)
    print(f"Append-only check passed against {ref[:10]}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="HEAD")
    check(parser.parse_args().base)
