"""Isolated worker; inputs/expected outputs come only from the trusted runner."""
import ast, gc, hashlib, json, linecache, math, statistics, sys, time, tracemalloc
from pathlib import Path
from copy import deepcopy
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent))
sys.path.insert(0,str(BASE))
from cases import make_case
from effilearner_feedback import line_feedback,render_feedback

def namespace(code, filename):
    scope={}
    exec('from typing import *\nfrom math import *\nfrom itertools import *\nfrom collections import *\nfrom functools import *\nfrom bisect import *\nimport random\nimport math',scope)
    linecache.cache[filename]=(len(code),None,code.splitlines(keepends=True),filename)
    exec(compile(code,filename,'exec'),scope)
    return scope

def outcome(function,args,task):
    args=deepcopy(args)
    value=function(*args)
    if task in (26,80):
        return value,args[0][:value]
    if task==134:
        gas,cost=args
        if value==-1:
            return sum(gas)<sum(cost)
        if not isinstance(value,int) or not 0<=value<len(gas):
            return False
        tank=0
        for k in range(len(gas)):
            i=(value+k)%len(gas)
            tank+=gas[i]-cost[i]
            if tank<0:return False
        return True
    return value

def official(scope,task):
    result={}
    for key in ('small_test_cases','test_case'):
        ns=dict(scope)
        ns['solution']=ns['Solution']()
        try:
            exec(compile(task[key],f'<official {key}>','exec'),ns)
            result[key]={'status':'ok','assertions':sum(isinstance(n,ast.Assert) for n in ast.walk(ast.parse(task[key])))}
        except Exception as e:
            import traceback
            result[key]={'status':'error','error':f'{type(e).__name__}: {str(e)[:180]}','trace':traceback.format_exc(limit=2)}
    return result

def measure(function,cases):
    # Warm up first. Copying, compilation, assertions and GC are outside intervals.
    for case in cases:function(*deepcopy(case))
    samples=[]
    for case in cases:
        values=[]
        for _ in range(12):
            args=deepcopy(case)
            gc.collect()
            oldgc=gc.isenabled()
            gc.disable()
            try:
                start=time.perf_counter_ns()
                function(*args)
                elapsed=time.perf_counter_ns()-start
            finally:
                if oldgc:gc.enable()
            values.append(max(1,elapsed)/1e9)
        samples.append(values)
    return {'seconds':statistics.mean(statistics.mean(sorted(x)[1:-1]) for x in samples),'samples_seconds':samples}

def memory(function,cases):
    peaks=[]
    for case in cases:
        for _ in range(3):
            args=deepcopy(case)
            gc.collect()
            tracemalloc.start()
            try:
                function(*args)
                peaks.append(tracemalloc.get_traced_memory()[1])
            finally:tracemalloc.stop()
    return {'peak_python_bytes':statistics.median(peaks),'peak_samples_bytes':peaks}

def main(request):
    tasks=json.loads(Path(request.get('dataset', BASE/'dataset_20.json')).read_text(encoding='utf-8'))
    task=next(t for t in tasks if t['problem_idx']==request['task'])
    method=next(n.name for n in ast.walk(ast.parse(task['canonical_solution'])) if isinstance(n,ast.FunctionDef))
    if request['mode']=='profile':
        code=request.get('codes', {}).get('baseline')
        if code is None:
            code=(BASE/'baseline'/f"{task['problem_idx']}.py").read_text(encoding='utf-8-sig')
        result=line_feedback(code,method,make_case(task['problem_idx'],20261128,'profile'),return_profile=True)
        result.update(task_id=task['problem_idx'],profile_seed=20261128,profile_scale='profile',profile_args_repr=repr(make_case(task['problem_idx'],20261128,'profile')),baseline_sha256=hashlib.sha256(code.encode()).hexdigest())
        return {'profile':result,'prompt':task['markdown_description']+'\n\nOPEN EXAMPLES (raw dataset; audited corrections are recorded separately):\n'+task['small_test_cases']+'\n\nPROFILE INPUT:\n'+result['profile_args_repr']+'\n\nINITIAL CODE:\n'+code+'\n\n'+render_feedback(result)}
    codes={'canonical':task['canonical_solution']}
    if 'codes' in request:
        codes.update(request['codes'])
    else:
        for version in request.get('versions',['baseline','optimized']):
            codes[version]=(BASE/version/f"{task['problem_idx']}.py").read_text(encoding='utf-8-sig')
    seed=request.get('seed',20261201)
    cases=[make_case(task['problem_idx'],seed+j,'large') for j in range(3)]
    # Holdout cases use disjoint seeds and small sizes; expected values from canonical.
    validation=[make_case(task['problem_idx'],600000+j,'small') for j in range(80)]+cases
    functions={}
    results={}
    for version,code in codes.items():
        try:
            scope=namespace(code,f'<{version} {task["problem_idx"]}>')
            functions[version]=getattr(scope['Solution'](),method)
        except Exception as exc:
            results[version]={'passed':False,'error':f'{type(exc).__name__}: {exc}'}
            continue
        raw=official(scope,task)
        corrected=dict(task)
        for correction in json.loads((BASE/'test_corrections.json').read_text(encoding='utf-8-sig')):
            if correction['task_id']==task['problem_idx']:
                key=correction['suite']
                if correction['old'] not in corrected[key]:raise ValueError('Correction no longer matches source dataset')
                corrected[key]=corrected[key].replace(correction['old'],correction['new'])
        results[version]={'raw_official':raw,'official':official(scope,corrected),'code_sha256':hashlib.sha256(code.encode()).hexdigest()}
    if 'canonical' not in functions:
        return {'task_id':task['problem_idx'],'name':task['task_name'],'versions':results,'error':'canonical failed to load'}
    oracle=functions['canonical']
    answers=[outcome(oracle,c,task['problem_idx']) for c in validation]
    for version,function in functions.items():
        failures=[]
        for i,(case,expected) in enumerate(zip(validation,answers)):
            try:
                actual=outcome(function,case,task['problem_idx'])
                if actual!=expected:failures.append({'case':i,'reason':'oracle mismatch'})
            except Exception as e:failures.append({'case':i,'reason':f'{type(e).__name__}: {e}'})
        result=results[version]
        result['holdout_cases']=len(validation)
        result['holdout_failures']=failures
        result['passed']=not failures and all(x['status']=='ok' for x in result['official'].values())
        if result['passed'] and request.get('benchmark',True):
            result.update(measure(function,cases))
            result.update(memory(function,cases))
    return {'task_id':task['problem_idx'],'name':task['task_name'],'seed':seed,'versions':results,'performance_input_shapes':[shape(c) for c in cases]}

def shape(value):
    if isinstance(value,(str,list,tuple)):
        if isinstance(value,str):return {'str_len':len(value)}
        if isinstance(value,list):return {'list_len':len(value),'first_type':type(value[0]).__name__ if value else None}
        return [shape(x) for x in value]
    return value

if __name__=='__main__':
    request=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    try:reply=main(request)
    except Exception as exc:
        import traceback
        reply={'error':f'{type(exc).__name__}: {exc}','trace':traceback.format_exc()}
    Path(sys.argv[2]).write_text(json.dumps(reply,ensure_ascii=False,indent=2),encoding='utf-8')

