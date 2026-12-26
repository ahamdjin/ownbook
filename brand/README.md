# OwnBook brand colors

[colors.css](colors.css) is the source of truth for the approved palette. Use the shared tokens when styling the app and website.

| Color | Hex | CSS token | Suggested use |
| --- | --- | --- | --- |
| Primary brand | `#087F5B` | `--ownbook-primary` | Selection, links and money in |
| Deep emerald | `#065F46` | `--ownbook-deep-emerald` | Hover states and emphasis on light surfaces |
| Selection | `#EFF5F2` | `--ownbook-selection` | Active items only. Legacy alias `--ownbook-soft-mint` |
| Near white | `#FAFBFA` | `--ownbook-background` | Canvas and sidebar |
| Neutral wash | `#F8FAF9` | `--ownbook-wash` | Table headers and recessed areas |
| Divider | `#E6EAE8` | `--ownbook-line` | Light separators |
| Coral | `#FF5336` | `--ownbook-coral` | Logo, primary actions and cash out |
| Pure white | `#FFFFFF` | `--ownbook-surface` | Cards, forms, settings and data rows |
| Dark mode | `#161B19` | `--ownbook-dark-background` | Dark mode page background |
| Primary text | `#192D27` | `--ownbook-text` | Text on light backgrounds |

The primary mark is [the bookmark](counters-73/OwnBook-V.svg). Keep [the original](series-70/73/73-color.svg) as the secondary version.

[Shared Twenty variables](twenty-theme.css) are loaded by both the host and web bundle. [Shell styles](shell.css) handle the native drawer and header. Shared solid accent buttons use white text on coral in both modes. Keep native disabled, loading, neutral and danger states. Its contrast is 3.21 to 1, below the normal text target of 4.5 to 1. Dark mode uses Twenty’s native surfaces and a white version of the eyes in the dark browser tab.

The switcher shows the business workspace logo or initials and the active company. Use the two eyes in the browser tab. Reserve the full wordmark for the website. The shared SVG crop lives in `twenty/compose`.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
