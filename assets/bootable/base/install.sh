#!/usr/bin/env bash
# Turn a bare Ubuntu 24.04 into the drive's system. Runs inside the new system; see make-drive.sh.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
here=$(dirname "$0")
NVIDIA=580
KERNEL=generic-hwe-24.04

# Nothing may start while the drive is being made
printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d
chmod +x /usr/sbin/policy-rc.d

# Keep the settings copied on before their packages (base/files) instead of asking
echo 'Dpkg::Options { "--force-confold"; };' > /etc/apt/apt.conf.d/90keep-settings

apt-get update
apt-get install -y curl gpg
curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft.gpg
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/microsoft.gpg] https://packages.microsoft.com/repos/code stable main" \
  > /etc/apt/sources.list.d/vscode.list
apt-get update

# First, because the NVIDIA packages update the kernel's startup files as they install
apt-get install -y "linux-$KERNEL" cryptsetup-initramfs grub-efi-amd64 grub-efi-amd64-signed shim-signed
# The kernel's own prebuilt NVIDIA modules are signed by Ubuntu, so they load with Secure Boot on.
apt-get install -y \
  "linux-modules-nvidia-$NVIDIA-open-$KERNEL" "nvidia-driver-$NVIDIA-open" \
  plymouth-theme-spinner ubuntu-desktop-minimal \
  bindfs \
  build-essential code git python3-venv

# One user, signed in after the passphrase; its password is locked and never asked for. The number is fixed because
# an update keeps /home.
id cipher > /dev/null 2>&1 || useradd --uid 1000 --create-home --shell /bin/bash --groups sudo,video,render cipher
chown cipher:cipher /home/cipher
# Skip Ubuntu's welcome questions
runuser -u cipher -- bash -c 'mkdir -p ~/.config && echo yes > ~/.config/gnome-initial-setup-done'
while read -r extension; do
  case $extension in '' | '#'*) continue ;; esac
  runuser -u cipher -- env HOME=/home/cipher code --install-extension "$extension" --force
done < "$here/vscode-extensions.txt"
ln -sf ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm
ln -sf ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

dconf update
# Processing takes hours: a laptop that sleeps disconnects the drives.
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
# Where connected drives are opened; base/files has the rule that opens them
systemctl enable drives.mount
# Nothing to update from
systemctl mask apt-daily.timer apt-daily-upgrade.timer
