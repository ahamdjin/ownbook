import { InlineAction, Action, Picker, TextField, InputGroup } from "../../ui";
import { importGuide, openSupport } from "../../shared/support";
import { importFile, restoreBackup } from "../../shared/api";
import { checkSummary } from "./format";
import { XeroConnection } from "./xero";
import { usd } from "../../format";
import { BackupProgress } from "./connection/BackupProgress";
import { ReportDates } from "./connection";
import { RestoreBackup } from "./restore";
import { Start, recentView, type Stage } from "./start";
import { IconArrowLeft, IconBook, IconArrowUpRight } from "twenty-ui/icon";
import "./start/style.css";
import { ExportFiles, FileSteps } from "./manual";
import { FileReview } from "./manual/FileReview";
import { CatalogImport } from "./catalog";
import { WorkforceReview } from "../../preservation/Workforce";
import { useEffect, useRef, useState } from "react";
import {
  AdditionalExports,
  coverageReason,
} from "../../preservation/AdditionalExports";
import { OpeningStock } from "../../preservation/OpeningStock";
import { BalanceProof } from "../../preservation/BalanceProof";
import { ArchiveLinks } from "../../preservation/ArchiveLinks";
import { RecentChanges } from "../../preservation/RecentChanges";
import { ArchiveFields, RecoveryId } from "../../preservation/ArchiveFields";
import {
  IconCheck,
  IconAlertTriangle,
  IconDownload,
  IconChevronLeft,
  IconChevronRight,
  IconSearch,
} from "twenty-ui/icon";

import { Row, format } from "./format";
import { Original, originalAmount } from "./records";
import { TransactionCheck } from "./transactions";
import { CompanyCategories } from "./categories";
import { SourceFiles } from "./files";
import { AgingCheck } from "./aging";
function CaptureNotes({ row }: { row: Row }) {
  const errors: Row[] = row.errors || [];
  const warnings: Row[] = row.warnings || [];
  const notes = [...errors, ...warnings].map((e, i) => {
    const period =
      e.start && e.end
        ? e.start === e.end
          ? e.start
          : e.start + " – " + e.end
        : "";
    const location =
      period ||
      (e.position
        ? "Starting at record " + format(e.position)
        : e.id
          ? "ID " + e.id
          : "");
    return (
      <div key={i}>
        <small>
          {location && <strong>{location} · </strong>}
          {coverageReason(e.reason)}
        </small>
      </div>
    );
  });
  if (notes.length < 3) return <>{notes}</>;
  return (
    <details>
      <summary>
        {errors.length ? errors.length + " to review · " : ""}
        {notes.length} details
      </summary>
      {notes}
    </details>
  );
}

const savingBackup = "Saving records and files…";

export function ImportData({
  api,
  open,
  list,
  company,
  reload,
  bookId,
  switchBook,
  workspaceProgress,
  busy,
  book,
  saveAux,
  archiveOnly = false,
}: any) {
  const [stage, setStage] = useState<Stage>(archiveOnly ? "review" : "start");
  const [historyView, setHistoryView] = useState(recentView);
  const [openedDetails, showDetails] = useState(false);
  const [notice, announce] = useState("");
  const [serial, refresh] = useState(0);
  const [ready, connect] = useState<boolean | null>(null);
  const [environment, setEnvironment] = useState("sandbox");
  const [companyHint, setCompanyHint] = useState("");
  const [connectionError, setConnectionError] = useState(false);
  const [pending, setPending] = useState<Row[]>([]);
  const [working, task] = useState("");
  const [from, start] = useState(new Date().getFullYear() + "-01-01");
  const [through, end] = useState(() => {
    const now = new Date();
    return [
      now.getFullYear(),
      String(now.getMonth() + 1).padStart(2, "0"),
      String(now.getDate()).padStart(2, "0"),
    ].join("-");
  });
  const catalogVersion = useRef(0);
  const [catalog, update] = useState<Row[]>([]);
  const [token, pick] = useState("");
  const [file, setFile] = useState("");
  const [term, search] = useState("");
  const [page, go] = useState(0);
  const [record, focusRecord] = useState(0);
  const [data, set] = useState<Row>(null);
  const [error, fail] = useState("");
  const [loading, wait] = useState(true);
  useEffect(() => {
    let active = true;
    api("/imports/interrupted")
      .then((rows) => {
        if (active) setPending(rows);
      })
      .catch((e) => {
        if (active) fail(e.message);
      });
    api("/imports/connection")
      .then((x) => {
        if (active) {
          connect(x.ready);
          setEnvironment(x.environment);
          setCompanyHint(x.companyHint || "");
        }
      })
      .catch(() => {
        if (active) setConnectionError(true);
      });
    const version = ++catalogVersion.current;
    api("/imports/catalog")
      .then((rows) => {
        if (!active || version !== catalogVersion.current) return;
        update(rows);
        if (!archiveOnly) {
          wait(false);
          return;
        }
        const activeSource = list.sources.find(
          (x) => x.snapshot === company.source,
        );
        pick(
          (activeSource && rows.find((x) => x.source === activeSource.id))
            ?.id ??
            rows.find((x) => !x.demo)?.id ??
            rows[0]?.id ??
            "",
        );
        wait(false);
      })
      .catch((e) => {
        if (active && version === catalogVersion.current) {
          fail(e.message);
          wait(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    if (!token) return;
    let active = true;
    wait(true);
    const timer = setTimeout(
      () =>
        api(
          "/imports/review/" +
            token +
            "?" +
            new URLSearchParams({
              file,
              search: term,
              page: String(page),
              record: String(record),
            }),
        )
          .then((result) => {
            if (active) set(result);
          })
          .catch((e) => {
            if (active) {
              set(null);
              fail(e.message);
            }
          })
          .finally(() => {
            if (active) wait(false);
          }),
      term ? 180 : 0,
    );
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [token, file, page, term, serial, record]);
  useEffect(() => {
    if (archiveOnly) return;
    const host = document.querySelector<HTMLElement>(".import-review.guided");
    if (host) {
      host.closest("main")?.scrollTo(0, 0);
      if (document.hasFocus()) host.focus({ preventScroll: true });
    }
  }, [stage, token, archiveOnly]);
  const current = catalog.find((c) => c.id === token);
  const xero = current?.provider === "Xero";
  const selected =
    current?.source && list.sources.find((s) => s.id === current.source);
  const matches: Row[] = current?.workspaces || [];
  const linked =
    matches.find((x) => x.id === bookId && x.exact) ||
    matches.find((x) => x.exact) ||
    matches[0];
  const category = data?.files.find((c) => c.file === data.file);
  function selectFile(name: string) {
    focusRecord(0);
    setFile(name);
    search("");
    go(0);
  }
  function inspect(name: string, index: number) {
    selectFile(name);
    focusRecord(index);
    showDetails(true);
    requestAnimationFrame(() => {
      const preview = document.querySelector<HTMLElement>(
        ".import-review .originals",
      );
      preview?.focus({ preventScroll: true });
      preview?.scrollIntoView({ block: "start" });
    });
  }
  const receipt = data?.receipt;
  const coverage: Row[] = receipt?.coverage || [];
  const expectedFiles = receipt?.documentIndex?.filter(
    (r: Row) => r.state !== "note",
  );
  const needsReview = (x: Row) => x.state !== "saved" || x.warnings?.length > 0;
  const issues = coverage.filter(needsReview);
  const saved = (kind: string) =>
    coverage.filter((x) => x.kind === kind && x.state === "saved").length;
  function navigate(next: Stage, id?: string) {
    fail("");
    announce("");
    showDetails(false);
    if (id) {
      set(null);
      selectFile("");
      pick(id);
      wait(true);
    }
    if (next === "start") {
      pick("");
      set(null);
      selectFile("");
      wait(false);
    }
    setStage(next);
  }
  async function reviewSaved(id: string) {
    // A slow initial catalog request must never replace the just-saved entry.
    ++catalogVersion.current;
    try {
      const rows: Row[] = await api("/imports/catalog");
      if (!rows.some((row) => row.id === id)) throw new Error();
      update(rows);
    } catch {
      wait(false);
      throw new Error(
        "Backup saved. Reload Import data and open Recent imports to review it.",
      );
    }
    navigate("review", id);
    refresh((x) => x + 1);
  }
  async function saveExportFiles(payload: Row) {
    const isXero = stage === "xero" || (stage === "more" && xero);
    task(
      payload.tenantId
        ? "Reading Xero records. Keep this page open…"
        : payload.storageOnly ? "Saving original files…" : "Reading reports and preserving original files…",
    );
    announce("");
    fail("");
    try {
      const result = await api(
        payload.revisionOf ? "/imports/revise" : isXero
          ? payload.tenantId
            ? "/imports/xero-backup"
            : "/imports/xero-files"
          : "/imports/quickbooks-files",
        payload,
      );
      await reviewSaved(result.id);
      announce(
        result.id === token
          ? "Those files are already in this backup. No changes were made."
          : payload.replaceOriginal || payload.revisionOf
            ? "Correction saved in a new backup. Your previous version is still available."
            : "",
      );
    } finally {
      task("");
    }
  }
  async function saveExports(files: Row[]) {
    task("Saving a separate backup…");
    announce("");
    fail("");
    try {
      const result = await api("/imports/supplements/" + token, {
        files,
        capture: receipt.capture,
      });
      if (!result.added) {
        announce("These files are already saved in the selected categories.");
        return;
      }
      await reviewSaved(result.id);
      announce(
        "Saved " +
          result.added +
          (result.added === 1 ? " new file." : " new files.") +
          " Download this ZIP and save its new capture ID separately. Your earlier backup is unchanged.",
      );
    } finally {
      task("");
    }
  }
  async function restore(zip: File, digest: string) {
    if (!zip || !/^[0-9a-f]{64}$/.test(digest)) return;
    task("Verifying backup…");
    fail("");
    announce("");
    try {
      const result = await restoreBackup(digest, zip);
      await reviewSaved(result.id);
      announce("Backup verified and saved. Your current book is unchanged.");
    } catch (e: any) {
      fail(e.message);
    } finally {
      task("");
    }
  }
  async function recover(runId?: string) {
    task(
      runId
        ? "Checking saved data…"
        : "Checking source versions and retrying missing files…",
    );
    fail("");
    announce("");
    try {
      const result = await api(
        runId ? "/imports/recover/" + runId : "/imports/retry-files/" + token,
        {},
      );
      await reviewSaved(result.id);
      const added = result.documents.saved - (receipt?.documents?.saved ?? 0);
      announce(
        runId
          ? "Recovered a local archive. Your current book is unchanged."
          : added > 0
            ? "Recovered " +
              format(added) +
              (added === 1 ? " file." : " files.") +
              " The original backup is unchanged."
            : "No additional files were available. Check the file list for details.",
      );
    } catch (e: any) {
      fail(e.message);
    } finally {
      task("");
      api("/imports/interrupted")
        .then(setPending)
        .catch((e) => fail(e.message));
    }
  }
  async function run(verify: boolean) {
    announce("");
    fail("");
    task(
      verify
        ? "Checking balances and reopening a test workspace…"
        : savingBackup,
    );
    try {
      if (verify) {
        const result = await api("/imports/verify/" + token, {});
        if (result.workingBookVerified)
          announce(
            xero && !result.trialVerified
              ? "The test workspace matched the exported journals and open documents. Compare closing balances with Xero before switching."
              : "Account and document balances matched after reopening the temporary workspace.",
          );
        await reload();
        update(await api("/imports/catalog"));
        refresh((x) => x + 1);
      } else {
        const result = await api("/imports/backup", {
          from,
          through,
          environment,
        });
        await reviewSaved(result.id);
      }
    } catch (e: any) {
      fail(e.message);
      if (verify) {
        api("/imports/catalog")
          .then(update)
          .catch(() => {});
        refresh((x) => x + 1);
      } else
        api("/imports/interrupted")
          .then(setPending)
          .catch(() => {});
    } finally {
      task("");
    }
  }
  const manualIssue = receipt?.fileReview?.blocked;
  const paymentReview: Row[] = receipt?.fileReview?.pending || [];
  const reportKinds = new Set(
    receipt?.fileReview?.reports?.map((row: Row) => row.kind),
  );
  const closingReports =
    current?.provider !== "Xero" &&
    reportKinds.has("GeneralLedger") &&
    reportKinds.has("TrialBalance")
      ? [
          !reportKinds.has("OpenInvoices") &&
            paymentReview.some((r) => r.kind === "Invoice") &&
            "Open Invoices",
          !reportKinds.has("UnpaidBills") &&
            paymentReview.some((r) => r.kind === "Bill") &&
            "Unpaid Bills",
        ]
          .filter(Boolean)
          .join(" and ")
      : "";
  const linkedIssue =
    receipt?.recentChanges?.blocksImport || receipt?.recordLinks?.blocksImport;
  const gaps = coverage.filter((r) => r.state !== "saved");
  const warningCount = issues.length - gaps.length;
  const missingDocs = receipt?.documentErrors?.length || 0;
  const reviewTitle = receipt?.fileReview?.storageOnly ? "Originals saved" : current?.verificationBlocker
    ? "Backup saved with missing records"
    : manualIssue
      ? receipt?.fileReview?.pending?.length
        ? "Match your payments"
        : "A report needs attention"
      : linkedIssue
        ? "Review unresolved records"
        : selected
          ? linked
            ? linked.exact
              ? "Workspace found"
              : "This company has a different backup in use"
            : issues.length || missingDocs
              ? "Review coverage before creating a workspace"
              : receipt?.fileReview?.manual
                ? checkSummary(receipt.fileReview)
                : "Your book is ready"
          : current?.canVerify
            ? "Check your balances"
            : "Backup saved";
  const explanation =
    current?.verificationBlocker ||
    (manualIssue
      ? receipt?.fileReview?.pending?.length
        ? closingReports
          ? `Add ${closingReports} for the same closing date to reconcile balances, or match the payments below.`
          : "Your export didn’t include payment links. Confirm which invoices or bills were paid."
        : manualIssue
      : linkedIssue
        ? "Open Records, reports and detailed checks to review links and recent changes."
        : selected
          ? linked
            ? linked.exact
              ? "Open the existing workspace or create a separate copy."
              : "Create a separate copy to use these balances. Opening the existing workspace keeps its current data."
            : xero && !current?.trialVerified
              ? "Check these amounts against Xero. No independent trial balance was verified."
              : receipt?.fileReview?.manual
                ? "Review any unmatched records below. Creating a workspace leaves your current book unchanged."
                : "Review the totals, then create a workspace. Your current book stays unchanged."
          : current?.canVerify
            ? xero
              ? "We’ll reopen a temporary book and check its journal against the saved activity."
              : "We’ll reopen a temporary book and compare its balances with the source."
            : "This backup is available for download. It cannot create a working book yet.");
  const downloads = (
    <>
      {token && (data || error) && (
        <a
          className="backup-download"
          download
          href={importFile("download", token)}
        >
          Download backup ZIP
        </a>
      )}
      {token && receipt?.capture && token.endsWith(receipt.capture) && (
        <a
          className="backup-download"
          download={"capture-" + receipt.capture.slice(-8) + ".txt"}
          href={
            "data:text/plain;charset=utf-8," +
            encodeURIComponent(receipt.capture)
          }
        >
          Download ID file
        </a>
      )}
    </>
  );
  const restoreControls = (
    <RestoreBackup
      archiveOnly={archiveOnly}
      working={!!working}
      restore={restore}
      clearFailure={() => fail("")}
    />
  );
  const dateControls = (
    <ReportDates
      archiveOnly={archiveOnly}
      working={!!working}
      from={from}
      through={through}
      start={start}
      end={end}
      save={() => run(false)}
    />
  );
  const guide = importGuide(stage, !!error, xero);
  const help = (
    <div className="import-help">
      <Action className="link" onClick={() => openSupport(guide)}>
        <IconBook /> {guide === "troubleshooting" ? "Import help" : guide === "review" ? "Check your balances" : "Setup guide"}
      </Action>
      <Action className="link" onClick={() => openSupport("report")}>
        Report a problem <IconArrowUpRight />
      </Action>
    </div>
  );
  const feedback = (
    <>
      {notice && <p role="status">{notice}</p>}
      {working === savingBackup ? (
        <BackupProgress api={api} />
      ) : (
        working && <p role="status">{working}</p>
      )}
      {error && <div role="alert">{error}</div>}
      {error && current && !data && (
        <p>
          If this preview failed, try downloading the original files. The
          download will stop if stored files are damaged.
        </p>
      )}
    </>
  );
  const recovery = (
    <>
      {pending.map((run) => (
        <div key={run.id} className="between recovery-row">
          <div>
            <strong>
              Interrupted QuickBooks backup · {run.period.join(" – ")}
            </strong>
            <p>
              Started {run.started} UTC · {format(run.responses)} responses ·{" "}
              {format(run.savedFiles)} files saved
            </p>
            <p>
              {run.recordsFinished
                ? "Recover the archive offline, then retry missing files from the same sandbox."
                : "Record capture stopped early. Save what was received and start a new backup before importing."}
            </p>
          </div>
          <Action
            className="outline"
            disabled={!!working || loading}
            onClick={() => recover(run.id)}
          >
            Recover archive
          </Action>
        </div>
      ))}
    </>
  );
  const back = (
    <Action
      className="import-back"
      disabled={!!working || busy}
      onClick={() => navigate(stage === "more" ? "review" : "start")}
    >
      <IconArrowLeft size={15} />
      {stage === "more" ? "Back to review" : "Import data"}
    </Action>
  );
  if (!archiveOnly && stage !== "review")
    return (
      <section
        className="import-review guided"
        tabIndex={-1}
        aria-label="Import data"
      >
        {stage === "start" ? (
          <>
            <Start
              catalog={catalog}
              loading={loading}
              ready={ready}
              environment={environment}
              hint={companyHint}
              connectionError={connectionError}
              bookName={book ? company.name : undefined}
              history={historyView}
              setHistory={setHistoryView}
              choose={navigate}
              review={(id) => navigate("review", id)}
            />
            {recovery}
          </>
        ) : (
          back
        )}
        {stage === "connected" && (
          <>
            <div className="import-heading">
              <h2>QuickBooks Online</h2>
              <p>
                {ready
                  ? "Save a local copy, then review the data before creating a workspace."
                  : "A QuickBooks connection is required for automatic imports."}
              </p>
            </div>
            {ready ? (
              <>
                <div className="import-next">
                  <strong>
                    {environment === "sandbox"
                      ? "Intuit sandbox"
                      : "QuickBooks company"}
                    {companyHint && " · ID ending in " + companyHint}
                  </strong>
                  <p>
                    {environment === "sandbox"
                      ? "This connection contains test data."
                      : "Confirm this is the right company before continuing."}{" "}
                    Switching workspaces does not change the connected company.
                  </p>
                </div>
                <h3>Report dates</h3>
                <p>
                  Earlier activity helps verify opening balances. Later records
                  stay in the backup.
                </p>
                {dateControls}
              </>
            ) : (
              <>
                <p>
                  {connectionError
                    ? "Couldn’t check the connection. You can still import files."
                    : ready === null
                      ? "Checking QuickBooks connection…"
                      : "No company is connected. Use the ZIP, Excel or CSV files you exported from QuickBooks."}
                </p>
                <Action className="outline" onClick={() => navigate("files")}>
                  Import QuickBooks files
                </Action>
              </>
            )}
          </>
        )}
        {stage === "xero" && (
          <ExportFiles
            xero
            busy={busy || !!working}
            save={saveExportFiles}
            connection={
              <XeroConnection
                api={api}
                save={saveExportFiles}
                busy={busy || !!working}
              />
            }
          />
        )}
        {stage === "files" && (
          <ExportFiles busy={busy || !!working} save={saveExportFiles} />
        )}
        {stage === "more" && current && receipt && (
          <ExportFiles
            xero={xero}
            key={token}
            current={current}
            receipt={receipt}
            busy={busy || !!working || loading}
            save={saveExportFiles}
          />
        )}
        {stage === "restore" && (
          <>
            <div className="import-heading">
              <h2>Restore a backup ZIP</h2>
              <p>
                Select your OwnBook ZIP and the ID file you saved with it. You can also paste the 64-character capture ID.
              </p>
            </div>
            {restoreControls}
            <div className="restore-alternative">
            <span>Have a QuickBooks export instead?</span>
            <Action
              className="link"
              disabled={busy || !!working}
              onClick={() => navigate("files")}
            >
              Import QuickBooks files
            </Action>
            </div>
          </>
        )}
        {stage === "catalog" && (
          <CatalogImport {...{ book, bookId, api, saveAux, busy }} standalone />
        )}
        {feedback}
        {help}
      </section>
    );
  return (
    <section
      key={token}
      tabIndex={-1}
      className={
        archiveOnly ? "import-review" : "import-review guided reviewing"
      }
    >
      {archiveOnly ? (
        <>
          {ready ? (
            <details className="backup-summary" open={archiveOnly && !current}>
              <summary>New QuickBooks {environment} backup</summary>
              <p>
                This saves a backup of the connected {environment} company
                {companyHint && " ending in " + companyHint}. Switching
                workspaces does not change the connection. Your open book stays
                unchanged.
              </p>
              <p>
                Choose the report period. Earlier activity is included to verify
                opening balances. Later records stay in the archive.
              </p>
              {dateControls}
            </details>
          ) : (
            <p>
              {xero
                ? "Xero imports use a local XeroTrust export."
                : connectionError
                  ? "Couldn’t check the QuickBooks connection. Saved backups remain available offline."
                  : ready === null
                    ? "Checking QuickBooks connection…"
                    : "QuickBooks disconnected. Import files or restore a saved backup offline."}
            </p>
          )}
          <details
            className="backup-summary restore-archive"
            open={archiveOnly && !current && !ready}
          >
            <summary>Restore a backup ZIP</summary>
            <p>
              Choose a QuickBooks or Xero OwnBook ZIP and enter the
              capture ID or select its saved ID file. Restoring adds a local
              archive without replacing a book.
            </p>
            {restoreControls}
          </details>

          <div className="between">
            <h2>Saved backups</h2>
            {catalog.length > 1 && (
              <Picker
                aria-label="Archive"
                disabled={!!working}
                value={token}
                onChange={(e) => {
                  set(null);
                  fail("");
                  announce("");
                  pick(e.target.value);
                  selectFile("");
                }}
              >
                {catalog.map((c) => (
                  <option value={c.id} key={c.id}>
                    {c.provider} · {c.name} · {c.demo ? "Sample" : c.captured} ·{" "}
                    {c.id.slice(-8)}
                  </option>
                ))}
              </Picker>
            )}
            {downloads}
          </div>
          {recovery}
        </>
      ) : (
        <>
          {back}
          {(current?.fileImport || current?.xeroUpload) && (
            <FileSteps xero={xero} step="review" />
          )}
          <div className="import-heading">
            <h2>{current?.name || "Review import"}</h2>
            <p>
              {current?.fileImport
                ? "QuickBooks file import"
                : current?.xeroUpload
                  ? "Xero file import"
                  : current?.provider}
              {data?.period?.some(Boolean) &&
                " · " + data.period.filter(Boolean).join(" – ")}
              {current && (
                <span className="capture-number">
                  {" "}
                  · Backup {token.slice(-8)}
                </span>
              )}
            </p>
          </div>
          {current && data && (
            <div className="import-next">
              <div className="between">
                <div>
                  <strong className="review-title">{reviewTitle}</strong>
                  <p
                    role={
                      current?.verificationBlocker
                        ? "alert"
                        : manualIssue
                          ? "status"
                          : undefined
                    }
                  >
                    {selected && receipt?.fileReview?.manual && !linked && !linkedIssue &&
                      !manualIssue && !current?.verificationBlocker && !archiveOnly &&
                      (issues.length > 0 || missingDocs > 0) && (
                        <><strong>{checkSummary(receipt.fileReview)}</strong>. </>
                      )}
                    {explanation}
                  </p>
                </div>
                {!archiveOnly && current?.canVerify && !selected && data && (
                  <Action
                    className="primary"
                    disabled={!!working || loading || linkedIssue}
                    onClick={() => run(true)}
                  >
                    Verify for import
                  </Action>
                )}
                {selected &&
                  data &&
                  !loading &&
                  !working &&
                  !linked &&
                  !data.missing.length &&
                  (selected.snapshot === company.source ? (
                    <span>Current book</span>
                  ) : (
                    <Action
                      className="primary"
                      onClick={() =>
                        open("create", {
                          source: selected.id,
                          name: selected.name,
                        })
                      }
                    >
                      Create workspace from import
                    </Action>
                  ))}

                {manualIssue && !receipt?.fileReview?.storageOnly && (!paymentReview.length || closingReports) && (
                  <Action
                    className="primary"
                    disabled={!!working || loading}
                    onClick={() => navigate("more")}
                  >
                    Add missing files
                  </Action>
                )}
              </div>
              {selected && current.outstandingCents && (
                <div
                  className="review-balances"
                  role="group"
                  aria-label="Balances at import"
                >
                  <div>
                    Unpaid invoices{" "}
                    <strong>{usd(current.outstandingCents.Invoice)}</strong>
                  </div>
                  <div>
                    Unpaid bills{" "}
                    <strong>{usd(current.outstandingCents.Bill)}</strong>
                  </div>
                </div>
              )}
              {(issues.length > 0 || missingDocs > 0) && (
                <div className="coverage-notice coverage-warning">
                  <IconAlertTriangle size={16} />
                  <span>
                    {[
                      gaps.length &&
                        `${gaps.length} ${gaps.length === 1 ? "category" : "categories"} unavailable`,
                      warningCount && `${warningCount} with warnings`,
                      missingDocs &&
                        `${missingDocs} missing ${missingDocs === 1 ? "file" : "files"}`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                    .{" "}
                    {gaps
                      .slice(0, 5)
                      .map((r) =>
                        r.name === "LinkedRecords"
                          ? "Linked records"
                          : r.label || r.name,
                      )
                      .join(", ")}
                  </span>
                </div>
              )}
            </div>
          )}
          {!archiveOnly &&
            linked &&
            selected &&
            data &&
            !working &&
            !loading && (
              <div className="import-binding">
                <div>
                  <strong>{linked.name}</strong>
                  {workspaceProgress && <p role="status">{workspaceProgress}</p>}
                  <p>
                    {linked.exact
                      ? "This backup was used to create this workspace."
                      : "This workspace was created from a different backup."}
                  </p>
                  {matches
                    .filter((row) => row.id !== linked.id)
                    .map((row) => (
                      <Action
                        key={row.id}
                        className="link"
                        disabled={busy || row.id === bookId}
                        onClick={() => switchBook(row.id)}
                      >
                        {row.name}
                      </Action>
                    ))}
                </div>
                <div className="workspace-actions">
                  {linked.id === bookId ? (
                    <span>Current workspace</span>
                  ) : (
                    <Action
                      className="primary"
                      disabled={busy}
                      onClick={() => switchBook(linked.id)}
                    >
                      Open workspace
                    </Action>
                  )}
                  {!data.missing.length && (
                    <Action
                      className="outline"
                      disabled={busy}
                      onClick={() =>
                        open("create", {
                          source: selected.id,
                          name: selected.name.slice(0, 43) + " (copy)",
                        })
                      }
                    >
                      Create separate copy
                    </Action>
                  )}
                </div>
              </div>
            )}
          {(data || error) && token && (
            <div className="review-downloads">
              <div className="backup-tools">
                <IconDownload size={16} />
                {downloads}
                {(current?.fileImport || current?.xeroUpload || current?.canAddExports) &&
                  receipt &&
                  (!manualIssue ||
                    (paymentReview.length > 0 && !closingReports)) && (
                    <Action
                      className="outline"
                      disabled={loading || !!working}
                      onClick={() => navigate("more")}
                    >
                      Add files to backup
                    </Action>
                  )}
              </div>
              {receipt?.capture && (
                <p>
                  Keep the ZIP intact and store the ID separately. You’ll need
                  both to restore this backup.
                </p>
              )}
            </div>
          )}
        </>
      )}
      {feedback}
      {!archiveOnly && current && receipt?.fileReview && (
        <FileReview
          api={api}
          verified={Boolean(selected)}
          key={token}
          current={current}
          receipt={receipt}
          busy={!!working || loading || busy}
          save={saveExportFiles}
        />
      )}
      {loading && !data && <p>Checking original files…</p>}
      {!loading && !error && !current && !pending.length && (
        <p>No backups saved here yet.</p>
      )}
      {current && data && (
        <>
          {archiveOnly && (
            <div className="import-title">
              <b>{current.name}</b>
              {current.demo && <span className="sample">Sample data</span>}
              <span>{data.period.filter(Boolean).join(" – ")}</span>
            </div>
          )}
          <div className="import-meta">
            <span>
              <IconCheck size={14} />
              {format(receipt.verifiedFiles ?? data.files.length)} archive files
              verified
            </span>
            {archiveOnly ? (
              <span>Saved locally</span>
            ) : selected ? (
              <>
                <span>{format(current.count)} transactions</span>
                <span>{format(current.lines)} journal lines</span>
              </>
            ) : (
              <span>{xero ? "Xero source records" : "Saved locally"}</span>
            )}
          </div>
          {receipt && (
            <>
              {(!receipt.fileReview?.manual || archiveOnly) && <div className="backup-stats">
                <div>
                  <span>Record categories saved</span>
                  <strong>
                    {saved("entity")} of{" "}
                    {coverage.filter((x) => x.kind === "entity").length}
                  </strong>
                </div>
                {current.fileImport || current.xeroUpload ? (
                  <div>
                    <span>Reports and files</span>
                    <strong>{receipt.fileReview.reports.length} saved</strong>
                  </div>
                ) : (
                  !xero && (
                    <div>
                      <span>Report categories saved</span>
                      <strong>
                        {saved("report")} of{" "}
                        {coverage.filter((x) => x.kind === "report").length}
                      </strong>
                    </div>
                  )
                )}
                {current.fileImport || current.xeroUpload ? (
                  <div>
                    <span>Archive only</span>
                    <strong>
                      {
                        receipt.fileReview.reports.filter(
                          (r: Row) => r.kind === "Archive only",
                        ).length
                      }{" "}
                      files or sheets
                    </strong>
                  </div>
                ) : (
                  <div>
                    <span>Attachments and PDFs</span>
                    <strong>
                      {receipt.full
                        ? format(
                            expectedFiles.filter(
                              (r: Row) => r.state === "saved",
                            ).length,
                          ) +
                          " of " +
                          format(expectedFiles.length) +
                          " saved"
                        : "Not requested"}
                    </strong>
                  </div>
                )}
                {archiveOnly ? (
                  <div>
                    <span>Saved records</span>
                    <strong>
                      {format(
                        coverage
                          .filter((x) => x.kind === "entity")
                          .reduce((n, x) => n + (x.count || 0), 0),
                      )}
                    </strong>
                  </div>
                ) : (
                  <div>
                    <span>Ledger check</span>
                    <strong>
                      {current.verificationBlocker ||
                      (xero && !current.canVerify && !selected) ||
                      receipt.incompleteRecords
                        ? "Archive only"
                        : current.fileImport && selected
                          ? checkSummary(receipt.fileReview)
                          : current.trialVerified
                            ? "Balances matched"
                            : selected
                              ? "Activity only"
                              : "Unverified"}
                    </strong>
                  </div>
                )}
              </div>}
              {archiveOnly &&
                (issues.length > 0 || receipt.documentErrors.length > 0) && (
                  <p className="coverage-notice">
                    Check backup coverage before relying on this copy.{" "}
                    {issues.length} categories need review and{" "}
                    {receipt.documentErrors.length} files are missing.
                  </p>
                )}
              {archiveOnly && (
                <p>
                  Keep the ZIP intact and store the ID separately. You’ll need
                  both to restore this backup.
                </p>
              )}
              {!xero && (
                <p>
                  To browse offline, extract a copy of the ZIP and open Start
                  here.html.
                </p>
              )}
              {receipt.incompleteRecords && (
                <div role="alert">
                  Some records could not be captured. Download the archive for
                  safekeeping and retry before importing.
                </div>
              )}
              {receipt.verificationWarning && (
                <div role="alert">{receipt.verificationWarning}</div>
              )}
              <RecoveryId key={"id-" + token} id={receipt.capture} />
              {current.canAddExports && receipt.full && (
                <AdditionalExports
                  key={"exports-" + token}
                  receipt={receipt}
                  token={token}
                  busy={!!working || loading}
                  save={saveExports}
                />
              )}
              <details
                className="backup-summary"
                open={archiveOnly || openedDetails}
                onToggle={(e) => showDetails(e.currentTarget.open)}
              >
                <summary>Records, reports and detailed checks</summary>
                {!!receipt.recordLinks?.total && (
                  <ArchiveLinks
                    key={"links-" + token}
                    summary={receipt.recordLinks}
                    token={token}
                    api={api}
                    inspect={inspect}
                  />
                )}
                {receipt.recentChanges && (
                  <RecentChanges
                    key={"changes-" + token}
                    check={receipt.recentChanges}
                    inspect={inspect}
                  />
                )}
                {receipt.customFields && (
                  <ArchiveFields
                    key={"fields-" + token}
                    summary={receipt.customFields}
                    token={token}
                    api={api}
                    inspect={inspect}
                  />
                )}
                {!receipt.incompleteRecords &&
                  ready &&
                  current.canRetryFiles &&
                  receipt.documentErrors.length > 0 && (
                    <div className="between recovery-row">
                      <div>
                        <strong>
                          Missing files ·{" "}
                          {format(receipt.documentErrors.length)}
                        </strong>
                        <p>
                          Save a separate copy with available files from
                          unchanged records. The original backup and book stay
                          intact.
                        </p>
                      </div>
                      <Action
                        className="outline"
                        disabled={!!working || loading}
                        onClick={() => recover()}
                      >
                        Retry missing files
                      </Action>
                    </div>
                  )}
                {receipt.workforce && (
                  <WorkforceReview
                    key={"workforce-" + token}
                    data={receipt.workforce}
                  />
                )}
                {receipt.stockAtClose && (
                  <OpeningStock
                    key={"stock-" + token}
                    stock={receipt.stockAtClose}
                  />
                )}
                {receipt.balanceProof && (
                  <BalanceProof
                    key={"balances-" + token}
                    proof={receipt.balanceProof}
                  />
                )}
                {receipt.transactionIndex && (
                  <TransactionCheck
                    key={"transactions-" + token}
                    index={receipt.transactionIndex}
                    inspect={inspect}
                  />
                )}
                {(receipt.agingConflict || current.aging) && (
                  <AgingCheck
                    key={token + String(!!receipt.agingConflict)}
                    result={receipt.agingConflict || current.aging}
                    blocked={!!receipt.agingConflict}
                  />
                )}
                {current.forms && Object.keys(current.forms).length > 0 && (
                  <details className="backup-summary" open>
                    <summary>Estimates and purchase orders</summary>
                    {!archiveOnly && selected && current.canVerify && (
                      <Action
                        className="link"
                        disabled={
                          !!working ||
                          loading ||
                          receipt?.recentChanges?.blocksImport ||
                          receipt?.recordLinks?.blocksImport
                        }
                        onClick={() => run(true)}
                      >
                        Recheck draft eligibility
                      </Action>
                    )}
                    {Object.entries(current.forms).map(
                      ([kind, group]: [string, Row]) => (
                        <p key={kind}>
                          {kind === "Estimate"
                            ? "Estimates"
                            : "Purchase orders"}{" "}
                          · {group.total} saved · {group.linked} with source
                          links · {group.eligible} eligible for drafts
                        </p>
                      ),
                    )}
                    <p>
                      In the new workspace, open Sales &amp; expenses →
                      Estimates &amp; orders. These originals add no ledger
                      entries.
                    </p>
                  </details>
                )}
                {current.credits && (
                  <details className="backup-summary" open>
                    <summary>Credits applied · ${current.credits.used}</summary>
                    <p>
                      {current.credits.applications} applications ·{" "}
                      {current.credits.creditOnly} without a cash payment
                    </p>
                    <p>
                      Customer credit remaining · $
                      {current.credits.available.CreditMemo} &nbsp; Vendor
                      credit remaining · $
                      {current.credits.available.VendorCredit}
                    </p>
                    {!!current.credits.calculated.length && (
                      <p>
                        QuickBooks omitted the remaining balance for these
                        credit IDs. Check the amounts calculated from linked
                        applications · {current.credits.calculated.join(", ")}
                      </p>
                    )}
                  </details>
                )}
                {archiveOnly ? null : current.history ? (
                  <p>
                    {format(current.history.transactions)} earlier transactions
                    included from {current.history.fromDate}. Opening balances
                    matched as of {current.history.asOf}. No extra opening entry
                    was added.
                  </p>
                ) : (
                  receipt.historyFrom && (
                    <p>
                      Earlier activity starts on {receipt.historyFrom}. Verify
                      the ledger to check opening balances.
                    </p>
                  )
                )}
                {current.deposits && (
                  <details className="backup-summary">
                    <summary>
                      Deposits · {format(current.deposits.count)} matched ·{" "}
                      {format(current.deposits.linked)} linked transactions
                    </summary>
                    <p>
                      Net deposits{" "}
                      {originalAmount({
                        Total: current.deposits.net,
                        CurrencyCode: "USD",
                      })}{" "}
                      after{" "}
                      {originalAmount({
                        Total: current.deposits.deductions,
                        CurrencyCode: "USD",
                      })}{" "}
                      in deductions. Open a deposit in Sales &amp; expenses to
                      see its linked transactions and adjustments.
                    </p>
                  </details>
                )}
                {current.inventory && (
                  <details className="backup-summary" open>
                    <summary>
                      Inventory value ·{" "}
                      {Object.keys(current.inventory.movements).length}{" "}
                      movements · {Object.keys(current.inventory.sales).length}{" "}
                      sales or returns
                    </summary>
                    <p>
                      Inventory costs are included in the ledger and excluded
                      from customer totals.{" "}
                      {receipt.stockAtClose?.rows?.length
                        ? "Opening inventory shows quantities at import. Later transactions do not update those quantities."
                        : "No verified opening quantities are available for this book."}
                    </p>
                    {Object.entries(current.inventory.movements).map(
                      ([id, row]: [string, Row]) => (
                        <p key={id}>
                          {row.reportOnly
                            ? "Starting value from reports"
                            : "Inventory adjustment"}{" "}
                          · ID {id} · {row.date} ·{" "}
                          {Number(row.change).toLocaleString("en-US", {
                            style: "currency",
                            currency: "USD",
                          })}
                        </p>
                      ),
                    )}
                  </details>
                )}
                {!!current.nonposting?.length && (
                  <details className="backup-summary">
                    <summary>
                      Archived without amounts · {current.nonposting.length}
                    </summary>
                    <p>
                      These report entries have no dollar amounts. They remain
                      in the source reports and have no ledger posting.
                    </p>
                    {current.nonposting.map((row: Row) => (
                      <p key={row.type + row.id}>
                        {row.type} · ID {row.id} · {row.date}
                      </p>
                    ))}
                  </details>
                )}
                {!!current.rollovers?.length && (
                  <p>
                    Prior fiscal year earnings were compared with retained
                    earnings without creating a transfer.
                  </p>
                )}
                <SourceFiles
                  key={"files-" + token}
                  rows={receipt.documentIndex}
                  token={token}
                  inspect={inspect}
                />
                <CompanyCategories
                  key={token}
                  rows={receipt.categories || []}
                  xero={xero}
                  inspect={inspect}
                />
                <details className="backup-summary">
                  <summary>
                    Backup coverage ·{" "}
                    {current.fileImport || current.xeroUpload
                      ? "Uploaded files only"
                      : receipt.full
                        ? issues.length +
                          receipt.documentErrors.length +
                          " to review"
                        : issues.length + " categories outside this export"}
                  </summary>
                  <p>{receipt.scope}</p>
                  {receipt.fileRecovery && (
                    <p>
                      File recovery from backup{" "}
                      <code>{receipt.fileRecovery.parent}</code>
                    </p>
                  )}
                  {receipt.limitations.map((line: string) => (
                    <p key={line}>{line}</p>
                  ))}
                  <p>
                    Keep this ID separately to verify a restored ZIP. Backups
                    contain private, unencrypted data.
                  </p>
                  <code>{receipt.capture}</code>
                  {receipt.documentErrors.map((x: Row, i: number) => (
                    <p key={i}>
                      {x.name} · {x.reason}
                    </p>
                  ))}
                  <div className="coverage-table">
                    <table>
                      <thead>
                        <tr>
                          <th>Category</th>
                          <th>Capture</th>
                          <th>Saved</th>
                          <th>Working book</th>
                        </tr>
                      </thead>
                      <tbody>
                        {[
                          ...issues,
                          ...coverage.filter((x) => !needsReview(x)),
                        ].map((x) => (
                          <tr key={x.name}>
                            <td title={x.name}>{x.label || x.name}</td>
                            <td>
                              {x.state}
                              {x.discoverySummary && (
                                <div>
                                  <small>{x.discoverySummary}</small>
                                </div>
                              )}
                              {x.reportEvidence?.attempts.length > 0 && (
                                <div>
                                  <small>
                                    {x.reportEvidence.selected > 0 &&
                                      `Matched ${x.reportEvidence.matched} of ${x.reportEvidence.selected} saved ${x.reportEvidence.selected === 1 ? "period" : "periods"} · `}
                                    {x.reportEvidence.attempts.length} original{" "}
                                    {x.reportEvidence.attempts.length === 1
                                      ? "response"
                                      : "responses"}{" "}
                                    in ZIP
                                  </small>
                                </div>
                              )}
                              <CaptureNotes row={x} />
                            </td>
                            <td>
                              {x.count == null ? "—" : format(x.count)}
                              {x.sourceCount != null &&
                              x.sourceCount !== x.count
                                ? " of " + format(x.sourceCount)
                                : ""}
                            </td>
                            <td>{x.use}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </details>
              </details>
            </>
          )}
          {data.missing.length > 0 && (
            <div role="alert">
              Missing ledger files · {data.missing.join(", ")}
            </div>
          )}
          <div className="review-grid" hidden={!archiveOnly && !openedDetails}>
            <div
              className="file-list"
              aria-label={xero ? "Xero files" : "QuickBooks files"}
            >
              {data.files.map((f) => (
                <InlineAction
                  key={f.file}
                  aria-pressed={data.file === f.file}
                  onClick={() => selectFile(f.file)}
                >
                  <span>{f.label}</span>
                  <span>{format(f.count)}</span>
                </InlineAction>
              ))}
            </div>
            <div
              className="originals"
              role="region"
              aria-label="Saved records"
              tabIndex={-1}
              aria-busy={loading}
            >
              <div className="between">
                <h3>{category?.label}</h3>
                <InputGroup
                  size="sm"
                  className="record-search"
                  startElement={<IconSearch size={14} />}
                >
                  <TextField
                    type="search"
                    value={term}
                    onChange={(e) => {
                      focusRecord(0);
                      search(e.target.value);
                      go(0);
                    }}
                    placeholder="Search this file"
                    aria-label="Search this file"
                  />
                </InputGroup>
              </div>
              <div className="between file-info">
                <small>{data.file}</small>
                {!!data.record && (
                  <InlineAction
                    className="category-name"
                    onClick={() => selectFile(data.file)}
                  >
                    Record {data.record} · Show all
                  </InlineAction>
                )}
                <small>
                  {loading
                    ? "Searching…"
                    : format(data.total) +
                      (data.total === 1 ? " result" : " results")}
                </small>
              </div>
              {!data.rows.length && (
                <p>
                  {term
                    ? "No records match this search."
                    : coverage.find(
                          (x) =>
                            x.files?.includes(data.file) ||
                            x.file === data.file,
                        )?.state === "unavailable"
                      ? "Coverage is unverified. See Backup coverage for details."
                      : "No records saved in this file."}
                </p>
              )}
              {data.rows.map((raw, i) => (
                <Original
                  key={
                    data.file +
                    ":" +
                    data.record +
                    ":" +
                    page +
                    ":" +
                    term +
                    ":" +
                    i
                  }
                  reveal={data.record}
                  raw={raw}
                  number={data.record || page * 30 + i + 1}
                />
              ))}
              {data.total > 30 && (
                <div className="between">
                  <Action
                    disabled={!page || loading}
                    onClick={() => go(page - 1)}
                  >
                    <IconChevronLeft />
                    Previous
                  </Action>
                  <span>
                    Page {page + 1} of {Math.ceil(data.total / 30)}
                  </span>
                  <Action
                    disabled={(page + 1) * 30 >= data.total || loading}
                    onClick={() => go(page + 1)}
                  >
                    Next
                    <IconChevronRight />
                  </Action>
                </div>
              )}
            </div>
          </div>
        </>
      )}
      {help}
    </section>
  );
}
