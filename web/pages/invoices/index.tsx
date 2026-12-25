import { documentStatuses } from "../sales-and-expenses/view/model";
import { Picker } from "../../ui";
export function InvoiceStatus({
  tab,
  choose,
  limit,
  setPeriod,
  setPartyFilter,
}: any) {
  return (
    <label className="books-filter">
      Status
      <Picker
        aria-label="Document status"
        value={tab}
        onChange={(e) => {
          choose(e.target.value);
          limit(50);
          if (e.target.value === "Drafts") {
            setPeriod("All dates");
            setPartyFilter("");
          }
        }}
      >
        {documentStatuses.map((k) => (
          <option key={k} value={k}>
            {k}
          </option>
        ))}
      </Picker>
    </label>
  );
}
