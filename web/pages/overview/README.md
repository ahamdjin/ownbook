# Overview

Overview and Trend display the summary, cash flow, upcoming payments and recent transactions. The same components render individual Twenty widgets. Use [overview preferences](../../settings/dashboard/README.md) for display changes.

[Widget styles](style.css) fit the metrics and transactions within the available Twenty grid cells. The Create action opens the shared transaction chooser. Customize updates display preferences without rewriting the grid.

[Source](index.tsx)

The [Cloudscape dashboard pattern](https://cloudscape.design/patterns/general/service-dashboard/) informed the summary and action placement. Twenty owns the grid. The summary uses the shared Twenty Button wrapper. Upcoming payments use native ListItem buttons to open the corresponding document. The legend totals use the same monthly values and period as the graph. The two series describe bank movement, independent of the open invoice and bill balances.

Test switching periods and styles with `benchmarks/check_workspace_ui.py` and inspect both themes with `benchmarks/check_workspace_theme.mjs`. Check label and value widths inside each widget as well as the outer page.

---

[OwnBook](https://ownbook1.vercel.app/) · [User guide](https://ownbook1.vercel.app/docs/user-guide/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
