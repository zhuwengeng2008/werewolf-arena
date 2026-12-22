import argparse,json,sys
from pathlib import Path
from . import bench,field,replay,gate

def main():
    p=argparse.ArgumentParser(description='Arena Lab V3.3 strategic add-on')
    sub=p.add_subparsers(dest='cmd',required=True)
    f=sub.add_parser('field');f.add_argument('--archive',required=True);f.add_argument('--log');f.add_argument('--cutoff',default=field.DEFAULT_CUT);f.add_argument('--out',required=True)
    q=sub.add_parser('plan');q.add_argument('--seed',type=int,required=True);q.add_argument('--count',type=int,required=True);q.add_argument('--scenarios',default=','.join(bench.SCENARIOS));q.add_argument('--answers',default=','.join(bench.ANSWERS));q.add_argument('--crossover',type=int,default=0);q.add_argument('--group',choices=['villager','dual','rotate'],default='villager');q.add_argument('--bayes',choices=['on','off'],default='on');q.add_argument('--calibration');q.add_argument('--out',required=True)
    r=sub.add_parser('bench');r.add_argument('--plan',required=True);r.add_argument('--archive',required=True);r.add_argument('--base',required=True);r.add_argument('--candidate',required=True);r.add_argument('--python',default=sys.executable);r.add_argument('--timeout',type=float,default=60);r.add_argument('--calibration');r.add_argument('--out',required=True)
    r=sub.add_parser('replay');r.add_argument('--dataset',required=True);r.add_argument('--base',required=True);r.add_argument('--candidate',required=True);r.add_argument('--python',default=sys.executable);r.add_argument('--answer',choices=bench.ANSWERS,default='empty');r.add_argument('--bayes',choices=['on','off'],default='on');r.add_argument('--recent-only',action='store_true');r.add_argument('--out',required=True)
    g=sub.add_parser('gate');g.add_argument('--report-dir',required=True);g.add_argument('--min-pairs',type=int,default=144);g.add_argument('--min-coverage',type=int,default=5);g.add_argument('--alpha',type=float,default=.05);g.add_argument('--out',required=True)
    a=p.parse_args()
    if a.cmd=='field':result=field.run_field(a.archive,a.out,a.cutoff,a.log);small={k:result[k] for k in ('accepted','recent_games','public_prefix_counts')}
    elif a.cmd=='plan':
        result=bench.make_plan(a.seed,a.count,tuple(a.scenarios.split(',')),tuple(a.answers.split(',')),crossover=a.crossover,group=a.group,bayes=a.bayes,model_sha256=field.sha(a.calibration) if a.calibration else None);field.dump(a.out,result);small={'rows':len(result['rows']),'sha256':result['plan_sha256']}
    elif a.cmd=='bench':
        if not 0<a.timeout<=300:p.error('timeout out of bounds')
        result=bench.run(json.loads(Path(a.plan).read_text(encoding='utf-8')),a.archive,a.base,a.candidate,a.out,a.python,a.timeout,a.calibration);small=result['summary']
    elif a.cmd=='replay':result=replay.replay(a.dataset,a.base,a.candidate,a.out,recent_only=a.recent_only,answer=a.answer,python=a.python,bayes=a.bayes);small=result['counts']
    else:result=gate.audit(a.report_dir,a.min_pairs,a.min_coverage,a.alpha);field.dump(a.out,result);small={k:result[k] for k in ('status','blockers','sign_test_one_sided')}
    print(json.dumps(small,ensure_ascii=True,sort_keys=True))
if __name__=='__main__':main()
