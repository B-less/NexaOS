# NexaOS hardening: current state and remaining work

Last reconciled with the repository: 2026-12-14. This document distinguishes
features described as implemented in the current source/docs from work that
is still planned or requires real-hardware verification. A source-level review
is not a substitute for a full ISO build, boot test, or security audit.

## Implemented security controls

- **Firewall** (nftables): inbound traffic is dropped unless it belongs to
  traffic initiated by the machine; forwarding is dropped. SSH is installed
  but disabled by default.
- **Kernel and sysctl hardening**: the kernel configuration includes
  self-protection features such as KASLR, stack protection, strict kernel
  memory permissions, hardened user-copy and allocator options, seccomp and
  Landlock support. Runtime sysctl hardening includes restricted kernel
  pointer and dmesg access, protected symlinks/hardlinks, reverse-path
  filtering, disabled ICMP redirects and SYN cookies.
- **Privilege boundary**: system-changing operations go through the Rust
  `nexa-brokerd` service, not a collection of per-helper `doas` rules.
  The broker checks the peer credentials, administrator membership,
  capability token, action name and arguments, and password requirements.
  It serializes requests, records an audit log and returns undo information
  for supported settings.
- **Broker worker confinement**: most privileged actions run in a separate
  worker process restricted with Landlock to the paths and resources needed
  for that action. Service-start and drive-mount operations are documented
  exceptions because of their kernel/API constraints; they rely on explicit
  validation and narrow allow-lists instead.
- **Application confinement**: `.nexa` applications are launched through
  `nexa-run` and receive Landlock restrictions based on declared and
  user-enabled permissions. The implementation documentation explicitly
  identifies permissions that Landlock does not yet enforce.
- **Browser**: WebKit content runs inside a bubblewrap sandbox. Third-party
  cookies, WebRTC and DNS prefetching are disabled; private and Tor windows
  are available.
- **VPN configuration**: imported WireGuard files are restricted to plain
  tunnel settings. Command-running hooks and invalid values are rejected
  before the broker invokes privileged networking tools.
- **Session protection**: installed systems start at the lock screen and
  support an idle lock. The live USB has separate behavior.
- **Package integrity**: the `.nexa` package tooling supports Ed25519
  signatures and file-hash verification. The Store verifies signed catalogue
  data and downloaded package content before installation.
- **Kernel modules**: the current project TODO describes GPU drivers as
  signed loadable kernel modules. The older claim that the kernel has no
  loadable modules is no longer accurate.

## Kernel self-protection

The project records the following kernel protections as enabled in its
configuration. Confirm the exact options against the kernel configuration
used for each release build:

| Option or control | Purpose |
|---|---|
| `HARDENED_USERCOPY` | Bounds-checks copies between kernel and user memory |
| `FORTIFY_SOURCE` | Adds checks to kernel string and memory operations |
| `SLAB_FREELIST_RANDOM`, `SLAB_FREELIST_HARDENED`, `SHUFFLE_PAGE_ALLOCATOR` | Make allocator behavior less predictable |
| `INIT_ON_ALLOC_DEFAULT_ON` | Reduces exposure to stale data in reused allocations |
| `LIST_HARDENED` | Detects certain corrupted kernel-list operations |
| `SECURITY_YAMA` and `kernel.yama.ptrace_scope=1` | Restricts which processes may be traced |
| `IO_STRICT_DEVMEM` | Restricts userspace access to device memory |
| KASLR and strict kernel memory permissions | Reduce exploit reliability and prevent unsafe memory mappings |

These settings should be checked against the exact kernel config and build
artifacts for every release; this document alone is not build evidence.

## Remaining hardening work

### 1. Close remaining permission-enforcement gaps

The current TODO identifies microphone, notifications, location, background
execution and UDP as permissions that are not yet fully enforceable through
the existing Landlock model. Do not present their UI switches as effective
security boundaries until enforcement exists.

For each permission:
- identify the process and kernel/API boundary that must enforce it;
- implement deny-by-default behavior;
- add positive and negative tests for allowed and denied requests;
- make the Settings UI accurately show whether enforcement is active.

### 2. AppArmor for internet-facing applications

AppArmor remains a proposed additional layer, not a completed control.
Before enabling enforcement:
- verify `SECURITY_APPARMOR` and the active LSM configuration in the
  release kernel;
- provide dedicated launch paths or profiles for the browser, Tor and
  assistant services;
- begin in complain mode and collect denials during normal use;
- test expected workflows, then move reviewed profiles to enforce mode.

Do not apply one broad Python profile that unintentionally confines every
Python-based app or gives all of them the same access.

### 3. Verified boot

The project documentation records that the **live USB** can boot with Secure
Boot enabled using a signed boot chain. This must not be confused with
installed-system Secure Boot: the installer and installed boot chain still
need completion and validation.

The remaining work includes a reproducible signing process, key enrollment
and recovery guidance, and tests that reject modified or unsigned boot
artifacts. Consider kernel lockdown only after checking compatibility with
required drivers, suspend/hibernation and recovery workflows.

### 4. Disk encryption

The installer currently uses an unencrypted ext4 root according to the
project TODO. LUKS2 remains planned. It needs:
- kernel device-mapper and crypto support;
- cryptsetup in the initramfs;
- a clear passphrase and recovery-key design;
- installer confirmation before destructive disk operations;
- tested boot, recovery and data-preservation paths.

Do not describe TPM-backed unlock or encrypted installation as available
until those paths are implemented and tested.

### 5. Broker and service assurance

The broker is a critical security boundary. Keep its tests focused on:
- rejecting non-administrators and missing/invalid capability tokens;
- checking every action and argument before privileged execution;
- password-required actions, lockout behavior and secret redaction;
- worker confinement, including denial of access outside each allow-list;
- exceptions for service startup and drive mounting;
- audit-log integrity and failure handling;
- safe cleanup and rollback after partial failures.

A passing unit test suite does not replace review of the privileged code paths
or end-to-end tests on a booted system.

## Release verification checklist

Before calling a security change release-ready:

1. Run the native Rust tests and Python/application tests required by
   `BUILDING.md`.
2. Build the ISO using the documented release process.
3. Run the live-boot tests and inspect their logs and screenshots.
4. Verify Secure Boot behavior separately for live media and installed
   systems.
5. Test on physical hardware, including the target laptop's Wi-Fi, graphics,
   suspend/resume, battery and input devices.
6. Record the commit, build artifacts, test commands, results and known
   limitations.

## Not planned

- **SELinux**: its policy and maintenance cost is not justified for the
  current project size; AppArmor is the proposed additional MAC layer.
- Claims that NexaOS is categorically "more secure" than another operating
  system. Security should be described through specific controls, test
  evidence and clearly stated limitations.
