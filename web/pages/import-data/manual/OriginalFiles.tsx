import { importFile } from "../../../shared/api";

type Original = { name: string; bytes: number; sha256: string };

export function OriginalFiles({
  capture,
  originals,
}: {
  capture: string;
  originals: Original[];
}) {
  if (!originals.length) return null;
  const groups = [
    ["PDFs and images", /\.(pdf|jpe?g|png|tiff?|webp|heic)$/i],
    ["Spreadsheets and ZIPs", /\.(csv|xlsx?|zip)$/i],
  ] as const;
  const categories = [
    ...groups.map(([label, pattern]) => ({
      label,
      files: originals.filter((f) => pattern.test(f.name)),
    })),
    {
      label: "Other originals",
      files: originals.filter(
        (f) => !groups.some(([, pattern]) => pattern.test(f.name)),
      ),
    },
  ];
  return (
    <details className="backup-summary">
      <summary>Download original files ({originals.length})</summary>
      {categories.map(
        ({ label, files }) =>
          files.length > 0 && (
            <div key={label}>
              <strong>
                {label} ({files.length})
              </strong>
              <ul>
                {files.map((f) => (
                  <li key={f.sha256}>
                    <a
                      download
                      href={
                        importFile("originals", capture, f.sha256)
                      }
                    >
                      {f.name}
                    </a>
                    {" · "}
                    {f.bytes.toLocaleString()} bytes · {f.sha256.slice(0, 10)}
                  </li>
                ))}
              </ul>
            </div>
          ),
      )}
      <p>Unrecognized formats download with a .bin suffix.</p>
    </details>
  );
}
