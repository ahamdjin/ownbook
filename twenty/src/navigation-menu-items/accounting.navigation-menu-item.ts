import {
  defineNavigationMenuItem,
  NavigationMenuItemType,
} from "twenty-sdk/define";
import { ACCOUNTING_SECTION } from "../sections";
export default defineNavigationMenuItem({
  universalIdentifier: ACCOUNTING_SECTION,
  name: "All apps",
  type: NavigationMenuItemType.SECTION,
  position: -0.5,
});
