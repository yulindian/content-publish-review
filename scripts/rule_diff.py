"""Compare two local registries, including previous evidence and scope changes."""
from pathlib import Path
import json
import argparse
from review_core import load_registry

ROOT=Path(__file__).resolve().parents[1]/'resources'


def compare(before, after):
    a,b=({row['id']:row for row in rows} for rows in (before,after))
    return dict(added=sorted(b.keys()-a.keys()), removed=sorted(a.keys()-b.keys()),
                changed={k:sorted(f for f in a[k].keys()|b[k].keys() if a[k].get(f)!=b[k].get(f))
                         for k in sorted(a.keys()&b.keys()) if a[k]!=b[k]})


def changes(old, new):
    r1,s1,v1=load_registry(old)
    r2,s2,v2=load_registry(new)
    return dict(previous=v1,current=v2,rules=compare(r1,r2),sources=compare(s1,s2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before',type=Path,default=ROOT/'history'/'1.1.0')
    parser.add_argument('--after',type=Path,default=ROOT)
    args=parser.parse_args()
    print(json.dumps(changes(args.before,args.after),ensure_ascii=False,indent=2))
