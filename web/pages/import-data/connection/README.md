# Connected QuickBooks reports

ReportDates shares date validation and the save action between the Twenty importer and the standalone backup library. The parent owns the report period, checks server configuration and requests the backup. Credentials stay on the server.

[BackupProgress](BackupProgress.tsx) reads committed counts while the capture runs. It stops polling when the request finishes. A failed status request must never repeat the backup request.

---

[OwnBook](https://ownbook1.vercel.app/) · [Import help](https://ownbook1.vercel.app/docs/migration/troubleshooting) · [Report a problem](https://ownbook1.vercel.app/#report)
