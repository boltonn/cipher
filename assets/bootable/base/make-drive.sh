#!/usr/bin/env bash
# Partition and encrypt a drive, then install Ubuntu on it. Runs in the build container; start it with ../build.sh.
#
#   1 cipher-efi     1 GB     starts the laptop            replaced by an update
#   2 cipher-boot    2 GB     asks for the passphrase      replaced by an update
#   3 cipher-system  100 GB   Ubuntu and the apps          encrypted, replaced by an update
#   4 cipher-data    the rest results, models and /home    encrypted, kept by an update
set -euo pipefail
disk=$1 keep_data=$2 apps=("${@:3}")
here=$(dirname "$0")
root=/mnt/drive
passphrase=/dev/shm/passphrase
(umask 077 && cat > "$passphrase")

cleanup() {
  rm -f "$passphrase"
  # Anything an install left running would keep the drive open. Only in the container, where this script is process 1.
  if [ $$ = 1 ]; then kill -KILL -1 2> /dev/null || true; sleep 1; fi
  mountpoint -q "$root" && umount --recursive "$root"
  for name in cipher-data cipher-system; do [ ! -e /dev/mapper/$name ] || cryptsetup close $name; done
}
trap cleanup EXIT

for name in cipher-system cipher-data; do
  [ ! -e /dev/mapper/$name ] || { trap - EXIT; rm -f "$passphrase"; echo "/dev/mapper/$name is open already: is another build running?" >&2; exit 1; }
done

part() { if [[ $disk =~ [0-9]$ ]]; then echo "${disk}p$1"; else echo "$disk$1"; fi; }
wait_for_parts() {
  for _ in $(seq 20); do [ -b "$(part 4)" ] && return; sleep 0.5; done
  echo "The partitions of $disk didn't appear." >&2; exit 1
}

if [ "$keep_data" = 1 ]; then
  wait_for_parts
  sgdisk --info=4 "$disk" | grep -q "'cipher-data'" || { echo "$disk wasn't made by build.sh." >&2; exit 1; }
  # Opened before anything is erased, so a wrong passphrase changes nothing
  cryptsetup open --key-file "$passphrase" "$(part 4)" cipher-data
else
  wipefs --all "$disk"
  sgdisk --zap-all "$disk"
  sgdisk --new=1:0:+1G --typecode=1:ef00 --change-name=1:cipher-efi \
         --new=2:0:+2G --typecode=2:8300 --change-name=2:cipher-boot \
         --new=3:0:+100G --typecode=3:8309 --change-name=3:cipher-system \
         --new=4:0:0 --typecode=4:8309 --change-name=4:cipher-data "$disk"
  blockdev --rereadpt "$disk" || true
  wait_for_parts
  cryptsetup luksFormat --type luks2 --batch-mode --key-file "$passphrase" "$(part 4)"
  cryptsetup open --key-file "$passphrase" "$(part 4)" cipher-data
  mkfs.ext4 -q -L cipher-data /dev/mapper/cipher-data
fi
cryptsetup luksFormat --type luks2 --batch-mode --key-file "$passphrase" "$(part 3)"
cryptsetup open --key-file "$passphrase" "$(part 3)" cipher-system
mkfs.ext4 -q -L cipher-system /dev/mapper/cipher-system
mkfs.ext4 -q -F -L cipher-boot "$(part 2)"
mkfs.vfat -F 32 -n CIPHER-EFI "$(part 1)" > /dev/null

mkdir -p "$root"
mount /dev/mapper/cipher-system "$root"
mmdebstrap --variant=minbase --components=main,restricted,universe,multiverse \
  --include=apt,ca-certificates,systemd-sysv,sudo noble "$root" \
  "deb http://archive.ubuntu.com/ubuntu noble main restricted universe multiverse" \
  "deb http://archive.ubuntu.com/ubuntu noble-updates main restricted universe multiverse" \
  "deb http://security.ubuntu.com/ubuntu noble-security main restricted universe multiverse"

mkdir -p "$root/boot" "$root/data" "$root/home"
mount "$(part 2)" "$root/boot"
mkdir -p "$root/boot/efi"
mount "$(part 1)" "$root/boot/efi"
mount /dev/mapper/cipher-data "$root/data"
mkdir -p "$root/data/home"
mount --bind "$root/data/home" "$root/home"

# The system unlocks the data with a key of its own, so the passphrase is typed once. Slot 1 is always that key.
install -d -m 700 "$root/etc/cryptsetup-keys.d"
(umask 077 && head -c 64 /dev/urandom > "$root/etc/cryptsetup-keys.d/cipher-data.key")
if [ "$keep_data" = 1 ]; then cryptsetup luksKillSlot --batch-mode --key-file "$passphrase" "$(part 4)" 1; fi
cryptsetup luksAddKey --key-file "$passphrase" --key-slot 1 "$(part 4)" "$root/etc/cryptsetup-keys.d/cipher-data.key"

uuid() { blkid -s UUID -o value "$1"; }
cat > "$root/etc/crypttab" <<TAB
cipher-system UUID=$(uuid "$(part 3)") none luks,discard,initramfs
cipher-data UUID=$(uuid "$(part 4)") /etc/cryptsetup-keys.d/cipher-data.key luks,discard
TAB
cat > "$root/etc/fstab" <<TAB
/dev/mapper/cipher-system / ext4 defaults,noatime 0 1
UUID=$(uuid "$(part 2)") /boot ext4 defaults,noatime 0 2
UUID=$(uuid "$(part 1)") /boot/efi vfat umask=0077 0 1
/dev/mapper/cipher-data /data ext4 defaults,noatime 0 2
/data/home /home none bind 0 0
TAB

cp -r --no-preserve=ownership "$here/files/." "$root/"
chmod 440 "$root/etc/sudoers.d/cipher"
cp -r /coding/. "$root/usr/local/"
# Packages set up a startup loader as they install, so the new system sees only the drive: not this computer's own
# disks, nor its firmware's list of what to start.
mount -t tmpfs -o mode=755 tmpfs "$root/dev"
mkdir "$root/dev/pts" "$root/dev/shm" "$root/dev/mapper"
cp -a /dev/{null,zero,full,random,urandom,tty} "$disk" "$(part 1)" "$(part 2)" "$(part 3)" "$(part 4)" "$root/dev/"
cp -aL /dev/mapper/{control,cipher-system,cipher-data} "$root/dev/mapper/"
ln -s /proc/self/fd "$root/dev/fd"
ln -s pts/ptmx "$root/dev/ptmx"
mount --bind /dev/pts "$root/dev/pts"
mount -t tmpfs tmpfs "$root/dev/shm"
mount -t proc proc "$root/proc"
mount -t sysfs sys "$root/sys"
[ ! -d "$root/sys/firmware" ] || mount -t tmpfs tmpfs "$root/sys/firmware"
mount -t tmpfs tmpfs "$root/run"
mkdir -p "$root/var/cache/apt/archives" "$root/run/bootable" "$root/cache"
mount --bind /cache "$root/cache"
mount --bind /cache/apt "$root/var/cache/apt/archives"
mount --bind /bootable "$root/run/bootable"
rm -f "$root/etc/resolv.conf"
cp /etc/resolv.conf "$root/etc/resolv.conf"

chroot "$root" /run/bootable/base/install.sh
for app in "${apps[@]}"; do chroot "$root" "/run/bootable/$app/install.sh" "/cache/$app"; done
chroot "$root" /run/bootable/base/finish.sh
umount "$root/cache" && rmdir "$root/cache"
rm -f "$root/etc/resolv.conf"
sync
echo "Done: $disk"
