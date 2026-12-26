# Restore a saved backup

This form collects the original ZIP and its separately saved capture ID. Download the ID file next to the backup ZIP and keep it separately. Choose ID file reads up to 128 bytes locally, checks for a 64-character hexadecimal ID and fills the same field used for pasted IDs. A bad file clears the previous value and blocks submission. Neither the ZIP name nor its contents supply the trusted ID. Leaving the form clears both inputs. The parent submits them to the existing restore endpoint and opens the verified backup. The server checks the manifest and original files before accepting the archive.

---

[OwnBook](https://ownbook1.vercel.app/) · [Restore a backup](https://ownbook1.vercel.app/docs/migration/backups) · [Report a problem](https://ownbook1.vercel.app/#report)
