import workspace from "../workspace.json";
import {
  defineNavigationMenuItem,
  definePageLayout,
  NavigationMenuItemType,
} from "twenty-sdk/define";
import {
  MAIN_PAGE_LAYOUT_UNIVERSAL_IDENTIFIER,
  MAIN_PAGE_NAVIGATION_MENU_ITEM_UNIVERSAL_IDENTIFIER,
} from "./constants/universal-identifiers";

export const ACCOUNTING_SECTION = workspace.sectionId;

// Preserve the original overview URL. Twenty requires new tab and widget IDs when changing their parent layout.
const sections = workspace.pages;
type Slug = { [K in keyof typeof sections]: typeof sections[K] extends {layout: number} ? K : never }[keyof typeof sections];

function section(slug: Slug) {
  const item = sections[slug];
  return { ...item, title: "title" in item ? item.title : item.label };
}
const layoutId = (i: number) =>
  i === 0
    ? MAIN_PAGE_LAYOUT_UNIVERSAL_IDENTIFIER
    : "bc18dbf3-a61a-4697-a303-" + String(100000000000 + i);

export function accountingLink(slug: Slug) {
  const { layout: i, title: name, icon, color } = section(slug);
  return {
    universalIdentifier:
      i === 0
        ? MAIN_PAGE_NAVIGATION_MENU_ITEM_UNIVERSAL_IDENTIFIER
        : "20c4b8a9-72ce-4a47-b02a-" + String(100000000000 + i),
    type: NavigationMenuItemType.PAGE_LAYOUT,
    name,
    icon,
    color: color as Parameters<typeof defineNavigationMenuItem>[0]["color"],
    position: slug === "migration" ? 0.15 : i,
    parentUniversalIdentifier: ACCOUNTING_SECTION,
    pageLayoutUniversalIdentifier: layoutId(i),
  } satisfies Parameters<typeof defineNavigationMenuItem>[0];
}

export function accountingPage(slug: Slug) {
  const { layout: i, title, icon } = section(slug);
  return {
    universalIdentifier: layoutId(i),
    name: title,
    type: "STANDALONE_PAGE",
    tabs: [
      {
        title,
        icon,
        position: 0,
        universalIdentifier:
          (i === 0 ? "6a080d72-4413-4082-acd2-" : "100ddb5f-4806-40ce-a1b3-") +
          String(100000000000 + i),
        layoutMode: "VERTICAL_LIST",
        widgets: [
          {
            universalIdentifier:
              (i === 0
                ? "71de4d21-fcbf-47fe-8be7-"
                : "7ff37be6-ea67-4351-b37d-") + String(100000000000 + i),
            title: " ",
            type: "IFRAME",
            heightBehavior: "TAB_VIEWPORT",
            configuration: {
              configurationType: "IFRAME",
              url: workspace.bookOrigin + "/twenty/" + slug,
            },
          },
        ],
      },
    ],
  } satisfies Parameters<typeof definePageLayout>[0];
}
