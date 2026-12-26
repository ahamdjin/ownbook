"""Exercise the web settings editors and a short-lived grant on a disposable book."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch
import api_suite
import crm
import key_settings
from tests.sample_book import initialize_sample

CHECK = r"""
import { chromium } from 'playwright-core'
import assert from 'node:assert/strict'
const browser=await chromium.launch({channel:'chrome',headless:true})
const page=await browser.newPage({viewport:{width:1020,height:790}})
const click=text=>page.getByText(text,{exact:true}).first().click()
page.setDefaultTimeout(7000)
try {
const visit=path=>page.goto('http://127.0.0.1:'+process.argv[1]+'/twenty/settings?theme=dark&page='+path)
await visit('book-api-keys')
await click('New API key')
await page.getByPlaceholder("Reporting app").fill("Test integration")
await click('Create key')
const once=page.getByLabel('New accounting API key')
await once.waitFor()
assert.ok((await once.inputValue()).length===48)
await click('Done')
await page.reload()
await visit('book-api-keys')
await click('Revoke')
await click('Confirm revoke')
await page.getByText('No active keys for this book.').waitFor()
await page.reload()
await visit('invoicing/branding')
await page.getByLabel('Business name',{exact:true}).fill('Disposable QA business')
await click('Preview')
await page.locator('.invoice-paper').getByText('Disposable QA business',{exact:true}).waitFor()
await click('Save changes')
await page.getByText('Invoice branding saved').waitFor()
await visit('invoicing/defaults')
await page.getByLabel('Message to customer').fill('Example terms')
await click('Save changes')
await page.getByText('Invoice defaults saved').waitFor()
await page.reload()
assert.equal(await page.getByLabel('Message to customer').inputValue(),'Example terms')
await visit('custom-fields')
await click('New field')
await page.getByLabel('Field name').fill('Temporary project reference')
await click('Save field')
await page.getByText('Temporary project reference',{exact:true}).first().waitFor()
await page.reload()
await visit('invoicing/branding')
assert.equal(await page.getByLabel('Business name',{exact:true}).inputValue(),'Disposable QA business')
await visit('dashboard')
await click('Save changes')
await page.getByText('Overview saved').waitFor()
await visit('business')
await click('Check book')
await page.getByText(/Verified .* transactions/).waitFor()
await visit('custom-fields')
await page.getByText('Temporary project reference',{exact:true}).first().waitFor()
console.log('Branding and custom field changes saved and reopened')
console.log('Created, hid, reloaded, revoked temporary book key.')
} catch(e){console.log(e.name,e.message.slice(0,160));process.exitCode=1} finally{await browser.close()}
"""

if __name__ == "__main__":
    with (
        TemporaryDirectory() as tmp,
        patch.object(crm, "KEY", Path(tmp) / "offline.key"),
    ):
        root = Path(tmp)
        book = initialize_sample(root, "Temporary")
        with api_suite.serve(root) as port:
            subprocess.run(
                ["node", "--input-type=module", "-e", CHECK, str(port)],
                cwd=api_suite.ROOT / "web",
                check=True,
            )
            assert list(key_settings.active(root, book)) == []
