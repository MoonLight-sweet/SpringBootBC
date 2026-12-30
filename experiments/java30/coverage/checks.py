"""Recompute matched pairs, automatic disagreements and parser controls offline."""
import argparse
import csv
import json
from pathlib import Path
from collections import Counter
from evaluate import HERE, ITEMS, BLOCK, HEADING, evaluate, write


def load(path, delimiter=","):
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f, delimiter=delimiter))


def controls(row):
    text = row["response"]
    yield "unchanged", text
    if row["condition"] == "S4":
        for field in ("errorLocation", "errorReason", "learningAdvice",
                      "knowledgePoints", "suggestion", "correctCode"):
            obj = json.loads(text)
            obj[field] = [] if field == "knowledgePoints" else ""
            yield "empty_" + field, json.dumps(obj, ensure_ascii=False)
    else:
        fence = chr(96) * 3
        for label, token, replacement in (
            ("colon", "修改建议：", "修改建议:"),
            ("heading", "修改建议：", "修正建议："),
            ("language_tag", fence + "java", fence),
        ):
            if token not in text:
                raise ValueError(row["blind_id"] + " has no " + token)
            yield label, text.replace(token, replacement, 1)
        yield "remove_code", BLOCK.sub("", text)
        start = HEADING.search(text).end()
        end = text.index("修改后的", start)
        yield "remove_advice", text[:start] + "\n" + text[end:]


def run(out):
    out.mkdir(parents=True, exist_ok=True)
    answers = [json.loads(s) for s in (HERE/"answers.jsonl").read_text(encoding="utf-8-sig").splitlines()]
    rules = {a["case_id"]: a for a in load(HERE/"rules.tsv", "\t")}
    scores = load(HERE.parent/"summary"/"scores.csv")
    index = {r["blind_id"]: r for r in scores}
    groups = ("S1", "S2", "S3", "S4", "P5")
    expected = {(case, group, n) for case in rules for group in groups for n in ("1", "2")}
    if (len(scores) != len(index) or len(index) != 300 or
            {(r["case_id"], r["condition"], r["repeat"]) for r in scores} != expected):
        raise ValueError("Incomplete score matrix")
    if len(answers) != 120 or {r["blind_id"] for r in answers} != {
            r["blind_id"] for r in scores if r["condition"] in groups[-2:]}:
        raise ValueError("Expected paired answers for S4 and P5")

    pairs = []
    for case in sorted(rules):
        totals = {g: sum(r["code_runs"] == "1" for r in scores
                         if r["case_id"] == case and r["condition"] == g) for g in groups}
        pairs.append(dict(case_id=case, **totals, P5_minus_S4=totals["P5"]-totals["S4"]))
    write(out/"paired_passes.csv", pairs)

    direction = []
    fields = ("location_correct", "root_cause_correct", "fix_correct", "knowledge_correct")
    for k in fields:
        counts = Counter(r["A_"+k]+r["B_"+k] for r in scores)
        if set(counts) - {"11", "00", "10", "01"}:
            raise ValueError("Missing initial assessment")
        direction.append(dict(field=k, both_one=counts["11"], both_zero=counts["00"],
                              A_only=counts["10"], B_only=counts["01"]))
    write(out/"direction.csv", direction)

    tests = {}
    for a in answers:
        source = index[a["blind_id"]]
        if any(str(a[k]) != source[k] for k in ("case_id", "condition", "repeat")):
            raise ValueError("Mismatched records")
        for name, text in controls(a):
            for original in (True, False):
                version = "original" if original else "revised"
                result = evaluate(text, rules[a["case_id"]], original=original)
                vector = tuple(result[k] for k in ITEMS)
                if name == "unchanged" and original:
                    baseline = vector
                tests.setdefault((a["condition"], name, version), []).append((vector, vector != baseline))
    output = []
    for (group, mode, version), records in sorted(tests.items()):
        sums = {k: sum(v[i] for v, _ in records) for i, k in enumerate(ITEMS)}
        output.append(dict(group=group, control=mode, parser=version, n=len(records), **sums,
                           changed_answers=sum(diff for _, diff in records),
                           mean=f"{sum(sums.values())/len(records):.2f}"))
    write(out/"controls.csv", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE/"results")
    run(parser.parse_args().out)
