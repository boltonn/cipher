#!/usr/bin/env bash
# The last step, after the apps: remove the network drivers and make the drive start. Runs inside the new system.
set -euo pipefail
export LC_ALL=C.UTF-8

# No network, ever: without their drivers, Wi-Fi, Ethernet, phone tethering and Bluetooth hardware does nothing.
for modules in /lib/modules/[0-9]*; do
  rm -rf "$modules/kernel/drivers/net" "$modules/kernel/drivers/bluetooth" "$modules/kernel/net/bluetooth"
  depmod "$(basename "$modules")"
done

sed -i 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=2/; s/^GRUB_CMDLINE_LINUX_DEFAULT=.*/GRUB_CMDLINE_LINUX_DEFAULT="quiet splash"/' /etc/default/grub
# Never list what is installed on the laptop itself
echo 'GRUB_DISABLE_OS_PROBER=true' >> /etc/default/grub
update-initramfs -u -k all
# Also written where a laptop that has never seen this drive looks for something to start
grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=ubuntu \
  --uefi-secure-boot --no-nvram
# Start directly: fbx64.efi would add this drive to the laptop's own startup list
cp /boot/efi/EFI/ubuntu/grubx64.efi /boot/efi/EFI/BOOT/
rm /boot/efi/EFI/BOOT/fbx64.efi
update-grub
grep -q ' root=/dev/mapper/cipher-system ' /boot/grub/grub.cfg || { echo "The startup menu doesn't point at the system." >&2; exit 1; }

rm -f /usr/sbin/policy-rc.d
