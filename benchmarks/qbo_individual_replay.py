"""Public Intuit detail examples from REA, with synthetic report rows and links."""

from pathlib import Path
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from qbo_reference_replay import strings
from preservation import by_id, links
from source_categories import directory, transaction_categories
from qbo_backup import Capture
from qbo_migration import filename
from tests.test_qbo_backup import response


def evidence(path):
    obj = json.loads(path.read_text())
    assert obj["normalized_result"]["browser"]["cleanup"] == "terminated-owned-process"
    return max(strings(obj["normalized_result"]), key=len), obj["evidence_id"]


def main():
    where = ROOT / "output/qbo-preservation/discovery"
    proof = {
        "authenticated": False,
        "synthetic": ["report data rows", "attachment reference"],
    }
    report_text, proof["reportReference"] = evidence(where / "TransactionList-doc.json")
    assert "transaction_type Optional" in report_text and by_id.FILTER in report_text
    envelopes = {}
    for name in by_id.KINDS:
        text, ref = evidence(
            ROOT / "data/rea-qbo-explain-20261217" / (name + "-doc.json")
        )
        read = text.split("GET /v3/company/<realmID>/" + name.lower() + "/", 1)[1]
        raw = next(
            l.split("text: ", 1)[1] for l in read.splitlines() if 'text: "{' in l
        )
        body = json.loads(json.loads(raw))
        uid = body[name]["Id"]
        envelopes[name.lower() + "/" + uid] = body
        proof[name] = dict(reference=ref, uid=uid)

    def get(path, params):
        if path == "reports/TransactionList":
            assert params["transaction_type"] == by_id.FILTER
            return response(
                dict(
                    Header=dict(
                        ReportName="TransactionList",
                        StartPeriod=params["start_date"],
                        EndPeriod=params["end_date"],
                    ),
                    Columns=dict(
                        Column=[
                            dict(ColTitle="Date"),
                            dict(ColTitle="Transaction Type"),
                        ]
                    ),
                    Rows=dict(
                        Row=[
                            dict(
                                ColData=[
                                    dict(value="2024-05-02"),
                                    dict(
                                        id=proof["InventoryAdjustment"]["uid"],
                                        value=by_id.FILTER,
                                    ),
                                ]
                            )
                        ]
                    ),
                )
            )
        return response(envelopes[path])

    with tempfile.TemporaryDirectory() as path:
        root = Path(path)
        cap = Capture(root, "123", "sandbox", "2024-05-01", "2024-09-30", get)
        cap.dataset(by_id.REPORT, True)
        cap.discover(
            {
                "EntityRef": {
                    "type": "ChangeOrder",
                    "value": proof["ChangeOrder"]["uid"],
                }
            },
            "Attachable",
        )
        files, raw = {}, {}
        for name in by_id.KINDS:
            cap.dataset(name)
            info = cap.meta["datasets"][name]
            files[filename(name)] = (root / filename(name)).read_bytes()
            (entry,) = info["responses"]
            raw[entry["path"]] = (root / entry["path"]).read_bytes()
            expected = envelopes[entry["endpoint"]][name]
            assert json.loads(files[filename(name)]) == json.loads(
                json.dumps(expected), parse_float=str
            )
            proof[name].update(
                state=info["state"], saved=info["count"], matchesReference=True
            )
        by_id.verify(files, cap.meta, raw)
        # Project details are only the reference delivered with the order.
        # The parent estimate and its line links must retain their original IDs.
        order = envelopes["changeorder/" + proof["ChangeOrder"]["uid"]]["ChangeOrder"]
        seen = list(links.scan("ChangeOrder", order))
        project = order["ProjectRef"]
        assert ("/ProjectRef", "Project", project["value"]) in seen
        assert not links.lookup_key("Project", project["value"])
        refs = [r for r in transaction_categories(order, {}) if r["kind"] == "Project"]
        assert len(refs) == 1 and not refs[0]["resolved"]
        categories = directory(files, {filename(k): k for k in by_id.KINDS})
        (row,) = [c for c in categories if c["kind"] == "Project"]
        assert row["name"] == project["name"] and row["id"] == project["value"]
        assert row["status"] == "Reference only"
        proof["projectReference"] = {
            "preservedNameAndId": True,
            "status": row["status"],
            "parentEstimateLinks": sum(target == "Estimate" for _, target, _ in seen),
        }
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    main()
