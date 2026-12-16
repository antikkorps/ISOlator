# ISOlator

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-support-yellow?logo=buymeacoffee)](https://buymeacoffee.com/fvienot)

ISOlator is a hand-built multiboot USB disk: Debian's GRUB plus one exFAT partition for the
ISO files. A minimal, auditable alternative to Ventoy: no opaque binaries,
everything is a script you can read.

## Security by design

- **No third-party dependencies**: Python's standard library and tools packaged
  by Debian only. No pip, nothing downloaded besides the distribution.
- **ISOs are read in place**: built-in ISO9660 reader, no mount, no sudo.
- **Filtered input**: every ISO path, file name, label and kernel argument that
  reaches the GRUB script is whitelisted (`[A-Za-z0-9._+/-]`, plus `=:,` for
  kernel arguments); the menu is checked with `grub-script-check` before it is
  written, then written atomically.
- **Untrusted ISO content stays contained**: when building add-ons, symlinks
  and `..` from the ISO's initrd or squashfs are refused.
- **Signed checksums with pinned keys**: `verify-isos.py` trusts a checksum
  only if it is signed by a key whose fingerprint is pinned in
  `keys/trusted.txt` (see the sources in that file).
- **Destructive guard rails**: the installer checks the disk serial and bus,
  and refuses the system disk.

## Disk layout

| Partition | File system | Role |
|-----------|-------------|------|
| `MBOOT-EFI` (512 MB) | FAT32 | GRUB x86_64-efi in removable mode, minimal `grub.cfg` |
| `MULTIBOOT` (rest) | exFAT | ISOs, `multiboot/menu.cfg`, `multiboot/local.cfg`, `multiboot/addons/` |

## Usage

The easy way: run `./isolator-setup.py` as your normal user (not with sudo)
and answer its questions. It offers only USB disks that do not hold the
running system, prepares the chosen one (sudo asks for your password, then
you type `YES`), copies your ISOs (type their paths or drag them into the
terminal), sets the theme, generates the menu and unmounts the disk. It
also updates a disk that is already prepared, without erasing it.

The same steps by hand:

1. `sudo ./install-multiboot.sh /dev/sdX "<serial>"` (once; **erases the disk**).
   The serial is required and must match: get it with `lsblk -o NAME,SERIAL,TRAN,SIZE`.
2. Copy ISOs anywhere on `MULTIBOOT` (names without spaces or accents).
3. `./gen-menu.py` (or `--dry-run` to preview without writing).
4. Hand-written entries: `multiboot/local.cfg` on the disk (example in `examples/local.cfg`).
   Menu settings (timeout, default entry, order, hidden entries, submenus,
   theme): `multiboot/isolator.toml` (example in `examples/isolator.toml`),
   then re-run `./gen-menu.py`.
5. Optional, recommended: download each distribution's checksum file and its
   signature next to the ISO, then run `./verify-isos.py`.

## What `gen-menu.py` recognises

ISOs are identified by content, not by name:

| Family | Signature | Status |
|--------|-----------|--------|
| Anaconda (Rocky, Alma, RHEL…) | `.treeinfo` + `images/pxeboot/` | OK |
| Fedora Live | `LiveOS/squashfs.img` | OK |
| Ubuntu / Mint (casper) | `casper/vmlinuz` | OK, with an exFAT add-on (below) |
| loopback.cfg (Arch, CachyOS…) | `boot/grub/loopback.cfg` | OK |
| Debian installer (netinst, CD, DVD) | `install.amd/vmlinuz` | OK, with an exFAT add-on (below) |
| Debian Live, Kali Live (live-boot) | `live/vmlinuz*` | OK |
| Pop!_OS 26.04 (dracut live in a directory) | `rd.live.dir=` in the ISO's menu | OK, with an exFAT add-on (below) |
| archiso without `loopback.cfg` (EndeavourOS) | `loader/entries/` with `archisobasedir=` | OK, with an exFAT add-on (below) |
| Windows | `sources/install.wim` | skipped |
| ISO without `BOOTX64.EFI` (arm64) | — | skipped |

### The casper exFAT add-on

casper cannot read exFAT: its initrd has no exfat module, and its iso-scan only
tries a fixed list of file systems. For each casper ISO, `gen-menu.py` builds,
unprivileged and from the ISO itself, a small extra initrd
(`multiboot/addons/<name>-<hash>.img`) that GRUB loads after the ISO's own:

- the `exfat.ko` matching the initrd's kernel, taken from the ISO's squashfs;
- `modules.*` regenerated with `depmod`;
- the ISO's own `scripts/casper-helpers`, patched in two exact places (exfat
  added to the supported file systems and loaded with the others). An unknown
  casper version is refused rather than half-patched.

Host tools used: `unmkinitramfs` (initramfs-tools-core), `unsquashfs`
(squashfs-tools), `depmod` (kmod).

### The debian-installer exFAT add-on

The installer of a Debian CD/DVD image only looks for a physical medium, and
its initrd has neither the `loop` nor the `exfat` module. For each of these
ISOs, `gen-menu.py` builds an extra initrd, in pure Python and from the ISO
itself:

- `exfat.ko` and `loop.ko` for the installer's kernel, read from the
  `linux-image` package in the ISO's `pool/`;
- a small script (`isolator/di-mount-iso.sh`) that mounts the exFAT partition
  on `/hd-media` and the ISO on `/cdrom`, both read-only: the layout of
  Debian's own "hd-media" installer;
- the ISO's own `cdrom-detect` script, patched in one exact place to run that
  script before scanning for a CD. An unknown version is refused rather than
  half-patched.

Debian Live needs no add-on: its initrd reads exFAT and takes the ISO path
from `findiso=`.

### The dracut exFAT add-on (Pop!_OS)

Pop!_OS 26.04 boots a dracut live image whose initrd already looks for its
ISO (`iso-scan/filename=`) but ships no exfat module. The add-on is the casper
one without the script patch: the `exfat.ko` of the initrd's kernel, taken
from the ISO's squashfs, and `modules.*` regenerated with `depmod`.

### The archiso exFAT add-on (EndeavourOS)

An archiso image with no `loopback.cfg` only has a systemd-boot menu. Its
default entry is rebuilt as a GRUB entry using archiso's own loop-mount hook
(`img_dev=`, `img_loop=`), and the add-on brings the missing exfat module the
same way, from the ISO's `airootfs.sfs`. archiso images that do ship a
`loopback.cfg` (CachyOS, SystemRescue) keep using their own menu.

## Retro theme

Add a `[theme]` section to `multiboot/isolator.toml` and `gen-menu.py` writes
a graphical theme to `multiboot/theme/`: an ASCII-art banner, a framed menu,
a three-letter tag per distribution family (`DEB`, `UBU`, `FED`, `RKY`,
`ARC`, `POP`; `LNX` for the others, `>>>` for submenus), a countdown, in
green or amber on black. Submenus and the console shown while an entry loads
use the same look. The theme is rewritten on every run of `gen-menu.py`;
remove the section to go back to GRUB's plain text menu.

```toml
[theme]
accent = "amber"    # or "green" (default)
```

Nothing in it is a stored binary: the PNG images are drawn by Python code
(`isolator/png.py`, `isolator/icons.py`), the font is the Unifont that
`grub-common` ships. Distribution logos are not used: they are trademarks.
GRUB prefers 1024x768 so that the 16-pixel font stays readable on large
screens. If the graphical terminal cannot start, GRUB keeps its text menu, in
matching colours. The font covers ASCII only: keep ISO titles free of accents.

## Verifying ISOs

Put the files exactly as published next to the ISO; rename them freely if two
distributions use the same name (the signature covers the content, not the
name):

| Distribution | Files |
|--------------|-------|
| Ubuntu | `SHA256SUMS` + `SHA256SUMS.gpg` |
| Debian | `SHA512SUMS` + `SHA512SUMS.sign` |
| Linux Mint | `sha256sum.txt` + `sha256sum.txt.gpg` |
| Fedora | `*-CHECKSUM` (clearsigned) |
| Rocky | `<iso>.CHECKSUM` + `<iso>.CHECKSUM.asc` |
| CachyOS | `<iso>.sig` (signature of the ISO itself) |

`./verify-isos.py` exits with 0 if everything is verified, 1 if something is
unverified, and 2 on a checksum mismatch.

By default every ISO is re-read. `--cache` reuses digests stored in
`~/.cache/isolator/` (on the host, never on the disk) for ISOs whose path, size
and mtime are unchanged; signatures are still checked every run. Size and mtime
can be forged by anyone who had the disk, so cached results are flagged as
such: use it for quick checks of your own disk, not after it left your hands.

Signatures are refused if made by a revoked or expired key, or if expired;
two signed lists disagreeing about an ISO verify nothing; symlinks and
non-regular files are never reported as verified.

## Testing in a virtual machine

`./qemu-test.py /dev/sdX "<serial>" [--target disk.qcow2]` boots the disk
under QEMU with UEFI firmware (OVMF), optionally with a virtual disk to
install onto. The USB disk is strictly read-only: sudo only opens it with
`O_RDONLY` and hands the descriptor to QEMU, which runs as you. Debian
packages: `qemu-system-x86`, `qemu-utils`, `ovmf`.

## Development

```sh
python3 -m unittest discover -s tests -t .
```

Test ISOs are generated in Python at test time (`tests/isobuilder.py`).

## Roadmap

- [x] Disk installation
- [x] Automatic menu generation
- [x] Ubuntu / Mint from exFAT (casper add-on)
- [x] GPG verification of ISOs with pinned keys
- [x] Debian installer / Debian Live from exFAT
- [ ] Full GRUB customisation, driven by a user config file on the disk:
  - [x] timeout, default entry, entry order, hidden entries (`isolator.toml`)
  - [x] submenus: automatic (installers, live systems) and custom (`isolator.toml`)
  - [x] ISOlator retro theme (banner, colours, layout), green or amber
  - [x] per-distribution icons through `--class`
  - alternative themes
  - menu title / branding
  - resolution / `gfxmode`, keyboard layout (AZERTY…)
  - theme preview without rebooting (QEMU/OVMF)
- [ ] Secure Boot with personal keys, GRUB arm64
- [x] Setup wizard in the terminal (`isolator-setup.py`): pick the disk,
  prepare it, copy ISOs, theme, menu
- [ ] Graphical front-end (tkinter, standard library): pick the disk, install,
  copy ISOs, generate the menu, verify; root steps through `pkexec`
- [ ] Faster re-verification of ISOs signed directly (CachyOS `.sig`)

## Support

ISOlator is a personal project. If it saves you a few USB sticks, you can
[buy me a coffee](https://buymeacoffee.com/fvienot).

## License

ISOlator is free software, released under the
[GNU General Public License v3.0](LICENSE): you may use, study, share and
modify it; modified versions you distribute must stay under the GPL-3.0.
