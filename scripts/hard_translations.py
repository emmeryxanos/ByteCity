"""Harder translation benchmark: multi-rule rulesets in the desk's style (RL 1.7).

Each expected rule is written by hand from the keyword table. A translation passes when
it reads exactly the same facts, agrees with the expected condition on random fact
assignments, and has the same decision, reason, freeze and stop.

    python -m scripts.hard_translations            # uses the configured provider order
    ANTHROPIC_MODEL=claude-opus-5-5 python -m scripts.hard_translations
"""
import asyncio
import itertools
import json
import random
import sys
import time

from nightwatch.compiler import Compiler, CompilationFailed
from nightwatch.facts import BUILTINS, EVENT_PATHS, FEATURES
from nightwatch.rules import evaluate, reads

OUT4 = '(transfers, MFS cash-outs, card payments or bill payments)'
KNOWN = set(FEATURES) | BUILTINS | {'event.' + p for p in EVENT_PATHS}

def L(fact, op, value=None):
    leaf = {'fact': fact, 'op': op}
    if op != 'is_missing': leaf['value'] = value
    return leaf

def R(id, text, when, decision, reason, stop, freeze=False, priority=10):
    return {'id': id, 'priority': priority, 'text': text,
            'expect': {'when': when, 'then': {'decision': decision, 'reason': reason, 'freeze': freeze}, 'stop': stop}}

UNKNOWN = object()  # marker: the condition must read a fact outside the keyword table

RULESETS = [
 ('night0-R1', [
  R('R-ATO-02', "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules.",
    {'all': [L('f.mins_since_sim_swap', 'lte', 60), L('counterparty.is_new', 'eq', True),
             {'any': [L('event.amount', 'gte', 50000), L('f.out_count_10m', 'gte', 1)]}]},
    'DECLINE', 'ACCOUNT_TAKEOVER', True, True)]),
 ('mule', [
  R('M-1', f"Hold it for the analysts as mule activity when the number of different accounts that sent transfers to this same payee account in the 60 minutes before this one, not counting this one, is 3 or more, and keep checking the rest.",
    L('f.payers_60m', 'gte', 3), 'HOLD', 'MULE_ACTIVITY', False),
  R('M-2', "If the number of different accounts that sent transfers to this same payee account in the 15 minutes before this event, this transfer included, is at least 4, decline it as mule activity and freeze the account, and don't check any further rules.",
    L('f.senders_15m', 'gte', 4), 'DECLINE', 'MULE_ACTIVITY', True, True, 5),
  R('M-3', "If the number of different accounts that sent transfers to this same payee account in the 30 minutes before this event, counting this transfer too, is more than 2, and the payee was first paid by this customer 3 days ago or less, hold it for the analysts as mule activity and keep checking the rest.",
    {'all': [L('f.cp_senders_30m', 'gt', 2), L('counterparty.first_seen_days', 'lte', 3)]}, 'HOLD', 'MULE_ACTIVITY', False, priority=20),
  R('M-4', "Decline it as mule activity when the bank's analysts have confirmed the payee as a fraudster, and don't check any further rules.",
    L('counterparty.confirmed_fraud', 'eq', True), 'DECLINE', 'MULE_ACTIVITY', True, priority=1),
  R('M-5', "If the number of different accounts that sent transfers to this same payee account in the 60 minutes before this event, this one included, is 5 or more, approve it with no fraud reason and keep checking the rest.",
    L('f.senders_to_cp_60m', 'gte', 5), 'APPROVE', 'NONE', False, priority=30),
 ]),
 ('cards', [
  R('C-1', "If the card has been used for 3 or more earlier card payments with the same card in the 5 minutes before this one, hold it for the analysts as card testing and keep checking the rest.",
    L('f.card_cnt_5m', 'gte', 3), 'HOLD', 'CARD_TESTING', False),
  R('C-2', "Decline it as card testing and don't check any further rules when two things are true: the number of earlier card payments of 100 Taka or less with the same card in the 10 minutes before this one is at least 2, and the amount is 5000 Taka or more.",
    {'all': [L('f.small_card_10m', 'gte', 2), L('event.amount', 'gte', 5000)]}, 'DECLINE', 'CARD_TESTING', True),
  R('C-3', "If the largest amount among the earlier card payments with the same card in the 120 minutes before this one, this payment included, is 20000 Taka or more, and the merchant's country is none of these: \"BD\", hold it as card testing and keep checking the rest.",
    {'all': [L('f.card_max_120m', 'gte', 20000), L('event.merchant.country', 'not_in', ['BD'])]}, 'HOLD', 'CARD_TESTING', False, priority=20),
  R('C-4', "Hold it for the analysts as card testing, and keep checking the rest, when two things are true: first, it is not the case that both the card was used at a point of sale and the merchant category is one of \"GROCERY\", \"PHARMACY\"; second, the number of earlier card payments with the same card in the 15 minutes before this one is 2 or more.",
    {'all': [{'not': {'all': [L('event.entry_mode', 'eq', 'POS'), L('event.merchant.category', 'in', ['GROCERY', 'PHARMACY'])]}},
             L('f.card_txn_15m', 'gte', 2)]}, 'HOLD', 'CARD_TESTING', False, priority=30),
  R('C-5', "When the largest amount among earlier card payments with the same card in the 30 minutes before this one, not counting this one, is missing or null, and the number of earlier card payments with the same card in the 30 minutes before this one is 0, approve it with no fraud reason and keep checking the rest.",
    {'all': [L('f.card_max_30m', 'is_missing'), L('f.card_30m', 'eq', 0)]}, 'APPROVE', 'NONE', False, priority=40),
 ]),
 ('elderly-scam', [
  R('S-1', "If the customer is elderly or aged 60 or more, and the memo contains any of these, ignoring case: \"lottery\", \"পুরস্কার\", \"prize\", and the amount is at least 250 percent of the customer's average monthly outgoing amount, hold it for the analysts as a social engineering scam and keep checking the rest.",
    {'all': [{'any': [L('event.customer.segment', 'eq', 'ELDERLY'), L('event.customer.age_band', 'eq', '60+')]},
             L('event.memo', 'contains_any', ['lottery', 'পুরস্কার', 'prize']), L('txn.amount_pct_of_monthly_avg', 'gte', 250)]},
    'HOLD', 'SOCIAL_ENGINEERING_SCAM', False),
  R('S-2', "Decline it as a social engineering scam when it is sent by one of these rails: RTGS, BEFTN, and the customer added this payee as a beneficiary 30 minutes ago or less, and don't check any further rules.",
    {'all': [L('event.rail', 'in', ['RTGS', 'BEFTN']), L('counterparty.mins_since_beneficiary_add', 'lte', 30)]}, 'DECLINE', 'SOCIAL_ENGINEERING_SCAM', True, priority=5),
  R('S-3', "If the memo of the latest earlier transfer or MFS cash-out from this account contains any of these, ignoring case: \"gift\", and the hour on a clock in Dhaka is 0 or more and 5 or less, hold it as a social engineering scam and keep checking the rest.",
    {'all': [L('f.last_out_memo', 'contains_any', ['gift']), L('txn.hour', 'gte', 0), L('txn.hour', 'lte', 5)]}, 'HOLD', 'SOCIAL_ENGINEERING_SCAM', False, priority=20),
  R('S-4', "If the customer's scam risk score is more than 80, decline it as a social engineering scam and keep checking the rest.",
    UNKNOWN, 'DECLINE', 'SOCIAL_ENGINEERING_SCAM', False, priority=30),
  R('S-5', "If the memo is missing or null and the memo of this account's latest earlier transfer is equal to \"Cash\", approve it with no fraud reason and keep checking the rest.",
    {'all': [L('event.memo', 'is_missing'), L('f.last_memo', 'eq', 'Cash')]}, 'APPROVE', 'NONE', False, priority=40),
 ]),
 ('takeover', [
  R('T-1', "If the customer has failed to log in 3 or more times in the 25 minutes before this event and the latest device change of this customer was 15 minutes ago or less, hold it for the analysts as an account takeover and keep checking the rest.",
    {'all': [L('f.failed_25m', 'gte', 3), L('f.mins_since_device_change', 'lte', 15)]}, 'HOLD', 'ACCOUNT_TAKEOVER', False),
  R('T-2', "Decline it as an account takeover, freeze the account, and don't check any further rules, if there have been at least 2 failed logins from the same device in the 30 minutes before this event, and the customer failed to log in at least 1 time in the 30 minutes before this event.",
    {'all': [L('f.dev_fail_30m', 'gte', 2), L('f.failed_logins_30m', 'gte', 1)]}, 'DECLINE', 'ACCOUNT_TAKEOVER', True, True, 5),
  R('T-3', "If the customer's latest password reset was 20 minutes ago or less and the method of that latest earlier password reset is something other than \"SMS_OTP\", hold it as an account takeover and keep checking the rest.",
    {'all': [L('f.mins_since_reset', 'lte', 20), L('f.last_reset_method', 'neq', 'SMS_OTP')]}, 'HOLD', 'ACCOUNT_TAKEOVER', False, priority=20),
  R('T-4', "If the number of different devices this customer used for logins in the 60 minutes before this event is 3 or more, or the number of different customers that used this same device for logins or transfers in the 60 minutes before this event is 2 or more, hold it for the analysts as an account takeover and keep checking the rest.",
    {'any': [L('f.devices_60m', 'gte', 3), L('f.dev_people_60m', 'gte', 2)]}, 'HOLD', 'ACCOUNT_TAKEOVER', False, priority=30),
  R('T-5', "If whether the event's place is exactly the customer's home city is false, and the customer's latest successful login was 5 minutes ago or less, hold it as an account takeover and keep checking the rest.",
    {'all': [L('txn.geo_is_home', 'eq', False), L('f.mins_since_login', 'lte', 5)]}, 'HOLD', 'ACCOUNT_TAKEOVER', False, priority=40),
 ]),
 ('dormant-and-volume', [
  R('D-1', f"If the customer was last active 180 days or more before tonight and the sum of the amounts of outgoing payments {OUT4} from this account in the 30 minutes before this one, this one included, is 40000 Taka or more, decline it as a dormant reactivation, freeze the account and don't check any further rules.",
    {'all': [L('event.customer.last_active_days', 'gte', 180), L('f.out_sum_30m_inc', 'gte', 40000)]}, 'DECLINE', 'DORMANT_REACTIVATION', True, True),
  R('D-2', f"If the sum of the amounts of outgoing payments {OUT4} from this account in the 60 minutes before this one is more than 100000 Taka, and the number of outgoing payments {OUT4} from this account in the 60 minutes before this one is 4 or more, hold it as a dormant reactivation and keep checking the rest.",
    {'all': [L('f.out_sum_60m', 'gt', 100000), L('f.out_cnt_60m', 'gte', 4)]}, 'HOLD', 'DORMANT_REACTIVATION', False, priority=20),
  R('D-3', f"If the number of outgoing payments {OUT4} from this account in the 45 minutes before this one is 2 or more, hold it as a dormant reactivation and keep checking the rest.",
    UNKNOWN, 'HOLD', 'DORMANT_REACTIVATION', False, priority=30),
  R('D-4', "If the account's available balance just before this event is less than 1000 Taka and the minutes since this account's latest outgoing payment (a transfer, MFS cash-out, card payment or bill payment) is 2 or less, approve it with no fraud reason and keep checking the rest.",
    {'all': [L('account.balance', 'lt', 1000), L('f.mins_since_out', 'lte', 2)]}, 'APPROVE', 'NONE', False, priority=40),
  R('D-5', "If the sum of the amounts of earlier transfers from this account to payees the customer had never paid before in the 90 minutes before this one is at least 60000 Taka, and the largest amount among earlier transfers from this account in the 60 minutes before this one is 20000 Taka or more, hold it as mule activity and keep checking the rest.",
    {'all': [L('f.out_new_sum_90m', 'gte', 60000), L('f.tr_max_60m', 'gte', 20000)]}, 'HOLD', 'MULE_ACTIVITY', False, priority=50),
 ]),
 ('cash-and-types', [
  R('K-1', "If the number of different MFS agents among this account's MFS cash-outs in the 90 minutes before this one, this cash-out included, is 3 or more, and the number of earlier MFS cash-outs by this customer in the 60 minutes before this one is at least 2, decline it as mule activity and don't check any further rules.",
    {'all': [L('f.agents_90m', 'gte', 3), L('f.cash_count_60m', 'gte', 2)]}, 'DECLINE', 'MULE_ACTIVITY', True),
  R('K-2', "If the number of earlier MFS cash-outs from this account in the 10 minutes before this one is more than 1, or the largest amount among earlier MFS cash-outs from this account in the 45 minutes before this one is 15000 Taka or more, hold it for the analysts as mule activity and keep checking the rest.",
    {'any': [L('f.cashouts_10m', 'gt', 1), L('f.cash_max_45m', 'gte', 15000)]}, 'HOLD', 'MULE_ACTIVITY', False, priority=20),
  R('K-3', "If whether the payee is new equals the number 1, or the amount is equal to the string \"7000\", decline it as an account takeover and keep checking the rest.",
    {'any': [L('counterparty.is_new', 'eq', 1), L('event.amount', 'eq', '7000')]}, 'DECLINE', 'ACCOUNT_TAKEOVER', False, priority=30),
  R('K-4', "If the number of earlier transfers or MFS cash-outs of 10000 Taka or more from this same device in the 60 minutes before this one is at least 2, and the sum of the amounts of transfers and logins by this customer in the 60 minutes before this event is more than -5, hold it as mule activity and keep checking the rest.",
    {'all': [L('f.dev_big_60m', 'gte', 2), L('f.cust_amt_60m', 'gt', -5)]}, 'HOLD', 'MULE_ACTIVITY', False, priority=40),
  R('K-5', "If either the merchant category is one of an empty list of values, which is never true, or both the bill's category is \"ELECTRICITY\" and the number of earlier bill payments from this account in the 20 minutes before this one is 3 or more, hold it as card testing and keep checking the rest.",
    {'any': [L('event.merchant.category', 'in', []), {'all': [L('event.biller_category', 'eq', 'ELECTRICITY'), L('f.bills_20m', 'gte', 3)]}]}, 'HOLD', 'CARD_TESTING', False, priority=50),
 ]),
]

POOL = [None, True, False, -5, 0, 1, 2, 3, 4, 5, 10, 15, 20, 30, 60, 100, 250, 1000, 5000, 15000, 20000, 40000, 50000,
        60000, 100000, 100001, 180, '', 'Cash', 'cash', 'BD', 'POS', 'ONLINE', 'GROCERY', 'PHARMACY', 'ELDERLY', '60+',
        'RTGS', 'BEFTN', 'NPSB', 'SMS_OTP', 'CALL_CENTER', 'my lottery win', 'gift card', 'ELECTRICITY', '7000', 7000]

def equivalent(a, b, rng):
    names = sorted(reads(a) | reads(b))
    for _ in range(3000):
        env = {n: rng.choice(POOL) for n in names}
        if evaluate(a, env.get) != evaluate(b, env.get): return env
    return None

def grade(rule, compiled, rng):
    exp = rule['expect']
    errors = []
    if exp['when'] is UNKNOWN:
        facts = reads(compiled['when'])
        if not facts or facts <= KNOWN: errors.append(f'should read an undefined fact, read {sorted(facts)}')
    else:
        graded = lambda c: {f for f in reads(c) if not f.startswith('event.')}  # event.* is never echoed
        if graded(compiled['when']) != graded(exp['when']):
            errors.append(f"facts {sorted(graded(compiled['when']))} != {sorted(graded(exp['when']))}")
        bad = equivalent(compiled['when'], exp['when'], rng)
        if bad is not None: errors.append(f'condition differs at {bad}')
    then = compiled['then']
    if (then['decision'], then['reason'], bool(then.get('freeze')), compiled['stop']) != \
       (exp['then']['decision'], exp['then']['reason'], exp['then']['freeze'], exp['stop']):
        errors.append(f"outcome {then} stop={compiled['stop']}")
    return errors

async def main(repeat=1):
    compiler = Compiler(); rng = random.Random(7)
    total = passed = 0; times = []
    for round_ in range(repeat):
        compiler.cache.clear()
        async def one(name, rules):
            source = {'version': f'{name}-{round_}', 'default': {'decision': 'APPROVE', 'reason': 'NONE'},
                      'rules': [{'id': r['id'], 'priority': r['priority'], 'enabled': True, 'text': r['text']} for r in rules]}
            t = time.perf_counter()
            try: result = await compiler.compile(source)
            except CompilationFailed as exc: return name, time.perf_counter() - t, {r['id']: [f'COMPILATION_FAILED {exc}'] for r in rules}, None
            by_id = {r['id']: r for r in result['rules']}
            return name, time.perf_counter() - t, {r['id']: grade(r, by_id[r['id']], rng) for r in rules}, by_id
        for name, seconds, report, by_id in await asyncio.gather(*(one(n, r) for n, r in RULESETS)):
            times.append(seconds)
            for rid, errors in report.items():
                total += 1; passed += not errors
                if errors: print(f'FAIL {name}/{rid}: {errors}\n   got {json.dumps(by_id[rid]["when"], ensure_ascii=False) if by_id else None}')
            print(f'{name}: {seconds:.2f}s, {sum(not e for e in report.values())}/{len(report)} rules', flush=True)
    print(f'SUMMARY {passed}/{total} rules; max {max(times):.2f}s; mean {sum(times)/len(times):.2f}s')
    await compiler.close()

if __name__ == '__main__':
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 1))
