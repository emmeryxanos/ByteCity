"""Keyword table implementation; history indexed by the five published keys."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date
from .validation import OUT, timestamp

def get(obj,path):
    for part in path.split('.'):
        if not isinstance(obj,dict): return None
        obj=obj.get(part)
    return obj

def typed(value):
    # Prevent Python's True == 1 from merging different JSON types.
    if isinstance(value,dict): return ('dict',tuple(sorted((k,typed(v)) for k,v in value.items())))
    if isinstance(value,list): return ('list',tuple(typed(v) for v in value))
    return (type(value).__name__,value)

EVENT_PATHS = set('''type amount account_id customer.id customer.segment customer.age_band
customer.account_age_days customer.last_active_days customer.avg_monthly_out customer.home_geo
geo device_id rail memo counterparty.account_id counterparty.bank counterparty.name
counterparty.first_seen agent_id card_id merchant.id merchant.category merchant.country entry_mode
biller_category source source_country success old_device_id new_device_id method
beneficiary.account_id beneficiary.bank beneficiary.name ref_seq verdict'''.split())
BUILTINS = set('''account.balance txn.hour txn.geo_is_home txn.amount_pct_of_monthly_avg
counterparty.is_new counterparty.first_seen_days counterparty.confirmed_fraud
counterparty.mins_since_beneficiary_add'''.split())
KEYS=('account_id','customer.id','card_id','device_id','counterparty.account_id')

# name -> (key, event types, minutes, include current, aggregation, value path, filter)
FEATURES={}
def feature(name,key,types,minutes,include=False,agg='count',value='amount',where=None):
    FEATURES['f.'+name]=(key,set(types.split()),minutes,include,agg,value,where)

feature('agents_90m','account_id','MFS_CASHOUT',90,True,'distinct','agent_id')
feature('bills_20m','account_id','BILL_PAY',20)
for name,minutes in [('card_30m',30),('card_cnt_5m',5),('card_count_10m',10),('card_txn_15m',15)]:
    feature(name,'card_id','CARD_TXN',minutes)
feature('card_max_120m','card_id','CARD_TXN',120,True,'max')
feature('card_max_30m','card_id','CARD_TXN',30,False,'max')
feature('cash_count_60m','customer.id','MFS_CASHOUT',60)
feature('cash_max_45m','account_id','MFS_CASHOUT',45,False,'max')
feature('cashouts_10m','account_id','MFS_CASHOUT',10)
feature('cp_senders_30m','counterparty.account_id','TRANSFER',30,True,'distinct','account_id')
feature('cust_amt_60m','customer.id','TRANSFER LOGIN',60,False,'sum')
feature('dev_big_60m','device_id','TRANSFER MFS_CASHOUT',60,where=lambda e:type(e.get('amount')) is int and e['amount']>=10000)
feature('dev_fail_30m','device_id','LOGIN',30,where=lambda e:e.get('success') is False)
feature('dev_people_60m','device_id','LOGIN TRANSFER',60,False,'distinct','customer.id')
feature('devices_60m','customer.id','LOGIN',60,False,'distinct','device_id')
for name,minutes in [('failed_25m',25),*[(f'failed_logins_{n}m',n) for n in (20,30,45,60)]]:
    feature(name,'customer.id','LOGIN',minutes,where=lambda e:e.get('success') is False)
for name,types,value in [('last_memo','TRANSFER','memo'),('last_out_memo','TRANSFER MFS_CASHOUT','memo'),
                         ('last_reset_method','PASSWORD_RESET','method'),('new_device','DEVICE_CHANGE','new_device_id')]:
    feature(name,'account_id' if 'memo' in name else 'customer.id',types,None,False,'last',value)
for name,types,key,where in [
    ('device_change','DEVICE_CHANGE','customer.id',None), ('fail','LOGIN','customer.id',lambda e:e.get('success') is False),
    ('login','LOGIN','customer.id',lambda e:e.get('success') is True), ('out',' '.join(OUT),'account_id',None),
    ('reset','PASSWORD_RESET','customer.id',None), ('sim_swap','SIM_SWAP','customer.id',None)]:
    feature('mins_since_'+name,key,types,None,False,'since',where=where)
for name,n in [('out_cnt_60m',60),*[(f'out_count_{n}m',n) for n in (10,15,20,25,30)]]:
    feature(name,'account_id',' '.join(OUT),n)
feature('out_new_sum_90m','account_id','TRANSFER',90,False,'sum',where=lambda e:get(e,'counterparty.first_seen') is None)
feature('out_sum_30m_inc','account_id',' '.join(OUT),30,True,'sum')
for n in (15,30,60,90): feature(f'out_sum_{n}m','account_id',' '.join(OUT),n,False,'sum')
for name,n,inc in [('payers_60m',60,False),('senders_15m',15,True),('senders_to_cp_60m',60,True)]:
    feature(name,'counterparty.account_id','TRANSFER',n,inc,'distinct','account_id')
feature('small_card_10m','card_id','CARD_TXN',10,where=lambda e:type(e.get('amount')) is int and e['amount']<=100)
feature('tr_max_60m','account_id','TRANSFER',60,False,'max')

class History:
    def __init__(self):
        self.events={}
        # Store feature-qualified streams, so count/sum/last queries do not rescan
        # unrelated events. The table is fixed; updates see the full prior night.
        self.indices={name:defaultdict(lambda:([],[],[0])) for name in FEATURES}
        self.beneficiaries={}

    def add(self,event):
        self.events[event['seq']]=event
        t=timestamp(event['ts']).timestamp()
        for name,(key,types,window,include,agg,path,where) in FEATURES.items():
            group=get(event,key)
            if group is None or event['type'] not in types or (where is not None and not where(event)):continue
            times,values,prefix=self.indices[name][typed(group)]
            times.append(t)
            value=get(event,path)
            if agg=='sum': prefix.append(prefix[-1]+(value if type(value) is int else 0))
            elif agg=='distinct': values.append(typed(value) if value is not None else None)
            elif agg in {'max','last'}: values.append(value)
        if event['type']=='BENEFICIARY_ADD':
            self.beneficiaries[(event['customer']['id'],event['beneficiary']['account_id'])]=t

    def compute(self,name,event,t):
        key,types,window,include,agg,value,where=FEATURES[name]
        group=get(event,key)
        if group is None: return None
        times,values,prefix=self.indices[name].get(typed(group),([],[],[0]))
        low=bisect_left(times,t-window*60) if window is not None else 0
        high=bisect_right(times,t)
        if agg in {'last','since'}:
            if high<=low:return None
            return int((t-times[high-1])//60) if agg=='since' else values[high-1]
        current=include and event['type'] in types and (where is None or where(event))
        if agg=='count': return high-low+int(current)
        current_value=get(event,value) if current else None
        if agg=='sum': return prefix[high]-prefix[low]+(current_value if type(current_value) is int else 0)
        selected=values[low:high]
        if agg=='distinct':
            unique=set(selected);unique.discard(None)
            if current_value is not None:unique.add(typed(current_value))
            return len(unique)
        numeric=[v for v in selected if type(v) is int]
        if type(current_value) is int:numeric.append(current_value)
        return max(numeric,default=None)

class Facts:
    def __init__(self,session,event):
        self.session,self.event=session,event
        self.dt=timestamp(event['ts']);self.t=self.dt.timestamp();self.cache={}

    def read(self,name):
        if name not in self.cache: self.cache[name]=self._read(name)
        return self.cache[name]

    def _read(self,name):
        e,s=self.event,self.session
        if name.startswith('event.'):
            path=name[6:]
            return get(e,path) if path in EVENT_PATHS else None
        if name in FEATURES: return s.history.compute(name,e,self.t)
        if name=='account.balance': return s.balances[e['account_id']]
        if name=='txn.hour': return self.dt.hour
        if name=='txn.geo_is_home': return e['geo']==e['customer']['home_geo'] if e.get('geo') is not None else None
        if name=='txn.amount_pct_of_monthly_avg': return e['amount']*100//max(1,e['customer']['avg_monthly_out'])
        if e['type']!='TRANSFER': return None
        cp=e['counterparty'];first=cp['first_seen']
        if name=='counterparty.is_new': return first is None
        if name=='counterparty.first_seen_days': return (self.dt.date()-date.fromisoformat(first)).days if first is not None else None
        if name=='counterparty.confirmed_fraud': return cp['account_id'] in s.fraud_payees
        if name=='counterparty.mins_since_beneficiary_add':
            prior=s.history.beneficiaries.get((e['customer']['id'],cp['account_id']))
            return int((self.t-prior)//60) if prior is not None else None
        return None
