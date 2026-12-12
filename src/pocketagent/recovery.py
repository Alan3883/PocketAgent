"""Compare environment snapshots before considering any effect or cached result."""
from collections import deque

from .documents import digest, short_id
from .paths import PocketError, checked_path, read_regular
from .state import put, uid


def closure(db, roots):
    dirty = set(roots)
    queue = deque(dirty)
    while queue:
        parent = queue.popleft()
        for child, in db.execute("SELECT child FROM edges WHERE parent=?", (parent,)):
            if child not in dirty:
                dirty.add(child)
                queue.append(child)
    return dirty


def recover(engine):
    cap, corpus = engine.cap, engine.corpus
    s = cap.load()
    if s.status in {"CANCELLED","FAILED"}:
        return
    historical = s.status == "COMPLETED"
    previous = s.return_to if s.status in {"RECOVERING","PAUSED"} and s.return_to else s.status
    old_run = s.run_id
    if not historical:
        with cap.change(s,"recover",{"previous_run":old_run,"from":previous}) as n:
            n.status, n.run_id, n.return_to = "RECOVERING", uid("r"), previous
            n.usage.active_ms += n.usage.lease_ms
            n.usage.lease_ms = 0
    old = s.manifest
    current = {k: d["version"] for k,d in corpus.docs.items()}
    added, deleted = set(current)-set(old), set(old)-set(current)
    modified = {k for k in set(old)&set(current) if old[k]!=current[k]}
    changed = bool(s.corpus_revision and s.corpus_revision!=corpus.revision)
    report = {"prior_run":old_run, "previous_revision":s.revision, "added":sorted(added),
              "deleted":sorted(deleted), "modified":sorted(modified), "invalidated":[]}
    if s.observation.get("reserved_action"):
        report["interrupted_read"] = {"action_id":s.observation["reserved_action"],"outcome":"unconfirmed_read",
                                      "external_effect":False}
    if historical:
        a = cap.get(s.artifact,"artifact",current=False)
        try:
            path = checked_path(cap.root,"workspace/output/"+s.contract.target)
            report["output_matches_receipt"] = digest(read_regular(path,a["size"])) == a["sha256"]
        except (OSError,PocketError):
            report["output_matches_receipt"] = False
    with cap.change(cap.load(),"environment_checked",report) as n:
        if changed:
            all_docs = not (added or deleted or modified)  # Parser/index version changed.
            roots = {k for k,e in cap.objects("evidence") if all_docs or e["document_id"] in deleted|modified}
            roots.update(k for k,q in cap.objects("search")
                         if all_docs or q["document_id"] is None or q["document_id"] in modified|deleted)
            # Publication binds the entire reviewed workspace snapshot.
            roots.update(k for k,_ in cap.objects("artifact"))
            if getattr(engine,"full_restart",False):
                roots.update(k for kind in ("step","search","evidence") for k,_ in cap.objects(kind))
            dirty = closure(cap.db,roots)
            cap.db.executemany("UPDATE objects SET valid=0 WHERE id=? AND kind NOT IN ('receipt','intent','decision')",
                               [(k,) for k in sorted(dirty)])
            report["invalidated"] = sorted(dirty)
            n.completed = {step:k for step,k in s.completed.items() if cap.get(k,"step")}
            if getattr(engine,"full_restart",False) and not historical:
                n.plan = None
            n.observation = {"outcome":"environment_changed","changed_documents":sorted(added|deleted|modified),
                             "preserved_steps":list(n.completed),"invalidated_count":len(dirty)}
            if not historical:
                n.artifact = n.approval = None
        if changed or not s.corpus_revision:
            put(cap.db,uid("m"),"manifest",{"corpus_revision":corpus.revision, "parser":corpus.parser,
                "documents":list(corpus.docs.values())})
        n.manifest, n.corpus_revision = current, corpus.revision
        if historical:
            n.status = "COMPLETED"
            n.reason = ("Historical publication; source freshness or output requires inspection"
                        if changed or not cap.get(n.artifact,"artifact") or not report["output_matches_receipt"] else "")
        elif changed:
            if n.intent or deleted:
                n.status = "BLOCKED"
                n.reason = "Sources removed or prepared effect invalidated; preserve output and inspect recovery report"
            elif n.usage.replans >= n.limits.replans:
                n.status, n.reason = "PAUSED", "Replan limit reached after source change"
            else:
                n.usage.replans += 1
                n.status, n.reason = "PLANNING", "Replan against updated source versions"
        elif (s.status=="PAUSED" and s.observation.get("outcome") in {"claim_review_failed","review_failed"}
              and s.usage.replans<s.limits.replans and s.usage.iterations<s.limits.iterations):
            n.usage.replans+=1
            n.completed={}
            n.artifact=n.approval=None
            n.status,n.reason="PLANNING","Reopen evidence gathering after unsuccessful verification"
        elif s.status == "PAUSED" and (s.usage.no_progress >= s.limits.no_progress or s.usage.repairs > s.limits.repairs):
            if s.usage.replans >= s.limits.replans:
                n.status, n.reason = "PAUSED", "No-progress repair and replan budgets exhausted"
            else:
                n.usage.replans += 1
                n.status, n.reason = "PLANNING", "Replan after a bounded unsuccessful attempt"
        elif previous in {"WAITING_APPROVAL","COMMITTING","VERIFYING","BLOCKED","PLANNING"}:
            n.status = previous
        else:
            n.status = "RUNNING" if n.plan else "PLANNING"
        report.update(route=n.status, preserved_steps=list(n.completed), new_run=n.run_id,
                      unresolved_intent=n.intent if not historical else None)
        n.recovery = report.copy()
        n.return_to = n.status if n.status != "PAUSED" else "PLANNING"
