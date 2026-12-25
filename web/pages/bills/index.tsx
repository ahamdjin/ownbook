import { documentStatuses } from "../sales-and-expenses/view/model";
import React from "react";
export function BillViews({
  tabs,
}: {
  tabs: (names: string[]) => React.ReactNode;
}) {
  return (
    <div className="between tools">
      {tabs(documentStatuses)}
    </div>
  );
}
