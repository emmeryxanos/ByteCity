"""Strict request boundary. Problem Statement sections 7 and 8.4."""
import json
import re
from datetime import datetime, date

OUT = {'TRANSFER', 'MFS_CASHOUT', 'CARD_TXN', 'BILL_PAY'}
IN = {'SALARY_CREDIT', 'REMITTANCE_IN'}
MONEY = OUT | IN
ENVELOPE = ('session_id', 'seq', 'type', 'ts', 'received_at')
MEMO_TYPES = {'TRANSFER', 'MFS_CASHOUT'}
FIELDS = {
    'SESSION_START': 'config', 'SESSION_END': '', 'RULES_UPDATE': 'rules',
    'ANALYST_VERDICT': 'ref_seq verdict', 'SIM_SWAP': 'customer',
    'LOGIN': 'customer device_id geo success',
    'DEVICE_CHANGE': 'customer old_device_id new_device_id',
    'PASSWORD_RESET': 'customer device_id method',
    'BENEFICIARY_ADD': 'customer beneficiary',
    'TRANSFER': 'customer account_id amount rail device_id geo counterparty',
    'MFS_CASHOUT': 'customer account_id amount agent_id geo',
    'CARD_TXN': 'customer account_id amount card_id merchant entry_mode',
    'BILL_PAY': 'customer account_id amount biller_category',
    'SALARY_CREDIT': 'customer account_id amount source',
    'REMITTANCE_IN': 'customer account_id amount source_country',
}
ENUMS = {
    'rail': {'NPSB','BEFTN','RTGS','INTERNAL'}, 'entry_mode': {'ONLINE','POS'},
    'verdict': {'FRAUD','LEGIT'},
    'segment': {'STUDENT','SALARIED','BUSINESS','ELDERLY','EXPAT_FAMILY','GENERAL'},
    'age_band': {'18-25','26-35','36-45','46-59','60+'},
}
BLOCKS = {
    'customer': 'id segment age_band account_age_days last_active_days avg_monthly_out home_geo',
    'counterparty': 'account_id bank name first_seen',
    'beneficiary': 'account_id bank name', 'merchant': 'id category country',
    'config': 'night_start night_end hold_capacity_per_hour gap_timeout_ms accounts rules',
}
INTS = {'seq','amount','ref_seq','account_age_days','last_active_days','avg_monthly_out',
        'hold_capacity_per_hour','gap_timeout_ms','balance'}
TIMES = {'ts','received_at','night_start','night_end'}

class Invalid(Exception):
    def __init__(self, code, status=400):
        self.code, self.status = code, status
        super().__init__(code)

def timestamp(s):
    if not isinstance(s,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00',s):
        raise Invalid('INVALID_FIELD')
    try: return datetime.fromisoformat(s)
    except ValueError: raise Invalid('INVALID_FIELD') from None

def parse_body(raw):
    def bad_constant(_): raise ValueError('non-JSON number')
    try: event=json.loads(raw,parse_constant=bad_constant)
    except (ValueError,UnicodeError,RecursionError): raise Invalid('MALFORMED_JSON') from None
    if type(event) is not dict: raise Invalid('MALFORMED_JSON')
    return event

def required(obj, key, nullable=False):
    if key not in obj or (obj[key] is None and not nullable): raise Invalid('MISSING_FIELD')
    value=obj[key]
    if nullable and value is None: return
    if key in BLOCKS:
        if type(value) is not dict: raise Invalid('INVALID_FIELD')
        for child in BLOCKS[key].split(): required(value,child,child=='first_seen')
    elif key in INTS:
        if type(value) is not int: raise Invalid('INVALID_FIELD')
        if value < (1 if key in {'seq','amount','ref_seq','gap_timeout_ms'} else 0): raise Invalid('INVALID_FIELD')
    elif key in TIMES: timestamp(value)
    elif key == 'success':
        if type(value) is not bool: raise Invalid('INVALID_FIELD')
    elif key == 'accounts':
        if type(value) is not list: raise Invalid('INVALID_FIELD')
        seen=set()
        for account in value:
            if type(account) is not dict: raise Invalid('INVALID_FIELD')
            for child in ('account_id','customer_id','balance'): required(account,child)
            if account['account_id'] in seen: raise Invalid('INVALID_FIELD')
            seen.add(account['account_id'])
    elif key == 'rules':
        # Rule Language p4 explicitly guarantees valid rulesets.
        if type(value) is not dict: raise Invalid('INVALID_FIELD')
    else:
        if type(value) is not str: raise Invalid('INVALID_FIELD')
        if key in ENUMS and value not in ENUMS[key]: raise Invalid('INVALID_FIELD')
        if key == 'first_seen':
            try:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value): raise ValueError()
                date.fromisoformat(value)
            except ValueError: raise Invalid('INVALID_FIELD') from None

def validate(event):
    for field in ENVELOPE: required(event,field)
    if event['type'] not in FIELDS: raise Invalid('UNKNOWN_TYPE')
    for field in FIELDS[event['type']].split(): required(event,field)
    if event['type'] in MEMO_TYPES and event.get('memo') is not None:
        required(event,'memo')
    if timestamp(event['received_at']) < timestamp(event['ts']): raise Invalid('INVALID_FIELD')
    if event['type']=='SESSION_START':
        if event['seq']!=1: raise Invalid('INVALID_FIELD')
        c=event['config']
        if timestamp(c['night_end']) < timestamp(c['night_start']): raise Invalid('INVALID_FIELD')
    return event

def event_fields(event):
    """Keep fields defined for this event type, independently of duplicate identity."""
    kind = event['type']
    payload = {field: event[field] for field in (*ENVELOPE, *FIELDS[kind].split())}
    if kind in MEMO_TYPES and 'memo' in event:
        payload['memo'] = event['memo']
    return payload

def validate_accounts(event, accounts):
    if event['type'] not in MONEY: return
    if event['account_id'] not in accounts: raise Invalid('UNKNOWN_ACCOUNT')
    if event['type']=='TRANSFER' and event['rail']=='INTERNAL' and event['counterparty']['account_id'] not in accounts:
        raise Invalid('UNKNOWN_ACCOUNT')
