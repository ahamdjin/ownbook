import { Action } from "../../../ui";
type Props = {
  archiveOnly: boolean;
  working: boolean;
  from: string;
  through: string;
  start: (value: string) => void;
  end: (value: string) => void;
  save: () => void;
};
export function ReportDates({
  archiveOnly,
  working,
  from,
  through,
  start,
  end,
  save,
}: Props) {
  const invalid = !!from && !!through && through < from;
  const submit = (
    <Action
      className="primary"
      disabled={working || !from || !through || invalid}
      onClick={save}
    >
      Save backup
    </Action>
  );
  return (
    <>
      <div className={archiveOnly ? "backup-dates" : "import-fields"}>
        <label>
          From
          <input
            type="date"
            disabled={working}
            value={from}
            onChange={(e) => start(e.target.value)}
          />
        </label>
        <label>
          Through
          <input
            type="date"
            disabled={working}
            value={through}
            onChange={(e) => end(e.target.value)}
          />
        </label>
        {archiveOnly && submit}
      </div>
      {invalid && (
        <p role="alert">Choose an end date on or after the start date.</p>
      )}
      {!archiveOnly && <div className="import-footer">{submit}</div>}
    </>
  );
}
