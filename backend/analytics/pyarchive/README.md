# pyarchive

Safe, streaming archive extraction into a content-addressed output store. zip and tar are read
in-process by the standard library; everything else by the official 7-Zip running in a pure-Python
sandbox. In the pipeline it is the `archive_extraction` enrichment (`cipher extract-archives`, also run
first by `extract-text`); how members become `file` rows, compression and encryption are in
[docs/pipeline.md](../../docs/pipeline.md) §5.

```bash
pyarchive extract some.zip --output-uri ~/data/cipher/output   # or s3://bucket/prefix
uv run pyarchive sandbox                                       # which sandbox layers work here
```

## Engines

| Formats | Engine | Why |
|---|---|---|
| zip, tar (+ gz/bz2/xz, zstd/lz4 with their extras), mbox (split into one `.eml` per message) | Python standard library, in-process | container parsing in memory-safe code; C decoders that release the GIL |
| 7z, rar, iso, cab, msi, wim, arj, lzh, xar, dmg, squashfs; zip members the stdlib can't read (AES, deflate64) | official static 7-Zip `7zz`, sandboxed | fastest, official RAR code; a crash stays inside the sandbox |

No libarchive: a C library inside the process (which holds database credentials) can't be contained; a
subprocess can. Install `7zzs` from the ip7z/7zip release as `~/.local/share/cipher/bin/7zz` (or
`SEVENZIP_PATH`, or `7zz` on `PATH`); verify its sha256 when copying it to an offline network.

**A missing tool is an error, never a skip.** Without `7zz` (or the zstd / lz4 decoders), an archive that
needs it fails as `missing: <what to install>`, the command ends with an `ERROR:` line per tool and exits
1. After installing, nothing needs resetting: every run re-queues `missing:` failures first.

**Passwords** come only from `ARCHIVE_PASSWORDS_FILE` (default `~/data/cipher/archive-passwords.txt`,
one per line, `chmod 600`), tried in order, and reach 7-Zip on stdin, never its command line. A member a
password opens is stored decrypted; one no password opens is not stored, and its archive is flagged
`is_encrypted`. When the passwords file is newer than an archive's last run, archives with encrypted
members are queued again and only what's still missing is extracted.

## The sandbox

`7zz` is started through `jail.py`, a stdlib-only launcher that locks itself down and then `exec`s
7-Zip, which inherits every restriction. No package, daemon, root or network is needed: only Linux
kernel features.

| Layer | Stops | Needs |
|---|---|---|
| rlimits + `NO_NEW_PRIVS` | a member growing past `max_member_bytes`, runaway memory, setuid tricks | any Linux |
| network namespace | any connection out | unprivileged user namespaces (default on Ubuntu/Debian/RHEL 8+; Ubuntu 24.04+ also `kernel.apparmor_restrict_unprivileged_userns=0`) |
| Landlock | reading anything but the archive, executing anything but `7zz`, writing outside its scratch dir (so `.env`, `~/.ssh`, the output store and other datasets are out of reach) | Linux 5.13+ with Landlock enabled (Ubuntu 22.04+, RHEL 9) |

The environment is emptied and `/proc` stays hidden. `pyarchive sandbox` reports each layer as `ok` or
`NO` with the fix. `--sandbox best_effort` (default) warns once per missing layer and carries on;
`required` fails the archive instead; `off` runs 7-Zip unconfined (size limits still hold). The
launcher is run by file path because importing the package starts threads, and the kernel won't create a
namespace for a multi-threaded process.

## Nesting and limits

Nested archives go back through the queue; the analytic never recurses itself. The workflow drains in
passes, and each newly found container is checked against its `parent_id` chain:

- deeper than `--max-depth` (5) → `SKIPPED: depth`;
- its sha256 equals the archive's own or an ancestor's (a quine, A→B→A) → recorded, never queued;
- same content already extracted in the dataset → `SKIPPED`, "same content as file X".

| Limit | Default | Measured on |
|---|---|---|
| `max_total_bytes` | 20 GiB per archive | bytes actually written, never header claims |
| `max_member_bytes` | 8 GiB | written bytes (`RLIMIT_FSIZE` for 7zz) |
| `max_ratio` | 250× once a member passes 64 MiB | written ÷ compressed bytes consumed |
| `max_entries` | 1,000,000 | members seen |
| `min_free_disk` | 10 GiB | checked before each member and every 256 MiB |
| `max_archive_bytes` | none local, 50 GiB on S3 (what a `7zz` temp copy could cost) | archive size |

When a limit trips, the partial member is dropped and members already written stay (they're evidence);
the archive is `FAILED` with e.g. `limit:max_ratio after 1,204 members`. A corrupt archive keeps what was
read. `cipher retry-failed archive_extraction` re-queues failures (raise the named limit first).

## Speed, memory and interruptions

- One pass per member: decompress → md5 + sha256 → scratch file in 1 MiB chunks → atomic rename onto its
  key. If the key exists, the copy is dropped.
- A thread pool works across archives (`--concurrency`, 4); large zips fan members out across threads.
- A killed run resumes: rows commit in batches, recorded members are skipped (zip jumps over them, tar
  reads through without writing, 7-Zip leaves them out of its list), and stale scratch files are swept.
- On S3, zip / tar / mbox read the archive as a seekable stream; `7zz` gets a temp copy.
- Progress: archives done / total on the pipeline view, plus members and bytes of the archive in progress
  (`enrichment_run.progress.archives`).

| Measured | |
|---|---|
| 1 GiB member | peak RSS 109 MB, ~185 MB/s with md5 + sha256 |
| 300k-member tar.gz | 72 s, peak 198 MB; skipping them on resume: 14 s |
| `rag`: 20 archives | 1,979 members in ~2 s |

## Code

```
src/pyarchive/
  __init__.py   public API: extract(), decode_to_store(), supported_filetypes(), missing_dependency()
  extract.py    drives one archive through its backend, the guard and the output store
  schemas.py    ExtractedMember, ArchiveLimits, ArchiveProgress, MemberSkipReason
  guard.py      byte / ratio / entry / disk accounting
  names.py      display-path normalization
  backends/     stdlib, sevenzip, mbox
  jail.py       the sandbox launcher
  cli.py        `pyarchive extract …`, `pyarchive sandbox`
```

Orchestration: `extract_archives.py`; the output store is `cipher.utils.output.OutputStore`.

**Not built:** members skipped inside an archive (encrypted, links, unsupported methods) are counted on
the run, not recorded as rows.
