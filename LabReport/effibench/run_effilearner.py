"""EffiLearner educational reproduction; replay frozen GPT-authored artifacts, no API.
Run from any directory. Uses subprocess timeout and the Python standard library.
"""
from pathlib import Path
import argparse,csv,hashlib,json,os,platform,statistics,subprocess,sys,time
from datetime import datetime,timezone,timedelta
BASE=Path(__file__).resolve().parent

def run_worker(request,timeout):
    # Normal mkdir avoids restrictive TemporaryDirectory ACLs in managed Windows sessions.
    path=BASE/'.work'/f"{request['task']}-{request['mode']}"
    path.mkdir(parents=True,exist_ok=True)
    requestpath=path/'request.json'
    replypath=path/'reply.json'
    requestpath.write_text(json.dumps(request),encoding='utf-8')
    if replypath.exists():replypath.unlink()
    try:
        p=subprocess.run([sys.executable,'-B',str(BASE/'worker.py'),str(requestpath),str(replypath)],cwd=path,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout)
        if p.returncode!=0:return {'error':'worker process failed','stderr':p.stderr.decode('utf-8',errors='replace')[-1500:]}
        return json.loads(replypath.read_text(encoding='utf-8'))
    except subprocess.TimeoutExpired:return {'error':f'worker exceeded timeout {timeout}s'}

def select_final(record):
    versions=record.get('versions',{})
    selection=record.get('selection',{}).get('versions',{})
    eligible=[name for name in ('baseline','optimized') if
              versions.get(name,{}).get('passed') and 'seconds' in versions[name] and
              selection.get(name,{}).get('passed') and 'seconds' in selection[name]]
    if not eligible:return 'none',{}
    name=min(eligible,key=lambda candidate:selection[candidate]['seconds'])
    return name,versions[name]

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=['profile','validate-baseline','replay'],default='replay')
    parser.add_argument('--tasks',type=int,nargs='*')
    parser.add_argument('--timeout',type=float,default=120)
    parser.add_argument('--seed',type=int,default=20261201)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.timeout<=0:parser.error('--timeout must be positive')
    manifest=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
    tasks=[t for t in manifest['tasks'] if not args.tasks or t['problem_idx'] in args.tasks]
    unknown=set(args.tasks or [])-{t['problem_idx'] for t in tasks}
    if unknown:parser.error(f'Tasks outside the committed subset: {sorted(unknown)}')
    out=args.output or BASE/'results'
    out.mkdir(parents=True,exist_ok=True)
    records=[]
    for task in tasks:
        tid=task['problem_idx']
        mode='profile' if args.mode=='profile' else 'measure'
        request={'task':tid,'mode':mode,'seed':args.seed}
        if args.mode=='validate-baseline':request.update(versions=['baseline'],benchmark=False)
        selection=None
        if args.mode=='replay':
            selection_request=dict(request,seed=20261129)
            selection=run_worker(selection_request,args.timeout)
        reply=run_worker(request,args.timeout)
        if selection is not None:reply['selection']=selection
        if args.mode=='profile':
            folder=BASE/'feedback'
            (folder/f'{tid}.json').write_text(json.dumps(reply,ensure_ascii=False,indent=2),encoding='utf-8')
            if 'prompt' in reply:(folder/f'{tid}.txt').write_text(reply['prompt'],encoding='utf-8')
            print(tid,'PROFILE',reply.get('error','ok'),flush=True)
        else:
            reply['category']=task['category']
            records.append(reply)
            (out/f'{tid}.json').write_text(json.dumps(reply,ensure_ascii=False,indent=2),encoding='utf-8')
            print(tid,{k:('PASS' if v['passed'] else 'FAIL') for k,v in reply.get('versions',{}).items()},reply.get('error',''),flush=True)
    if args.mode=='replay':
        settings={'date_local':datetime.now(timezone(timedelta(hours=8))).isoformat(),'python':sys.version,'platform':platform.platform(),'cpu':platform.processor(),'mode':'frozen GPT artifacts replay','model_provenance':manifest['generation_mode'],'seed':args.seed,'profile_seed':20261128,'holdout_seed_start':600000,'timing_repeats':12,'trim':'remove one min and one max per case; arithmetic mean of remaining 10; then mean across 3 cases','memory':'median of 9 tracemalloc peak Python-allocation samples; excludes inputs allocated before tracing; not RSS or paper TMU','selection':'fastest correct among baseline and optimized on 3 cases with seed=20261129; final reported time on independent seed cases; small seed-independent fixtures may coincide','dataset_sha256':hashlib.sha256((BASE/'dataset_20.json').read_bytes()).hexdigest(),'tasks':[t['problem_idx'] for t in tasks]}
        (out/'settings.json').write_text(json.dumps(settings,ensure_ascii=False,indent=2),encoding='utf-8')
        rows=[]
        for r in records:
            v=r.get('versions',{})
            b=v.get('baseline',{});o=v.get('optimized',{});c=v.get('canonical',{})
            sv=r.get('selection',{}).get('versions',{})
            chosen,best=select_final(r)
            row={'Task_ID':r.get('task_id'),'Task_Name':r.get('name'),'Category':r.get('category'),'Canonical_Passed':c.get('passed',False),'Baseline_Passed':b.get('passed',False),'Optimized_Passed':o.get('passed',False),'Ref_Time':c.get('seconds',''),'Baseline_Time':b.get('seconds',''),'Optimized_Time':o.get('seconds',''),'Final_Source':chosen,'Final_Time':best.get('seconds',''),'Speedup':c['seconds']/best['seconds'] if 'seconds' in c and 'seconds' in best else '', 'Baseline_to_Optimized':b['seconds']/o['seconds'] if 'seconds' in b and 'seconds' in o else '', 'Baseline_to_Final':b['seconds']/best['seconds'] if 'seconds' in b and 'seconds' in best else '', 'Baseline_Peak_Bytes':b.get('peak_python_bytes',''),'Optimized_Peak_Bytes':o.get('peak_python_bytes',''),'Final_Peak_Bytes':best.get('peak_python_bytes',''),'Selection_Baseline_Time':sv.get('baseline',{}).get('seconds',''),'Selection_Optimized_Time':sv.get('optimized',{}).get('seconds',''),'Error':r.get('error','')}
            rows.append(row)
        if rows:
            with (out/'experiment_results_effilearner.csv').open('w',encoding='utf-8-sig',newline='') as f:
                w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
        print('Results:',out,flush=True)
        if any(row['Final_Source']=='none' for row in rows):raise SystemExit(1)

if __name__=='__main__':main()


