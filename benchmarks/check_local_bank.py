"""Browser regression for the statement picker. Run after building web/."""
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import create_app
from tests.sample_book import initialize_sample
import operations

# Exercise the actual built UI and a fresh, private sample book. The listener
# owns an ephemeral port before the browser starts. No Twenty publishing.
FLOW = """async page => {
  page.setDefaultTimeout(5000);
  const button = name => page.getByRole('button', {name, exact:true});
  const preview = async () => {
    await button('Import statement').click();
    await page.locator('input[type=file]').setInputFiles(process.argv[2]);
    await button('Preview rows').click();
  };
  const choose = async (name, label) => {
    await page.getByRole('combobox', {name,exact:true}).click();
    await page.getByRole('option', {name:label,exact:true}).click();
  };
  await preview();
  await choose('Post against', 'Supplies');
  await button('Confirm 1 entry').waitFor();
  await choose('Possible match · review', /^Match SALE-.*Orbit Architects/);
  await button('Confirm 2 entries').click();
  await page.getByRole('dialog').waitFor({state:'hidden'});
  await page.reload();
  await preview();
  await page.getByText('2 entries · 2 previously imported').waitFor();
  if (await button('Confirm 0 entries').isEnabled()) throw Error('Duplicate allowed');
  return 'bank-check-complete';
}"""


def run(folder):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        initialize_sample(folder / "books", "Northstar Studio")
        app = create_app(folder / "books", port, [])
        path, = (folder / "books").glob("*.sqlite")
        before = operations.snapshot(path)
        sale = next(a for a in before["acts"] if a["kind"] == "Sale" and a["total"] == 175000)
        (folder / "statement.csv").write_text(
            "Date,Description,Amount,Transaction ID\n"
            f"{sale['day']},Courier,-65.85,courier\n"
            f"{sale['day']},Site consultation,1750,consultation\n"
        )
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
        thread.start()

        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            if not server.started:
                raise RuntimeError("Test server did not start")
            check = """
import { chromium } from "playwright-core";
const run = """ + FLOW + """;
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage();
  await page.goto(process.argv[1]);
  await run(page);
} finally {
  await browser.close();
}
"""
            subprocess.run(
                ["node", "--input-type=module", "-e", check,
                 f"http://127.0.0.1:{port}/twenty/register", str(folder / "statement.csv")],
                cwd=ROOT / "web", check=True, timeout=45,
            )
            after = operations.snapshot(path)
            assert len(after["acts"]) == len(before["acts"]) + 1
            courier, = [a for a in after["acts"] if a["detail"].get("bankFile")]
            names = {a["id"]: a["name"] for a in after["accounts"]}
            assert {names[l["account"]]: l["value"] for l in courier["lines"]} == {
                "Checking": -6585, "Supplies": 6585,
            }
            with operations.book.readonly(path) as db:
                linked = {r[0] for r in db.execute("SELECT activity FROM bank_imports")}
                assert linked == {sale["id"], courier["id"]}
            operations.check(path)
            print("PASS: posted one expense, matched one sale, blocked both duplicates")
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="bank-check-", dir=ROOT / "data") as tmp:
        run(Path(tmp))
