"""Bounded projections over one capsule's current evidence, claims and episodes."""
from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import Field

from .schemas import Strict, Text


class Recall(Strict):
    query: Text
    kind: Literal["evidence","claim","episode"] = "evidence"
    top_k: int = Field(default=4,ge=1,le=10)


def terms(text):
    return set(re.findall(r"[^\W_]+",text.casefold())[:64])


def eligible_evidence(cap,corpus):
    return {eid:value for eid,value in cap.objects("evidence") if
            value["document_id"] in corpus.docs and corpus.docs[value["document_id"]]["version"]==value["version"]}


def recall(cap,corpus,args: Recall):
    query=terms(args.query)
    eligible=eligible_evidence(cap,corpus)
    records=[]
    if args.kind=="evidence":
        for eid,e in eligible.items():
            records.append((eid,e["text"],{"id":eid,"source":e["path"],"locator":e["locator"],"text":e["text"][:500]}))
    elif args.kind=="claim":
        for cid,c in cap.objects("claim"):
            if all(eid in eligible for eid in c["evidence_ids"]):
                records.append((cid,c["statement"],{"id":cid,"origin":"model inference","statement":c["statement"],
                                                    "evidence_ids":c["evidence_ids"]}))
    else:
        for rev,kind,raw in cap.db.execute("SELECT rev,kind,data FROM events ORDER BY rev DESC LIMIT 64"):
            event=json.loads(raw)
            summary=" ".join(str(x) for x in (kind,event.get("tool",""),event.get("outcome",""),event.get("error","")) if x)
            records.append((str(rev),summary,{"revision":rev,"historical":True,"event":summary}))
    ranked=sorted(((len(query & terms(text)),index,record) for index,(_,text,record) in enumerate(records)),
                  key=lambda item:(-item[0],item[1]))
    return [record for score,_,record in ranked if score][:args.top_k]
