import { Chip, Card, Section } from "../ui";
import { params as query } from "../host";
import { GettingStarted } from "./getting-started";
import {
  IconFile,
  IconListDetails,
  IconLayoutDashboard,
  IconMail,
  IconBell,
  IconColorSwatch,
  IconCreditCard,
} from "twenty-ui/icon";
import { Item } from "./Item";
import { BookKeys } from "./book-api-keys";
import { Providers } from "./ai-providers";
import { FieldManager } from "./custom-fields";
import { scopes } from "./custom-fields/definitions";
import { OverviewSettings } from "./dashboard";
import { Business } from "./business";
import { Invoicing } from "./invoicing";
import pages from "./pages.json";

import type { SettingsProps } from "./types";

const page = query.get("page") || "custom-fields";
const kind = query.get("kind") || "Invoice";
const entry = pages.find((p) => p.path === page);

// Only bundle the native icons used in related links.
const icons = {
  IconFile, IconListDetails, IconLayoutDashboard, IconMail,
  IconBell, IconColorSwatch, IconCreditCard,
};
function RelatedSettings() {
  const links = entry?.related;
  if (!links) return null;
  return (
    <Section.Root>
      <Section.Header title="Related settings" />
      <Card.Root className="pref-group">
        {links.map((path) => {
          const dest = pages.find((x) => x.path === path && !x.admin);
          if (!dest) return null;
          return (
            <Item
              key={path}
              icon={icons[dest.icon as keyof typeof icons]}
              title={dest.label}
              detail={dest.detail}
              href={"/settings/" + path}
            />
          );
        })}
      </Card.Root>
    </Section.Root>
  );
}

function Content(props: SettingsProps) {
  const { b, id, toast } = props;
  switch (page) {
    case "getting-started":
      return <GettingStarted sample={b.company.sample} />;
    case "business":
      return <Business {...props} />;
    case "ai-providers":
      return <Providers />;
    case "book-api-keys":
      return <BookKeys {...props} name={b.company.name} />;
    case "dashboard":
      return (
        <OverviewSettings
          id={id}
          name={b.company.name}
          onSaved={() => toast("Overview saved")}
        />
      );
    case "custom-fields":
      return (
        <FieldManager
          {...props}
          inline
          kind={Object.hasOwn(scopes, kind) ? kind : "Invoice"}
        />
      );
    default:
      return entry && page.startsWith("invoicing/") ? (
        <Invoicing {...props} page={page} />
      ) : (
        <p role="alert">Unknown setting</p>
      );
  }
}

export function BookSettings(props: SettingsProps) {
  const { b, msg, error } = props;
  return (
    <main className="book-prefs">
      <Section.Root>
        <Section.Header
          level={1}
          size="lg"
          title={entry?.label || "Settings"}
          description={
            entry?.admin
              ? "Shared across workspaces"
              : b.company.name
          }
          actions={
            <Chip variant="soft" truncate={false}>
              {entry?.admin
                ? "Admin"
                : entry?.browserOnly
                  ? "This browser"
                  : b.company.sample
                    ? "Sample book"
                    : "Local book"}
            </Chip>
          }
        />
      </Section.Root>
      <Content {...props} />
      {error && page !== "custom-fields" && <div role="alert">{error}</div>}
      <RelatedSettings />
      {msg && (
        <div role="status" className="toast">
          {msg}
        </div>
      )}
    </main>
  );
}
