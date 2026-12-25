"""Keep the first copy per source ID and isolate differing repeats for review."""

import json

from qbo_reads import digest

NAME = "PageVariants"
FILE = "page_variants.jsonl"


class Pages:
    def __init__(self, cap, name, info):
        self.cap = cap
        self.name = name
        self.info = info
        self.seen = {}
        self.stalled = 0
        self.uncertain = False

    def problem(self, position, reason):
        self.uncertain = True
        errors = self.info.setdefault("errors", [])
        if not any(e["reason"] == reason for e in errors):
            errors.append(dict(position=position, reason=reason))

    def variant(self, row, first, path, index):
        self.cap.discover(row, self.name)
        meta = self.cap.meta
        info = meta["datasets"].setdefault(
            NAME,
            dict(
                kind="variant",
                state="saved",
                responses=[],
                count=0,
                warnings=[
                    dict(
                        reason="These copies differ from an earlier record with the same ID. Compare both versions and back up again. Neither version is selected as the latest."
                    )
                ],
            ),
        )
        entry = dict(
            Type=self.name,
            Id=row["Id"],
            first=first,
            repeat=dict(path=path, row=index),
            data=row,
        )
        with (self.cap.folder / FILE).open("a", encoding="utf-8") as out:
            out.write(json.dumps(entry, allow_nan=False) + "\n")
        info["count"] += 1
        meta["counts"][NAME] = info["count"]

    def collect(self, rows, offset, path):
        """Advance by source rows even when some cannot become unique records."""
        accepted = 0
        for index, row in enumerate(rows, 1):
            position = offset + index - 1
            if not isinstance(row, dict):
                self.problem(
                    position, "Unexpected record. See the original response in the ZIP."
                )
                continue
            uid = row.get("Id")
            if uid is not None:
                if (
                    not isinstance(uid, (str, int))
                    or isinstance(uid, bool)
                    or not str(uid).strip()
                ):
                    self.problem(
                        position,
                        "Invalid record ID. See the original response in the ZIP.",
                    )
                    continue
                key = str(uid)
                fingerprint = digest(row)
                if key in self.seen:
                    original, first = self.seen[key]
                    self.problem(
                        position,
                        "Repeated ID during pagination. Kept the first copy and continued reading. Back up again.",
                    )
                    self.info["repeatedRows"] = self.info.get("repeatedRows", 0) + 1
                    if fingerprint != original:
                        self.variant(row, first, path, index)
                        self.problem(
                            position,
                            "A repeated ID changed. See Conflicting record versions in this backup.",
                        )
                    continue
                self.seen[key] = (fingerprint, dict(path=path, row=index))
            accepted += 1
            yield row
        self.stalled = self.stalled + 1 if rows and not accepted else 0

    def more(self, offset, page, rows, limit):
        """Never treat a contradictory count as an instruction to drop later pages."""
        total = self.info.get("sourceCount")
        method = self.info.get("countMethod")
        end = offset + len(rows) - 1
        if page.get("maxResults", len(rows)) != len(rows):
            self.problem(offset, "Page size differs from returned rows")
        if total is not None and end > total:
            self.problem(offset, "More rows than the reported total")
        if not rows:
            if total is not None and end < total:
                self.problem(offset, "Incomplete page set")
            return False
        if self.stalled >= 2:
            self.problem(
                offset,
                "Two pages returned no new records. Stopped to avoid a repeating page.",
            )
            return False
        if self.uncertain or (total is None and method == "unavailable"):
            if not all(
                isinstance(row, dict) and row.get("Id") is not None for row in rows
            ):
                # A bounded next page is still useful without IDs. An open-ended
                # retry without stable IDs could keep returning the same rows.
                if total is not None and end < total:
                    return True
                self.problem(offset, "Cannot check the next page without record IDs")
                return False
            return True
        if total is not None:
            return end < total or (len(rows) == limit and method == "unavailable")
        return len(rows) == limit
