"""Use temporary directories. No downloads, changes to public/data or extra packages."""
import csv
import gzip
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from add_lessons import add
from build_data import article, build, dolly, oasst
from corpus import clean, shards
from validate import MAX_BYTES, read_json, validate

DAY = date(2026, 12, 17)
TASK = {"type": "task", "topic": "email", "task": "instruction text", "answer": "answer text"}
TEXT = {"type": "text", "topic": "science", "title": "Photosynthesis", "text": "article text " * 4}


class DataTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.index = self.data / "index.json"
        self.first = self.data / "dolly-001.json"
        self.put(self.first, {"lessons": [{"id": "dolly-000001", **TASK}]})
        self.put(self.index, {"updated": "2026-12-16", "total": 1,
                             "shards": [{"file": self.first.name, "count": 1,
                                         "source": "dolly", "added": "2026-12-16"}]})

    @staticmethod
    def put(path, obj):
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.data.iterdir()}

    def test_csv_and_json(self):
        original = self.first.read_bytes()
        path = self.put(self.root / "new.json", {"lessons": [TASK, TEXT]})
        add(path, self.data, DAY)
        results = read_json(self.data / "daily-2026-12-17.json")["lessons"]
        self.assertEqual([x["id"] for x in results], ["daily-20261217-001", "daily-20261217-002"])
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "already exists"):
            add(path, self.data, DAY)
        self.assertEqual(self.snapshot(), before)
        path = self.root / "next.csv"
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["type","topic","task","answer","title","text"])
            writer.writeheader()
            writer.writerows([{**TASK,"answer":"<div>Café, **tea**</div>\nnext line"}, TEXT])
        add(path, self.data, date(2026,12,18))
        row = read_json(self.data / "daily-2026-12-18.json")["lessons"][0]
        self.assertEqual(row["answer"], "Café, tea\n\nnext line")
        self.assertEqual(read_json(self.index)["total"], 5)
        self.assertEqual(read_json(self.index)["updated"], "2026-12-18")
        self.assertEqual(original, self.first.read_bytes())
        validate(self.data)

    def test_validation_aggregates_errors(self):
        self.put(self.first, {"lessons":[{"id":"dup",**TASK,"answer":"<br>xx"},
                                         {"id":"dup",**TASK,"task":""}]})
        (self.data / "rogue.json").write_bytes(b"\xff")
        with self.assertRaises(ValueError) as failure:
            validate(self.data)
        for msg in ("duplicate id","HTML tag","nonempty","not listed","expected 1 lessons","total","utf-8"):
            self.assertIn(msg, str(failure.exception))

    def test_limits_measure_utf8_bytes(self):
        self.assertEqual([n for n, _ in shards([TASK] * 2001)], [2000, 1])
        parts = list(shards([{**TASK, "answer":"é" * 1_250_000}] * 2))
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(len(data) <= MAX_BYTES for _, data in parts))
        self.first.write_bytes(b" " * MAX_BYTES + self.first.read_bytes())
        with self.assertRaisesRegex(ValueError, "exceeds"):
            validate(self.data)

    def test_failed_append_leaves_no_changes(self):
        before = self.snapshot()
        path = self.root / "invalid.json"
        for rows in ([{**TASK,"answer":" "}, TASK], [TASK]*2001, [], [{**TASK, "id":"bad"}]):
            with self.assertRaises(ValueError):
                add(self.put(path, rows), self.data, DAY)
        with patch("validate.FOLDER_LIMIT", sum(map(len,before.values()))+1):
            with self.assertRaisesRegex(ValueError, "under"):
                add(self.put(path, [TASK]), self.data, DAY)
        self.assertEqual(self.snapshot(), before)

    def test_no_rebuild_on_existing_data(self):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "cannot be replaced"):
            build(self.data,self.root)
        self.assertEqual(before, self.snapshot())

    def test_clean_and_article(self):
        self.assertEqual(clean("## **Title**\n[[Link|Text]] &amp; [more](https://example.org)"),"Title\nText & more")
        self.assertEqual(clean("a <script>bad</script><i>b</i> {{citation}}"), "a b")
        topic, text = article("Article text. " * 500 + "\n\nReferences\n\nPhysics")
        self.assertEqual(topic, "science")
        self.assertLessEqual(len(text), 4000)
        self.assertTrue(text.endswith("."))

    def test_context_precedes_instruction(self):
        path = self.put(self.root / "input.jsonl", {"instruction":TASK["task"],"context":"context",
                                                  "response":TASK["answer"],"category":"general"})
        self.assertEqual(next(dolly(path,[]))["task"], "context\n\ninstruction text")

    def test_english_best_reply_even_if_out_of_order(self):
        path = self.root / "input.jsonl.gz"
        common = {"review_result": True, "lang":"en", "synthetic":False}
        prompt = {**common, "role":"prompter", "text":TASK["task"], "message_id":"p"}
        reply = {**common, "role":"assistant", "text":TASK["answer"], "parent_id":"p", "rank":0}
        rows = [{**reply, "text":"lower", "rank":1}, reply, prompt]
        for i, change in enumerate(({"synthetic":True},{"lang":"de"},{"deleted":True},{"rank":None})):
            rows.extend([{**prompt,"message_id":str(i)}, {**reply,"parent_id":str(i),**change}])
        with gzip.open(path,"wt",encoding="utf-8") as f:
            for row in rows:
                print(json.dumps(row),file=f)
        self.assertEqual(list(oasst(path)), [{**TASK,"topic":"general"}])


if __name__ == "__main__":
    unittest.main()
