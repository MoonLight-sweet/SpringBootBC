import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import five_conditions


class SummaryTest(unittest.TestCase):
    def test_conditions_isolate_task_from_code_and_keep_full_inputs_identical(self):
        case = dict(code="CODE", task="TASK", error_message="ERR", actual_output="ACT", expected_output="EXP")
        for group, count in zip(five_conditions.CONDITIONS, (1, 2, 3, 5, 5), strict=True):
            prompt = five_conditions.prompt(case, group)
            self.assertEqual([v for v in case.values() if v in prompt], list(case.values())[:count])
        self.assertEqual(five_conditions.prompt(case, "S4").split("代码：")[-1],
                         five_conditions.prompt(case, "P5").split("代码：")[-1])

    def test_blind_forms_include_location(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs = root / "runs.jsonl"
            runs.write_text(json.dumps(dict(case_id="a", condition="S1", repeat=1, error=None,
                                            response="{}", config_id="v2")), encoding="utf-8")
            five_conditions.blind(SimpleNamespace(runs=runs, output=root / "forms"))
            for reviewer in ("A", "B"):
                scores = five_conditions.read_scores(root / "forms" / f"reviewer_{reviewer}.csv")
                self.assertEqual(scores["B0001"]["location_correct"], "")

    def test_reports_agreement_before_adjudication_and_requires_reason(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runs = [
                {"case_id": "c1", "condition": "S1", "repeat": 1, "error": None, "response": "{}", "structure_valid": True},
                {"case_id": "c1", "condition": "S2", "repeat": 1, "error": None, "response": "text", "structure_valid": False},
            ]
            mapping = [
                {"blind_id": "B0001", "case_id": "c1", "condition": "S1", "repeat": 1},
                {"blind_id": "B0002", "case_id": "c1", "condition": "S2", "repeat": 1},
            ]
            run_path, map_path = root / "runs.jsonl", root / "mapping.json"
            run_path.write_text("\n".join(json.dumps(r) for r in runs), encoding="utf-8")
            map_path.write_text(json.dumps(mapping), encoding="utf-8")
            fields = ["blind_id", *five_conditions.SCORE_FIELDS]
            for reviewer, values in (("A", ["1", "0"]), ("B", ["0", "0"])):
                with (root / f"reviewer_{reviewer}.csv").open("w", newline="", encoding="utf-8") as file:
                    writer = csv.DictWriter(file, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows({"blind_id": f"B{i:04d}", **{f: values[i - 1] for f in five_conditions.SCORE_FIELDS}}
                                     for i in (1, 2))
            args = SimpleNamespace(runs=run_path, mapping=map_path, reviewer_a=root / "reviewer_A.csv",
                                   reviewer_b=root / "reviewer_B.csv", output_dir=root / "summary", adjudicated=None)
            five_conditions.summarize(args)
            result = json.loads((root / "summary" / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(result["agreement_before_review"]["root_cause_correct"]["agreement_rate"], 0.5)
            self.assertEqual(result["disagreement_cells"], 5)
            self.assertNotIn("after_review", result)
            with (root / "summary" / "disagreements.csv").open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))
            for row in rows:
                row["adjudicated"] = "1"
                row["reason"] = "对照标准答案和离线测试记录"
            args.adjudicated = args.output_dir / "disagreements.csv"
            with args.adjudicated.open("w", encoding="utf-8-sig", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            five_conditions.summarize(args)
            final = json.loads((root / "summary" / "summary.json").read_text(encoding="utf-8"))
            self.assertIn("对照标准答案", args.adjudicated.read_text(encoding="utf-8-sig"))
            self.assertEqual(final["after_review"]["location_correct"]["S1"], {"scored": 1, "correct": 1})
            self.assertEqual(final["after_review"]["root_cause_correct"]["S1"], {"scored": 1, "correct": 1})


if __name__ == "__main__":
    unittest.main()
