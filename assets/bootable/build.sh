#!/usr/bin/env bash
# Make the bootable drive. See README.md.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cache=${BOOTABLE_CACHE:-$HOME/data/cipher/bootable/cache}

usage() {
  cat >&2 <<'USAGE'
Usage: build.sh <disk> [--keep-data] [--base-only]

  <disk>        a whole external disk, such as /dev/sdb. It is ERASED.
  --keep-data   replace the system on a drive made earlier; its data partition is left as it is
  --base-only   only Ubuntu, to check that a laptop starts from the drive; add the apps later with --keep-data
USAGE
  exit 2
}
fail() { echo "$*" >&2; exit 1; }

target='' keep_data=0 apps=(cipher)
while [ $# -gt 0 ]; do
  case $1 in
    --keep-data) keep_data=1 ;;
    --base-only) apps=() ;;
    -*) usage ;;
    *) [ -z "$target" ] || usage; target=$1 ;;
  esac
  shift
done
[ -n "$target" ] || usage

target=$(readlink -f "$target")
[ -b "$target" ] || fail "$target isn't a disk."
[ "$(lsblk -dno TYPE "$target")" = disk ] || fail "$target is a partition or something else; give the whole disk."
[ "$(lsblk -dno TRAN "$target")" = usb ] || fail "$target isn't a USB disk, so it may be this computer's own. Nothing was changed."
[ -z "$(lsblk -no MOUNTPOINT "$target" | tr -d '[:space:]')" ] || fail "$target is in use. Eject its partitions first."
[ "$(lsblk -bdno SIZE "$target")" -ge 400000000000 ] || fail "$target is too small: the drive needs at least 400 GB: Cipher, its models and the map take about 230 GB."
lsblk -o NAME,SIZE,MODEL,LABEL,FSTYPE "$target"
[ $keep_data = 1 ] && what='the system on it' || what='EVERYTHING on it'
read -rp "This erases $what. Type $target to go on: " typed
[ "$typed" = "$target" ] || fail "Nothing was changed."

read -rsp "Passphrase for the drive: " passphrase; echo
if [ $keep_data = 0 ]; then
  [ ${#passphrase} -ge 12 ] || fail "Use at least 12 characters: it is all that protects a lost drive."
  read -rsp "Again: " again; echo
  [ "$passphrase" = "$again" ] || fail "They don't match."
fi

mkdir -p "$cache/apt"
for app in "${apps[@]}"; do "$here/$app/prepare.sh" "$cache/$app"; done
docker build --tag cipher-bootable "$here/base"
# Privileged with this computer's /dev, because making partitions and encrypted volumes needs both.
printf '%s' "$passphrase" | docker run --rm --interactive --privileged \
  -v /dev:/dev -v "$here:/bootable:ro" -v "$cache:/cache" \
  cipher-bootable /bootable/base/make-drive.sh "$target" "$keep_data" "${apps[@]}"
