"""Test preservation in Tryton attachments. No attempt to map archive-only records."""

import hashlib
import json
from io import BytesIO
from zipfile import ZipFile

from proteus import Model


def preserve(sample, company, invoices, statement):
    Attachment = Model.get("ir.attachment")

    def save(record, name, data):
        digest = hashlib.sha256(data).hexdigest()
        query = [("resource", "=", str(record)), ("name", "=", name)]
        if not Attachment.find(query):
            a = Attachment()
            a.resource = record
            a.name = name
            a.data = data
            a.save()
        (stored,) = Attachment.find(query)
        fetched = bytes(stored.data)
        assert hashlib.sha256(fetched).hexdigest() == digest and str(
            stored.resource
        ) == str(record)
        return fetched

    body = sample.read_bytes()
    original = save(company, "OwnBook-sample.zip", body)
    results = {"archive_sha256": hashlib.sha256(original).hexdigest(), "files": {}}
    with ZipFile(BytesIO(original)) as archive:

        def rows(key):
            return [
                json.loads(line)
                for line in archive.read("capture/" + key + ".jsonl").splitlines()
            ]

        inv = next(r for r in rows("invoice") if r["Id"] == "10")
        assert inv["CustomField"][0]["NumberValue"] == 0
        assert inv["Line"][0]["CustomField"][0]["StringValue"] == "A-001"
        assert rows("bill")[0]["CustomField"][0]["StringValue"] == "P-012"
        results["custom_fields_preserved_in_archive"] = 3
        for doc in rows("documents"):
            key = doc["entity"], doc["id"]
            if key[0] == "Invoice":
                record = invoices[key[1]]
            elif key == ("Attachable", "9"):
                (link,) = doc["links"]
                assert link["EntityRef"]["type"] == "Invoice"
                record = invoices[link["EntityRef"]["value"]]
            elif key == ("Payment", "12"):
                record = statement
            elif key == ("Estimate", "10"):
                # Source has no customer on this estimate. Never attach to same-ID invoice.
                record = company
            else:
                raise ValueError(key)
            data = archive.read("capture/" + doc["path"])
            assert hashlib.sha256(data).hexdigest() == doc["sha256"]
            assert len(data) == doc["size"]
            save(record, doc["name"], data)
            results["files"][doc["name"]] = {
                "sha256": doc["sha256"],
                "target": str(record).split(",")[0],
            }
    assert len(results["files"]) == 5
    return results
