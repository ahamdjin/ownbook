# Third-party software in OwnBook

The [OwnBook license](LICENSE) covers original material only within its stated scope. Upstream copyrights, permissions and obligations remain in force. A source checkout, a local installation and an installer contain different sets of dependencies. This inventory does not authorize redistribution of a combined build.

## Pinned source dependencies

Git records the exact revisions as submodules. Use [the repository setup](README.md#source-checkout) to fetch them. Each link points to the source at the recorded revision.

| Source | License text | Purpose |
| --- | --- | --- |
| [twenty · b2276f12b68a](https://github.com/twentyhq/twenty/tree/b2276f12b68a44cb4a2d326549bc32cd0988bc36) | [AGPL-3.0 with Application Exception, MIT and separate commercial terms](licenses/twenty.txt) | Workspace and SDK reference |
| [dlt-quickbooks · 569b78eaa1ae](https://github.com/jpig18/dlt-quickbooks/tree/569b78eaa1aeb16e18249d9204406e5fe9847dfe) | [Apache-2.0](licenses/dlt-quickbooks.txt) | QuickBooks Online connector |
| [qbd-exporter · 9e0f29948a12](https://github.com/teich/qbd-exporter/tree/9e0f29948a122a586a20aec6ec933cf1541a45ba) | [MIT](licenses/qbd-exporter.txt) | QuickBooks Desktop export tool |
| [xerotrust · 12aa08fc0747](https://github.com/cjw296/xerotrust/tree/12aa08fc07476c980efa578157661aeb25f95e5a) | [MIT](licenses/xerotrust.txt) | Xero connector |
| [python-accounting · 501e9ac19bfe](https://github.com/ekmungai/python-accounting/tree/501e9ac19bfeeafb1c2a04956b86feb73eb24c1c) | [MIT](licenses/python-accounting.txt) | Standalone accounting engine |
| [beancount · a8dfa67d85d9](https://github.com/beancount/beancount/tree/a8dfa67d85d93412a5873844789f7b619f9132e1) | [GPL-2.0-only](licenses/beancount.txt) | Independent journal checks |
| [django-ledger · 2a1aeb882e98](https://github.com/arrobalytics/django-ledger/tree/2a1aeb882e98e8694b22b3bcf3bbfd2c226535c8) | [GPL-3.0 text](licenses/django-ledger.txt) | Engine benchmarks |

## Workspace and interface

- Twenty's exception applies to qualifying applications using its specified interfaces. The local settings and onboarding installers also change the host frontend at runtime. Treat covered host modifications as AGPL work, including corresponding-source obligations for remote interaction where applicable. Preserve notices and provide the exact source and scripts for covered changes when required. The exception grants no rights to enterprise-only code or trademarks.
- The [web dependencies](web/package-lock.json) include [React](licenses/react.txt), [React DOM](licenses/react-dom.txt), [Scheduler](licenses/scheduler.txt) and [Twenty UI](licenses/twenty-ui.txt) under MIT terms. The bundled [Inter font](licenses/inter.txt) uses the SIL Open Font License 1.1.
- The [workspace extension](twenty/package-lock.json) uses the [Twenty CLI](licenses/sdk-twenty.txt), [Twenty SDK](licenses/sdk-twenty-sdk.txt) and its own [React version](licenses/sdk-react.txt).
- The [optional FlexigoTech package](qbo_conversion/README.md) is excluded from the source distribution and desktop builds. Its [Odoo Proprietary License](qbo_conversion/FLEXIGOTECH-LICENSE) does not grant redistribution rights. Local reuse permission does not transfer to recipients of this repository.

## Runtime and release checks

The [app](app-requirements.txt), [book](book-requirements.txt), [connectors](connectors.lock) and [Tryton](benchmarks/tryton/requirements.lock) use separate dependency lists. Tryton is a separate GPL accounting runtime. Review its installed modules and any linked GPL components before distributing a build. The [Mac notices](macos/notices/README.md) cover the selected Docker CLI and Compose versions. Platform builds add their own runtimes and utilities.

Before sharing an installer or hosting a modified service, inventory the actual binaries, fonts, modules, images and transitive dependencies. Retain required attribution, include applicable licenses and notices, meet source distribution requirements and obtain any necessary commercial permissions. If the combined work requires terms incompatible with the OwnBook license, obtain appropriate permission or change the distribution before release.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs)
