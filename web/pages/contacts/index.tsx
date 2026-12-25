import { InlineAction } from "../../ui";
import { IconUsers as Users, IconPencil as PenLine } from "twenty-ui/icon";
import { usd, sum } from "../../format";

export function Contacts({
  tabs,
  search,
  contacts,
  tab,
  find,
  open,
  acts,
}: any) {
  return (
    <section className="panel">
      <div className="between tools">
        {tabs(["All", "Customer", "Vendor"])}
        {search}
      </div>
      {contacts
        .filter(
          (a) => (tab === "All" || a.kind === tab) && find([a.name, a.email]),
        )
        .map((a) => (
          <InlineAction className="row" key={a.id} onClick={() => open("contact", a)}>
            <i>
              <Users />
            </i>
            <span>
              {a.name}
              <small>
                {a.kind} {a.email}
              </small>
            </span>
            <b>
              {usd(
                sum(
                  acts.filter((x) => x.contact === a.id),
                  (x) =>
                    [
                      "Receipt",
                      "Payment",
                      "CreditMemo",
                      "VendorCredit",
                    ].includes(x.kind)
                      ? -x.balance
                      : x.balance,
                ),
              )}{" "}
              net due
            </b>
            <PenLine />
          </InlineAction>
        ))}
      {!contacts.length && (
        <p className="empty">Create a customer or vendor to get started.</p>
      )}
    </section>
  );
}
