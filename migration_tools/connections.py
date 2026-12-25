"""Follow explicit relationships only, scoped to one book and typed source IDs."""

from collections import defaultdict


def connect(acts, forms):
    by_id = {a["id"]: a for a in acts}
    source = defaultdict(list)
    edges = defaultdict(set)
    origins = defaultdict(set)

    def link(i, j):
        if j in by_id and i in by_id and i != j:
            edges[i].add(j)
            edges[j].add(i)

    for a in acts:
        d = a["detail"]
        if a.get("imported") and d.get("sourceEntity") and d.get("sourceId"):
            source[d["sourceEntity"], str(d["sourceId"])].append(a)
    for form in forms:
        for item in [*form.get("parts", []), *form["links"], form]:
            if item.get("activity") in by_id:
                origins[item["activity"]].add(form["id"])
        for part in form.get("parts", []):
            if part.get("activity") in by_id:
                by_id[part["activity"]]["orderPortion"] = True
    for a in acts:
        i = a["id"]
        for item in a["links"]:
            link(i, item.get("id"))
            for member in item.get("members", []):
                link(i, member.get("id"))
        for deposit in a.get("depositLinks", []):
            link(i, deposit.get("id"))
        for key in ("original", "offset", "replacedBy"):
            link(i, a.get(key))
        d = a["detail"]
        link(i, d.get("replaces"))
        if not a.get("imported"):
            continue
        for line in [dict(LinkedTxn=d.get("sourceLinks")), *(d.get("sourceLines") or [])]:
            if not isinstance(line,dict):
                continue
            for ref in line.get("LinkedTxn") or []:
                if not isinstance(ref,dict):
                    continue
                targets = source.get((str(ref.get("TxnType")), str(ref.get("TxnId"))), [])
                if len(targets) == 1 and a.get("contact") and a["contact"] == targets[0]["contact"]:
                    link(i, targets[0]["id"])
    for a in acts:
        a["connections"] = dict(entries=sorted(edges[a["id"]]), forms=sorted(origins[a["id"]]))
