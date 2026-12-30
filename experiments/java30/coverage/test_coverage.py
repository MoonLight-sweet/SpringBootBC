import csv
import json
import tempfile
import unittest
from pathlib import Path

from evaluate import HERE, ITEMS, evaluate, run


class CoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (HERE/"rules.tsv").open(encoding="utf-8-sig") as f:
            cls.rules = {r["case_id"]: r for r in csv.DictReader(f, delimiter="\t")}
        cls.source = HERE/"answers.jsonl"
        cls.archive = HERE.parent/"summary"/"scores.csv"

    def test_identical_content_different_forms(self):
        info = dict(errorLocation="int y=x*2", errorReason="缺少分号", suggestion="添加分号",
                    correctCode="int y=x*2;", knowledgePoints=["分号"])
        plain = "int y=x*2缺少分号。修改建议：添加分号。\n修改后的代码：\n```java\nint y=x*2;\n```"
        for text in (json.dumps(info), plain):
            self.assertEqual(evaluate(text, self.rules["J01"])["total"], 5)

    def test_no_credit_for_headers_or_input_only(self):
        for text in ("{}", "修改建议：\n修改后的代码：",
                     '{"errorLocation":"Main.java:1","correctCode":"int x=in.nextInt();"}'):
            for rule in self.rules.values():
                self.assertEqual(evaluate(text, rule)["total"], 0)

    def test_presence_is_independent_of_correctness(self):
        # An incorrect change can name the point of failure, mechanism, and concept.
        text = "x^2为异或。修改建议：使用Math.pow(x,3)。"
        a = evaluate(text, self.rules["J29"])
        self.assertEqual((a["cause"],a["change"],a["code"]), (1,1,0))

    def test_reproduction_and_sensitivity(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            rows = run(self.source, folder, self.archive)
            self.assertEqual(len(rows), 120)
            self.assertEqual({r["blind_id"] for r in rows if r["total"] < 5},
                             {"B0014", "B0106", "B0143"})
            for row in rows:
                for k in ITEMS:
                    self.assertEqual(bool(row[k]), bool(row[k+"_excerpt"]))
            for name in ("items.csv", "coverage.csv", "sensitivity.csv"):
                self.assertEqual((folder/name).read_text(encoding="utf-8-sig"),
                                 (HERE/"results"/name).read_text(encoding="utf-8-sig"))

    def test_advice_needs_more_than_a_verb(self):
        obj = dict(errorLocation="(x+2)/2", errorReason="整数除法", suggestion="改为",
                   correctCode="int z=1;", knowledgePoints=[])
        text = json.dumps(obj)
        self.assertEqual(evaluate(text, self.rules["J24"], original=True)["total"], 5)
        self.assertEqual(evaluate(text, self.rules["J24"])["change"], 0)

    def test_robustness_and_missing_sections(self):
        from checks import load, run as check_controls
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            check_controls(folder)
            for name in ("paired_passes.csv", "direction.csv", "controls.csv"):
                self.assertEqual(load(folder/name), load(HERE/"results"/name))
            checks = load(folder/"controls.csv")
            self.assertEqual(len(checks), 26)
            for item in checks:
                self.assertEqual(item["n"], "60")
                name = item["control"]
                if name == "unchanged":
                    self.assertEqual(item["changed_answers"], "0")
                if name in ("colon", "heading", "language_tag"):
                    expected = "60" if item["parser"] == "original" else "0"
                    self.assertEqual(item["changed_answers"], expected)
                if name in ("remove_advice", "empty_suggestion"):
                    self.assertEqual(item["change"], "0")
                if name in ("remove_code", "empty_correctCode"):
                    self.assertEqual(item["code"], "0")

    def test_program_counts_per_case_and_initial_disagreements(self):
        from checks import load
        pairs = load(HERE/"results"/"paired_passes.csv")
        self.assertEqual([sum(int(r[g]) for r in pairs) for g in ("S1","S2","S3","S4","P5")],
                         [6,36,33,39,56])
        self.assertEqual(sum(int(r["P5_minus_S4"]) > 0 for r in pairs), 10)
        self.assertEqual([r["case_id"] for r in pairs if int(r["P5_minus_S4"]) < 0], ["J18"])
        counts = load(HERE/"results"/"direction.csv")
        self.assertEqual(sum(int(r["both_one"]) for r in counts), 978)
        self.assertEqual(sum(int(r["both_zero"]) for r in counts), 192)



    def test_unpaired_or_duplicate_data_rejected(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            original = self.source.read_text(encoding="utf-8-sig").splitlines()
            for changed in (original[1:], original+[original[0]]):
                sample = folder/"bad.jsonl"
                sample.write_text("\n".join(changed), encoding="utf-8")
                with self.assertRaises(ValueError):
                    run(sample, folder)


if __name__ == "__main__":
    unittest.main()
