"""Recompute content coverage without executing any answer or contacting a model."""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
GROUPS = ("S4", "P5")
ITEMS = ("location", "cause", "change", "code", "concept")
OLD_BLOCK = re.compile(r"```java\s*\n(.*?)```", re.S | re.I)
BLOCK = re.compile(r"```(?:java)?[ \t]*\r?\n(.*?)```", re.S | re.I)
HEADING = re.compile(r"(?:修改|修正)建议[ \t]*[:：]")


def flatten(text):
    """Remove layout syntax. Keep actual operators such as * and ||."""
    return re.sub(r"\s+|`|\*\*", "", text)


def sections(text, *, original=False):
    # Only the representation parser varies. No condition or score is passed in.
    if text.lstrip().startswith("{"):
        obj = json.loads(text)
        parts = [obj.get("errorLocation", ""), obj.get("errorReason", ""), obj.get("learningAdvice", "")]
        diagnostic = "。".join(parts)
        change = obj.get("suggestion", "")
        concept = "。".join([diagnostic, change] + obj.get("knowledgePoints", []))
        code = obj.get("correctCode", "")
    else:
        block = OLD_BLOCK if original else BLOCK
        plain = block.sub("", text)
        if not original:
            plain = HEADING.sub("修改建议：", plain, count=1)
        before, _, after = plain.partition("修改建议：")
        change = after.split("修改后的")[0]
        diagnostic = before + "。" + "。".join(after.split("修改后的")[1:])
        concept = plain
        code = "\n".join(block.findall(text))
    return tuple(map(flatten, (diagnostic, change, concept))) + (code.strip(),)


def match(pattern, text):
    hit = re.search(pattern, text)
    if not hit:
        return ""
    snippet = text[max(0, hit.start()-8):hit.end()+14].strip()
    return "…" + snippet if snippet.startswith(("=", "+", "-", "@")) else snippet


def evaluate(text, rules, *, original=False):
    diagnostic, suggestion, concept, code = sections(text, original=original)
    # Ignore scanner initialization/input alone when looking for a code example.
    substantive = re.sub(r"[^;\n{}]*(?:nextInt|new\s+(?:java\.util\.)?Scanner)\s*\([^;]*;", "", code)
    evidence = {
        "location": match(rules["location"], diagnostic),
        "cause": match(rules["cause"], diagnostic),
        "change": match(rules["change"], suggestion),
        "code": match(r"(?:\b(?:int|char|double|String|var)\s+\w+\s*=[^;]+;|System\.out\.println\([^;]+;)", substantive),
        "concept": match(rules["concept"], concept),
    }
    for section, fields in ((diagnostic, ("location", "cause")), (suggestion, ("change",)), (concept, ("concept",))):
        if re.fullmatch(r"(?:无|不详|未知|待补充|未提供|无法判断|N/?A)[。.]?",section):
            for field in fields:
                evidence[field] = ""
    if not original and re.fullmatch(r"(?:改为|转换为|修改为|替换为)[。.]?", suggestion):
        evidence["change"] = ""
    result = {k: int(bool(evidence[k])) for k in ITEMS}
    result["total"] = sum(result.values())
    result.update({k+"_excerpt": v for k, v in evidence.items()})
    return result


def write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def compare_programs(rows, source, target):
    # Join only AFTER evaluating coverage. A rejected program can still supply code.
    with source.open(encoding="utf-8-sig", newline="") as f:
        entries = [x for x in csv.DictReader(f) if x["condition"] in GROUPS]
    by_id = {a["blind_id"]: a for a in entries}
    if len(by_id) != len(entries) or set(by_id) != {r["blind_id"] for r in rows}:
        raise ValueError("Expected one archived program result per answer")
    comparison = []
    for group in GROUPS:
        part = [r for r in rows if r["condition"] == group]
        counts = {"no_program": 0, "failed": 0, "passed": 0}
        strict = 0
        for r in part:
            a = by_id[r["blind_id"]]
            if any(a[k] != str(r[k]) for k in ("case_id", "condition", "repeat")):
                raise ValueError("Mismatched program result")
            status = {"": "no_program", "0": "failed", "1": "passed"}[a["code_runs"]]
            strict += r["total"] - r["code"] + int(status != "no_program")
            if r["total"] == len(ITEMS):
                counts[status] += 1
        comparison.append(dict(condition=group, full=sum(counts.values()), **counts,
                               strict_total=strict, strict_mean=f"{strict/len(part):.2f}"))
    write(target/"sensitivity.csv", comparison)


def run(source, target, programs=None):
    with (HERE/"rules.tsv").open(encoding="utf-8-sig") as f:
        rules = {r["case_id"]: r for r in csv.DictReader(f, delimiter="\t")}
    if set(rules) != {f"J{i:02d}" for i in range(1,31)}:
        raise ValueError("Expected rules for all 30 cases")
    expected = {(k, g, t) for k in rules for g in GROUPS for t in (1,2)}
    rows, seen = [], set()
    for line in source.read_text(encoding="utf-8-sig").splitlines():
        a = json.loads(line)
        if a["condition"] not in GROUPS:
            continue
        key = (a["case_id"], a["condition"], a["repeat"])
        if key not in expected or a["blind_id"] in seen:
            raise ValueError(f"Unexpected or duplicate record {key}")
        expected.remove(key)
        seen.add(a["blind_id"])
        text = a["response"]
        entry = {k:a[k] for k in ("blind_id","case_id","condition","repeat")}
        entry.update(evaluate(text,rules[key[0]]))
        entry["response_sha256"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        rows.append(entry)
    if expected:
        raise ValueError(f"Missing {len(expected)} records")
    rows.sort(key=lambda r:r["blind_id"])
    totals = []
    for g in GROUPS:
        part = [r for r in rows if r["condition"]==g]
        sums = {i:sum(r[i] for r in part) for i in (*ITEMS, "total")}
        full = sum(r["total"] == len(ITEMS) for r in part)
        totals.append(dict(condition=g, n=len(part), **sums, full=full,
                           mean=f"{sums['total']/len(part):.2f}"))
    target.mkdir(parents=True, exist_ok=True)
    if programs is not None:
        compare_programs(rows, programs, target)
    write(target/"items.csv", rows)
    write(target/"coverage.csv", totals)
    for row in totals:
        print(row)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=HERE/"answers.jsonl")
    parser.add_argument("--out", type=Path, default=HERE/"results")
    parser.add_argument("--scores", type=Path, default=HERE.parent/"summary"/"scores.csv")
    args = parser.parse_args()
    run(args.input, args.out, args.scores)
