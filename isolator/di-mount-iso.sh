#!/bin/sh
# ISOlator - mount the installation ISO for debian-installer.
#
# Run by the ISO's own cdrom-detect, patched to call this script before it
# scans for a CD. Same layout as Debian's hd-media installer: the partition
# holding the ISO on /hd-media, the ISO itself on /cdrom. The existence of
# /hd-media also tells apt-setup that /cdrom is not a drive it can remount.
#
# Everything is mounted read-only; the disk is never written.

iso=
# shellcheck disable=SC2013  # kernel arguments are words, not lines
for arg in $(cat /proc/cmdline); do
	case "$arg" in
		iso-scan/filename=*) iso="${arg#iso-scan/filename=}" ;;
	esac
done
[ -n "$iso" ] || exit 0

# The modules were added next to the initrd's own: index them first.
depmod -a
modprobe loop
modprobe exfat
mkdir -p /hd-media /cdrom

# USB storage may still be settling when the installer gets here.
for try in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
	for dev in $(list-devices usb-partition; list-devices partition); do
		mount -t exfat -o ro "$dev" /hd-media 2>/dev/null || continue
		if [ -f "/hd-media$iso" ] &&
		   mount -t iso9660 -o ro,exec,loop "/hd-media$iso" /cdrom; then
			if [ -e /cdrom/.disk/info ]; then
				logger -t isolator "installation ISO $iso found on $dev (try $try)"
				exit 0
			fi
			umount /cdrom
		fi
		# Lazy as a last resort: a busy /hd-media must not outlive a failure.
		umount /hd-media || umount -l /hd-media
	done
	sleep 1
done

logger -t isolator "installation ISO $iso not found on any exFAT partition"
# Leave no trace: an empty /hd-media would still switch apt-setup's behaviour.
rmdir /hd-media
exit 1
