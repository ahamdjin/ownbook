"""Install accounting column presets without changing user-created layouts or filters."""
import json
from pathlib import Path

if __package__:
    from .records import LISTS
    from .workspace_config import CONFIG
else:
    from records import LISTS
    from workspace_config import CONFIG

PRESETS = json.loads((Path(__file__).parent / "src/records/columns.json").read_text())


def _factory(slug):
    """Known shipped layouts as field -> (position, width, visible)."""
    if slug in LISTS:
        keys = ["name"] + [c.split(":")[0] for c in LISTS[slug][3][1:]]
        original = {k: (i, 150 if i else 200, True) for i,k in enumerate(keys)}
        yield original
        if slug == "recurring":
            # Older factory views had Status fourth (zero-based) before Amount was appended.
            yield {**original, "recordState": (4, 120, True)}
        if slug in ("bank-transactions","reconcile"):
            bank = slug == "bank-transactions"
            order = ["partyName","entryDay","bankName","amount","balance","recordState","name"] if bank else [
                "entryDay","partyName","bankName","amount","recordState","name"]
            widths = [208,126,132,138,158,122,160] if bank else [132,248,172,146,134,160]
            # The SDK appends new fields while retaining the previous layout.
            yield {**original, **{k:(i,widths[i],k!="name") for i,k in enumerate(order)}}
    elif slug in ("invoices","bills"):
        for title_width in (184,220):
            yield dict(transactionTitle=(-1,title_width,True), name=(1,134,False),
                       paymentState=(2,108,True), entryDay=(3,113,True), dueDay=(4,113,True),
                       amount=(5,117,True), balance=(6,122,True), person=(7,160,False),
                       memo=(8,200,False), bookName=(9,165,False), company=(10,166,False))
        yield dict(transactionTitle=(-1,220,True), name=(1,134,False),
                   paymentState=(5,121,True), entryDay=(0,123,True), dueDay=(2,122,True),
                   amount=(3,132,True), balance=(4,142,True), person=(7,160,False),
                   memo=(8,200,False), bookName=(9,165,False), company=(10,166,False))
    elif slug in ("estimates","purchase-orders"):
        yield dict(name=(0,190,True),partyName=(1,180,True),entryDay=(2,125,True),
                   amount=(3,130,True),recordState=(4,140,True))
    else:
        yield dict(transactionTitle=(0,190,True),entryDay=(1,125,True),amount=(2,130,True),
                   company=(3,160,True),person=(4,145,True),memo=(5,190,True),name=(6,135,False))


def changes(slug, current):
    preset = PRESETS[slug]
    for original in _factory(slug):
        if current.keys() != original.keys():
            continue
        # Workflow fields are initially created without Status. Preserve the
        # positions of all existing columns when adding it to a stock view.
        order = [k for k in preset if k in original] + [k for k in original if k not in preset]
        target = {k: (i, preset.get(k, original[k][1]), k in preset) for i,k in enumerate(order)}
        if all(current[k] in (original[k], target[k]) for k in original):
            return {k:v for k,v in target.items() if current[k] != v}
    return {}


CASH_VIEWS = {w["slug"]: w["kind"] for w in CONFIG["workflows"] if not w["source"]}


def needs_status(slug, current):
    """Append Status only to a factory layout that never had the field."""
    if "paymentState" in current or "paymentState" not in PRESETS[slug]:
        return False
    return any(current == {**original, **changes(slug, original)}
               for original in _factory(slug))


def apply_columns(meta, routes):
    data = meta("""{objects(paging:{first:250}){edges{node{id fieldsList{id name}}}}
                    getViews{id objectMetadataId viewFilters{fieldMetadataId operand value}
                        viewFields{id fieldMetadataId position size isVisible}}}""")
    objects = {o["node"]["id"]: {f["name"]: f["id"] for f in o["node"]["fieldsList"]}
               for o in data["objects"]["edges"]}
    views = {v["id"]: v for v in data["getViews"]}
    for slug in PRESETS:
        if slug not in routes:
            continue
        view = views[routes[slug][1]]
        ids = objects[view["objectMetadataId"]]
        names = {v: k for k, v in ids.items()}
        fields = {names.get(f["fieldMetadataId"]): f for f in view["viewFields"]}
        current = {k: (f["position"], f["size"], f["isVisible"]) for k, f in fields.items()}
        filters = [(names.get(f["fieldMetadataId"]), f["operand"], f["value"])
                   for f in view["viewFilters"]]
        # A customized type filter opts the view out of the entire preset,
        # including width and visibility changes from earlier releases.
        kind = CASH_VIEWS.get(slug)
        if kind and filters != [("entryKind", "IS", kind)]:
            continue
        updates = changes(slug, current)
        for key, (pos, width, visible) in updates.items():
            meta("""mutation($input:UpdateViewFieldInput!){updateViewField(input:$input){id}}""",
                 input=dict(id=fields[key]["id"], update=dict(position=pos,size=width,isVisible=visible)))
        if kind and "paymentState" in ids and needs_status(slug, {**current, **updates}):
            meta("""mutation($input:CreateViewFieldInput!){createViewField(input:$input){id}}""",
                 input=dict(viewId=view["id"], fieldMetadataId=ids["paymentState"],
                            position=len(fields), size=PRESETS[slug]["paymentState"], isVisible=True))
