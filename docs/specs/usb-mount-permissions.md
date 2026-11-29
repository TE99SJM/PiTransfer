# USB mount root permissions

## Problem

The systemd service runs with UMask=0077. Its privileged USB helper creates
`/run/pi-nas-drop-drives` using mkdir(mode=0755), which that inherited mask can
reduce to root-owned 0700. The pidrop process then cannot traverse the parent of
an otherwise correctly mounted FAT/exFAT/NTFS volume. A BinoX 6 exposed as a
whole-device VFAT volume reproduced this failure on the user's Pi.

## Focused change

Create or repair only the managed mount root to its intended 0755 mode, using a
no-follow directory descriptor and checking root ownership first. Apply this
before mounting or using an existing managed mount. Preserve UMask=0077, the
per-volume uid/gid and umask=0077, read-only mount flags, device checks and deletion
verification. Do not recursively chmod, chown, remount or modify source files.

## Work and acceptance

1. Reproduce creation under umask 0077 and fix the mount-root preparation.
2. Test fresh and already-mounted whole-device VFAT paths, repair after restrictive
   creation, refusal of symlinks/non-root-owned roots, unchanged child permissions,
   and unchanged caller umask. Run the repository checks and review the full diff.

Expected: a new or existing valid root becomes 0755 before the pidrop process
receives the mount path. Existing source mounts remain read-only and are not
remounted just to repair their parent. Files and child directories retain their
permissions. Unsafe root paths fail before chmod or device operations.

Hardware confirmation still requires retrying browsing and a small copy from the
BinoX; filesystem simulation alone cannot establish complete device compatibility.
