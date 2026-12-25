import { Action } from "../../../ui";
import { useRef, useState } from "react";

const validId = /^[a-f0-9]{64}$/;

export function RestoreBackup({
  archiveOnly,
  working,
  restore,
  clearFailure,
}: {
  archiveOnly: boolean;
  working: boolean;
  restore: (zip: File, digest: string) => Promise<void>;
  clearFailure: () => void;
}) {
  const [zip, chooseZip] = useState<File | null>(null);
  const [digest, enterDigest] = useState("");
  const [reading, setReading] = useState(false);
  const [error, setError] = useState("");
  const idFile = useRef<HTMLInputElement>(null);

  async function loadId(file: File) {
    clearFailure();
    enterDigest("");
    setError("");
    setReading(true);
    try {
      const value =
        file.size <= 128 ? (await file.text()).trim().toLowerCase() : "";
      if (validId.test(value)) enterDigest(value);
      else setError("Choose the saved ID text file or paste the 64-character ID.");
    } catch {
      setError("Couldn’t read the ID file. Paste the ID instead.");
    } finally {
      setReading(false);
    }
  }

  const submit = (
    <Action
      className={archiveOnly ? "outline" : "primary"}
      disabled={working || reading || !zip || !validId.test(digest)}
      onClick={() => zip && restore(zip, digest)}
    >
      Verify and restore
    </Action>
  );
  return (
    <>
      <div className={archiveOnly ? "backup-dates" : "import-fields"}>
        <label>
          Backup ZIP
          <input
            disabled={working}
            type="file"
            accept=".zip"
            onChange={(e) => {
              clearFailure();
              chooseZip(e.target.files?.[0] || null);
            }}
          />
        </label>
        <div className="restore-key">
          <label>
            Capture ID
            <input
              disabled={working || reading}
              value={digest}
              placeholder="Paste your ID"
              onChange={(e) => {
                clearFailure();
                setError("");
                enterDigest(e.target.value.trim().toLowerCase());
              }}
            />
          </label>
          <input
            ref={idFile}
            type="file"
            aria-label="Saved ID file"
            accept=".txt"
            style={{ display: "none" }}
            disabled={working || reading}
            onChange={(e) => {
              const file = e.currentTarget.files?.[0];
              e.currentTarget.value = "";
              if (file) void loadId(file);
            }}
          />
          <Action
            className="outline"
            disabled={working || reading}
            onClick={() => idFile.current?.click()}
          >
            Choose ID file
          </Action>
        </div>
        {archiveOnly && submit}
      </div>
      {error && <p role="alert">{error}</p>}
      {digest && !validId.test(digest) && (
        <p role="alert">Enter all 64 characters of the saved capture ID.</p>
      )}
      {!archiveOnly && <div className="import-footer">{submit}</div>}
    </>
  );
}
