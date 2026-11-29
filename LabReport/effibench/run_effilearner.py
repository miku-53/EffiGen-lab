"""EffiLearner with DeepSeek line feedback or offline archive replay."""
from pathlib import Path
import argparse,ast,csv,hashlib,json,platform,subprocess,sys,tempfile
from datetime import datetime,timezone,timedelta
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent))
from deepseek_api import client, complete, extract_code, model_settings
from optimization.measurement import _worker_env

def run_worker(request,timeout):
    try:
        with tempfile.TemporaryDirectory(prefix='effilearner-') as directory:
            path=Path(directory)
            requestpath=path/'request.json'
            replypath=path/'reply.json'
            requestpath.write_text(json.dumps(request),encoding='utf-8')
            python=getattr(sys,'_base_executable',sys.executable) if sys.platform=='win32' else sys.executable
            p=subprocess.run([python,'-I','-S','-B',str(BASE/'worker.py'),str(requestpath),str(replypath)],
                             cwd=path,env=_worker_env(directory),stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout)
            if p.returncode!=0:return {'error':f'worker process failed ({p.returncode})'}
            return json.loads(replypath.read_text(encoding='utf-8'))
    except subprocess.TimeoutExpired:return {'error':f'worker exceeded timeout {timeout}s'}
    except (OSError,ValueError) as exc:return {'error':f'worker output unavailable ({type(exc).__name__})'}


def generate_candidates(task, timeout, dataset_path):
    from effilearner_feedback import render_feedback

    method=next(node for node in ast.walk(ast.parse(task['canonical_solution'])) if isinstance(node,ast.FunctionDef))
    prompt=(f"{task['markdown_description']}\n\n"
            f"Implement Python class Solution with method {method.name}({ast.unparse(method.args)}). "
            "Return only the complete code in a Python code block. Preserve in-place mutations if required.")
    baseline=extract_code(complete(prompt)).strip()
    request={'task':task['problem_idx'],'mode':'measure','benchmark':False,
             'dataset':str(dataset_path),'codes':{'baseline':baseline}}
    validation=run_worker(request,timeout)
    if not validation.get('versions',{}).get('baseline',{}).get('passed'):
        baseline=extract_code(complete(
            f"{prompt}\n\nThis attempt failed the benchmark correctness checks. Fix it:\n{baseline}"
        )).strip()
        request['codes']['baseline']=baseline
        validation=run_worker(request,timeout)
    codes={'baseline':baseline}
    if not validation.get('versions',{}).get('baseline',{}).get('passed'):
        return codes,{'error':'DeepSeek baseline failed correctness checks after repair'}
    profile=run_worker({'task':task['problem_idx'],'mode':'profile',
                        'dataset':str(dataset_path),'codes':codes},timeout)
    if 'profile' in profile:
        optimized=extract_code(complete(
            f"{prompt}\n\nCurrent correct code:\n{baseline}\n\n"
            f"Measured line profile:\n{render_feedback(profile['profile'])}\n\n"
            "Improve runtime and reduce unnecessary allocation. Preserve correctness."
        )).strip()
        if optimized:
            codes['optimized']=optimized
    return codes,profile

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
    parser.add_argument('--mode',choices=['deepseek','profile','validate-baseline','replay'],default='deepseek')
    parser.add_argument('--tasks',type=int,nargs='*')
    parser.add_argument('--timeout',type=float,default=120)
    parser.add_argument('--seed',type=int,default=20261201)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--dataset',type=Path,default=BASE/'dataset_20.json',
                        help='dataset containing the selected tasks from the curated manifest')
    args=parser.parse_args()
    if args.timeout<=0:parser.error('--timeout must be positive')
    manifest=json.loads((BASE/'manifest.json').read_text(encoding='utf-8'))
    tasks=[t for t in manifest['tasks'] if not args.tasks or t['problem_idx'] in args.tasks]
    unknown=set(args.tasks or [])-{t['problem_idx'] for t in tasks}
    if unknown:parser.error(f'Tasks outside the committed subset: {sorted(unknown)}')
    dataset_path=args.dataset.resolve()
    raw_dataset=dataset_path.read_bytes()
    dataset={task['problem_idx']:task for task in json.loads(raw_dataset)}
    missing={task['problem_idx'] for task in tasks}-dataset.keys()
    if missing:parser.error(f'Selected tasks absent from dataset: {sorted(missing)}')
    live=args.mode=='deepseek'
    if live:
        client()
    out=args.output or BASE/('deepseek_results' if live else 'results')
    if live and out.resolve()==(BASE/'results').resolve():
        parser.error('Use a separate output directory for DeepSeek results')
    out.mkdir(parents=True,exist_ok=True)
    records=[]
    for task in tasks:
        tid=task['problem_idx']
        mode='profile' if args.mode=='profile' else 'measure'
        request={'task':tid,'mode':mode,'seed':args.seed,'dataset':str(dataset_path)}
        if args.mode=='validate-baseline':request.update(versions=['baseline'],benchmark=False)
        selection=None
        if live:
            print(tid,'DeepSeek generation and line feedback',flush=True)
            codes,profile=generate_candidates(dataset[tid],args.timeout,dataset_path)
            request['codes']=codes
        if args.mode in ('replay','deepseek'):
            selection_request=dict(request,seed=20261129)
            selection=run_worker(selection_request,args.timeout)
        reply=run_worker(request,args.timeout)
        if live:
            reply.update(codes=codes,profile=profile)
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
    if args.mode in ('replay','deepseek'):
        settings={'date_local':datetime.now(timezone(timedelta(hours=8))).isoformat(),'python':sys.version,'platform':platform.platform(),'cpu':platform.processor(),'mode':'frozen GPT artifacts replay','model_provenance':manifest['generation_mode'],'seed':args.seed,'profile_seed':20261128,'holdout_seed_start':600000,'timing_repeats':12,'trim':'remove one min and one max per case; arithmetic mean of remaining 10; then mean across 3 cases','memory':'median of 9 tracemalloc peak Python-allocation samples; excludes inputs allocated before tracing; not RSS or paper TMU','selection':'fastest correct among baseline and optimized on 3 cases with seed=20261129; final reported time on independent seed cases; small seed-independent fixtures may coincide','dataset_sha256':hashlib.sha256((BASE/'dataset_20.json').read_bytes()).hexdigest(),'tasks':[t['problem_idx'] for t in tasks]}
        if live:
            model,temperature=model_settings()
            settings.update(mode='DeepSeek API line feedback',model_provenance='Generated in this run',
                            model=model,temperature=temperature)
        settings['dataset_sha256']=hashlib.sha256(raw_dataset).hexdigest()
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


