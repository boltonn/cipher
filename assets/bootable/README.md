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

**Keep it awake:** the laptop must stay plugged in and must not sleep while it processes, or the external drives
disconnect. The drive's system has to turn off sleep and ignore the lid.

Not built yet: the scripts that make the drive.
