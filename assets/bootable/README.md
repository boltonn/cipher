# Bootable drive

CIPHER on an external SSD: plug it into a laptop, boot from it, point it at another drive. It runs the same code
as every other install; only the settings differ ([cipher.env](cipher.env)).

**Needs:** an x86 laptop that can boot from USB, with an NVIDIA GPU (RTX 20 series or newer). The assistant,
summaries and translation use about 20 GB of GPU memory.

**Time estimates:** `cipher check-computer` times each laptop on the same sample files, kept on the drive in
`SAMPLE_FILES_DIR`. A standard set is written the first time; add or swap in your own files there.

**Using it:** open **Process files**, run the system check on a new laptop, pick a folder on the plugged-in drive, choose
analytics by their times, and press Go. Drives appear in `DRIVES_DIR`; files are read in place, never changed.

Not built yet: the scripts that make the drive.
