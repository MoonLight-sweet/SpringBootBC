"""Validate and join 300 runs, two AI reviews, decisions and JDK results."""
import argparse
import csv
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import five_conditions as ex

FIELDS = ('location_correct', 'root_cause_correct', 'fix_correct', 'knowledge_correct')


def require(ok, label):
    if not ok:
        raise ValueError(f'数据核对失败 {label}')


def index(rows, fields, keys, label):
    result = {}
    for row in rows:
        k = tuple(row[f] for f in fields)
        require(k not in result and None not in row, (label, k))
        result[k] = row
    require(set(result) == keys, (label, set(result) ^ keys))
    return result


def readcsv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def writecsv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def merge(folder, prepare):
    cases = ex.load(HERE / 'cases.jsonl')
    cfg = json.loads((HERE / 'batch.config.json').read_text(encoding='utf8'))
    ex.validate(cases, False)
    require(ex.digest(cases) == cfg['manifest_sha256'], '题库')
    by_id = {c['case_id']: c for c in cases}
    runs = ex.load(folder / 'batch_runs.jsonl')
    expected = {(c, k, r) for c in by_id for k in ex.CONDITIONS for r in (1, 2)}
    index(runs, ('case_id', 'condition', 'repeat'), expected, '条件及重复次数')
    index(runs, ('blind_id',), {(f'B{i:04d}',) for i in range(1, 301)}, '盲编号')
    result = []
    for start in range(0, 300, 30):
        num = f'{start // 30 + 1:02d}'
        group = runs[start:start+30]
        keys = {(r['blind_id'],) for r in group}
        reviewers = [index(readcsv(folder / sub / f'score{num}.csv'), ('blind_id',), keys, sub)
                     for sub in ('A', 'B')]
        differences = set()
        questions = []
        for r in sorted(group, key=lambda x: x['blind_id']):
            i = r['blind_id']
            c = by_id[r['case_id']]
            require(r['config_id'] == ex.digest(cfg) and r['request_prompt'] == ex.prompt(c, r['condition']), i)
            require(bool(ex.structure(r['response'])) == r['structure_valid'], i)
            a, b = (t[i,] for t in reviewers)
            for review in (a, b):
                require(review['notes'].strip() and all(review[f] in ('0', '1', '') for f in FIELDS), i)
                require(not r['error'] or not any(review[f] for f in FIELDS), i)
            diff = [f for f in FIELDS if a[f] and b[f] and a[f] != b[f]]
            if diff:
                differences.update((i, f) for f in diff)
                questions.append(dict(blind_id=i, case_id=c['case_id'], response=r['response'], fields=diff))
        if prepare:
            dest = folder / 'disputed'
            dest.mkdir(exist_ok=True)
            (dest / f'questions{num}.json').write_text(json.dumps(questions, ensure_ascii=False, indent=1),
                                                       encoding='utf8')
            continue
        decisions = index(readcsv(folder / 'disputed' / f'decisions{num}.csv'),
                          ('blind_id', 'field'), differences, num)
        programs = index(ex.load(folder / 'marks' / num / 'results.jsonl'), ('blind_id',), keys, num)
        for r in group:
            i = r['blind_id']
            c = by_id[r['case_id']]
            p = programs[i,]
            require(p['case_id'] == c['case_id'] and p['code_runs'] in ('', 0, 1), i)
            if p['code_runs'] == 1:
                require(p['reason'] == 'all_pass' and len(p['checks']) == len(c['tests']) and
                        all(x['input'] == t['input'] and x['expected'] == x['output'] == t['expected']
                            and x['exit'] == 0 for x, t in zip(p['checks'], c['tests'])), i)
            elif p['code_runs'] == 0:
                require(p['reason'] in ('compile_error', 'runtime_error', 'output_mismatch'), i)
            else:
                require(p['reason'] not in ('all_pass', 'compile_error', 'runtime_error', 'output_mismatch'), i)
            row = {k: r[k] for k in ('blind_id', 'case_id', 'condition', 'repeat', 'elapsed_ms', 'error', 'finish')}
            row.update(category=c['category'], structure=int(r['structure_valid']) if r['condition'] != 'P5' else '',
                       code_runs=p['code_runs'], reason=p['reason'])
            for f in FIELDS:
                a, b = (t[i,][f] for t in reviewers)
                row['A_' + f], row['B_' + f] = a, b
                if (i, f) in differences:
                    decision = decisions[i, f]
                    require(decision['reason'].strip() and decision['adjudicated'] in ('0', '1'), (i, f))
                    row[f] = decision['adjudicated']
                else:
                    row[f] = a if a == b else ''
            result.append(row)
    return result


def summarize(rows, dest):
    dest.mkdir(parents=True, exist_ok=True)
    writecsv(dest / 'scores.csv', sorted(rows, key=lambda r: r['blind_id']))
    agreement = []
    for f in FIELDS:
        pairs = [(r['A_' + f], r['B_' + f]) for r in rows if r['A_' + f] and r['B_' + f]]
        equal = sum(a == b for a, b in pairs)
        agreement.append(dict(field=f, both=len(pairs), equal=equal, conflicts=len(pairs)-equal,
                              missing=len(rows)-len(pairs)))
    writecsv(dest / 'agreement.csv', agreement)
    metrics = []
    for key, labels in [('all', ['all']), ('condition', ex.CONDITIONS),
                        ('category', ('compile', 'runtime', 'logic'))]:
        for label in labels:
            group = [r for r in rows if key == 'all' or r[key] == label]
            stat = dict(group=label, n=len(group), errors=sum(bool(r['error']) for r in group),
                        median_ms=statistics.median(r['elapsed_ms'] for r in group))
            for f in (*FIELDS, 'structure', 'code_runs'):
                values = [int(r[f]) for r in group if r[f] != '']
                stat[f] = sum(values)
                stat[f + '_n'] = len(values)
            metrics.append(stat)
    writecsv(dest / 'metrics.csv', metrics)
    counts = Counter(r['reason'] for r in rows)
    writecsv(dest / 'programs.csv', [dict(reason=k, n=v) for k, v in sorted(counts.items())])
    print(metrics[0], counts, '分歧项', sum(r['conflicts'] for r in agreement))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--questions', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    data = merge(args.folder, args.questions)
    if not args.questions:
        summarize(data, args.out or args.folder / 'summary')
