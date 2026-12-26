import { support } from "../../twenty/workspace.json";

// Only open fixed destinations. Never forward a local URL, book ID or import details.
export function openSupport(key: keyof typeof support) {
  window.open(support[key], "_blank", "noopener,noreferrer");
}

export function importGuide(stage: string, error: boolean, xero: boolean) {
  if (error) return "troubleshooting";
  switch (stage) {
    case "files":
    case "connected":
      return "quickbooks";
    case "more":
      return xero ? "xero" : "quickbooks";
    case "restore":
    case "catalog":
    case "review":
    case "xero":
      return stage;
    default:
      return "troubleshooting";
  }
}
