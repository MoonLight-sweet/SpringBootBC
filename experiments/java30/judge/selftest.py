import json
import tempfile
from pathlib import Path
from verify_java import build, evaluate, extract, HERE

def main(stmt):
    return 'public class Main { public static void main(String[] args) throws Exception { '+stmt+' } }'
ok=main("int n=new java.util.Scanner(System.in).nextInt(); System.out.println(n*2);")
code_fence='```java\n'+ok+'\n```'
for sample in [ok,{'correctCode':ok}, {'correctCode':code_fence},
               '答案\n'+code_fence+'\n解释', code_fence.replace('\n','\r\n'),
               '```json\n'+json.dumps(dict(correctCode=ok))+'\n```',
               '回复：'+json.dumps(dict(correctCode=ok))]:
    assert extract(sample)[0]==ok, (extract(sample),sample)
assert extract('no complete code')==(None,'no_complete_program')
assert extract(code_fence+'\n'+code_fence.replace('*2','*3'))[1]=='multiple_programs'
tests=(('5\n','10'),('0','0'),('-2\n','-4'))
with tempfile.TemporaryDirectory(dir=HERE) as folder:
    work=Path(folder)
    build(work)
    samples=[
        (ok,1,'all_pass'),
        ('import java.io.*;'+main("int n=Integer.parseInt(new BufferedReader(new InputStreamReader(System.in)).readLine()); System.out.println(n*2);"),1,'all_pass'),
        (main('System.out.println(10);'),0,'output_mismatch'),
        (main('System.out.println(10)'),0,'compile_error'),
        (main('int[] a={1}; System.out.println(a[1]);'),0,'runtime_error'),
        ('System.out.println(10);','','no_complete_Main'),
        (main('System.out.println(java.util.UUID.randomUUID());'),'','outside_allowlist'),
        (main('System.out.println(java.time.LocalDate.now());'),'','outside_allowlist'),
        (main('while(true){}'),'','timeout'),
        (main('while(true){System.out.print("1234567890");}'),'','output_limit')]
    for source,score,reason in samples:
        result=evaluate(work,source,tests)
        print(reason,result['reason'],result['code_runs'],flush=True)
        assert (result['code_runs'],result['reason'])==(score,reason),result
print('PASS')
