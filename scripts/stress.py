"""Synthetic CPU and local HTTP stress; no official maximum sizes are published."""
import asyncio
import json
import platform
import statistics
import time
import tracemalloc
import uuid
from pathlib import Path
import httpx
from tests.test_core import event,start,rule
from nightwatch.engine import Session
from nightwatch.facts import Facts,FEATURES
from nightwatch.rules import run
from tests.test_core import EmptyCompiler

def stats(values):
    ordered=sorted(values)
    return {'samples':len(values),'p50_ms':round(statistics.median(values)*1000,3),'p95_ms':round(ordered[min(len(ordered)-1,int(.95*len(ordered)))]*1000,3),'max_ms':round(max(values)*1000,3)}

async def main():
    report={'environment':{'python':platform.python_version(),'os':platform.platform(),'processor':platform.processor()},'note':'Synthetic stress, not a published maximum.'}
    session=Session(start(balance=10**20)['config'],EmptyCompiler())
    # Dense 10,000-event history: one account/card/device, all within largest window.
    kinds=['TRANSFER','BILL_PAY','MFS_CASHOUT','CARD_TXN','LOGIN','SIM_SWAP','PASSWORD_RESET','DEVICE_CHANGE','BENEFICIARY_ADD']
    tracemalloc.start()
    t=time.perf_counter()
    for seq in range(1,10001):
        e=event(seq,kinds[seq%len(kinds)],seconds=seq//2)
        # Extra shared keys are permitted by PS 7.2; stress the longest groups.
        e.update(account_id='A',device_id='D',card_id='Card')
        session.history.add(e)
    report['history_build_seconds']=round(time.perf_counter()-t,4)
    report['history_memory_peak_mb']=round(tracemalloc.get_traced_memory()[1]/1024**2,3);tracemalloc.stop()
    names=list(FEATURES)
    ruleset={'default':{'decision':'APPROVE','reason':'NONE'},'rules':[rule({'fact':n,'op':'is_missing'},decision='APPROVE',id=f'r{i}') for i,n in enumerate(names)]}
    timings=[]
    for i in range(100):
        e=event(10001,'TRANSFER',seconds=5001);e.update(card_id='Card')
        t=time.perf_counter();run(ruleset,Facts(session,e));timings.append(time.perf_counter()-t)
    report['cpu']={'history_events':10000,'enabled_rules':len(names),'all_features_read':len(names),**stats(timings)}
    timings=[];errors=[]
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8000',trust_env=False,timeout=8) as client:
        for wave in range(5):
            sid='stress-'+uuid.uuid4().hex;s=start(sid,balance=100,gap=1500)
            response=await client.post('/decide',json=s)
            assert response.status_code==200
            async def send(seq):
                t=time.perf_counter();r=await client.post('/decide',json=event(seq,sid=sid));timings.append(time.perf_counter()-t)
                return r
            responses=await asyncio.gather(*(send(seq) for seq in reversed(range(2,32))))
            if sum(r.json().get('decision')=='APPROVE' for r in responses)!=10:errors.append(wave)
    report['http_rush']={'waves':5,'concurrency':30,'failures':errors,**stats(timings)}
    print(json.dumps(report,indent=2));Path('evidence/stress.json').write_text(json.dumps(report,indent=2),encoding='utf-8')

if __name__=='__main__':asyncio.run(main())
