# Srigna School

Srigna reads a static collection of UTF-8 JSON lessons. The website, fonts, notices and complete corpus are already in `public/`. The Python tools run locally or during validation. There is no runtime service, account system or database.

## Preview and validate

From the repository root with Python 3.11 or newer, run

```sh
python3 scripts/validate.py
python3 -m unittest discover -s tests -v
python3 -m http.server 8000 --directory public --bind 127.0.0.1
```

Visit [the overview](http://127.0.0.1:8000/), [the browser](http://127.0.0.1:8000/browse.html) and [the credits](http://127.0.0.1:8000/licenses.html). Opening the HTML from Finder can block JSON requests. Use the HTTP server for preview.

## Connect Srigna

1. Fetch [the manifest](public/data/index.json) at `/data/index.json`. The server path omits the local `public/` prefix.
2. For every new `shards[].file`, fetch `/data/<file>` from the same site. Parse the top-level `lessons` array. Check its length against the manifest entry's `count`.
3. For `task`, use `task` and `answer`. For `text`, use `title` and `text`. Both have `id`, `type` and `topic`. Keep IDs and processed filenames locally to avoid relearning old records. Record success only after the shard has been fully processed.
4. Poll the manifest for new filenames. Multiple sources can share an `added` date. Browsers may cache responses for five minutes. Save the [source credits](public/licenses.html) alongside redistributed data.

The initial release contains 50,257 lessons across 27 shards. Each shard holds at most 2,000 lessons and 5,000,000 UTF-8 bytes, including JSON syntax. The whole data folder must stay below 150,000,000 bytes. Validation checks the manifest, file membership, fields, dates, type-specific content, markup, counts, IDs and size limits.

## Add a daily batch

Use a single UTF-8 CSV or JSON file. Supply human-authored, openly licensed material with no private information. Everything committed to this repository and everything under `public/` is public. Keep raw submissions outside the repository. Add any new source credit and license to `public/licenses.html` before publishing.

- JSON accepts one record, an array of records or a `{"lessons": [...]}` object.
- For a mixed CSV use the header `type,topic,task,answer,title,text`. Leave unused cells empty. Quote fields containing commas or newlines.
- A task needs an instruction of at least 8 characters and an answer of at least 4. A text lesson needs a title and at least 40 characters of body text. The default topic is `general`. Omit IDs.
- The script removes common markup and reports invalid rows. A failed batch leaves the existing files in place. Submit all of a day's records together. A second batch on the same local calendar date is refused.

Run one import command per day, choosing the matching file format.

```sh
python3 scripts/add_lessons.py ../lessons.csv
# Alternatively
python3 scripts/add_lessons.py ../lessons.json
```

The importer creates `daily-YYYY-MM-DD.json`, assigns `daily-YYYYMMDD-001` and subsequent IDs, stages the updated index and validates the combined collection. It publishes the new shard before atomically replacing the index and validates again. Existing shards and IDs are immutable.

```sh
python3 scripts/validate.py
python3 scripts/check_history.py HEAD
git add public/data public/licenses.html
git commit -m "Add daily lessons"
git push origin main
```

### Email starter set

[emails-001.json](public/data/emails-001.json) has three real email-writing examples from Dolly (1-based rows 1194, 11643 and 13360). These were reserved for this shard and omitted from the other shards. They show the expected format without adding model-written answers.

For the live collection, keep those three IDs intact. To reach 50 email lessons, add 47 of your own with `topic` set to `email` using the daily importer. To use 50 entirely original examples, append all 50 and have the learner skip `emails-001.json` if desired. For an independent collection that has never been downloaded, use `--emails ../my-emails.csv` during its first build to replace the starter set. Update the email credit and terms accordingly. Never replace a previously published shard in place.

## Rebuild from the original sources

A normal checkout is ready to serve. A fresh reconstruction needs Python 3.12, PyArrow, network access and about 400 MB of free space. Run the following in a clean environment.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/build_data.py --data-dir ../srigna-rebuilt --date 2026-12-17
diff -qr public/data ../srigna-rebuilt
```

This comparison applies to the initial release. Later daily shards come from Git. Running `python scripts/build_data.py` with an existing complete `public/data` validates it and leaves it unchanged. With an empty directory it downloads pinned Hugging Face snapshots, verifies SHA-256, caches inputs in `.cache/`, builds the shards in source order, then runs the validator. Use `--cache-dir PATH` for another cache. The date defaults to the local day. Always reconstruct into a separate, empty directory when checking a published corpus.

| Collection | Lessons | Source and processing |
| --- | ---: | --- |
| Dolly | 14,432 | [Databricks Dolly 15k](https://huggingface.co/datasets/databricks/databricks-dolly-15k), [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Context precedes the instruction. Categories become topics. |
| OpenAssistant | 5,822 | [OASST1](https://huggingface.co/datasets/OpenAssistant/oasst1), [Apache 2.0](public/notices/oasst-apache-2.0.txt). Reviewed English prompter and rank-zero English assistant pairs from the ready export. Both must be marked nonsynthetic. Lower ranks never substitute for excluded replies. |
| Simple English Wikipedia | 30,000 | [March 2022 snapshot](https://huggingface.co/datasets/legacy-datasets/wikipedia/tree/main/data/20220301.simple), credited to Wikipedia contributors. The source is labeled CC BY-SA 3.0. Adaptations use [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The browser links each title to its original article and contributor history. Articles retain 180–4,000 characters. Category hints supply topics when available. |
| Emails | 3 | Reserved examples from Databricks Dolly 15k, CC BY-SA 3.0. |

No language model generates lessons in this pipeline. The scripts exclude marked synthetic records, common model self-identifications, selected sensitive terms and short or malformed items. These checks cannot establish every contributor's authorship or guarantee accuracy or suitability. Review the source content for your application. See [licenses.html](public/licenses.html) for notices, attribution and changes.

## Deploy to Vercel

The repository is [Shibukedang27/srigna](https://github.com/Shibukedang27/srigna). For a new installation, import the GitHub repository in [Vercel](https://vercel.com/new), use the repository root and the **Other** framework preset, and choose **main** for production. Keep the settings in [vercel.json](vercel.json). The build runs `python3 scripts/validate.py` against the committed data and serves only `public/`. No PyArrow install, environment variables or Vercel credentials in GitHub Actions are required for deployment.

[Vercel's Git integration](https://vercel.com/docs/git/vercel-for-github) deploys pushes to main and creates previews for other branches. GitHub Actions independently runs tests, validates the collection and compares existing shards with the prior commit. The action reports failures separately from Vercel. For enforced review, require the verification job before merging to main in GitHub branch protection.

Verify both the index and an individual shard on the production domain.

```sh
curl -fsSI https://srigna-school.vercel.app/data/index.json
curl -fsSI https://srigna-school.vercel.app/data/dolly-001.json
```

Expect HTTP 200, `Access-Control-Allow-Origin: *` and `Cache-Control: public, max-age=300`. Use the stable production hostname for Srigna. Preview URLs can require authentication.
