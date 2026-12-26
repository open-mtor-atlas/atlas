#!/usr/bin/env python3
"""Boundary-claim gate: compare an edge's prose against what the edge actually holds.

An edge stores its studies as linked records and, separately, prose that
*describes* that evidence in words ("one study, not replicated", "three
studies", "mouse only"). Add a study and the list changes while the sentence
does not. Nothing ties the two together. This gate ties them.

Usage:  py check_boundary_claims.py [atlas_data_dir] [--strict]
        --strict exits 1 on any finding (use in the deploy); otherwise exits 0.

Tuning notes, from triaging a first run that produced 20 false positives out of
21: well-written evidence prose *must* contain phrases like "single study" or
"mouse only" - narrowed to a specific claim. So a count is only read as a claim
about the whole edge when nothing narrows it:
  - compare "a single study" against the supporting count, not supporting+conflicting
    (GLN-MTORC1-ARF1 has one of each, and "rests on a single study" is right);
  - a narrowing subject BEFORE the number changes what is counted
    ("the *direct interaction* rests on a single study" - MTORC1-PGC1A);
  - a narrowing verb or year AFTER it does the same
    ("one study *tests the GATOR1 link*", "two studies *from 2017*");
  - a prepositional mention describes rather than counts
    ("in one study", "unresolved in both papers");
  - for "outside this corpus", search the marker's own sentence and skip what sits
    next to "in this corpus" - otherwise "BAY2024, in this corpus ... also Zhao
    2025, PMID 39824976, outside this corpus" reports BAY2024;
  - prose that explains an empty conflicting-studies list ("a competing model, not
    an opposing result") is deliberate, and flagging it would report exactly the
    edges where the curator reasoned most carefully.

Regression: against 6d02b11 (24 Dec 2026, before the 25 Dec corrections) this
reports 8 findings and no false positives, catching 6 of the 9 errors fixed that
day. It does not catch the three that are semantic rather than countable (a
missing rescue experiment, a study discussed as conflicting but absent from cf,
a stale consensus claim). It covers the mechanical part of this error class."""
import json, re, sys, collections

W={'one':1,'a single':1,'single':1,'two':2,'both':2,'three':3,'four':4,'five':5,
   'six':6,'seven':7,'eight':8,'nine':9,'ten':10}
NUM=r'(?:'+'|'.join(sorted(W,key=len,reverse=True))+r'|\d+)'
def n(w):
    w=w.lower().strip()
    return W.get(w) or (int(w) if w.isdigit() else None)

def load(p='atlas_data'):
    E=json.load(open(f'{p}/relations_baked.json'))['edges']
    S=json.load(open(f'{p}/studies_baked.json'))
    return E,{s['sid']:s for s in S}

def lst(v):
    if isinstance(v,list): return v
    try: return json.loads(str(v).replace("'",'"')) or []
    except Exception: return []

FIELDS=('ctx','mech','mech_beginner','note','teach','conflict_basis','context')
HUMAN=re.compile(r'human|patient|clinical|men\b|women\b|volunteer',re.I)
ANIMAL_ONLY=re.compile(r'\b(?:mouse|mice|murine|rodent|animal|rat)[- ](?:only|alone)\b|\bonly in (?:mice|rodents|animals|rats)\b|\bno human (?:data|evidence|studies)\b|\bsingle[- ]species\b|\banimal (?:data|evidence) only\b',re.I)
NOREP=re.compile(r'\bnot (?:been )?replicated\b|\bunreplicated\b|\bnever been replicated\b|\bawaits replication\b',re.I)
CURATOR=re.compile(r"\bcurator'?s?\b|\bTODO\b|\bFIXME\b|needs? (?:a )?decision|to be decided|decide whether|check whether we|note to self|\bXXX\b|\?\?",re.I)
OUTSIDE=re.compile(r'(?:outside|not in|absent from) (?:this|the) (?:corpus|atlas)',re.I)
COUNT=re.compile(r'\b(?:only |just |all |both )?('+NUM+r')\s+(?:supporting |conflicting |human |animal |mouse )?(stud(?:y|ies)|paper|papers|report|reports)\b',re.I)
# edge-level quantifier: only this describes the edge as a whole
EDGEQ=re.compile(r'\b(only|just|rests? (?:on|upon)|based on|limited to|total|single[- ]stud)\b',re.I)
# narrowing turns the count into a claim about a part, not the edge
# narrowing BEFORE the number changes the subject of the claim
NARROW_PRE=re.compile(r'\b(direct|binding|downstream|upstream|nuclear|branch|branches|arm|phenotype|measured|resolved|unresolved|structural|homologue|interaction|biochemical|lifespan|step)\b',re.I)
# narrowing AFTER the number that also qualifies it
NARROW_POST=re.compile(r'\b(from \d{4}|\d{4} stud|of the \w+ (?:branch|arm))\b',re.I)
# a verb right after the count narrows the claim to one part
NARROW_VERB=re.compile(r'^\W{0,3}(?:tests?|tested|measure[sd]?|assay(?:s|ed)?|examine[sd]?|address(?:es|ed)?|resolve[sd]?|show(?:s|ed)?|cover(?:s|ed)?|report(?:s|ed)?)\b',re.I)
# prepositional mention describes rather than counts
PREP=re.compile(r'\b(?:in|from|by|of)\s+(?:'+NUM+r')\s+(?:stud|paper|report)',re.I)
SINGLE=re.compile(r'\bsingle[- ]stud(?:y|ies)\b|\b(?:a single|only one|just one)(?: \w+){0,2}? (?:stud(?:y|ies)|papers?|reports?)',re.I)
# prose that explains why cf is empty
CFOK=re.compile(r'no conflicting stud|not an opposing result|competing (?:model|assignment)|recorded as the conflicting stud|rather than as support|hence no conflicting|not a conflict',re.I)

def is_human(sid,S):
    s=S.get(sid) or {}
    blob=' '.join(str(s.get(k,'')) for k in ('model','ai_species','tier','pyramid'))
    return bool(HUMAN.search(blob))

def check(E,S):
    out=[]
    def hit(e,f,code,msg,frag):
        out.append(dict(edge=e['id'],field=f,code=code,msg=msg,frag=frag.strip()[:190]))
    for e in E:
        st,cf=lst(e.get('st')),lst(e.get('cf'))
        allsid=st+cf; tot=len(allsid)
        for f in FIELDS:
            t=str(e.get(f) or '')
            if not t or t=='None': continue
            for m in CURATOR.finditer(t):
                hit(e,f,'C1-curator-note','internal note in public prose',t[max(0,m.start()-70):m.end()+70])
            for m in SINGLE.finditer(t):
                pre,post=t[max(0,m.start()-70):m.start()],t[m.end():m.end()+70]
                seg=t[max(0,m.start()-110):m.end()+110]
                if 1 in (tot,len(st),len(cf)) or NARROW_PRE.search(pre) or NARROW_POST.search(post) or NARROW_VERB.search(t[m.end():m.end()+34]) or PREP.search(seg): continue
                hit(e,f,'C2-count','says "a single study" while the edge cites %d supporting + %d conflicting (%s)'%(len(st),len(cf),', '.join(allsid)),seg)
            for m in COUNT.finditer(t):
                c=n(m.group(1))
                if c is None or c>12: continue
                seg=t[max(0,m.start()-60):m.end()+60]
                if not (EDGEQ.search(seg) or c>1): continue
                if NARROW_PRE.search(t[max(0,m.start()-70):m.start()]) or NARROW_POST.search(t[m.end():m.end()+70]) or NARROW_VERB.search(t[m.end():m.end()+34]) or PREP.search(seg): continue
                if c not in (tot,len(st),len(cf)):
                    hit(e,f,'C3-count','says %d %s; the edge has %d supporting and %d conflicting'%(c,m.group(2),len(st),len(cf)),seg)
            for m in NOREP.finditer(t):
                if len(st)>1: hit(e,f,'C4-replication','says "not replicated" while %d studies support it (%s)'%(len(st),', '.join(st)),t[max(0,m.start()-80):m.end()+60])
            for m in ANIMAL_ONLY.finditer(t):
                # the claim describes supporting evidence; a human conflicting study does not contradict it
                h=[s for s in st if is_human(s,S)]
                if h: hit(e,f,'C5-species','claims animal-only or no human data while citing human support: %s'%', '.join(h),t[max(0,m.start()-80):m.end()+80])
            for m in OUTSIDE.finditer(t):
                # the marker's own sentence only
                lo=max((t.rfind(x,0,m.start()) for x in ('. ','; ','! ')),default=-1)
                seg=t[lo+1:m.end()+90]
                def claimed_in(tok):
                    i=seg.find(tok)
                    return i>=0 and re.search(r'in (?:this|the) corpus',seg[i:i+70],re.I)
                for pm in re.findall(r'\b(\d{7,8})\b',seg):
                    if claimed_in(pm): continue
                    inc=[s['sid'] for s in S.values() if str(s.get('pmid') or '')==pm]
                    if inc: hit(e,f,'C6-corpus','PMID %s called outside the corpus; it is in it as %s'%(pm,inc[0]),seg)
                for sid in set(re.findall(r'\b([A-Z]{2,6}\d{4}[A-Z]?)\b',seg)):
                    if sid in S and not claimed_in(sid) and sid not in allsid: hit(e,f,'C6-corpus','%s called outside the corpus; it is in it'%sid,seg)
            if not cf and not CFOK.search(t):
                for sid in set(re.findall(r'\b([A-Z]{2,6}\d{4}[A-Z]?)\b',t)):
                    if sid in S and sid not in st and re.search(r'(?:oppos|contradic|conflict|disagree|argues against|challenge|fails to|did not (?:find|replicate)|contrary)',t,re.I):
                        hit(e,f,'C7-conflict','prose treats %s as conflicting while cf is empty'%sid,t[:190])
    return out

if __name__=='__main__':
    args=[a for a in sys.argv[1:] if not a.startswith('--')]
    strict='--strict' in sys.argv
    E,S=load(args[0] if args else 'atlas_data')
    r=check(E,S); seen=set(); d=[]
    for h in r:
        k=(h['edge'],h['field'],h['frag'][:60])
        if k not in seen: seen.add(k); d.append(h)
    r=d
    for h in sorted(r,key=lambda x:(x['code'],x['edge'])):
        print(f"[{h['code']}] {h['edge']}.{h['field']}\n    {h['msg']}\n    ... {h['frag']} ...")
    if r and strict:
        print()
        print('ABORTED: an edge describes evidence it does not hold. Rewrite the prose')
        print('(or fix the linked studies) for each finding above. NOT deploying.')
    print(f"\nFINDINGS {len(r)} in {len(E)} edges;",dict(collections.Counter(h['code'] for h in r)))
    sys.exit(1 if (r and strict) else 0)
