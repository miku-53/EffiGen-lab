"""Deterministic extra cases. Official dataset tests are kept separately and intact."""
import random

def make_case(task, seed, mode='large'):
    r=random.Random(seed)
    small=mode=='small'
    profile=mode=='profile'
    n=8 if small else 60 if profile else 700
    if task==3:
        return (''.join(r.choices('abcdefghijklmnopqrstuvxyz',k=n if not small else r.randrange(15))),)
    if task==11:
        return ([r.randint(1,10000) for _ in range(n)],)
    if task in (26,80):
        return (sorted(r.randrange(max(1,n//3)) for _ in range(n)),)
    if task==55:
        return ([r.randrange(4) for _ in range(n)] if small else [1]*n,)
    if task==62:
        return (r.randint(1,8),r.randint(1,8)) if small else (12,18+seed%3)
    if task==64:
        m=5 if small else 12 if profile else 100
        return ([[r.randrange(20) for _ in range(m)] for _ in range(m)],)
    if task in (72,1143):
        m=6 if small else 20 if profile else 200
        return (''.join(r.choices('abcd',k=m)),''.join(r.choices('abcd',k=m+3)))
    if task==121:
        return ([r.randint(0,10000) for _ in range(n)],)
    if task==122:
        n=8 if small else 100 if profile else 10000
        return ([r.randint(0,10000) for _ in range(n)],)
    if task==134:
        if small:
            return ([r.randrange(5) for _ in range(n)],[r.randrange(5) for _ in range(n)])
        # Unique feasible start is station zero; reverse brute-force restarts repeatedly.
        return ([2]+[1]*(n-2)+[0],[1]*n)
    if task==135:
        n=8 if small else 100 if profile else 5000
        return ([r.randrange(1000) for _ in range(n)],)
    if task in (198,213):
        return ([r.randrange(50) for _ in range(8 if small else 30 if profile else 100)],)
    if task==322:
        return ([1,3,7,11,23], r.randrange(40) if small else 100 if profile else 2000+seed%100)
    if task==345:
        n=12 if small else 100 if profile else 10000
        return (''.join(r.choices('aeiouBCDFgh',k=n)),)
    if task==392:
        n=15 if small else 200 if profile else 10000
        t='a'*n
        return ('a'*(5 if small else 30 if profile else 100),t)
    if task==455:
        n=8 if small else 100 if profile else 5000
        return ([r.randint(1,100) for _ in range(n)],[r.randint(1,100) for _ in range(n)])
    if task==860:
        n=3 if small else 50 if profile else 3000
        if small:
            return ([r.choice([5,10,20]) for _ in range(8)],)
        return ([5]*n+[10]*n+[20]*n,)
    raise ValueError(task)

