import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {chromium} from '../web/node_modules/playwright-core/index.mjs';
const browser=await chromium.launch({channel:'chrome'});
const page=await browser.newPage({viewport:{width:1300,height:900},colorScheme:'light'});
const base='http://127.0.0.1:8325';
const directory='data/integration/onboard/';
const shot=name=>page.screenshot({path:directory+name+'.png'});
page.setDefaultTimeout(12000);
page.on("console",m=>{if(m.type()==="error") console.log(m.text().slice(0,330))});
page.on('pageerror',e=>console.error(e.message.slice(0,125)));
const button=name=>page.getByRole('button',{name,exact:true}).first();
const progress=()=>page.evaluate(()=>JSON.parse(localStorage.getItem('ownbook.setup.v1')));
const setup=async()=>{
  await page.waitForURL(base+'/getting-started');
  await page.getByText("Get started with OwnBook",{exact:true}).waitFor();
};
try {
  const url=execFileSync('.venv/bin/python',['-B','-c','from twenty.launch import sign_in_url;print(sign_in_url())'],{encoding:'utf8'}).trim();
  await page.goto(url).catch(()=>{});
  await page.locator('.navigation-drawer-item').first().waitFor({timeout:30000});
  const card=page.locator('a[href="/getting-started"]').first();
  await card.waitFor();
  await page.waitForTimeout(1800);
  await shot('sidebar');
  await card.click();
  await setup();
  await page.waitForTimeout(800);
  await shot('guide');
  assert.equal(await page.locator('a.navigation-drawer-item[href="/accounting/import-data"]:visible').count(),0);
  assert.equal(await page.locator('iframe[src*="/twenty/migration"]').count(),0);
  const importer = page.frameLocator('#ledger-settings-frame');
  await button("Import books").click();
  await page.waitForURL(base+"/settings/import-data");
  await importer.locator('.import-review > .import-heading:first-child').waitFor();
  await importer.getByRole("button",{name:"Xero",exact:true}).click();
  await importer.getByText("Import Xero files",{exact:true}).waitFor();
  await importer.getByRole("button",{name:"Import data",exact:true}).click();
  await importer.getByRole("button",{name:"Import QuickBooks files",exact:true}).click();
  await importer.getByText("QuickBooks export ZIP",{exact:true}).waitFor();
  await page.goBack();
  await setup();
  await page.setViewportSize({width:850,height:710});
  await button("Import contacts & companies").waitFor();
  await page.waitForTimeout(450);
  await shot("two-choices");
  await button("Import contacts & companies").click();
  await page.waitForURL(base+"/settings/import-data?section=contacts");
  await importer.locator(".workspace-imports:first-child").waitFor();
  assert.ok(await page.locator("#ledger-settings-frame").evaluate(f=>f.sandbox.contains("allow-downloads")));
  await page.setViewportSize({width:1300,height:900});
  console.log("PASS both onboarding choices and Settings destinations");
  for (const [kind,csv] of [
    ["contacts","First name,Last name,Email\nTest,Contact,test@example.com"],
    ["companies","Name,Domain name\nTest Company,example.com"]
  ]) {
    for (const name of ["Import QuickBooks files","QuickBooks Online","Xero","Restore a backup ZIP","Products and services","Import contacts","Import companies"]) {
      await importer.getByRole("button",{name,exact:true}).waitFor();
    }
    await page.waitForTimeout(500);
    await shot("import-"+kind);
    await importer.getByRole("button",{name:"Import "+kind,exact:true}).click();
    const input=page.locator('input[type=file][accept*="csv"]').last();
    await input.waitFor({state:"attached"});
    await input.setInputFiles({name:kind+".csv",mimeType:"text/csv",buffer:Buffer.from(csv)});
    await page.getByText(kind==="contacts" ? "First name" : "Domain name",{exact:true}).first().waitFor();
    await page.waitForTimeout(400);
    await shot(kind);
    assert.ok(!(await progress())?.done?.includes("bringData"));
    console.log("PASS spreadsheet preview",kind);
    if(kind==="contacts") await page.goto(base+"/settings/import-data");
  }

  assert.ok(!(await progress())?.done?.includes("bringData"));
  console.log("PASS native sidebar, guide and import");
  await page.goto(base+'/getting-started');
  await button("Mark as done").click();
  await button("Open book details").click();
  const frame=page.frameLocator('#ledger-settings-frame');
  await frame.getByRole("button",{name:"Check book"}).click();
  await page.waitForFunction(()=>JSON.parse(localStorage.getItem('ownbook.setup.v1')).done.includes('verify'));
  await page.goto(base+'/getting-started');
  await button('Preview branding').waitFor();
  await button('Mark as done').click();
  await button('View invoices').waitFor();
  await page.reload();
  await button('View invoices').waitFor();
  console.log('PASS book check and saved progress');
  await button('Snooze').click();
  await page.waitForURL(u=>u.pathname!='/getting-started');
  assert.ok(Date.parse((await progress()).until)>Date.now());
  await page.goto(base+'/settings/getting-started');
  await frame.getByRole('link',{name:/Open guided setup/}).click();
  await setup();
  assert.equal((await progress()).until,null);
  await button('Hide for good').click();
  await page.waitForURL(u=>u.pathname!='/getting-started');
  assert.equal((await progress()).hidden,true);
  await page.goto(base+'/accounting/overview');
  await page.locator('.navigation-drawer-item').first().waitFor();
  assert.equal(await card.count(),0);
  console.log('PASS snooze, resume and hide');
} catch(error) {
  console.log(new URL(page.url()).pathname,error.message.slice(0,240));
  await shot('error');
  process.exitCode=1;
} finally {await browser.close()}
