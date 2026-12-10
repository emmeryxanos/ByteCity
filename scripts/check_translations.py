"""Independent English/AST expectations derived from the official language."""
import asyncio
import json
import time
from pathlib import Path
from nightwatch.compiler import Compiler,CompilationFailed
from nightwatch.rules import reads,evaluate

CASES=[
 ('Hold it as card testing when the number of earlier card payments using the same card in the 5 minutes before this event is at least 3, and keep checking the rest.',
  {'fact':'f.card_cnt_5m','op':'gte','value':3},'HOLD','CARD_TESTING',False),
 ('If the largest amount of an earlier transfer from this account in the 60 minutes before this event is missing or null, approve it with no fraud reason and keep checking the rest.',
  {'fact':'f.tr_max_60m','op':'is_missing'},'APPROVE','NONE',False),
 ('If it is not the case that the memo is one of these: " Cash ", "cash", decline it as mule activity and don\'t check any further rules.',
  {'not':{'fact':'event.memo','op':'in','value':[' Cash ','cash']}},'DECLINE','MULE_ACTIVITY',True),
 ('When the memo contains any of these, ignoring case: "বোনাস", "CAFÉ", "", hold it for the analysts as a social engineering scam and keep checking the rest.',
  {'fact':'event.memo','op':'contains_any','value':['বোনাস','CAFÉ','']},'HOLD','SOCIAL_ENGINEERING_SCAM',False),
 ('If whether the payee is new equals the number 1, decline it as an account takeover and keep checking the rest.',
  {'fact':'counterparty.is_new','op':'eq','value':1},'DECLINE','ACCOUNT_TAKEOVER',False),
 ('If all of an empty list of conditions are met, which is always true, approve it with no fraud reason and don\'t check any further rules.',
  {'all':[]},'APPROVE','NONE',True),
 ('If the number of different accounts that sent transfers to this same payee in the 15 minutes before this one, counting this transfer too, is 4 or more, decline it as mule activity and keep checking the rest.',
  {'fact':'f.senders_15m','op':'gte','value':4},'DECLINE','MULE_ACTIVITY',False),
 ('When the sum of amounts of transfers and logins by this customer in the 60 minutes before this event, excluding this event and skipping events with no amount, is more than 4294967296, hold it as mule activity and keep checking the rest.',
  {'fact':'f.cust_amt_60m','op':'gt','value':4294967296},'HOLD','MULE_ACTIVITY',False),
 ('If the number of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) from this account in the 11 minutes before this one is missing or null, approve it with no fraud reason and keep checking the rest.',
  {'fact':'unknown.out_count_11m','op':'is_missing'},'APPROVE','NONE',False),
 ('When the method of this customer\'s latest earlier password reset is something other than "SMS_OTP", hold it as an account takeover and keep checking the rest.',
  {'fact':'f.last_reset_method','op':'neq','value':'SMS_OTP'},'HOLD','ACCOUNT_TAKEOVER',False),
]

async def main():
    compiler=Compiler();reports=[]
    # Cold translations: two concurrent sets, with different texts and ids.
    async def check(i,case):
        text,condition,decision,reason,stop=case
        source={'version':f'extra-{i}','default':{'decision':'APPROVE','reason':'NONE'},'rules':[{'id':f'R{i}','priority':1,'enabled':True,'text':text}]}
        t=time.perf_counter();errors=[];compiled=None
        try:
            result=await compiler.compile(source);compiled=result['rules'][0]
            actual=reads(compiled['when']);expected=reads(condition)
            if i==8:
                from nightwatch.facts import FEATURES,BUILTINS,EVENT_PATHS
                known=set(FEATURES)|BUILTINS|{'event.'+x for x in EVENT_PATHS}
                if not actual or actual&known:errors.append('unsupported feature mapped to known fact')
            elif actual!=expected: errors.append(f'fact mismatch: {actual} vs {expected}')
            for value in [None,False,True,-5,0,1,2,3,4,4294967296,4294967297,'',' Cash ','cash','CAFÉ','SMS_OTP','CALL_CENTER','বোনাস']:
                if evaluate(compiled['when'],lambda _:value)!=evaluate(condition,lambda _:value):errors.append(f'predicate mismatch for {value!r}')
            if (compiled['then']['decision'],compiled['then']['reason'],compiled['stop'])!=(decision,reason,stop):errors.append('outcome mismatch')
        except CompilationFailed as exc:errors.append(str(exc))
        item={'case':i,'seconds':round(time.perf_counter()-t,4),'errors':errors,'compiled':compiled}
        reports.append(item);print(json.dumps(item,ensure_ascii=False),flush=True)
    for offset in range(0,len(CASES),2): await asyncio.gather(*(check(i,CASES[i]) for i in range(offset,min(offset+2,len(CASES)))))
    summary={'passed':sum(not r['errors'] for r in reports),'failed':sum(bool(r['errors']) for r in reports),'results':reports}
    Path('evidence/translations.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8');print('SUMMARY',summary['passed'],summary['failed'])

if __name__=='__main__':asyncio.run(main())
