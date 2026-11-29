# USB deletion and read-only restoration

## Problem and scope

A BinoX 6 USB-storage transfer copied and verified 28 files, then cleanup reported
`mount point is busy` after verifying the first original. The helper currently
holds that file open after unlink while attempting to remount the source read-only.
Linux can refuse that remount while a removed inode remains open. Deletion may
therefore have occurred without a success acknowledgement or durable receipt.

Keep explicit confirmation, fresh source/NAS checksums, exact device and path
validation, and read-only restoration. Close the original handle before restoring
read-only protection, including exception paths. Do not force a remount or delete
anything automatically. Only acknowledge deletion after protection is restored.

An explicitly retried operation must also handle an original already absent from
a healthy managed USB mount: recheck its NAS backup, report it separately as absent,
and continue. Never call it deleted, add a deletion receipt, or treat an unavailable
mount/parent, permission/I/O error, or missing/changed backup as a successful absence.

## Tickets and observable acceptance

1. Reproduce the open-unlinked-file condition in a regression test, then fix the
   helper handle lifetime. Both normal and fsync-error paths close the file before
   RO restoration. Restore failures still close all source handles and try unmount.
2. Add a strict helper absence response and retry accounting (depends on 1).
   Detect only ENOENT on the final source component, with existing parents and
   revalidated mounted source. Successful helper exit is required. No deletion
   authorization is sent for absence. Reuse NAS-only verification and separate
   missing counters; a reappearing original must pass full verification next time.
3. Review and run helper, protocol, engine, browser and repository checks (depends
   on 1–2). Cover mismatches, cancellation, mount errors, changed identity, missing
   parent, corrupt backups, uncertain deletion followed by retry, and honest counts.

No changes to automatic deletion, file previews, media content serving, original
selection scope, or NAS copies. A real BinoX/Pi test is still needed: simulated
remount errors do not establish hardware support for writable remounts.
