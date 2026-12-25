// Only for the pinned Twenty 2.70.0 distribution. Build a separate local entry.
// Original assets stay byte-for-byte intact, including on container restarts.
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const hash = (text) => createHash("sha256").update(text).digest("hex");
const assets = "dist/front/assets/";
const original = "index-CipsPFD0.js";
const read = (file) => fs.readFileSync(assets + file, "utf8");
const source = read(original);
if (
  hash(source) !==
  "dac20a178b3df9cafe6c54799d0334f122f66b05d66463a8e4e5a1c3fcd4d6ad"
)
  throw Error(
    "Twenty changed. Review the native settings integration before upgrading.",
  );
const pages = JSON.parse(process.env.BOOK_PAGES);
const files = fs.readdirSync(assets);
const importIcon = (name) => {
  const match = files.filter(
    (f) => f.startsWith(name + "-") && f.endsWith(".js"),
  );
  if (match.length !== 1 || !/(?:export\{| as )t\}/.test(read(match[0])))
    throw Error("Review " + name);
  return "import {t as Ledger" + name + '} from "./' + match[0] + '";';
};
const icons = [...new Set([...pages.map((p) => p.icon), "IconFile", "IconFiles", "IconCoins", "IconCreditCard", "IconCurrencyDollar", "IconArrowUpRight", "IconUpload"])];
const imports = icons.map(importIcon).join("\n");
const prefix = [
  imports,
  "let ownBookFinding = false;",
  ownBookFind.toString(), useOwnBookFind.toString(), OwnBookQuickActions.toString(),
  "const ledgerIcons={" + icons.map((i) => i + ":Ledger" + i).join(",") + "};",
  "const ledgerPages=" +
    JSON.stringify(pages) +
    ".map(p=>({...p,Icon:ledgerIcons[p.icon]}));",
  process.env.BOOK_NAVIGATION.replace("export function", "function"),
  process.env.BOOK_PAGE.replace("export function", "function"),
].join("\n");
let entry = installOnboarding(source, read, (name, code) => fs.writeFileSync(assets + name, code), hash);
function insert(before, after) {
  if (entry.split(before).length !== 2)
    throw Error("Review Twenty extension point: " + before.slice(0, 40));
  entry = entry.replace(before, () => after);
}
// Reuse the actual General page's lazy CSS dependencies for the shared layout.
const lazy = source.match(
  /Pee=\(0,v\.lazy\)\(\(\)=>Z\(\(\)=>import\("\.\/SettingsGeneral-[^"]+\.js"\)\.then\(e=>\(\{default:e.SettingsGeneral\}\)\),__vite__mapDeps\(\[[0-9,]+\]\)\)\)/,
)?.[0];
if (!lazy) throw Error("Missing SettingsGeneral preload");
insert(
  lazy,
  lazy +
    "," +
    lazy
      .replace("Pee=", "LedgerSettings=")
      .replace("SettingsGeneral-BUKVRE8r", "SettingsPageLayout-QbVP_hPs")
      .replace("default:e.SettingsGeneral", "default:makeSettingsPage(v,e.t)"),
);
// Hand data to the normal navigation renderer and the same permission guards.
const hook = "xse=()=>{const e=GT(),";
insert(hook, "xse=()=>{const e=withBookSettings(GT(),ledgerPages),");
for (const [anchor, admin] of [
  ["General", false],
  ["AdminPanel", true],
]) {
  const start = "(0,n.jsx)(re,{path:H." + anchor + ",";
  const additions = pages
    .filter((p) => !!p.admin === admin)
    .map((page) => {
      const path = JSON.stringify(page.path);
      return (
        "(0,n.jsx)(re,{path:" +
        path +
        ",element:(0,n.jsx)(LedgerSettings,{page:ledgerPages.find(p=>p.path===" +
        path +
        ")}," +
        path +
        ")}),"
      );
    });
  insert(start, additions.join("") + start);
}
installActions(insert, source);
const bundle = prefix + "\n" + entry;
const file = "ledger-settings-" + hash(bundle).slice(0, 12) + ".js";
fs.writeFileSync(assets + file, bundle);
const path = "dist/front/index.html";
const html = fs.readFileSync(path, "utf8");
const updated = html.replace(
  /src="\/assets\/(?:index-CipsPFD0|ledger-settings-[0-9a-f]+)\.js"/,
  'src="/assets/' + file + '"',
);
if (!updated.includes('src="/assets/' + file + '"'))
  throw Error("Check the Twenty entry script");

// Brand the local shell and installed web app without touching the upstream checkout.
const mark = process.env.LEDGER_ACCOUNTING_ROUTES.match(/data:image\/svg\+xml;base64,([A-Za-z0-9+/=]+)/);
if (!mark) throw Error("Missing OwnBook icon");
fs.writeFileSync(assets + "ownbook.svg", Buffer.from(mark[1], "base64"));
const manifestPath = "dist/front/manifest.json";
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
fs.writeFileSync(manifestPath, JSON.stringify({
  ...manifest, name: "OwnBook", short_name: "OwnBook",
  theme_color: "#087F5B", background_color: "#F3FBF8",
  icons: [{src: "/assets/ownbook.svg", sizes: "any", type: "image/svg+xml"}]
}));
// Render before React boots. The accounting frames signal when data or an error is visible.
const eyes = Buffer.from(mark[1], "base64").toString().replace(/<style>.*?<\/style>/, "");
const startup = `<style id="ownbook-start">
#ownbook-blink {
  position:fixed;inset:0;background:#f3fbf8;color:#161717;
  display:grid;place-items:center;z-index:2147483647;
}
html.dark #ownbook-blink {background:#161b19;color:white}
@media(prefers-color-scheme:dark) {
  html:not(.light) #ownbook-blink {background:#161b19;color:white}
}
#ownbook-blink > svg {width:78px;height:78px}
#ownbook-blink g[color] {color:inherit}
#ownbook-blink path[fill="currentColor"] {
  transform-box:fill-box;transform-origin:center;
  animation:ownbook-blink 1.25s ease-in-out infinite;
}
@media(prefers-reduced-motion:reduce) {
  #ownbook-blink path[fill="currentColor"] {animation:none}
}
@keyframes ownbook-blink {
  0%,29%,72%,100% {transform:scaleY(1)}
  45%,52% {transform:scaleY(.09)}
}
</style><script>
(() => {
  const path = location.pathname;
  const accounting = path.startsWith("/accounting/");
  const settings = ${JSON.stringify(pages.map(p=>"/settings/"+p.path))}.includes(path);
  if (!accounting && !settings) return;
  const badge = document.createElement("div");
  badge.id = "ownbook-blink";
  badge.setAttribute("role", "status");
  badge.setAttribute("aria-label", "Loading OwnBook");
  badge.innerHTML = ${JSON.stringify(eyes)};
  document.body.prepend(badge);

  const painted = new WeakSet();
  // Imported standalone pages use the transaction viewer directly, without
  // a record-list summary. Accept its paint signal on reload as well.
  const selector = settings ? "#ledger-settings-frame" :
    'iframe[data-document-tools="summary"], iframe[src*="/twenty/overview?widget="], iframe[src*="/twenty/transactions?view="]';
  function finish() {
    clearTimeout(fallback);
    clearInterval(routeCheck);
    window.removeEventListener("message", ready);
    badge.remove();
  }
  function ready(event) {
    if (event.origin !== window.ownBookWorkspace.bookOrigin || event.data !== "ownbook:painted") return;
    const frames = [...document.querySelectorAll(selector)];
    const frame = frames.find(f => f.contentWindow === event.source);
    if (!frame) return;
    painted.add(frame);
    if (frames.every(f => painted.has(f) || !f.getClientRects().length))
      requestAnimationFrame(finish);
  }
  window.addEventListener("message", ready);
  // Never cover a redirect, sign-in screen or a failed application boot.
  const routeCheck = setInterval(() => {
    if (location.pathname !== path || document.querySelector('#root [role="alert"], #root input[type="password"]')) finish();
  }, 150);
  const fallback = setTimeout(finish, 45000);
})();
</script>`;
fs.writeFileSync(path, updated
  .replace(/<style id="ownbook-start">[\s\S]*?<\/script>/, "")
  .replace("<body>", () => "<body>" + startup)
  .replaceAll('content="Twenty"', 'content="OwnBook"')
  .replace('<title>Twenty</title>', '<title>OwnBook</title>')
  .replaceAll('A modern open-source CRM', 'OwnBook · Local accounting and CRM')
  .replaceAll('https://raw.githubusercontent.com/twentyhq/twenty/main/docs/static/img/social-card.png', '/assets/ownbook.svg')
  .replace('type="image/x-icon"', 'type="image/svg+xml"')
  .replace('/images/icons/android/android-launchericon-48-48.png', '/assets/ownbook.svg')
  .replace('/images/icons/pwa/180.png', '/assets/ownbook.svg')
  .replace('name="theme-color" content="#000000"', 'name="theme-color" content="#087F5B"'));
