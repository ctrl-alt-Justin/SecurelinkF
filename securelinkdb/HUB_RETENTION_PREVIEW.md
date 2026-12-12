# Hub retention preview

From the `securelinkdb` folder on `feature/pilot-03-hub-retention`, run:

```powershell
python hub_retention_preview.py --demo
```

The demo creates fictional records in a temporary folder. It uses 14 days for media and 30 for incident records as examples, not school policy. Expected incident counts: **1 eligible, 1 retained, 2 protected**. It does not connect to the running hub.

To compare proposed periods against a specifically selected data directory, use `--hub-data <directory> --media-days <days> --record-days <days>`. An optional `--hold-file <file>` accepts a JSON array of incident IDs to preserve in that preview. The output contains counts only, not IDs, transcript text, filenames, or media. Pending cases and requested holds are protected. Shared media is retained if any linked record still needs it; unlinked or suspicious files are marked for review.

This is deliberately **preview only**. It has no deletion switch and does not change the running hub’s existing cleanup. It does not cover the pin queue, archive spool, training records, logs, backups, or external copies. School-approved retention periods and safe deletion across those copies are separate work.
