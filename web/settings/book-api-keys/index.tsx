import { Action, Picker, TextField } from "../../ui";
import { useEffect, useState } from "react";
import { IconKey } from "twenty-ui/icon";
import { embedded } from "../../host";
import { Item } from "../Item";
const scopes = {
  read: "Read only",
  write: "Read and write",
  delivery: "Read and manage delivery",
};
export function BookKeys({ api, id, name }: any) {
  const [items, setItems] = useState<any[]>([]);
  const [busy, wait] = useState(true),
    [error, fail] = useState(""),
    [secret, reveal] = useState("");
  const [label, setLabel] = useState(""),
    [scope, setScope] = useState("read"),
    [days, setDays] = useState("30");
  const [confirm, setConfirm] = useState(""),
    [editing, edit] = useState(false);
  async function call(body: any) {
    wait(true);
    fail("");
    try {
      const data = await api("/" + id + "/access-keys", body);
      setItems(data.keys);
      setConfirm("");
      if (data.token) {
        reveal(data.token);
        edit(false);
        setLabel("");
        setScope("read");
        setDays("30");
      }
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    call({ action: "list" });
  }, [id]);
  return (
    <>
      <p>
        Connect a local integration to <strong>{name}</strong>. These keys work
        with this book on this Mac. Use the narrowest permission needed.
      </p>
      <h2>Book API address</h2>
      <code className="pref-path">
        {location.origin}/api/v1/books/{id}
      </code>
      <p>
        Send the key in the Authorization header as a Bearer token. Keep it out
        of URLs and browser code.
      </p>
      <div className="pref-line">
        <h2>Active keys</h2>
        {!editing && !secret && (
          <Action
            className="primary"
            disabled={busy}
            onClick={() => {
              edit(true);
              setConfirm("");
            }}
          >
            New API key
          </Action>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {secret && (
        <div className="pref-editor">
          <strong>Save this key now</strong>
          <p>
            This is the only time you’ll see the key. Store it privately before
            closing.
          </p>
          <TextField
            readOnly
            aria-label="New accounting API key"
            value={secret}
            onFocus={(e) => e.currentTarget.select()}
          />
          <div className="pref-line">
            <Action onClick={() => reveal("")}>Done</Action>
          </div>
        </div>
      )}
      {editing && (
        <form
          className="pref-editor"
          onSubmit={(e) => {
            e.preventDefault();
            if (!busy)
              call({
                action: "create",
                name: label,
                scope,
                days: Number(days),
              });
          }}
        >
          <label>
            Key name
            <TextField
              required
              autoFocus
              maxLength={60}
              placeholder="Reporting app"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
          </label>
          <label>
            Permissions
            <Picker value={scope} onChange={(e) => setScope(e.target.value)}>
              {Object.entries(scopes).map(([key, title]) => (
                <option key={key} value={key}>
                  {title}
                </option>
              ))}
            </Picker>
          </label>
          <p>
            {scope === "delivery"
              ? "Can read the book, send emails, configure payment links and manage reminders."
              : scope === "write"
                ? "Can read this book and change accounting records, including posted transactions."
                : "Can read financial records, reports, attachments and linked CRM data."}
          </p>
          <label>
            Expires in
            <Picker value={days} onChange={(e) => setDays(e.target.value)}>
              {[1, 7, 30, 90, 365].map((d) => (
                <option value={String(d)} key={d}>
                  {d} {d === 1 ? "day" : "days"}
                </option>
              ))}
            </Picker>
          </label>
          <div className="pref-line">
            <Action
              disabled={busy}
              onClick={() => {
                edit(false);
                fail("");
              }}
            >
              Cancel
            </Action>
            <Action
              type="submit"
              className="primary"
              disabled={busy || !label.trim()}
            >
              Create key
            </Action>
          </div>
        </form>
      )}
      {!items.length && !editing && !error && (
        <p>{busy ? "Loading…" : "No active keys for this book."}</p>
      )}
      {!!items.length && (
        <div className="pref-group">
          {items.map((item) => (
            <div key={item.id} className="pref-item">
              <IconKey size={18} />
              <span>
                <strong>{item.name}</strong>
                <small>
                  {scopes[item.scope]} · Expires{" "}
                  {new Date(item.expires * 1000).toLocaleDateString()}
                </small>
                {confirm === item.id && (
                  <small>
                    Revoking this key immediately stops its integration.
                  </small>
                )}
              </span>
              {confirm === item.id ? (
                <>
                  <Action disabled={busy} onClick={() => setConfirm("")}>
                    Cancel
                  </Action>
                  <Action
                    disabled={busy}
                    onClick={() => call({ action: "revoke", id: item.id })}
                  >
                    Confirm revoke
                  </Action>
                </>
              ) : (
                <Action
                  disabled={busy || !!secret || editing}
                  onClick={() => setConfirm(item.id)}
                >
                  Revoke
                </Action>
              )}
            </div>
          ))}
        </div>
      )}
      {embedded && (
        <>
          <h2>Workspace API</h2>
          <div className="pref-group">
            <Item
              icon={IconKey}
              title="CRM keys & webhooks"
              detail="Manage access to the workspace API."
              href="/settings/developers"
            />
          </div>
        </>
      )}
    </>
  );
}
