"""Offline Java judge for a small educational subset. Only vetted Main.class files run.
Requires JDK 25 and Python 3.11+. Keep the judge directory local and trusted.
"""
import argparse, csv, hashlib, json, os, re, shutil, subprocess, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = HERE.parent
JAVA = Path(shutil.which('java') or 'java').resolve()
JAVAC = JAVA.with_name('javac.exe' if os.name == 'nt' else 'javac')
FENCE = re.compile(r"(?ims)^[ \t]*```[ \t]*(?:java\d*|json)?[ \t]*\n(.*?)[ \t]*```[ \t]*(?:\n|$)")
MAIN = re.compile(r"\bclass\s+Main\s*\{")
LIMIT = 16384
JVM = ['-Xms8m','-Xmx48m','-Xss512k','-XX:MaxMetaspaceSize=48m','-XX:MaxDirectMemorySize=8m',
       '-XX:+UseSerialGC','-XX:ActiveProcessorCount=1','-XX:TieredStopAtLevel=1','-XX:-UsePerfData',
       '-Duser.language=en','-Duser.country=US','-Dstdout.encoding=UTF-8','-Dfile.encoding=UTF-8']
def env(folder):
    keep = {'SYSTEMROOT','WINDIR'}
    return {**{k:v for k,v in os.environ.items() if k.upper() in keep},
            'TMP':str(folder),'TEMP':str(folder),'LANG':'C.UTF-8'}
def extract(text):
    if isinstance(text,dict): text=json.dumps(text,ensure_ascii=False)
    if not isinstance(text,str) or not text.strip():return None,'empty_response'
    if len(text)>64000:return None,'response_too_long'
    text=text.split('</think>')[-1].replace('\r\n','\n').strip()
    blocks=[b.strip() for b in FENCE.findall(text)]
    for b in [text]+blocks:
        try: data=json.loads(b,strict=False)
        except (ValueError,RecursionError): continue
        if isinstance(data,dict) and 'correctCode' in data:
            code=data['correctCode']
            if not isinstance(code,str): return None,'non_string_correctCode'
            match=FENCE.fullmatch(code.strip())
            return (match[1].strip() if match else code.strip()),'correctCode'
    matches=re.findall(r'"correctCode"\s*:\s*("(?:[^"\\]|\\.)*")',text)
    if len(matches)==1:
        try: return json.loads(matches[0],strict=False).strip(),'raw_correctCode'
        except ValueError: pass
    programs=list(dict.fromkeys(b for b in blocks if MAIN.search(b)))
    if len(programs)==1:return programs[0],'fenced_java'
    if len(programs)>1:return None,'multiple_programs'
    if not blocks and re.match(r'^(?:import\s|(?:public\s+)?class\s+Main\b)',text) and text.endswith('}'):
        return text,'raw_java'
    return None,'no_complete_program'

def check_source(code):
    if not code or not MAIN.search(code) or not re.search(r'\bmain\s*\(',code):
        return 'no_complete_Main'
    if len(code)>12000 or len(code.encode('utf8','replace'))>18000:return 'source_too_long'
    if re.search(r'\\u|\x00|[\ud800-\udfff]|[\u202a-\u202e\u2066-\u2069]',code):
        return 'unsupported_escape'
    return None

def command(cmd,folder,timeout,data=b''):
    """Bound the size of both streams together and never run through a shell."""
    proc=subprocess.Popen([str(x) for x in cmd],cwd=folder,env=env(folder),stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
    chunks=[bytearray(),bytearray()]
    over=threading.Event()
    def consume(pipe,buf):
        with pipe:
            while part:=pipe.read(4096):
                buf.extend(part)
                if len(buf)>LIMIT:
                    over.set()
                    proc.kill()
                    break
    readers=[threading.Thread(target=consume,args=(s,b)) for s,b in zip([proc.stdout,proc.stderr],chunks)]
    for thread in readers:thread.start()
    try:
        try:proc.stdin.write(data)
        except BrokenPipeError:pass
        finally:proc.stdin.close()
        proc.wait(timeout=timeout)
        reason=''
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        reason='timeout'
    finally:
        for thread in readers:thread.join()
    if over.is_set():reason='output_limit'
    return proc.returncode,*[s.decode('utf8','replace') for s in chunks],reason

def normalize(text):
    return text.replace('\r\n','\n').removesuffix('\n')

def evaluate(work,code,tests):
    reason=check_source(code)
    if reason:return dict(code_runs='',reason=reason)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        folder=Path(tmp)
        (folder/'Main.java').write_text(code,encoding='utf8',newline='\n')
        flags=[f'-Djava.io.tmpdir={folder}',f'-Duser.home={folder}']
        rc,out,err,problem=command([JAVA,*JVM,*flags,'-cp',work,'JudgeCompile'],folder,18)
        if problem or rc not in (0,1,3):
            return dict(code_runs='',reason='judge_'+(problem or 'compiler_error'),detail=err[:150])
        if rc==3:return dict(code_runs='',reason='outside_allowlist',detail=out.strip()[:100])
        if rc==1:
            if out.startswith('line '):return dict(code_runs=0,reason='compile_error',detail=out.strip()[:100])
            return dict(code_runs='',reason='judge_compiler_error',detail=err[:150])
        if not tests:return dict(code_runs='',reason='no_tests')
        records=[]
        for source,expected in tests:
            if len(source.encode('utf8'))>1024:
                return dict(code_runs='',reason='oversized_stdin')
            data=(source if source.endswith('\n') else source+'\n').encode('utf8')
            rc,out,err,problem=command([JAVA,*JVM,*flags,'--limit-modules','java.base','-cp','.', 'Main'],folder,4,data)
            record={'input':source,'expected':expected,'exit':rc,'output':normalize(out)[:240]}
            records.append(record)
            if problem or 'OutOfMemoryError' in err or 'Could not create the Java Virtual Machine' in err:
                return dict(code_runs='',reason=problem or 'resource_limit',checks=records)
            if rc!=0:
                return dict(code_runs=0,reason='runtime_error',detail=err.splitlines()[0][:180] if err else '',checks=records)
            if normalize(out)!=normalize(expected):
                return dict(code_runs=0,reason='output_mismatch',checks=records)
        return dict(code_runs=1,reason='all_pass',checks=records)

def build(work):
    rc,o,e,status=command([JAVAC,'-proc:none','-encoding','UTF-8','-d',work,HERE/'JudgeCompile.java'],work,25)
    if rc or status:raise RuntimeError(f'JDK 25 compiler failed {status} {o[:150]} {e[:300]}')

def items(path):
    s=path.read_text(encoding='utf-8-sig')
    return json.loads(s) if s.lstrip().startswith('[') else [json.loads(x) for x in s.splitlines() if x.strip()]
def run(cases,rows,target,jobs):
    by_id={case['case_id']:case for case in cases}
    if not rows or not cases or len(by_id)!=len(cases) or len({r['blind_id'] for r in rows})!=len(rows):
        raise ValueError("Input is empty or has duplicate identifiers")
    if any(r['case_id'] not in by_id for r in rows):
        raise ValueError("Unknown case_id")
    target.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=HERE) as tmp, ThreadPoolExecutor(max_workers=jobs) as pool:
        work=Path(tmp)
        build(work)
        todo=[]
        cache={}
        for row in rows:
            cid=row['case_id']
            tests=tuple((str(t['input']),str(t['expected'])) for t in by_id[cid]['tests'])
            code,via=extract(row.get('response'))
            if row.get('request_failed'):code,via=None,'request_failed'
            key=(code,tests)
            if code and key not in cache:cache[key]=pool.submit(evaluate,work,code,tests)
            meta=dict(blind_id=row['blind_id'],case_id=cid,extraction=via,
                      code_sha256=hashlib.sha256(code.encode('utf8','replace')).hexdigest() if code else '')
            todo.append((meta,cache.get(key)))
        counts={}
        with (target/'results.jsonl').open('w',encoding='utf8') as detail,(target/'results.csv').open('w',encoding='utf-8-sig',newline='') as score:
            writer=csv.DictWriter(score,fieldnames=['blind_id','case_id','code_runs','reason','extraction','code_sha256'],extrasaction='ignore')
            writer.writeheader()
            for i,(meta,job) in enumerate(todo,1):
                result=job.result() if job else dict(code_runs='',reason=meta['extraction'])
                record={**meta,**result}
                writer.writerow(record)
                print(json.dumps(record,ensure_ascii=False),file=detail,flush=True)
                score.flush()
                counts[result['reason']]=counts.get(result['reason'],0)+1
                if i%25==0 or i==len(todo): print(f'{i}/{len(todo)} unique_programs={len(cache)} {counts}',flush=True)
        return counts

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--cases',type=Path,default=HOME/'cases.jsonl')
    p.add_argument('--blind',type=Path,default=HOME/'blind.json')
    p.add_argument('--out',type=Path,default=HERE)
    p.add_argument('--workers',type=int,choices=range(1,7),default=3)
    p.add_argument('--reference',action='store_true')
    args=p.parse_args()
    cases=items(args.cases)
    if args.reference:
        rows=[dict(blind_id='ref_'+c['case_id'],case_id=c['case_id'],response={'correctCode':c['reference_code']}) for c in cases]
        counts=run(cases,rows,args.out/'reference',args.workers)
        if counts!={'all_pass':len(cases)}:raise SystemExit(1)
    else:run(cases,items(args.blind),args.out,args.workers)
