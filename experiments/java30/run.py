"""Run this synthetic study only. Never executes model output."""
import json
import random
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import five_conditions as ex


def run(folder):
    cases = ex.load(HERE / 'cases.jsonl')
    ex.validate(cases, False)
    config = json.loads((HERE / 'batch.config.json').read_text(encoding='utf8'))
    if ex.digest(cases) != config['manifest_sha256'] or list(ex.CONDITIONS) != config['conditions']:
        raise ValueError('题库或分组已变化')
    folder.mkdir(parents=True, exist_ok=True)
    config_id = ex.digest(config)
    out = folder / 'batch_runs.jsonl'
    old = ex.load(out) if out.exists() else []
    jobs = [(c, k, r) for c in cases for k in ex.CONDITIONS for r in (1, 2)]
    random.Random(config['seed']).shuffle(jobs)
    ids = list(range(1, len(jobs) + 1))
    random.Random(47819).shuffle(ids)
    if len(old) > len(jobs):
        raise ValueError('请求记录数异常')
    for idx, (c, k, r) in enumerate(jobs):
        prompt = ex.prompt(c, k)
        fields = dict(config_id=config_id, case_id=c['case_id'], condition=k,
                      repeat=r, request_prompt=prompt, blind_id=f'B{ids[idx]:04d}')
        if idx < len(old):
            if any(old[idx][key] != value for key, value in fields.items()):
                raise ValueError('记录与预期顺序或设置不一致，请更换目录')
            continue
        payload = dict(model=config['model'], think=config['think'], stream=False,
                       keep_alive='15m', options=config['options'], messages=[
                           dict(role='system', content='你是编程教学助手。' + config['prompt_suffix']),
                           dict(role='user', content=prompt)])
        req = urllib.request.Request('http://127.0.0.1:11434/api/chat',
                                     json.dumps(payload).encode(), {'Content-Type': 'application/json'})
        start = time.monotonic()
        error = ans = None
        resp = {}
        try:
            with urllib.request.urlopen(req, timeout=150) as f:
                resp = json.load(f)
            ans = resp['message']['content']
            if not ans:
                error = 'Empty'
        except Exception as err:
            error = type(err).__name__
        elapsed = round((time.monotonic() - start) * 1000)
        row = dict(**fields, response=ans, error=error, elapsed_ms=elapsed,
                   structure_valid=ex.structure(ans) if ans else False,
                   finish=resp.get('done_reason'), tokens=resp.get('eval_count'),
                   load_ms=resp.get('load_duration', 0) // 1000000)
        with out.open('a', encoding='utf8') as f:
            print(json.dumps(row, ensure_ascii=False), file=f)
        print(idx + 1, elapsed, error, flush=True)
        if error:
            time.sleep(3)
    # 续跑后从请求记录重建盲评文件，避免两个文件长度不一致。
    rows = ex.load(out)
    key = {c['case_id']: {k: c[k] for k in ('code', 'task', 'root_cause',
           'reference_code', 'expected_output')} for c in cases}
    blind = folder / 'blind'
    blind.mkdir(exist_ok=True)
    (blind / 'key.json').write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding='utf8')
    (blind / 'rubric.txt').write_bytes((HERE / 'rubric.txt').read_bytes())
    for i in range(0, len(rows), 30):
        with (blind / f'round{i//30+1:02d}.jsonl').open('w', encoding='utf8') as f:
            for row in sorted(rows[i:i+30], key=lambda x: x['blind_id']):
                print(json.dumps({k: row[k] for k in ('blind_id', 'case_id', 'response')},
                                 ensure_ascii=False), file=f)


if __name__ == '__main__':
    run(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / 'output')
