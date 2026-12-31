# Bootable drive

CIPHER on an external SSD: plug it into a laptop, boot from it, point it at another drive. It runs the same code
as every other install; only the settings differ ([cipher.env](cipher.env)).

**Needs:** an x86 laptop that can boot from USB, with an NVIDIA GPU (RTX 20 series or newer). The assistant,
summaries and translation use about 20 GB of GPU memory.

**Time estimates:** `cipher check-computer` times each laptop on the same sample files, kept on the drive in
`SAMPLE_FILES_DIR`. A standard set is written the first time; add or swap in your own files there.

**Using it:** the laptop opens on [starting.html](starting.html), then on Cipher's Home. Connect the drive with the
files and it opens by itself (drives appear in `DRIVES_DIR`; files are read in place, never changed). Pick a folder, choose
analytics by their times, run them. On a new laptop, run the system check first for accurate times (optional, about
10 minutes). The app's menu appears once there are results to look at.

**Evidence drives:** every disk except the one Cipher runs from is made read-only as soon as the laptop sees it, its own
disks included. USB and Thunderbolt drives and SD cards are then opened in `/drives`, one folder per partition, named after
its label or the drive's model; a drive keeps its name when it is connected again. Windows (NTFS, exFAT, FAT) and Linux
(ext2/3/4, XFS, Btrfs) formats open. Encrypted, Mac and other formats are left alone; `journalctl -u 'evidence-drive@*'`
says why. The kernel enforces this, not hardware: use a write blocker when procedure calls for one.

**Keep it awake:** the laptop must stay plugged in and must not sleep while it processes, or the external drives
disconnect. The drive's system has to turn off sleep and ignore the lid.

## Making the drive

`build.sh` erases an external SSD, encrypts it and installs Ubuntu 24.04, its own NVIDIA driver and Cipher: a laptop
started from the drive uses nothing installed on that laptop. The building computer needs Docker, an internet connection,
the repo set up as in the [main README](../../README.md), and a Hugging Face login that can read the NER model.

**The base has started an HP Omen Max 16; Cipher opens there and lists an exFAT USB hard disk.** Models already in `~/models` are
reused. Otherwise the first build downloads about 23 GB of them, and a 141 GB street map of the world, into
`~/data/protomaps`; both go on where they stopped if the network drops. The SSD needs at least 400 GB.

```bash
./build.sh /dev/sdX --base-only     # Ubuntu alone, to check that a laptop starts from it
./build.sh /dev/sdX --keep-data     # add Cipher, or update it: replaces the system, keeps results, models and /home
./build.sh /dev/sdX                 # everything, from empty
```

| Path | What it does |
|---|---|
| `build.sh` | Checks the disk, asks for the passphrase and starts the build container |
| `base/` | The drive itself: `make-drive.sh` partitions and encrypts, `install.sh` adds the driver, desktop and coding tools, `finish.sh` removes the network drivers and makes it start; `files/` is copied on as it is, including the rule that opens evidence drives |
| `cipher/` | The app: `prepare.sh` collects the code, models and map (`fetch-map.sh`) on the building computer, `install.sh` puts them on the drive, `services/` start them, `setup-database.sh` makes or updates the database at each start |

Another app is another folder with a `prepare.sh` and an `install.sh`, added to `apps` in `build.sh`. Downloads are kept
in `~/data/cipher/bootable/cache` (`BOOTABLE_CACHE`), so a second build is faster.
