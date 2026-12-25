import { defineNavigationMenuItem } from "twenty-sdk/define";
import { accountingLink } from "../sections";
export default defineNavigationMenuItem({
  ...accountingLink("transactions"),
  position: 0.5,
  icon: "IconSquarePlus",
});
