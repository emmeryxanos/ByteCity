import asyncio
import copy
import json
import random
import unittest
from datetime import datetime,timedelta
from types import SimpleNamespace
import httpx
from nightwatch.app import create_app
from nightwatch.compiler import CompilationFailed,validate_translation
from nightwatch.engine import Service
from nightwatch.facts import Facts,History,FEATURES
from nightwatch.rules import compare,evaluate,run
from nightwatch.validation import parse_body,validate,Invalid

BASE=datetime.fromisoformat('2026-12-10T22:00:00+06:00')
PROFILE={'id':'C','segment':'GENERAL','age_band':'26-35','account_age_days':100,'last_active_days':1,'avg_monthly_out':100,'home_geo':'Dhaka'}
def event(seq,kind='BILL_PAY',sid='S',seconds=None,**kw):
    ts=(BASE+timedelta(seconds=seq if seconds is None else seconds)).isoformat()
    e={'session_id':sid,'seq':seq,'type':kind,'ts':ts,'received_at':ts}
    if kind in {'BILL_PAY','TRANSFER','MFS_CASHOUT','CARD_TXN','SALARY_CREDIT','REMITTANCE_IN'}:
        e.update(customer=copy.deepcopy(PROFILE),account_id='A',amount=10)
    if kind=='BILL_PAY':e['biller_category']='ELECTRICITY'
    if kind=='TRANSFER': e.update(rail='INTERNAL',device_id='D',geo='Dhaka',counterparty={'account_id':'B','bank':'Bank','name':'Payee','first_seen':None})
    if kind=='MFS_CASHOUT':e.update(agent_id='Agent',geo='Dhaka')
    if kind=='CARD_TXN':e.update(card_id='Card',entry_mode='ONLINE',merchant={'id':'M','category':'GROCERY','country':'BD'})
    if kind=='SALARY_CREDIT':e['source']='Employer'
    if kind=='REMITTANCE_IN':e['source_country']='GB'
    if kind in {'SIM_SWAP','LOGIN','PASSWORD_RESET','DEVICE_CHANGE','BENEFICIARY_ADD'}: e['customer']=copy.deepcopy(PROFILE)
    if kind=='LOGIN':e.update(device_id='D',geo='Dhaka',success=False)
    if kind=='PASSWORD_RESET':e.update(device_id='D',method='SMS_OTP')
    if kind=='DEVICE_CHANGE':e.update(old_device_id='old',new_device_id='new')
    if kind=='BENEFICIARY_ADD':e['beneficiary']={'account_id':'B','bank':'Bank','name':'Payee'}
    e.update(kw);return e

def start(sid='S',balance=100,decision='APPROVE',capacity=2,gap=30):
    return event(1,'SESSION_START',sid,config={
        'night_start':BASE.isoformat(),'night_end':(BASE+timedelta(hours=6)).isoformat(),
        'hold_capacity_per_hour':capacity,'gap_timeout_ms':gap,
        'accounts':[{'account_id':'A','customer_id':'C','balance':balance},{'account_id':'B','customer_id':'C2','balance':0}],
        'rules':{'version':'v','default':{'decision':decision,'reason':'NONE'},'rules':[]}})

class EmptyCompiler:
    async def compile(self,source):
        if source['version']=='fail':raise CompilationFailed('test failure')
        return copy.deepcopy(source)

def rule(when,decision='DECLINE',reason='CARD_TESTING',stop=False,freeze=False,id='r',priority=1,enabled=True):
    return {'id':id,'priority':priority,'enabled':enabled,'when':when,'then':{'decision':decision,'reason':reason,'freeze':freeze},'stop':stop}

class ComparisonTests(unittest.TestCase):
    def test_missing_all_operators(self):
        for op in ['eq','neq','gt','gte','lt','lte','in','not_in','contains_any']:
            self.assertFalse(compare(None,op,[]))
        self.assertTrue(compare(None,'is_missing',False))
    def test_boolean_not_integer(self):
        for op in ['eq','neq','gt','gte','lt','lte']:self.assertFalse(compare(True,op,1))
        self.assertFalse(compare(True,'in',[1]));self.assertTrue(compare(True,'not_in',[1]))
    def test_string_exact(self):
        self.assertFalse(compare(' Cash ','eq','Cash'));self.assertFalse(compare('Cash','eq','cash'))
    def test_unicode_nfc_and_lower(self):
        self.assertTrue(compare('CAFE\u0301 টাকা','contains_any',['café']))
        self.assertTrue(compare('','contains_any',['']));self.assertFalse(compare('','contains_any',[]))
        self.assertFalse(compare(1,'contains_any',['1']))
    def test_empty_lists(self):
        self.assertFalse(compare('x','in',[]));self.assertTrue(compare('x','not_in',[]))
    def test_empty_groups(self):
        self.assertTrue(evaluate({'all':[]},lambda _:None));self.assertFalse(evaluate({'any':[]},lambda _:None))
        self.assertTrue(evaluate({'not':{'fact':'unknown','op':'neq','value':0}},lambda _:None))
    def test_large_numbers_and_bounds(self):
        n=2**80
        self.assertTrue(compare(n,'gte',n));self.assertFalse(compare(n,'gt',n));self.assertTrue(compare(n,'lt',n+1))
    def test_rule_order_stop_and_all_facts(self):
        rows=[rule({'fact':'f.a','op':'eq','value':1},id='z'),rule({'fact':'f.b','op':'eq','value':1},id='a',stop=True),rule({'fact':'f.disabled','op':'eq','value':1},enabled=False)]
        facts=SimpleNamespace(read=lambda _:1)
        result=run({'rules':rows,'default':{'decision':'APPROVE','reason':'NONE'}},facts)
        self.assertEqual(result[2],['a']);self.assertEqual(result[4],{'f.a':1,'f.b':1})
    def test_reasons_only_from_winning_decision(self):
        # Organizer clarification: strictest decision wins; reasons only from rules with that decision.
        yes={'fact':'f.x','op':'eq','value':1}
        rows=[rule(yes,'HOLD','ACCOUNT_TAKEOVER',id='a',priority=1),
              rule(yes,'DECLINE','MULE_ACTIVITY',id='b',priority=2),
              rule(yes,'APPROVE','NONE',id='c',priority=3),
              rule(yes,'DECLINE','CARD_TESTING',id='d',priority=4),
              rule(yes,'DECLINE','MULE_ACTIVITY',id='e',priority=5)]
        result=run({'rules':rows,'default':{'decision':'APPROVE','reason':'NONE'}},SimpleNamespace(read=lambda _:1))
        self.assertEqual(result[:3],('DECLINE',['MULE_ACTIVITY','CARD_TESTING'],['a','b','c','d','e']))
        rows=[rule(yes,'APPROVE','NONE',id='a'),rule(yes,'HOLD','SOCIAL_ENGINEERING_SCAM',id='b',priority=2)]
        result=run({'rules':rows,'default':{'decision':'APPROVE','reason':'NONE'}},SimpleNamespace(read=lambda _:1))
        self.assertEqual(result[:3],('HOLD',['SOCIAL_ENGINEERING_SCAM'],['a','b']))
    def test_default_only_no_match(self):
        result=run({'rules':[rule({'any':[]},stop=True)],'default':{'decision':'HOLD','reason':'NONE'}},SimpleNamespace(read=lambda _:None))
        self.assertEqual(result[:3],('HOLD',['NONE'],[]))

class ValidationTests(unittest.TestCase):
    def test_bad_json(self):
        for raw in [b'{',b'[]',b'null',b'2',b'"a"',b'{"x":NaN}',b'{"x":Infinity}']:
            with self.subTest(raw=raw),self.assertRaises(Invalid) as caught:parse_body(raw)
            self.assertEqual(caught.exception.code,'MALFORMED_JSON')
    def test_missing_fields_and_nulls(self):
        for field in ['session_id','seq','ts','received_at','type','customer','account_id','amount','biller_category']:
            for null in [False,True]:
                e=event(2)
                if null:e[field]=None
                else:del e[field]
                with self.subTest(field=field,null=null),self.assertRaises(Invalid) as caught:validate(e)
                self.assertEqual(caught.exception.code,'MISSING_FIELD')
    def test_integer_strict(self):
        for amount in [True,False,'10',1.5,1.0,0,-1,[],{}]:
            with self.subTest(amount=amount),self.assertRaises(Invalid) as caught:validate(event(2,amount=amount))
            self.assertEqual(caught.exception.code,'INVALID_FIELD')
        validate(event(2,amount=2**80))
    def test_dates_and_enum(self):
        for patch in [{'ts':'2026-12-10T22:00:00Z'},{'ts':'2026-02-30T22:00:00+06:00'},{'rail':'swift'}]:
            with self.assertRaises(Invalid):validate(event(2,'TRANSFER',**patch))
    def test_nullable_optional_and_unknown(self):
        e=event(2,'TRANSFER',memo=None,extra={'anything':True});validate(e)
        e['counterparty'].pop('first_seen')
        with self.assertRaises(Invalid) as caught:validate(e)
        self.assertEqual(caught.exception.code,'MISSING_FIELD')

class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.s=SimpleNamespace(history=History(),balances={'A':123},fraud_payees=set())
    def test_boundary_inclusion_and_current(self):
        self.s.history.add(event(1,'BILL_PAY',seconds=0,amount=7))
        self.s.history.add(event(2,'BILL_PAY',seconds=1,amount=11))
        f=Facts(self.s,event(3,'BILL_PAY',seconds=600,amount=13))
        self.assertEqual(f.read('f.out_count_10m'),2)
        self.assertEqual(f.read('f.out_sum_30m_inc'),31)
        f=Facts(self.s,event(3,'BILL_PAY',seconds=601))
        self.assertEqual(f.read('f.out_count_10m'),1)
    def test_missing_group_and_empty_aggregates(self):
        f=Facts(self.s,event(2,'BILL_PAY'))
        self.assertIsNone(f.read('f.card_30m'));self.assertEqual(f.read('f.out_sum_15m'),0)
        self.assertIsNone(f.read('f.tr_max_60m'));self.assertIsNone(f.read('f.out_count_11m'))
    def test_latest_missing_does_not_fall_back(self):
        self.s.history.add(event(1,'TRANSFER',memo='old'))
        self.s.history.add(event(2,'TRANSFER'))
        self.assertIsNone(Facts(self.s,event(3,'TRANSFER')).read('f.last_memo'))
    def test_minutes_floor(self):
        self.s.history.add(event(1,'SIM_SWAP',seconds=0))
        self.assertEqual(Facts(self.s,event(2,seconds=119)).read('f.mins_since_sim_swap'),1)
    def test_builtin_precision_and_dates(self):
        e=event(2,'TRANSFER',seconds=7200,amount=2**60)
        e['customer']['avg_monthly_out']=0;e['counterparty']['first_seen']='2026-12-09'
        f=Facts(self.s,e)
        self.assertEqual(f.read('txn.hour'),0);self.assertEqual(f.read('txn.amount_pct_of_monthly_avg'),2**60*100)
        self.assertEqual(f.read('counterparty.first_seen_days'),2);self.assertEqual(f.read('account.balance'),123)
    def test_beneficiary_key(self):
        self.s.history.add(event(1,'BENEFICIARY_ADD',seconds=0))
        self.assertEqual(Facts(self.s,event(2,'TRANSFER',seconds=120)).read('counterparty.mins_since_beneficiary_add'),2)
    def test_no_unknown_event_keyword(self):
        e=event(2,extra=7)
        self.assertIsNone(Facts(self.s,e).read('event.extra'))
    def test_card_windows_max_and_small_filter(self):
        for seq,seconds,amount in [(1,0,50),(2,600,150),(3,900,100)]:
            self.s.history.add(event(seq,'CARD_TXN',seconds=seconds,amount=amount))
        f=Facts(self.s,event(4,'CARD_TXN',seconds=1200,amount=900))
        expected={'f.card_cnt_5m':1,'f.card_count_10m':2,'f.card_txn_15m':2,'f.card_30m':3,
                  'f.card_max_120m':900,'f.card_max_30m':150,'f.small_card_10m':1}
        for name,value in expected.items():self.assertEqual(f.read(name),value,name)
    def test_cash_and_bill_features(self):
        self.s.history.add(event(1,'MFS_CASHOUT',seconds=0,agent_id='one',amount=20))
        self.s.history.add(event(2,'MFS_CASHOUT',seconds=100,agent_id='two',amount=40))
        self.s.history.add(event(3,'BILL_PAY',seconds=200,amount=10))
        f=Facts(self.s,event(4,'MFS_CASHOUT',seconds=300,agent_id='two',amount=80))
        for name,value in {'f.cash_count_60m':2,'f.cash_max_45m':40,'f.cashouts_10m':2,'f.agents_90m':2,'f.bills_20m':1}.items():self.assertEqual(f.read(name),value,name)
    def test_distinct_senders_current_inclusion(self):
        self.s.history.add(event(1,'TRANSFER',seconds=0,account_id='A'))
        self.s.history.add(event(2,'TRANSFER',seconds=100,account_id='C'))
        f=Facts(self.s,event(3,'TRANSFER',seconds=200,account_id='D'))
        for name,value in {'f.cp_senders_30m':3,'f.senders_15m':3,'f.senders_to_cp_60m':3,'f.payers_60m':2}.items():self.assertEqual(f.read(name),value,name)
    def test_device_customer_features(self):
        a=event(1,'LOGIN',seconds=0,success=False,amount=7);self.s.history.add(a)
        b=event(2,'LOGIN',seconds=60,success=True,device_id='Other');self.s.history.add(b)
        c=event(3,'TRANSFER',seconds=120,amount=10000);self.s.history.add(c)
        d=event(4,'LOGIN',seconds=180,success=False);d['customer']['id']='Else';self.s.history.add(d)
        f=Facts(self.s,event(5,'TRANSFER',seconds=240))
        expected={'f.dev_fail_30m':2,'f.dev_big_60m':1,'f.dev_people_60m':2,'f.devices_60m':2,
                  'f.failed_25m':1,'f.cust_amt_60m':10007,'f.mins_since_login':3,'f.mins_since_fail':4}
        for n in (20,30,45,60):expected[f'f.failed_logins_{n}m']=1
        for name,value in expected.items():self.assertEqual(f.read(name),value,name)
    def test_last_values_and_since_types(self):
        self.s.history.add(event(1,'PASSWORD_RESET',seconds=0,method='CALL_CENTER'))
        self.s.history.add(event(2,'DEVICE_CHANGE',seconds=60,new_device_id='next'))
        self.s.history.add(event(3,'TRANSFER',seconds=120,memo='first',amount=10))
        self.s.history.add(event(4,'MFS_CASHOUT',seconds=180,memo='last',amount=20))
        f=Facts(self.s,event(5,'TRANSFER',seconds=240))
        expected={'f.last_memo':'first','f.last_out_memo':'last','f.last_reset_method':'CALL_CENTER',
                  'f.new_device':'next','f.mins_since_reset':4,'f.mins_since_device_change':3,'f.mins_since_out':1,
                  'f.out_new_sum_90m':10,'f.out_cnt_60m':2}
        for name,value in expected.items():self.assertEqual(f.read(name),value,name)
    def test_random_independent_full_scan_oracle(self):
        rng=random.Random(73219);history=[]
        # Oracle scans raw events from scratch and does not use production indices,
        # feature definitions, timestamp conversion, or aggregation helpers.
        seconds=0
        for seq in range(1,501):
            seconds+=rng.randrange(1,40)
            e=event(seq,rng.choice(['TRANSFER','BILL_PAY','MFS_CASHOUT','CARD_TXN']),seconds=seconds,amount=rng.randrange(1,200))
            e['account_id']=rng.choice(['A','B','C']);f=Facts(self.s,e)
            for window in [10,15,20,25,30]:
                past=[p for t,p in history if t>=seconds-window*60 and p['account_id']==e['account_id']]
                self.assertEqual(f.read(f'f.out_count_{window}m'),len(past))
            for window in [15,30,60,90]:
                past=[p for t,p in history if t>=seconds-window*60 and p['account_id']==e['account_id']]
                self.assertEqual(f.read(f'f.out_sum_{window}m'),sum(p['amount'] for p in past))
            transfers=[p['amount'] for t,p in history if t>=seconds-3600 and p['account_id']==e['account_id'] and p['type']=='TRANSFER']
            self.assertEqual(f.read('f.tr_max_60m'),max(transfers,default=None))
            history.append((seconds,e));self.s.history.add(e)

class HTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app=create_app(EmptyCompiler());self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://test')
    async def asyncTearDown(self):await self.client.aclose()
    async def post(self,e):return await self.client.post('/decide',json=e)
    async def test_health_and_only_routes(self):
        r=await self.client.get('/health');self.assertEqual(r.status_code,200);self.assertEqual(r.json(),{'status':'ok'})
        self.assertEqual((await self.client.get('/docs')).status_code,404)
        self.assertEqual((await self.client.post('/decide/')).status_code,404)
    async def test_http_error_bodies(self):
        for raw in ['{','[]','null','{"x":NaN}']:
            r=await self.client.post('/decide',content=raw);self.assertEqual((r.status_code,r.json()),(400,{'error':'MALFORMED_JSON'}))
        r=await self.post(event(2));self.assertEqual(r.json(),{'error':'UNKNOWN_SESSION'})
        r=await self.post(event(2,'OTHER'));self.assertEqual(r.json(),{'error':'UNKNOWN_TYPE'})
    async def test_invalid_does_not_take_turn(self):
        await self.post(start())
        for bad in [event(2,amount='10'),event(2,account_id='unknown')]:self.assertEqual((await self.post(bad)).status_code,400)
        r=await self.post(event(2));self.assertEqual(r.json()['balance_after'],90)
    async def test_duplicate_and_mismatch(self):
        await self.post(start());e=event(2);r=await self.post(e)
        self.assertEqual((await self.post(dict(reversed(list(e.items()))))).json(),r.json())
        bad=copy.deepcopy(e);bad['amount']=11
        self.assertEqual(((await self.post(bad)).status_code,(await self.post(bad)).json()),(409,{'error':'PAYLOAD_MISMATCH'}))
        self.assertEqual((await self.post(event(3))).json()['balance_after'],80)

    async def test_duplicate_with_new_received_at_or_extra_field_replays(self):
        await self.post(start());e=event(2);r=await self.post(e)
        later=copy.deepcopy(e);later['received_at']='2026-12-10T23:59:59+06:00';later['trace']='x'
        again=await self.post(later)
        self.assertEqual((again.status_code,again.json()),(200,r.json()))
        self.assertEqual((await self.post(event(3))).json()['balance_after'],80)

    async def test_duplicate_replays_first_result_after_rules_change(self):
        await self.post(start())
        payment = event(2)
        first = await self.post(payment)
        update = {'version':'new','default':{'decision':'DECLINE','reason':'CARD_TESTING'},'rules':[]}
        await self.post(event(3,'RULES_UPDATE',rules=update))
        later = await self.post(event(4))
        self.assertEqual((later.json()['decision'], later.json()['balance_after']), ('DECLINE', 90))
        duplicate = await self.post(payment)
        self.assertEqual((duplicate.status_code, duplicate.content), (first.status_code, first.content))
        session = self.app.state.service.sessions['S']
        self.assertEqual(Facts(session,event(5)).read('f.out_count_10m'), 2)

    async def test_extra_fields_do_not_feed_rules_or_history(self):
        await self.post(start(balance=20000))
        await self.post(event(2,'LOGIN',amount=999))
        await self.post(event(3,'MFS_CASHOUT',device_id='D',amount=10000))
        session = self.app.state.service.sessions['S']
        session.rules['rules'] = [rule({'any':[
            {'fact':'f.cust_amt_60m','op':'gt','value':0},
            {'fact':'f.dev_big_60m','op':'gt','value':0},
            {'fact':'event.card_id','op':'eq','value':'extra'},
        ]})]
        response = (await self.post(event(4,'TRANSFER',card_id='extra'))).json()
        self.assertEqual(response['decision'], 'APPROVE')
        self.assertEqual(response['facts'], {'f.cust_amt_60m':0,'f.dev_big_60m':0})
    async def test_out_of_order_pending_duplicate(self):
        await self.post(start(gap=200));e=event(3)
        a=asyncio.create_task(self.post(e));b=asyncio.create_task(self.post(e))
        await asyncio.sleep(.01);r=await self.post(event(2));ra,rb=await asyncio.gather(a,b)
        self.assertEqual(r.json()['balance_after'],90);self.assertEqual(ra.json()['balance_after'],80);self.assertEqual(ra.json(),rb.json())
    async def test_pending_mismatch(self):
        await self.post(start(gap=50));task=asyncio.create_task(self.post(event(3)))
        await asyncio.sleep(.005)
        self.assertEqual((await self.post(event(3,amount=11))).status_code,409);await task
    async def test_gap_and_stale(self):
        await self.post(start());r=await self.post(event(5));self.assertEqual(r.status_code,200)
        r=await self.post(event(2));self.assertEqual((r.status_code,r.json()),(409,{'error':'STALE_SEQ'}))
    async def test_rush_no_overspend(self):
        await self.post(start(balance=100,gap=200))
        requests=[event(n) for n in range(2,32)];random.Random(1).shuffle(requests)
        results=await asyncio.gather(*(self.post(e) for e in requests))
        self.assertEqual(sum(r.json()['decision']=='APPROVE' for r in results),10)
        self.assertEqual(self.app.state.service.sessions['S'].balances['A'],0)
    async def test_internal_hold_legit_once(self):
        await self.post(start(decision='HOLD'))
        r=await self.post(event(2,'TRANSFER'));self.assertEqual(r.json()['balance_after'],90)
        s=self.app.state.service.sessions['S'];self.assertEqual(s.balances['B'],0)
        await self.post(event(3,'ANALYST_VERDICT',ref_seq=2,verdict='LEGIT'));self.assertEqual(s.balances,{'A':90,'B':10})
        await self.post(event(4,'ANALYST_VERDICT',ref_seq=2,verdict='LEGIT'));self.assertEqual(s.balances['B'],10)
    async def test_fraud_release_capacity_not_restored(self):
        await self.post(start(decision='HOLD',capacity=1))
        await self.post(event(2,'TRANSFER'));await self.post(event(3,'ANALYST_VERDICT',ref_seq=2,verdict='FRAUD'))
        r=await self.post(event(4,'TRANSFER'));self.assertEqual(r.json()['reason_codes'],['HOLD_CAPACITY_EXCEEDED'])
        s=self.app.state.service.sessions['S'];self.assertEqual(s.balances,{'A':90,'B':10});self.assertIn('B',s.fraud_payees)
    async def test_hour_capacity_reset(self):
        await self.post(start(decision='HOLD',capacity=1))
        self.assertEqual((await self.post(event(2,seconds=10))).json()['decision'],'HOLD')
        self.assertEqual((await self.post(event(3,seconds=3600))).json()['decision'],'HOLD')
    async def test_freeze_credit_and_precedence(self):
        await self.post(start());s=self.app.state.service.sessions['S']
        s.rules['rules']=[rule({'all':[]},freeze=True)]
        r=await self.post(event(2));self.assertEqual(r.json()['actions'],[{'type':'FREEZE','account_id':'A'}])
        r=await self.post(event(3,amount=1000));self.assertEqual(r.json()['reason_codes'],['ACCOUNT_FROZEN']);self.assertNotIn('facts',r.json())
        r=await self.post(event(4,'SALARY_CREDIT',amount=15));self.assertEqual(r.json()['balance_after'],115)
    async def test_insufficient_before_rules_and_history(self):
        await self.post(start());s=self.app.state.service.sessions['S'];s.rules['rules']=[rule({'all':[]},freeze=True)]
        r=await self.post(event(2,amount=101));self.assertEqual(r.json()['reason_codes'],['INSUFFICIENT_FUNDS']);self.assertFalse(s.frozen)
        self.assertEqual(Facts(s,event(3)).read('f.out_count_10m'),1)
    async def test_failed_start_and_update(self):
        e=start();e['config']['rules']['version']='fail'
        r=await self.post(e);self.assertEqual(r.status_code,422);self.assertEqual((await self.post(e)).json(),r.json())
        self.assertEqual((await self.post(event(2))).json()['decision'],'APPROVE')
        s=self.app.state.service.sessions['S'];s.rules['default']['decision']='HOLD'
        await self.post(event(3,'RULES_UPDATE',rules={'version':'fail','default':{'decision':'DECLINE','reason':'NONE'},'rules':[]}))
        self.assertEqual((await self.post(event(4))).json()['decision'],'HOLD')
    async def test_failed_rule_reuses_previous_rule_with_same_id(self):
        old=rule({'all':[]},'HOLD','ACCOUNT_TAKEOVER',id='keep')
        class Partial(EmptyCompiler):
            async def compile(self,source):
                if source['version']=='partial':
                    err=CompilationFailed('all failed');err.failed=[{'id':'keep','priority':7},{'id':'new','priority':8}];raise err
                return copy.deepcopy(source)
        self.app.state.service.compiler=Partial()
        s0=start();s0['config']['rules']['rules']=[old]
        await self.post(s0)
        r=await self.post(event(2,'RULES_UPDATE',rules={'version':'partial','default':{'decision':'APPROVE','reason':'NONE'},'rules':[]}))
        self.assertEqual(r.status_code,200)
        s=self.app.state.service.sessions['S']
        self.assertEqual([(x['id'],x['priority']) for x in s.rules['rules']],[('keep',7)])
        self.assertEqual((await self.post(event(3))).json()['decision'],'HOLD')
    async def test_gap_wait_starts_after_slow_compile(self):
        # seq 3 compiles slowly; seq 5 arrives meanwhile; seq 4 arrives just after 3 is done.
        # 4 must still be processed, not skipped as stale.
        release=asyncio.Event()
        class Slow(EmptyCompiler):
            async def compile(self,source):
                if source['version']=='slow': await release.wait()
                return copy.deepcopy(source)
        self.app.state.service.compiler=Slow()
        await self.post(start(gap=300))
        t3=asyncio.create_task(self.post(event(3,'RULES_UPDATE',rules={'version':'slow','default':{'decision':'APPROVE','reason':'NONE'},'rules':[]})))
        await asyncio.sleep(0.01)
        await self.post(event(2))
        t5=asyncio.create_task(self.post(event(5,amount=1)))
        await asyncio.sleep(0.5)  # longer than the gap timeout
        release.set();await t3
        r4=await self.post(event(4,amount=1))
        self.assertEqual(r4.status_code,200)
        self.assertEqual((await t5).json()['balance_after'],88)
    async def test_isolation_and_late_duplicate(self):
        await self.post(start());await self.post(start('T',balance=1000));r=await self.post(event(2))
        await self.post(event(3,'SESSION_END'));self.assertEqual((await self.post(event(2))).json(),r.json())
        self.assertEqual((await self.post(event(2,sid='T'))).json()['balance_after'],990)

    async def test_slow_compilation_does_not_block_another_night(self):
        began = asyncio.Event()
        release = asyncio.Event()

        class SlowCompiler(EmptyCompiler):
            async def compile(self, source):
                if source['version'] == 'slow':
                    began.set()
                    await release.wait()
                return await super().compile(source)

        service = Service(SlowCompiler())
        slow_night = start('slow')
        slow_night['config']['rules']['version'] = 'slow'
        pending = asyncio.create_task(service.deliver(slow_night))
        try:
            await asyncio.wait_for(began.wait(), 1)
            await asyncio.wait_for(service.deliver(start('fast')), 1)
            status, payment = await asyncio.wait_for(service.deliver(event(2,sid='fast')), 1)
            self.assertEqual((status, payment['balance_after']), (200, 90))
        finally:
            release.set()
            await pending
    async def test_large_json_integer_serialization(self):
        await self.post(start(balance=2**80));r=await self.post(event(2,amount=2**60))
        self.assertEqual(r.json()['balance_after'],2**80-2**60);self.assertIs(type(r.json()['balance_after']),int)
    async def test_fraud_mark_even_approved(self):
        await self.post(start());await self.post(event(2,'TRANSFER'))
        await self.post(event(3,'ANALYST_VERDICT',ref_seq=2,verdict='FRAUD'))
        s=self.app.state.service.sessions['S'];self.assertEqual(s.balances,{'A':90,'B':10})
        self.assertTrue(Facts(s,event(4,'TRANSFER')).read('counterparty.confirmed_fraud'))
    async def test_translation_finishing_early_installs_in_seq_order(self):
        began=asyncio.Event()
        class Delayed(EmptyCompiler):
            async def compile(self,source):
                if source['version']=='new':began.set();await asyncio.sleep(.01)
                return await super().compile(source)
        service=Service(Delayed());await service.deliver(start(gap=200))
        update=event(3,'RULES_UPDATE',rules={'version':'new','default':{'decision':'DECLINE','reason':'CARD_TESTING'},'rules':[]})
        task=asyncio.create_task(service.deliver(update))
        await began.wait();await asyncio.sleep(.02)
        before=await service.deliver(event(2));self.assertEqual(before[1]['decision'],'APPROVE')
        await task;after=await service.deliver(event(4));self.assertEqual(after[1]['decision'],'DECLINE')
    async def test_cancelled_delivery_does_not_cancel_processing(self):
        service=Service(EmptyCompiler());await service.deliver(start(gap=200))
        task=asyncio.create_task(service.deliver(event(3)));await asyncio.sleep(.005);task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        await service.deliver(event(2));result=await service.deliver(event(3))
        self.assertEqual(result[1]['balance_after'],80)

if __name__=='__main__':unittest.main()
