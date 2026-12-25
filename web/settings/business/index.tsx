import { Section, Action, TextField } from "../../ui";
import type { SettingsProps } from "../types";
import { useState } from "react";

export function Business({ b, action, busy, checkBook }: SettingsProps) {
  const [name, setName] = useState(b.company.name);
  return (
    <>
      <Section.Root>
        <Section.Header
          title="Book name"
          description="Used in financial records. Invoice branding controls the name customers see."
        />
        <form
          className="pref-line book-name-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim() && !busy)
              action({ op: "company", name: name.trim() }, "Book name saved");
          }}
        >
          <TextField
            aria-label="Book name"
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <Action
            type="submit"
            className="primary"
            disabled={busy || !name.trim() || name.trim() === b.company.name}
          >
            Save changes
          </Action>
        </form>
      </Section.Root>
      <Section.Root>
        <Section.Header
          title="Check balances"
          description="Verify that posted debits and credits balance."
          actions={
            <Action className="outline" disabled={busy} onClick={checkBook}>
              Check book
            </Action>
          }
        />
      </Section.Root>
      <Section.Root>
        <Section.Header
          title="Refresh saved views"
          description="Update transactions and account balances in workspace views."
          actions={
            <Action
              className="outline"
              disabled={busy}
              onClick={() => action({ op: "syncViews" }, "Views refreshed")}
            >
              Refresh views
            </Action>
          }
        />
      </Section.Root>
    </>
  );
}
