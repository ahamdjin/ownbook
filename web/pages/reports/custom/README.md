# Custom

CustomReport handles the user-selected reporting configuration. Keep filters aligned with the parent reporting period and verify totals against the equivalent unfiltered figures.

[Source](index.tsx)

Contact filters and groups share the same identity map in [directory.ts](../../../directory.ts). Two book contacts with identical names keep separate groups unless they share an explicit CRM link. The picker adds the role and, when needed, the book contact ID. CSV rows keep the original contact text.

---

[OwnBook](https://ownbook1.vercel.app/) · [Reports](https://ownbook1.vercel.app/docs/user-guide/reports) · [Report a problem](https://ownbook1.vercel.app/#report)
