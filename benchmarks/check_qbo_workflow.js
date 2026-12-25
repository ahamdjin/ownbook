// Executed only inside the temporary server harness in check_qbo_workflow.py.
page.setDefaultTimeout(6500);
const {step, origin, key} = config;
const button = (name) => page.getByRole("button",{name,exact:true});
const text = (name) => page.getByText(name,{exact:true});
const dialog = page.getByRole("dialog");
const workspace = button("Recovery test");
const shot = path => page.screenshot({path});
const enter = async () => {
  await page.locator("button.book-selector").waitFor();
  if (!(await workspace.isVisible())) {
    await button("Northstar Studio").click();
    await dialog.getByRole("button",{name:/Recovery test/}).click();
  }
  await workspace.waitFor();
};
const download = async path => {
  const done = page.waitForEvent("download");
  await page.getByRole("link",{name:"Download backup ZIP"}).click();
  await (await done).saveAs(path);
};
const restore = async () => {
  await text("Restore a backup ZIP").click();
  await page.getByLabel("Backup ZIP",{exact:true}).setInputFiles("backup.zip");
  await page.getByLabel("Capture ID",{exact:true}).fill(key);
  await button("Verify and restore").click();
  await text("Backup verified and saved. Your current book is unchanged.").waitFor();
};
if (step==="capture") {
  // Generate distinct, readable fixtures. A shared dummy file masks wrong links.
  const fixture = await page.context().newPage();
  const documents = [
    ["attachment.png", "Site survey · supporting document", "Juniper · Invoice I1"],
    ["invoice1.pdf", "Invoice I1", "Juniper · Site survey · $4,500.00"],
    ["invoice2.pdf", "Invoice I2", "Juniper · $2,350.00"],
    ["payment.pdf", "Payment P1", "Juniper · I1 and I2 · $3,500.01"],
    ["estimate.pdf", "Estimate 10", "Proposed work · $4,500.00"]
  ];
  for (const [path, title, body] of documents) {
    await fixture.setContent(`<!doctype html><meta charset="utf-8"><main style="font:18px system-ui;padding:42px;color:#193a50">
      <p>OwnBook · Synthetic migration test</p><h1>${title}</h1><p>${body}</p>
      <hr><small>Sample only. No payment requested.</small></main>`);
    if (path.endsWith(".pdf")) await fixture.pdf({path,format:"Letter"});
    else await fixture.locator("main").screenshot({path});
  }
  await fixture.close();
  await page.getByLabel("From",{exact:true}).fill(config.fromDate);
  await page.getByLabel("Through",{exact:true}).fill(config.through);
  await button("Save backup").click();
  await text("Save your capture ID").click();
  const capture = await page.locator(".recovery-id code").innerText();
  await download("backup.zip");
  return "workflow-ok "+capture;
}
if (step==="restore") {
  await restore();
  await text("Records, reports and detailed checks").click();
  await text("Custom fields · 5 fields · 5 populated entries").click();
  await page.getByLabel("Search saved custom fields").fill("A-001");
  await text("A-001").waitFor();
  await button("Verify for import").click();
  await button("Create workspace from import").waitFor({timeout:30000});
  await text("Open balances · Matched · 2026-03-31").waitFor();
  await text("Opening and closing balances · 5 transactions checked").click();
  await page.getByRole("region",{name:"Balances by account"}).scrollIntoViewIfNeeded();
  await shot("balances.png");
  await button("Create workspace from import").click();
  await dialog.getByLabel("Workspace name").fill("Recovery test");
  await dialog.getByRole("combobox", {name:"Starting data"}).getByText(
    /^QuickBooks · History fixture · 2026-03-31 · [a-f0-9]{6}$/
  ).waitFor();
  await button("Create workspace").click();
  await workspace.waitFor({timeout:30000});
  await page.getByRole("heading",{name:"Sales & expenses"}).waitFor();
  await shot("workspace.png");
} else {
  await enter();
  for (const [section,number,action,amount] of [
    ["invoices","I1","Receive payment","1500.00"],["bills","B1","Pay bill","150.00"]
  ]) {
    if (section==="bills") await page.goto(origin+"/twenty/bills");
    await workspace.waitFor();
    if (section==="invoices") {
      await page.getByLabel("Search",{exact:true}).fill("A-001");
      await button("I1").waitFor();
      await button("I2").waitFor({state:"hidden"});
      await button("I1").click();
      const fields = dialog.getByRole("region",{name:"QuickBooks line fields"});
      await fields.getByText("Line 1 · Line code",{exact:true}).waitFor();
      await fields.getByText("A-001",{exact:true}).waitFor();
      await dialog.getByRole("link",{name:"scan.png"}).waitFor();
      await dialog.getByRole("link",{name:"Download QuickBooks PDF"}).waitFor();
      if (step==="reopen") {
        await shot("line-fields.png");
        async function saveLink(name, file) {
          const waiting = page.waitForEvent("download");
          await dialog.getByRole("link",{name,exact:true}).click();
          await (await waiting).saveAs("download-"+file);
        }
        await saveLink("scan.png","attachment.png");
        await saveLink("Download QuickBooks PDF","invoice1.pdf");
        await dialog.getByRole("button",{name:/Applied · 12 ·/}).click();
        await dialog.getByText(/Payment · P1|Payment · 12|Receipt · P1/).first().waitFor();
        await saveLink("Download QuickBooks PDF","payment.pdf");
      }
      await dialog.getByRole("button",{name:"Close",exact:true}).click();
      await page.getByLabel("Search",{exact:true}).fill("");
      await button("I2").waitFor();
    }
    const row = page.getByRole("row").filter({has:button(number)});
    if (step==="settle") {
      await row.getByRole("button",{name:action,exact:true}).click();
      if (await dialog.getByLabel("Payment amount").inputValue()!==amount)
        throw Error("The amount to settle was incorrect for "+number);
      await dialog.getByText("Checking",{exact:true}).first().waitFor();
      await dialog.getByRole("button",{name:"Record payment",exact:true}).click();
      await dialog.waitFor({state:"hidden"});
      await page.reload();
    }
    if (section==="bills") await page.getByRole("tab",{name:"Paid",exact:true}).click();
    await row.getByText("Paid",{exact:true}).waitFor();
    if (step==="reopen") await shot(section+".png");
  }
  if (step==="reopen") {
    await page.goto(origin+"/twenty/migration");
    await workspace.waitFor();
    const saved = page.getByRole("button", {name:/History fixture/});
    await saved.getByText("In workspace",{exact:true}).waitFor();
    await restore();
    await text("Current workspace").waitFor();
    await download("verified.zip");
  }
}
return "workflow-ok";
