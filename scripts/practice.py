"""Replay the official delivery waves against an actual HTTP server."""
import argparse
import asyncio
import json
import time
import uuid
from pathlib import Path
import httpx

def differences(expected,actual,path=''):
    errors=[]
    if type(expected) is not type(actual): return [f'{path}: type {type(actual).__name__}, expected {type(expected).__name__}']
    if isinstance(expected,dict):
        for key,value in expected.items():
            if key=='explanation':
                if type(actual.get(key)) is not str or not actual[key]: errors.append(f'{path}.explanation: missing')
                continue # The statement explicitly excludes explanation wording from scoring.
            if key not in actual: errors.append(f'{path}.{key}: missing')
            else: errors+=differences(value,actual[key],path+'.'+key)
    elif isinstance(expected,list):
        if len(expected)!=len(actual): errors.append(f'{path}: length {len(actual)} expected {len(expected)}')
        else:
            for i,(x,y) in enumerate(zip(expected,actual)): errors+=differences(x,y,f'{path}[{i}]')
    elif expected!=actual: errors.append(f'{path}: {actual!r} expected {expected!r}')
    return errors

async def run(base_url):
    fixture=json.loads((Path(__file__).resolve().parent.parent/'tests'/'night0.json').read_text(encoding='utf-8'))
    deliveries=fixture['deliveries'];sid='practice-'+uuid.uuid4().hex
    for d in deliveries: d['event']['session_id']=sid
    results=[]
    async with httpx.AsyncClient(base_url=base_url,timeout=8,trust_env=False) as client:
        health=await client.get('/health');print('health',health.status_code,health.text)
        assert health.status_code==200 and health.json()=={'status':'ok'}
        async def deliver(d):
            start=time.perf_counter();response=await client.post('/decide',json=d['event']);elapsed=time.perf_counter()-start
            errors=[]
            if response.status_code!=d['status']: errors.append(f'status {response.status_code} expected {d["status"]}')
            try: errors+=differences(d['body'],response.json())
            except ValueError: errors.append('not JSON')
            if response.headers.get('content-type','').split(';')[0]!='application/json':errors.append('not application/json')
            item={'seq':d['event']['seq'],'seconds':round(elapsed,4),'status':response.status_code,'errors':errors,'body':response.json()}
            results.append(item)
        consumed=set()
        for d in deliveries:
            seq=d['event']['seq']
            if seq in consumed: continue
            if d['wave']=='ooo':
                wave=fixture['waves'][d['block']]
                lookup={x['event']['seq']:x for x in deliveries}
                tasks=[]
                for n in wave['order']:
                    consumed.add(n);tasks.append(asyncio.create_task(deliver(lookup[n])));await asyncio.sleep(.05)
                await asyncio.gather(*tasks)
            else: consumed.add(seq);await deliver(d)
    results.sort(key=lambda r:r['seq'])
    report={'base_url':base_url,'passed':sum(not r['errors'] for r in results),'failed':sum(bool(r['errors']) for r in results),'results':results}
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('url',nargs='?',default='http://127.0.0.1:8000');parser.add_argument('--output')
    args=parser.parse_args();result=asyncio.run(run(args.url))
    if args.output: Path(args.output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    raise SystemExit(bool(result['failed']))
