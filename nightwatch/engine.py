"""Atomic session ledger, history and per-sequence response cache."""
import asyncio
import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from .compiler import CompilationFailed
from .facts import Facts,History
from .rules import run
from .validation import IN,MONEY,Invalid,event_fields,validate_accounts,timestamp

log=logging.getLogger('nightwatch')

MAX_WAIT_SECONDS=6.0  # PS 5.1: 8 s per request; leave margin for processing

def ack(): return {'decision':'ACK','reason_codes':['NONE'],'matched_rules':[],'actions':[]}

@dataclass
class Pending:
    event:dict
    fingerprint:str
    future:asyncio.Future
    arrival:float
    translation:asyncio.Task|None=None

class Session:
    def __init__(self,config,compiler):
        self.config=config;self.compiler=compiler
        self.accounts={a['account_id']:a for a in config['accounts']}
        self.balances={a['account_id']:a['balance'] for a in config['accounts']}
        self.frozen=set();self.fraud_payees=set();self.holds={};self.capacity=defaultdict(int)
        self.history=History()
        self.rules={'version':config['rules']['version'],'default':config['rules']['default'],'rules':[]}
        self.pending={};self.saved={};self.next_seq=1;self.advanced_at=0.0;self.changed=asyncio.Event();self.worker=None

    async def deliver(self,event):
        validate_accounts(event,self.accounts)
        seq=event['seq']
        # Identity = the defined fields minus received_at: PS 7.2 says received_at is network
        # delay (never used by the pipeline) and unlisted fields are to be ignored.
        identity={k:v for k,v in event_fields(event).items() if k!='received_at'}
        fingerprint=json.dumps(identity,sort_keys=True,separators=(',',':'),ensure_ascii=False)
        if seq in self.saved:
            original,result=self.saved[seq]
            if fingerprint!=original: raise Invalid('PAYLOAD_MISMATCH',409)
            return result
        if seq in self.pending:
            pending=self.pending[seq]
            if fingerprint!=pending.fingerprint: raise Invalid('PAYLOAD_MISMATCH',409)
            return await asyncio.shield(pending.future)
        if seq<self.next_seq: raise Invalid('STALE_SEQ',409)
        loop=asyncio.get_running_loop()
        pending=Pending(event_fields(event),fingerprint,loop.create_future(),loop.time())
        if event['type'] in {'SESSION_START','RULES_UPDATE'}:
            source=event['config']['rules'] if event['type']=='SESSION_START' else event['rules']
            # Translation is pure. Start on arrival, but install only at seq's turn.
            # This overlaps gap waiting without changing which rules govern events.
            pending.translation=asyncio.create_task(self.compiler.compile(source))
        self.pending[seq]=pending
        self.changed.set()
        if self.worker is None or self.worker.done(): self.worker=asyncio.create_task(self._drain())
        return await asyncio.shield(pending.future)

    async def _drain(self):
        # Single actor per session: no ledger await except ruleset compilation.
        while self.pending:
            if self.next_seq not in self.pending:
                self.changed.clear()
                # Assumption: wait once from first higher arrival; skip the missing
                # contiguous prefix together so large gaps do not multiply timeout.
                # The wait starts when this slot became the one blocking the night (not before:
                # time spent compiling an earlier RULES_UPDATE must not eat the missing event's
                # chance to arrive), capped so the oldest waiting request still answers in < 8 s.
                first=min(p.arrival for p in self.pending.values())
                gap=self.config['gap_timeout_ms']/1000
                until=min(max(first,self.advanced_at)+gap,first+max(gap,MAX_WAIT_SECONDS))
                remaining=until-asyncio.get_running_loop().time()
                if remaining>0:
                    try:
                        await asyncio.wait_for(self.changed.wait(),remaining)
                        continue
                    except TimeoutError: pass
                self.next_seq=min(self.pending)
                self.advanced_at=asyncio.get_running_loop().time()
            pending=self.pending[self.next_seq]
            try:
                result=await self.process(pending.event,pending.translation)
            except Exception as exc:
                log.exception('Unexpected engine failure at seq %s',self.next_seq)
                # Fail closed at implementation boundary, never cache a fake success.
                pending.future.set_exception(exc)
                del self.pending[self.next_seq]
                # Give the slot up rather than stall every later event of the night.
                self.next_seq+=1
                self.advanced_at=asyncio.get_running_loop().time()
                continue
            self.saved[self.next_seq]=(pending.fingerprint,result)
            self.history.add(pending.event)
            del self.pending[self.next_seq]
            self.next_seq+=1
            self.advanced_at=asyncio.get_running_loop().time()
            pending.future.set_result(result)

    def _salvage(self,source,failed,compiled=()):
        """Fill untranslatable rules from the live ruleset's rule with the same id (new priority).
        Returns None when nothing at all is usable, so the caller answers the specified 422."""
        previous={r['id']:r for r in self.rules['rules']}
        rules=list(compiled)
        for item in failed:
            old=previous.get(item['id'])
            if old is not None: rules.append({**old,'priority':item['priority'],'enabled':True})
        if not rules: return None
        return {'version':source['version'],'default':dict(source['default']),'rules':rules}

    async def process(self,event,translation=None):
        kind=event['type']
        if kind in {'SESSION_START','RULES_UPDATE'}:
            source=event['config']['rules'] if kind=='SESSION_START' else event['rules']
            try: compiled=await asyncio.shield(translation) if translation is not None else await self.compiler.compile(source)
            except CompilationFailed as exc:
                failed=getattr(exc,'failed',None)
                salvaged=self._salvage(source,failed) if failed else None
                if salvaged is None:
                    log.warning('Rule compilation failed (%s)',str(exc))
                    return 422,{'error':'COMPILATION_FAILED'}
                self.rules=salvaged
                return 200,ack()
            if compiled.get('failed'):
                compiled=self._salvage(source,compiled.pop('failed'),compiled['rules'])
            self.rules=compiled
            return 200,ack()
        if kind=='ANALYST_VERDICT':
            ref=event['ref_seq'];prior=self.history.events.get(ref)
            if prior and prior['type']=='TRANSFER' and event['verdict']=='FRAUD':
                self.fraud_payees.add(prior['counterparty']['account_id'])
            held=self.holds.pop(ref,None)
            if held:
                if event['verdict']=='FRAUD': self.balances[held['account_id']]+=held['amount']
                elif held['type']=='TRANSFER' and held['rail']=='INTERNAL':
                    self.balances[held['counterparty']['account_id']]+=held['amount']
            return 200,ack()
        if kind not in MONEY: return 200,ack()
        account=event['account_id'];amount=event['amount']
        response={'decision':'APPROVE','reason_codes':['NONE'],'matched_rules':[],'actions':[]}
        if kind in IN: self.balances[account]+=amount
        elif account in self.frozen: response.update(decision='DECLINE',reason_codes=['ACCOUNT_FROZEN'])
        elif self.balances[account]<amount: response.update(decision='DECLINE',reason_codes=['INSUFFICIENT_FUNDS'])
        else:
            decision,reasons,matched,freeze,facts=run(self.rules,Facts(self,event))
            hour=timestamp(event['ts']).replace(minute=0,second=0).isoformat()
            if decision=='HOLD' and self.capacity[hour]>=self.config['hold_capacity_per_hour']:
                decision='APPROVE';reasons=['HOLD_CAPACITY_EXCEEDED']
            response.update(decision=decision,reason_codes=reasons,matched_rules=matched,facts=facts)
            if decision=='DECLINE' and freeze:
                self.frozen.add(account);response['actions']=[{'type':'FREEZE','account_id':account}]
            if decision in {'APPROVE','HOLD'}:
                self.balances[account]-=amount
                if decision=='HOLD':
                    self.capacity[hour]+=1;self.holds[event['seq']]=event
                elif kind=='TRANSFER' and event['rail']=='INTERNAL': self.balances[event['counterparty']['account_id']]+=amount
        response['balance_after']=self.balances[account]
        response['explanation']=f"{response['decision']}: {', '.join(response['reason_codes'])}; matched rules: {', '.join(response['matched_rules']) or 'none'}."
        return 200,response

class Service:
    def __init__(self,compiler): self.compiler=compiler;self.sessions={}
    async def deliver(self,event):
        sid=event['session_id']
        if sid not in self.sessions:
            if event['type']!='SESSION_START': raise Invalid('UNKNOWN_SESSION')
            self.sessions[sid]=Session(event['config'],self.compiler)
        return await self.sessions[sid].deliver(event)
