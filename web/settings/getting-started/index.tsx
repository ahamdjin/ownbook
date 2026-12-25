import { Section, Card } from "../../ui";
import {
  IconCompass, IconBook, IconPhoto, IconColorSwatch, IconFileText,
  IconLayoutDashboard, IconUpload,
} from "twenty-ui/icon";
import { Item } from "../Item";

export function GettingStarted({ sample }: { sample: boolean }) {
  return (
    <>
      <Section.Root>
        <Section.Header
          title="Start with your books"
          description={sample
            ? "You’re exploring a sample book. Import your own records into a separate workspace."
            : "Already have your records here? Skip the import and review your book details."}
        />
        <Card.Root className="pref-group">
          <Item icon={IconCompass} title="Open guided setup" href="/getting-started?resume=1"
            detail="Resume your checklist and show unfinished steps in the sidebar." />
          <Item icon={IconUpload} title="Import data" href="/settings/import-data"
            detail="Bring in books, contacts, companies or products." />
          <Item icon={IconBook} title="Book details" href="/settings/business"
            detail="Check the book name and verify your transactions and accounts." />
        </Card.Root>
      </Section.Root>
      <Section.Root>
        <Section.Header title="Set up your business" />
        <Card.Root className="pref-group">
          <Item icon={IconPhoto} title="Workspace logo" href="/settings/general"
            detail="Add your business logo to the sidebar." />
          <Item icon={IconColorSwatch} title="Invoice branding" href="/settings/invoicing/branding"
            detail="Preview the logo, address and colors your customers will see." />
        </Card.Root>
      </Section.Root>
      <Section.Root>
        <Section.Header title="Explore your workspace" />
        <Card.Root className="pref-group">
          <Item icon={IconLayoutDashboard} title="Business overview" href="/accounting/overview"
            detail="Review balances, cash flow and upcoming payments." />
          <Item icon={IconFileText} title="Invoices" href="/accounting/invoices"
            detail="Check outstanding invoices or create a new one." />
        </Card.Root>
      </Section.Root>
    </>
  );
}
