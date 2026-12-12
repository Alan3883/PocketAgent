"""Independent lexical retrieval measurements on frozen PocketBench source locators."""
import argparse
import json
from pathlib import Path
import re
import tempfile
import time

from pocketagent.documents import Corpus, digest

SPEC=Path(__file__).with_name("pocketbench-v1.json")


def measure():
    config=json.loads(SPEC.read_bytes())
    for case in config["cases"]:
        row={"case":case["id"],"query":case["goal"],"fixture_sha256":digest(SPEC.read_bytes()),
             "gold_locators":case["required"],"method":"BM25; English goal text, current post-mutation snapshot"}
        if not case["required"] or case["fault"]=="physical_usb":
            yield {**row,"eligible":False,"reason":"No positive gold locators or physical-only case"}
            continue
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            docs=config["documents"][case["bundle"]].copy()
            mutation=case.get("mutation",{})
            if case["fault"]=="modify":
                key=mutation["file"]
                docs[key]=docs[key].replace(*mutation["replace"])
            elif case["fault"]=="add":
                docs[mutation["file"]]=mutation["text"]
            for name,value in docs.items():
                (root/name).write_text(value,encoding="utf-8")
            start=time.perf_counter_ns()
            corpus=Corpus(root)
            row["index_ms"]=round((time.perf_counter_ns()-start)/1e6,4)
            try:
                gold=set()
                for g in case["required"]:
                    for eid,p in corpus.chunks.items():
                        first,last=map(int,re.fullmatch(r"L(\d+)-L(\d+)",p.locator).groups())
                        if p.path==g["file"] and first<=g["line"]<=last:
                            gold.add(eid)
                if not gold:
                    raise ValueError(f"Gold locators missing from {case['id']}")
                start=time.perf_counter_ns()
                ids=[p.evidence_id for p in corpus.select(case["goal"],4,None)]
                row["query_ms"]=round((time.perf_counter_ns()-start)/1e6,4)
                row.update(eligible=True,retrieved=ids,gold=sorted(gold))
                for k in (1,4):
                    hits=set(ids[:k])
                    row[f"precision_at_{k}"]=len(hits&gold)/len(hits) if hits else None
                    row[f"recall_at_{k}"]=len(hits&gold)/len(gold)
                yield row
            finally:
                corpus.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",required=True,type=Path)
    args=parser.parse_args()
    with args.out.open("x",encoding="utf-8") as out:
        for result in measure():
            out.write(json.dumps(result)+"\n")
