// Serialized into the pinned host entry. Use the same dropdown, button, icon
// and focus-management primitives as the rest of the native navigation drawer.
function OwnBookQuickActions() {
  const { jsx, jsxs } = n;
  const { pages, workflows, support } = window.ownBookWorkspace;
  const icons = {
    Invoice: LedgerIconFile, Receipt: LedgerIconCurrencyDollar, Sale: LedgerIconCoins,
    Bill: LedgerIconFiles, Expense: LedgerIconCreditCard, Payment: LedgerIconArrowUpRight,
  };
  function group(label, page) {
    // Follow sidebar order here. The split button uses the page's action order.
    const related = workflows.filter(w => !w.source && page.actions.includes(w.kind));
    return [label, [
      ["New " + page.kind.toLowerCase(), icons[page.kind], page.slug, "new"],
      ...related.map(w => [w.label, icons[w.kind], page.slug, w.kind]),
    ]];
  }
  const groups = [
    group("Sales", pages.invoices),
    group("Expenses", pages.bills),
    ["Data", [[pages.migration.label, LedgerIconUpload, pages.migration.slug]]],
    ["Help", [
      ["OwnBook docs", LedgerIconBook, null, support.docs],
      ["Report a problem", LedgerIconArrowUpRight, null, support.report],
    ]],
  ];
  return jsxs(Qe, {
    dropdownId: "ownbook-quick-actions",
    type: "menu",
    children: [
      jsx(k.Trigger, {
        render: jsx(cn, {
          "aria-label": "Quick actions",
          title: "Quick actions",
          variant: "ghost",
          className: "ownbook-plus",
          children: jsx(Yt, {size: 17}),
        }),
      }),
      jsx(Ke, {
        side: "right", align: "start", sideOffset: 8, width: Be.Medium,
        "aria-label": "Quick actions",
        children: groups.map(([label, actions]) => jsx(k.Section, {
          label,
          children: actions.map(([title, Icon, slug, intent]) => jsx(k.ActionItem, {
            startIcon: jsx(Icon, {
              style: {color: label === "Sales" ? "var(--t-color-green10)" : label === "Expenses" ? "var(--t-color-orange10)" : "var(--t-color-blue10)"},
            }),
            onClick: () => {
              if (slug === null) {
                window.open(intent, "_blank", "noopener,noreferrer");
                return;
              }
              if (slug === pages.migration.slug) return location.assign("/settings/" + slug);
              // Let the menu return focus before opening the book's modal.
              requestAnimationFrame(() => document.dispatchEvent(
                new CustomEvent("ownbook:quick-action", {detail: {slug,intent}})));
            },
            children: title,
          }, title)),
        }, label)),
      }),
    ],
  });
}

function installActions(insert, source) {
  // The header uses the normal command menu. Only its two local groups open
  // initially. Twenty automatically expands matches as a search is entered.
  insert('Lue=["GO_TO","CREATE_RECORD"]',
    'Lue=["WORKSPACE","GO_TO","CREATE_RECORD","DEVELOPER","ASK_AI","SEARCH"]');
  insert('preview:wi(Ie),onToggle:', 'preview:undefined,onToggle:');
  const search = source.match(/tre=\(\)=>\{const\{i18n:e,_:t\}=P\(\),a=Pe\(\),r=Co\(\),.*?(?=,pI=)/)?.[0];
  if (!search || !search.includes("openSidePanelMenu:s")) throw Error("Review drawer search");
  const drawer = search.replace("{openSidePanelMenu:s}=Ye()", "{openSidePanelMenu:open}=Ye(),s=()=>ownBookFind(open)")
    .replace('children:r?(0,n.jsx)(nG,', 'children:r?(0,n.jsxs)("div",{className:"ownbook-search-row",children:[(0,n.jsx)(nG,')
    .replace(':(0,n.jsx)(mv,', ',(0,n.jsx)(OwnBookQuickActions,{})]}):(0,n.jsx)(mv,');
  insert(search, drawer);
  insert('callback:()=>{s(),e()},containsModifier:!0,enableOnSettingsPage:i,dependencies:[s,e,i]',
    'callback:()=>{s(),ownBookFind(e)},containsModifier:!0,enableOnSettingsPage:i,dependencies:[s,e,i]');
  insert('Xpe=()=>{const{i18n:e,_:t}=P()', 'Xpe=()=>{const findMode=useOwnBookFind(),{i18n:e,_:t}=P()');
  insert('Ue=GC.filter(la)', 'Ue=findMode&&!ae?[]:GC.filter(la)');
  insert('children:Ue.map(Ie=>(0,n.jsx)(rr,',
    'children:findMode&&!ae?(0,n.jsx)("div",{className:"ownbook-search-help",children:"Search for records, pages, settings or actions."}):Ue.map(Ie=>(0,n.jsx)(rr,');
}

// Both entry points retain Twenty's own search hook, permission filters,
// keyboard navigation and results. Only the initial empty state is different.
let ownBookFinding = false;
function ownBookFind(open) {
  ownBookFinding = true;
  document.dispatchEvent(new Event("ownbook:find"));
  open();
}
function useOwnBookFind() {
  const [finding, setFinding] = v.useState(ownBookFinding);
  v.useEffect(() => {
    ownBookFinding = false;
    const find = () => { ownBookFinding = false; setFinding(true); };
    document.addEventListener("ownbook:find",find);
    return () => {
      document.removeEventListener("ownbook:find",find);
      ownBookFinding = false;
    };
  },[]);
  return finding;
}
