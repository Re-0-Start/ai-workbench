"""A private, synthetic A/B check. Same tools, targets, data, deliverables, and independent pixel checks."""
import argparse,hashlib,json,sys,tempfile,statistics,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from wb import bootstrap
bootstrap()
from aiwb.engine import Runner
from aiwb.base import VERSION,clock,read_json,save,hashfile,encode
from aiwb.state import Store
from aiwb.planning import preview,compact
from aiwb.policy import brief
from PIL import Image,ImageChops

def exercise(runner,plan):
    start=time.perf_counter()
    result=runner.flow(plan)
    elapsed=round((time.perf_counter()-start)*1000,2)
    files=[Path(i['result']['image']) for i in result['steps'][:4]]
    assert len(files)==len(set(files))==4 and result['quality_status']!='fail'
    hashes=[hashfile(f) for f in files]
    assert hashes[0]==hashes[1] and hashes[2]==hashes[3]
    for x,y,size in [(0,1,512),(2,3,192)]:
        with Image.open(files[x]) as a,Image.open(files[y]) as b:
            assert a.size==b.size==(size,size) and a.mode==b.mode
            assert not any(c.getbbox() for c in ImageChops.difference(a,b).split())
    assert result['steps'][4]['op']=='visual.compare' and not result['steps'][4].get('reused_from')
    checks=result['steps'][4]['result']
    assert Path(checks['preview']).is_file() and Path(checks['difference']).is_file()
    hashes.extend([hashfile(checks['preview']),hashfile(checks['difference'])])
    full=len(encode(result).encode('utf8'))
    small=compact(result)
    assert small['compact'] and read_json(small['result_file'])==result
    assert read_json(result['plan_file'])['executed'] is False
    return {'wall_ms':elapsed,'hashes':hashes,'bytes_returned':full,'compact_bytes':len(encode(small).encode('utf8')),
            'calls':result['resources']['module_calls'],'reused':result['resources']['reused'],
            'forecast_ms':read_json(result['plan_file'])['estimator_ms']}

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--report',type=Path)
    cli.add_argument('--pairs',type=int,default=4,choices=range(1,9))
    args=cli.parse_args()
    plan=read_json(ROOT/'examples/efficiency/same-output.json')
    with tempfile.TemporaryDirectory(prefix='wb-efficiency-') as td:
        work=Path(td)
        store=Store(work/'state')
        runners={'baseline':Runner(work,store=store,adaptive=False),'optimized':Runner(work,store=store)}
        decision=preview(runners['optimized'],steps=plan['steps'])
        assert decision['ready'] and decision['cost']['possible_reuse']==2
        # Initialize libraries symmetrically. Setup, external client and process launch are outside step timings.
        runners['optimized'].run('flower.paint',{'size':256})
        rows=[]
        for i in range(args.pairs):
            order=('baseline','optimized') if i%2==0 else ('optimized','baseline')
            pair={k:exercise(runners[k],plan) for k in order}
            a,b=pair['baseline'],pair['optimized']
            assert a['calls']==5 and b['calls']==3 and a['hashes']==b['hashes']
            assert a['reused']==0 and b['reused']==2
            rows.append(pair)
    def med(key,name='optimized'):return round(statistics.median(p[name][key] for p in rows),3)
    before,after=med('wall_ms','baseline'),med('wall_ms')
    doc={'version':VERSION,'at':clock(),'local_test':True,'same_bytes':True,'verified_outputs_per_run':6,
         'method':'alternating_order_same_process_single_machine','pairs':len(rows),
         'policy':brief('validation'),'baseline':{'calls':5,'median_ms':before},
         'optimized':{'calls':3,'median_ms':after,'median_planning_ms':med('forecast_ms')},
         'elapsed_reduction_pct':round(100*(1-after/before),1),'module_calls_reduction_pct':40,
         'response_bytes':med('bytes_returned'),'compact_bytes':med('compact_bytes'),
         'utf8_reduction_pct':round(100*(1-med('compact_bytes')/med('bytes_returned')),1),
         'host_tokens':None,'billing_quota':None,'results':rows}
    if args.report:save(args.report,doc)
    print(encode({k:v for k,v in doc.items() if k not in ('results','policy')}))
if __name__=='__main__':main()
