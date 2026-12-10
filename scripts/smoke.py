"""Small HTTP/TLS smoke suite for the team's authorized deployment."""
import argparse
import asyncio
import json
import time
import uuid
from pathlib import Path
import httpx
from tests.test_core import event,start

async def main(url,output):
    rows=[];sid='smoke-'+uuid.uuid4().hex
    async with httpx.AsyncClient(base_url=url,timeout=8,follow_redirects=False,trust_env=False) as c:
        async def check(name,method,path,expected_status,expected,**kw):
            t=time.perf_counter();r=await c.request(method,path,**kw);body=r.json()
            ok=r.status_code==expected_status and all(body.get(k)==v and type(body.get(k)) is type(v) for k,v in expected.items())
            ok=ok and r.headers.get('content-type','').split(';')[0]=='application/json'
            rows.append({'name':name,'status':r.status_code,'seconds':round(time.perf_counter()-t,4),'passed':ok,'body':body})
        await check('health','GET','/health',200,{'status':'ok'})
        await check('malformed','POST','/decide',400,{'error':'MALFORMED_JSON'},content='{',headers={'content-type':'application/json'})
        await check('non-object','POST','/decide',400,{'error':'MALFORMED_JSON'},json=[])
        await check('unknown-session','POST','/decide',400,{'error':'UNKNOWN_SESSION'},json=event(2,sid=sid))
        await check('start','POST','/decide',200,{'decision':'ACK'},json=start(sid,gap=1500))
        await check('no-string-coercion','POST','/decide',400,{'error':'INVALID_FIELD'},json=event(2,sid=sid,amount='10'))
        await check('no-boolean-coercion','POST','/decide',400,{'error':'INVALID_FIELD'},json=event(2,sid=sid,amount=True))
        await check('valid-retry','POST','/decide',200,{'balance_after':90,'decision':'APPROVE'},json=event(2,sid=sid))
        await check('duplicate','POST','/decide',200,{'balance_after':90,'decision':'APPROVE'},json=event(2,sid=sid))
        await check('mismatch','POST','/decide',409,{'error':'PAYLOAD_MISMATCH'},json=event(2,sid=sid,amount=11))
        await check('end','POST','/decide',200,{'decision':'ACK'},json=event(3,'SESSION_END',sid=sid))
    report={'url':url,'tls_verified':url.startswith('https://'),'redirects_followed':False,'passed':sum(x['passed'] for x in rows),'failed':sum(not x['passed'] for x in rows),'checks':rows}
    print(json.dumps(report,indent=2))
    if output:Path(output).write_text(json.dumps(report,indent=2),encoding='utf-8')
    return bool(report['failed'])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('url');p.add_argument('--output');args=p.parse_args()
    raise SystemExit(asyncio.run(main(args.url,args.output)))
