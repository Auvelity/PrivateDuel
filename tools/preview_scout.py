"""Suggest roster additions between current 4K pp values, from installed ranked boards."""
from collections import defaultdict
import json
import time
from .preview_opponents import sample, ranked, read_board, profile


def scout(folder, reader, limit=470, seed=845280):
    cache = folder / "research"
    cache.mkdir(exist_ok=True)
    scores = cache / "sampled-4k.jsonl"
    people = cache / "possible-4k.jsonl"
    rows = ranked(folder)
    existing = [json.loads(path.read_text("utf8")) for path in [folder/"ghost.json", *(folder/"opponents").glob("*.json")]]
    excluded = {d["user"] for d in existing}
    points = sorted({d["pp"] for d in existing})
    def available(path):
        if not path.is_file(): return {}
        return {r["id"]:r for r in map(json.loads,path.read_text("utf8").splitlines()) if 0 <= time.time()-r["ts"] < 86400}
    def save(path,row):
        with path.open("a",encoding="utf8") as dst:
            dst.write(json.dumps(row)+"\n")
    old = available(scores)
    hits = defaultdict(set)
    for i,bid in enumerate(sample(rows,limit,seed),1):
        if bid not in old:
            old[bid] = dict(id=bid,users=read_board(reader,bid),ts=int(time.time()))
            save(scores,old[bid])
        for uid in old[bid]["users"]:
            if uid not in excluded: hits[uid].add(bid)
        if i%50 == 0: print(i,"boards,",sum(len(v)>=50 for v in hits.values()),"repeat users",flush=True)
    found = available(people)
    for i,uid in enumerate(sorted(hits,key=lambda u:-len(hits[u]))[:130]):
        if len(hits[uid])<25: break
        if uid not in found:
            try: name,pp = profile(reader,uid)
            except ValueError: continue
            found[uid]=dict(id=uid,name=name,pp=pp,ts=int(time.time()))
            save(people,found[uid])
    for lo,hi in zip(points,points[1:]):
        candidates=[]
        for uid,rec in found.items():
            pp=rec["pp"]
            if uid in excluded or not pp or not lo<pp<hi: continue
            bids=hits[uid]
            stars=[rows[b]["stars"] for b in bids]
            if not stars: continue
            under=sum(s<6 for s in stars)
            cost=abs(pp-(hi+lo)/2)/(hi-lo)+max(0,56-len(bids))*.06+max(0,25-under)*.01
            candidates.append((round(cost,4),uid,rec["name"],round(pp),len(bids),under))
        print(round(lo),round(hi),sorted(candidates)[:5],flush=True)
