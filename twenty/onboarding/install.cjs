// This function is serialized into one shared browser module by the pinned installer.
function ownBookSetup() {
  const steps = [
    ["bringData", "IconUpload", "blue", "Import your data", "Import step complete",
      "Bring in your books from QuickBooks or Xero, or add contacts and companies from a spreadsheet.", null, null],
    ["verify", "IconBook", "green", "Check your book", "Book checked",
      "Open Book details and run Check book to verify that posted debits and credits balance.", "Open book details", "/settings/business"],
    ["branding", "IconColorSwatch", "purple", "Review invoice branding", "Invoice branding reviewed",
      "Preview the business name, logo and address customers will see on your invoices.", "Preview branding", "/settings/invoicing/branding"],
    ["invoices", "IconFileText", "orange", "Explore invoices", "Invoices explored",
      "See outstanding balances and find where to create your first invoice.", "View invoices", "/accounting/invoices"],
    ["reports", "IconChartBar", "green", "Explore reports", "Reports explored",
      "Open Reports to find your profit and loss statement and balance sheet.", "View reports", "/accounting/reports"],
  ].map(([actionKey,icon,iconColor,title,doneTitle,description,label,path]) =>
    ({actionKey,icon,iconColor,title,doneTitle,description,doneDescription:description,label,path,kind:"CUSTOM"}));
  // One local workspace per origin. Never store ledger records or company names.
  const key = "ownbook.setup.v1";
  function read() {
    let state;
    try { state = JSON.parse(localStorage.getItem(key)); } catch {}
    const valid = id => steps.some(s => s.actionKey === id);
    return {
      steps,
      completedStepActionKeys: steps.map(s=>s.actionKey).filter(id=>Array.isArray(state?.done)&&state.done.includes(id)),
      selectedStepActionKey: state?.done?.includes("import") ? null : valid(state?.selected) ? state.selected : null,
      isHidden: state?.hidden === true,
      snoozedUntil: state?.until || null,
    };
  }
  let progress = read();
  const listeners = new Set();
  function publish(next) {
    progress = next;
    listeners.forEach(fn=>fn());
  }
  function update(input) {
    const next = {...progress,...input};
    try {
      localStorage.setItem(key, JSON.stringify({done:next.completedStepActionKeys,selected:next.selectedStepActionKey,hidden:next.isHidden,until:next.snoozedUntil}));
    } catch {}
    publish(next);
    return true;
  }
  if (location.pathname === "/getting-started" && location.search === "?resume=1") {
    update({isHidden:false, snoozedUntil:null});
    history.replaceState(history.state, "", location.pathname);
  }
  function complete(id) {
    if (!steps.some(s=>s.actionKey===id) || progress.completedStepActionKeys.includes(id)) return;
    const done = [...progress.completedStepActionKeys,id];
    update({completedStepActionKeys:done,selectedStepActionKey:steps.find(s=>!done.includes(s.actionKey))?.actionKey || id});
  }
  window.addEventListener("storage", e=>{if(e.key===key || !e.key) publish(read())});
  document.addEventListener("ownbook:step", e=>complete(e.detail));
  const subscribe = fn => {listeners.add(fn);return ()=>listeners.delete(fn)};
  function useProgress(React) {
    return { progress:React.useSyncExternalStore(subscribe,()=>progress), loading:false };
  }
  function importStatus(jsx, Button, step, done) {
    if (step.actionKey !== "bringData") return null;
    return jsx(Button,{size:"sm",onClick:()=>done
      ? update({completedStepActionKeys:progress.completedStepActionKeys.filter(id=>id!==step.actionKey),selectedStepActionKey:step.actionKey})
      : complete(step.actionKey),children:done?"Mark incomplete":"Mark as done"});
  }
  function actions(jsx, Button, step, done) {
    if (step.actionKey === "bringData") {
      const destination = "/settings/import-data";
      return jsx("div",{style:{display:"flex",gap:8,flexWrap:"wrap"},children:[
        jsx(Button,{variant:"solid",color:"accent",onClick:()=>location.assign(destination),children:"Import books"},"books"),
        jsx(Button,{onClick:()=>location.assign(destination+"?section=contacts"),children:"Import contacts & companies"},"contacts"),
      ]});
    }
    return jsx("div",{style:{display:"flex",gap:8,flexWrap:"wrap"},children:[
      jsx(Button,{variant:"solid",color:"accent",onClick:()=>location.assign(step.path),children:step.label},"go"),
      done ? jsx(Button,{onClick:()=>update({completedStepActionKeys:progress.completedStepActionKeys.filter(id=>id!==step.actionKey),selectedStepActionKey:step.actionKey}),children:"Mark incomplete"},"undo")
        : step.actionKey!=="verify" && jsx(Button,{onClick:()=>complete(step.actionKey),children:"Mark as done"},"done"),
    ]});
  }
  return {useProgress,update,actions,importStatus};
}

function installOnboarding(entry,read,write,hash) {
  const runtime = 'export const setup=('+ownBookSetup.toString()+')();';
  const shared = 'ownbook-setup-'+hash(runtime).slice(0,12)+'.js';
  write(shared,runtime);
  // Redirect all consumers to a single module instance so Twenty keeps one
  // command context and a single spreadsheet dialog. Leave the source intact.
  const commandFile = "CommandMenuContextProvider-CiY1UmMY.js";
  const command = read(commandFile);
  if (hash(command)!=="c32161286fa8b5895a7d0a1720d3b45fcfd36c1f602bb212983889d9123e5457")
    throw Error("Review Twenty spreadsheet import hook");
  // Bind the type to the native view before Twenty builds queries, cache
  // keys, selection counts and exports. Retain any native preset as well.
  function extend(code, anchor, replacement) {
    if (code.split(anchor).length !== 2) throw Error("Review accounting view hook: "+anchor);
    return code.replace(anchor, () => replacement);
  }
  const preset = "zo({presetFilter:t?.presetFilter,currentWorkspaceMemberId:r?.id})";
  const scoped = extend(command, "return "+preset,
    "return Ut(["+preset+",window.ownBookPreset(t?.id)])");
  const commandCode = scoped.replace("await l({recordsToCreate:I,upsert:!0})}",
    'await l({recordsToCreate:I,upsert:!0});if(I.length)u?.onOwnBookImported?.()}')
    + '\nexport {rf as useOwnBookImport,ee as useBookClient,cn as useBookQuery};';
  if (!commandCode.includes('u?.onOwnBookImported')) throw Error("Missing import completion hook");
  const target = 'ownbook-commands-'+hash(commandCode).slice(0,12)+'.js';
  write(target,commandCode);
  const map = {imports:{['/assets/'+commandFile]:'/assets/'+target}};
  // Open inside Twenty's list context so field mapping and sample downloads
  // use the correct object. Only consume a fresh, same-tab onboarding request.
  const records = "RecordIndexPage-XJyBzpWF.js";
  const recordCode = read(records);
  if(hash(recordCode)!=="aea83f15abbe7425b46eb573f72fb725344c5009961a799ef9e969ec53a05446")
    throw Error("Review Twenty spreadsheet provider");
  function LaunchSpreadsheet({object}) {
    const {openObjectRecordsSpreadsheetImportDialog:open}=useOwnBookImport(object);
    j.useEffect(()=>{
      if (!sessionStorage.getItem("ownbook.openImport")) return;
      sessionStorage.removeItem("ownbook.openImport");
      open({onOwnBookImported:()=>document.dispatchEvent(new CustomEvent("ownbook:step",{detail:"bringData"}))});
    },[]);
    return null;
  }
  function ImportIntent() {
    const [object]=j.useState(()=>{
      let request;
      try {request=JSON.parse(sessionStorage.getItem("ownbook.openImport"));}catch{}
      if (!request || Date.now()-request.at>60000 || location.pathname!=="/objects/"+request.list) return null;
      return request.list==="people"?"person":request.list==="companies"?"company":null;
    });
    return object?e.jsx(LaunchSpreadsheet,{object}):null;
  }
  // Read the native table parameters, including saved predicates, even when
  // Apollo serves a reset or Back entirely from cache. The list order cannot
  // change totals, so paging uses the same stable order across sort changes.
  function useBookList(collection, params, rule, count, loading, error, firstId) {
    const client = useBookClient();
    const {findManyRecordsQuery:query} = useBookQuery({
      objectNameSingular:params.objectNameSingular,
      recordGqlFields:j.useMemo(()=>({id:true}),[]),
    });
    const route = location.pathname;
    const filter = JSON.stringify(params.filter || {});
    j.useLayoutEffect(()=>window.ownBookList(collection, JSON.parse(filter),
      async (lastCursor, signal) => {
        const result = await client.query({
          query, fetchPolicy:"no-cache",
          variables:{filter:JSON.parse(filter),orderBy:[{id:"AscNullsLast"}],limit:60,lastCursor},
          context:{queryDeduplication:false,fetchOptions:{signal}},
        });
        if (result.error) throw result.error;
        return result.data?.[collection];
      }),[collection,route,filter,client,query]);
    j.useLayoutEffect(()=>window.ownBookSelection(collection,rule,count,loading,error,firstId),
      [collection,route,rule,count,loading,error,firstId]);
  }
  // Read the same selection rule and count that drive Twenty's command bar.
  // Explicit IDs survive virtualization. Select-all uses exclusions from the
  // current filtered view, even when its other pages have not mounted.
  let lists = extend(recordCode,
    "{totalCount:I}=dc({...s,recordGqlFields:{id:!0},filter:u,limit:1,skip:r.mode===\"selection\"})",
    "{totalCount:I,loading:selectionLoading,error:selectionError,records:selectionRecords}=dc({...s,recordGqlFields:{id:!0},filter:u,limit:1,skip:r.mode===\"selection\"})");
  lists = extend(lists, "},[r,t,I]),null},kI=",
    "},[r,t,I]),useBookList(n,s,r,I,selectionLoading,selectionError,selectionRecords[0]?.id),null},kI=");

  // The advanced picker and its selected-field label live in shared lazy
  // modules. Bind both to the same presentation policy as the view bar.
  function fieldHook(file, digest, anchor, replacement) {
    const original = read(file);
    if (hash(original)!==digest) throw Error("Review Twenty field hook "+file);
    const code = extend(original, anchor, replacement);
    const copy = "ownbook-fields-"+hash(code).slice(0,12)+".js";
    write(copy,code);
    map.imports["/assets/"+file]="/assets/"+copy;
  }
  fieldHook("DropdownMenuInnerSelect-jVylyOJ2.js",
    "a45f1974982c44fa9e28ff5edb0e6cb3cd2cad72bb17af78f394c0b6c561ddab",
    "advancedFilterFieldMetadataItems:Kt({filterableFieldMetadataItems:o,shouldHideRelationFields:r})",
    "advancedFilterFieldMetadataItems:Kt({filterableFieldMetadataItems:o,shouldHideRelationFields:r}).map(window.ownBookField)");
  fieldHook("isRecordFilterGroupChildARecordFilterGroup-C-vWSRTQ.js",
    "d67bdf7b6705b7856363e3626fbb4bf3adb6d3b32e5795d2d29a03832fdd3d16",
    'i=r?.label??"",c=m(o)?', 'i=r?window.ownBookField(r).label:"",c=m(o)?');
  for (const anchor of [
    "n.filter(s=>s.label.toLocaleLowerCase().includes(r.toLocaleLowerCase()))", // Filter
    "d.filter(g=>g.label.toLocaleLowerCase().includes(i.toLocaleLowerCase()))", // Sort
    "u.filter(p=>p.label.toLowerCase().includes(t.toLowerCase()))", // Options search
  ]) {
    lists = extend(lists, anchor, anchor.replace(".filter(", ".map(window.ownBookField).filter("));
  }
  lists = extend(lists, "children:b?.label??h.label",
    "children:b?.label??window.ownBookField(h).label");
  lists = extend(lists, "u=l.filter(m=>!F(Kr({recordFields:c,fieldMetadataItemId:m.id})))",
    "u=l.filter(m=>!F(Kr({recordFields:c,fieldMetadataItemId:m.id}))).map(window.ownBookField)");
  const display = "Fi({fieldMetadataItem:V,columnKind:R,customLabel:S.label})";
  lists = extend(lists, display, "window.ownBookField("+display+")");
  const provider = lists.replace("children:[t.children,r.isOpen&&r.options", "children:[e.jsx(ImportIntent,{}),t.children,r.isOpen&&r.options")
    + '\nimport {useOwnBookImport,useBookClient,useBookQuery} from "./'+commandFile+'";\n'+useBookList.toString()+'\n'+LaunchSpreadsheet.toString()+'\n'+ImportIntent.toString();
  const recordTarget = 'ownbook-records-'+hash(provider).slice(0,12)+'.js';
  write(recordTarget,provider);
  map.imports['/assets/'+records]='/assets/'+recordTarget;
  const shell = fs.readFileSync('dist/front/index.html','utf8')
    .replace(/<script type="importmap" id="ownbook-imports">.*?<\/script>/,'');
  fs.writeFileSync('dist/front/index.html',shell.replace('<head>', '<head><script type="importmap" id="ownbook-imports">'+JSON.stringify(map)+'</script>'));
  function adapt(file,digest,changes) {
    let code=read(file);
    if(hash(code)!==digest)throw Error('Review Twenty onboarding '+file);
    for(const [needle,value] of changes) {
      const matches=code.match(needle);
      if(!matches || matches.length!==1)throw Error('Review onboarding hook '+needle);
      code=code.replace(needle,()=>value);
    }
    code='import {setup as ownSetup} from "./'+shared+'";\n'+code;
    const copy='ownbook-'+hash(code).slice(0,12)+'-'+file;
    write(copy,code);
    entry=entry.replaceAll(file,copy);
  }
  adapt('NavigationDrawerFixedContent-iKxQyDga.js','44ac3f9e87a52e65c6de22d5c9d847ff844969add03c439880905057bedf167a',[
    [/i=ht\(\)===ut.Trialing,\{progress:r\}=Ut\(\{isEnabled:i\}\)/g,'i=true,{progress:r}=ownSetup.useProgress(y)'],
    [/\|\|r.isHidden\|\|ss\(/g,'||r.isHidden||Date.parse(r.snoozedUntil)>Date.now()||ss('],
    [/\{isCountdownVisible:o,canKeepPlan:n\}=Vt\(\)/g,'o=false,n=false'],
  ]);
  adapt('GettingStartedPage-C1srNxGV.js','73fa10991d59e033447fdcda3863d8acd07a8849dfc62f0cc5e412da87f44b13',[
    [/n=Xs\(\),\{canKeepPlan:o\}=Je\(\)/g,'n=true,o=false'],
    [/N=\(\)=>\{const t=xt\(\).*?return\{updateGettingStarted:i,isSaving:l\}\}/g,'N=()=>({updateGettingStarted:ownSetup.update,isSaving:false})'],
    [/=Js\(\),\{daysLeft:i,isCountdownVisible:d\}=Je\(\),c=C\(H\);ee\(qe,\{skip:!Ms\(Es.WORKFLOWS\)\}\)/g,'=ownSetup.useProgress(O),i=0,d=false,c=C(H)'],
    [/t\._\(\{id:"97Hg0Y"\}\)/g,'"Get started with OwnBook"'],
    [/f=!s\|\|m\(ct\[t.actionKey\]\)/g,'f=true'],
    [/\(0,e.jsx\)\(jr,\{stepDefinition:t,isCompleted:s\}\)/g,'ownSetup.actions(e.jsx,b,t,s)'],
    [/s&&\(0,e.jsx\)\(br,\{stepDefinition:t\}\)/g,'ownSetup.importStatus(e.jsx,b,t,s)'],
    [/d=C\(Rs\)!==!1/g,'d=true'],
  ]);
  return entry;
}
