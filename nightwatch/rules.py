"""Pure typed comparison and rule evaluation, independent of HTTP and translation."""
import unicodedata

def equal(a,b):
    # Inputs are JSON; bool is deliberately not a number.
    if type(a) is not type(b): return False
    if isinstance(a,list): return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
    if isinstance(a,dict): return a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
    return a==b

def compare(fact,op,value):
    if op=='is_missing': return fact is None
    if fact is None: return False
    if op in {'eq','neq'}:
        if type(fact) is not type(value): return False
        return equal(fact,value) if op=='eq' else not equal(fact,value)
    if op in {'gt','gte','lt','lte'}:
        if type(fact) is not int or type(value) is not int: return False
        return {'gt':fact>value,'gte':fact>=value,'lt':fact<value,'lte':fact<=value}[op]
    if op in {'in','not_in'}:
        if type(value) is not list: return False
        found=any(equal(fact,v) for v in value)
        return found if op=='in' else not found
    if op=='contains_any':
        if type(fact) is not str or type(value) is not list or any(type(v) is not str for v in value): return False
        norm=lambda v:unicodedata.normalize('NFC',v).lower()
        return any(norm(v) in norm(fact) for v in value)
    return False

def evaluate(condition,read):
    if 'all' in condition: return all(evaluate(c,read) for c in condition['all'])
    if 'any' in condition: return any(evaluate(c,read) for c in condition['any'])
    if 'not' in condition: return not evaluate(condition['not'],read)
    return compare(read(condition['fact']),condition['op'],condition.get('value'))

def reads(condition):
    if 'fact' in condition: return {condition['fact']}
    if 'not' in condition: return reads(condition['not'])
    result=set()
    for child in condition.get('all',condition.get('any',[])): result.update(reads(child))
    return result

def run(ruleset,facts):
    enabled=sorted((r for r in ruleset['rules'] if r['enabled']),key=lambda r:(r['priority'],r['id']))
    names=set().union(*(reads(r['when']) for r in enabled)) if enabled else set()
    exposed={n:facts.read(n) for n in sorted(names) if not n.startswith('event.')}
    matched=[]
    for rule in enabled:
        if evaluate(rule['when'],facts.read):
            matched.append(rule)
            if rule['stop']: break
    if not matched:
        return ruleset['default']['decision'],[ruleset['default']['reason']],[],False,exposed
    # Organizer clarification (10 Dec): strictest decision wins, DECLINE > HOLD > APPROVE;
    # reason_codes come only from matched rules whose decision is that winning decision,
    # in evaluation order, without repeats.
    ranks={'APPROVE':0,'HOLD':1,'DECLINE':2}
    decision=max((r['then']['decision'] for r in matched),key=ranks.get)
    reasons=list(dict.fromkeys(r['then']['reason'] for r in matched if r['then']['decision']==decision))
    freeze=any(r['then']['decision']=='DECLINE' and r['then'].get('freeze',False) for r in matched)
    return decision,reasons,[r['id'] for r in matched],freeze,exposed
