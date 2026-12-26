type Row = Record<string, any>;

// A customer/vendor role is internal to the book. Directory identities are
// always keyed by object type and UUID, never matched by a display name.
export function parties(book: Row, role?: string): Row[] {
  const contacts = book.contacts.filter((c: Row) => !role || c.kind === role);
  if (!book.directory) return contacts;
  const key = (c: Row) => c.crm_source + ":" + c.crm_id;
  // Jobs are attached to a book contact. The same person can have distinct
  // customer and vendor contacts, each with its own eligible documents.
  const links = new Map<string, Row[]>();
  for (const contact of contacts) {
    if (!contact.crm_id) continue;
    const id = key(contact);
    if (!links.has(id)) links.set(id, []);
    links.get(id).push(contact);
  }
  const seen = new Set<string>();
  const names = new Map<string, number>();
  for (const r of book.directory)
    names.set(r.name, (names.get(r.name) ?? 0) + 1);
  const choices = book.directory.flatMap((r: Row) => {
    const id = r.source + ":" + r.uid;
    seen.add(id);
    const label = r.source === "companies" ? "Company" : "Person";
    const detail =
      names.get(r.name) > 1 ? " · " + (r.email || r.uid.slice(0, 8)) : "";
    const matches = links.get(id);
    const choice = {
      crm_source: r.source,
      crm_id: r.uid,
      name: r.name + " · " + label + detail,
    };
    if (!matches) return [{ ...choice, id: "crm:" + id }];
    return matches.map((contact) => ({
      ...choice,
      id: contact.id,
      name: matches.length > 1 ? choice.name + " · " + contact.kind : choice.name,
    }));
  });
  return choices.concat(
    contacts
      .filter((c: Row) => !seen.has(key(c)))
      .map((c: Row) => ({ ...c, name: c.name + " · Book only" })),
  );
}

// Reports combine roles only for an explicit directory link. A saved view may
// still reference the numeric book contact from before it was linked.
export function reportContacts(contacts: Row[]) {
  const keys = new Map<string, string>();
  const unique = new Map<string, Row>();
  for (const c of contacts) {
    const key = c.crm_id ? c.crm_source + ":" + c.crm_id : String(c.id);
    keys.set(String(c.id), key);
    unique.set(key, c);
  }
  const counts = new Map<string, number>();
  const roles = new Map<string, number>();
  for (const c of unique.values()) {
    counts.set(c.name, (counts.get(c.name) ?? 0) + 1);
    const label = c.name + " · " + c.kind;
    roles.set(label, (roles.get(label) ?? 0) + 1);
  }
  const labels = new Map<string, string>();
  const options = Array.from(unique, ([id, c]) => {
    let name = c.name;
    if (counts.get(name) > 1 || name === "No contact") {
      name += " · " + c.kind;
      if (roles.get(name) > 1) name += " #" + c.id;
    }
    labels.set(id, name);
    return { id, name };
  });
  const keyFor = (id: string | number) => keys.get(String(id)) ?? String(id);
  const labelFor = (id: string | number, fallback = "No contact") =>
    labels.get(keyFor(id)) ?? fallback;
  return { options, keyFor, labelFor };
}
