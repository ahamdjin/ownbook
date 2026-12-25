"""Check the offline navigation and source files in the synthetic Twenty export."""

from html.parser import HTMLParser
from hashlib import sha256
import json
import posixpath
from urllib.parse import unquote, urlsplit


class Page(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.ids = set()
        self.links = []
        self.feed(content.decode("utf-8"))
        self.close()

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])


def check_export(archive, downloads):
    receipt = json.loads(archive.read("receipt.json"))
    docs = {
        (d["entity"], d["sourceId"]): d["sha256"]
        for d in receipt["documentIndex"]
        if d["state"] == "saved"
    }
    assert len(docs) == 5
    assert downloads == {
        "attachment.png": docs["Attachable", "9"],
        "invoice1.pdf": docs["Invoice", "10"],
        "payment.pdf": docs["Payment", "12"],
    }
    names = set(archive.namelist())
    assert len(names) == len(archive.namelist())
    assert set(docs.values()) == {
        sha256(archive.read(p)).hexdigest()
        for p in names
        if p.startswith("capture/files/")
    }
    # Follow links in the ZIP without extracting private data to another folder.
    pages = {
        p: Page(archive.read(p))
        for p in names
        if p.endswith(".html") and not p.startswith("capture/")
    }
    seen = set()
    pending = ["Start here.html"]
    while pending:
        here = pending.pop()
        if here in seen:
            continue
        seen.add(here)
        for href in pages[here].links:
            url = urlsplit(href)
            assert not (url.scheme or url.netloc or url.path.startswith("/")), href
            dest = (
                posixpath.normpath(
                    posixpath.join(posixpath.dirname(here), unquote(url.path))
                )
                if url.path
                else here
            )
            assert dest in names, (here, href)
            if dest in pages:
                pending.append(dest)
                if url.fragment:
                    assert unquote(url.fragment) in pages[dest].ids, (here, href)
    assert seen == set(pages), sorted(set(pages) - seen)
    unavailable = [c["label"] for c in receipt["coverage"] if c["state"] != "saved"]
    assert all(name in archive.read("Start here.html").decode() for name in unavailable)
    return dict(
        offlinePages=len(pages),
        offlineLinks=sum(len(page.links) for page in pages.values()),
        unavailable=unavailable,
        documents=receipt["documents"],
        recordLinks=receipt["recordLinks"],
        customFieldValues=receipt["customFields"]["values"],
    )
