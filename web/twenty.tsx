import { InlineAction, Action, TextField } from "./ui";
import { host } from "./host";
import { useState,useEffect } from "react";
import {
IconArrowUpRight as ArrowUpRight,
IconTarget as Target,
} from "twenty-ui/icon";

type Row = Record<string, any>;
const source = {
  opportunities: "Opportunities",
};
export function RecordLink({ kind, uid }: { kind: string; uid: string }) {
  const entity = {
    companies: "company",
    people: "person",
    opportunities: "opportunity",
  }[kind];
  if (!entity || !/^[0-9a-f-]{36}$/.test(uid)) return null;
  return (
    <a
      className="record-link"
      href={`${host}/object/${entity}/${uid}`}
      target="_blank"
      rel="noreferrer"
    >
      Open {entity} <ArrowUpRight />
    </a>
  );
}
export function Lookup({ api, select, drafts, acts }: any) {
  const kind = "opportunities";
  const [search, filter] = useState("");
  const [page, show] = useState<{
    rows: Row[];
    next?: string;
    error?: string;
    loading?: boolean;
  }>({ rows: [], loading: true });
  const [cursor, more] = useState("");
  useEffect(() => {
    let active = true;
    show((prev) => ({ rows: cursor ? prev.rows : [], loading: true }));
    api(
      "/crm/" + kind + (cursor ? "?cursor=" + encodeURIComponent(cursor) : ""),
    )
      .then((result) => {
        if (active)
          show((prev) => ({
            rows: [...prev.rows, ...result.rows],
            next: result.next,
          }));
      })
      .catch((e) => {
        if (active) show({ rows: [], error: e.message });
      });
    return () => {
      active = false;
    };
  }, [kind, cursor]);
  const matches = page.rows.filter((r) =>
    [r.name, r.email, r.party, r.address, r.stage]
      .join(" ")
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  return (
    <div className="crm-lookup">
      <TextField
        aria-label={"Search " + source[kind]}
        placeholder={"Search " + source[kind].toLowerCase()}
        value={search}
        onChange={(e) => filter(e.target.value)}
      />
      {page.error && <p role="alert">{page.error}</p>}
      {matches.map((r) => {
        const ref = "Twenty-" + r.uid;
        const linked = acts.some(
          (a) =>
            a.kind === "Invoice" &&
            (a.opportunityId === r.uid || a.ref === ref) &&
            !a.correction,
        );
        const draft = drafts.find(
          (d) => d.payload.opportunityId === r.uid || d.payload.ref === ref,
        );
        return (
          <InlineAction
            key={r.uid}
            className="row"
            disabled={
              linked ||
              (!draft && (!r.amount || !r.name || !(r.company || r.person)))
            }
            onClick={() => select(r, draft)}
          >
            <Target />
            <span>
              {r.name || "Untitled"}
              <small>
                {[r.party, r.stage?.toLowerCase().replaceAll("_", " ")]
                  .filter(Boolean)
                  .join(" · ")}
              </small>
            </span>
            <b>
              {linked
                ? "Invoiced"
                : draft
                  ? "Open draft"
                  : !(r.company || r.person)
                    ? "Add contact"
                    : r.amount
                      ? Number(r.amount).toLocaleString("en-US", {
                          style: "currency",
                          currency: "USD",
                        })
                      : "Check amount"}
            </b>
          </InlineAction>
        );
      })}
      {page.loading && <p>Loading…</p>}
      {!page.error && !page.loading && !matches.length && (
        <p>No matching records in this list.</p>
      )}
      {page.next && (
        <Action className="link" onClick={() => more(page.next)}>
          Load more
        </Action>
      )}
      <p>
        Choose a positive USD amount in whole cents. Review the customer and
        amount before posting.
      </p>
    </div>
  );
}
