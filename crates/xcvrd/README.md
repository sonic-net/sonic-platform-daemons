# `sonic-xcvrd-rs`

Rust implementation of SONiC's transceiver management daemon (`xcvrd`).

## Design Overview

`sonic-xcvrd-rs` lives in the root Rust workspace (`crates/xcvrd`) alongside the
other PMON Rust daemons and shares `crates/pmon-common` for syslog logging,
shutdown plumbing, and Python-vs-Rust parity testing.

- **Binary & Packaging:** Builds `/usr/bin/xcvrd` (packaged as `sonic-xcvrd-rs`).
  The Python daemon remains installed at `/usr/local/bin/xcvrd`. Companion
  `sonic-buildimage` wiring (`use_rust_xcvrd` / `pmon_daemon_control.json` and
  supervisord template selection) is pending in a follow-up PR; nothing in the
  image selects `/usr/bin/xcvrd` by default yet.
- **CLI & Runtime Knobs:**
  - `--platform-api <pyo3|native>` (default: `pyo3`) selects the
    `platform-provider` backend, matching the other PMON Rust daemons so
    supervisord templates can pass `--platform-api` uniformly.
  - `XCVRD_LEGACY_STATUS_TABLE=1` redirects software-status writes from
    `TRANSCEIVER_STATUS_SW` to the legacy `TRANSCEIVER_STATUS` table (it does
    not mirror writes to both tables — `TRANSCEIVER_STATUS_SW` is not updated
    in this mode).
  - **Startup Setup Retry:** Transient boot setup failures (e.g., Redis or
    platform bridge temporarily unavailable before the daemon comes up) are
    retried every 3 seconds until either startup succeeds or a shutdown signal
    (`SIGTERM`/`SIGINT`) arrives. Once running, `SIGTERM`/`SIGINT` exits `0`,
    unrecoverable SFP system errors exit `4`, and detected CPO ports exit `1`
    without retrying.
- **Platform Access:** Uses `platform-api` and `platform-provider` from
  `sonic-platform-common` (physical-port-indexed `get_sfps(indices)` and
  non-blocking decoder-level `sfp_set_xcvr_lpmode()`), with no daemon-local
  PyO3 bridge crate.
- **Subsystems:**
  - `SfpStateUpdateTask` — presence/removal/error state machine, EEPROM retry,
    CONFIG_DB port add/remove, warm/fast reboot media SI gating, and graceful
    `deinit`.
  - `DomInfoUpdateTask` & `DomThermalInfoUpdateTask` — periodic DOM sensor,
    status, PM, VDM, and latched flag/metadata publishing plus APPL_DB
    `flap_count` link-change re-reads.
  - `CmisManagerTask` — CMIS datapath bring-up state machine, staged AppSel,
    optics SI settings (with `ModulePrecoding` separation), and tunable-laser
    configuration.
  - `SffManagerTask` — optional (`--enable_sff_mgr`) SFF-8636/SFF-8472 bring-up.
- **Signals & Logging:** Logs through `pmon_common::logging` (syslog with
  identifier `xcvrd` and standard severity levels). Catches `SIGTERM`/`SIGINT`
  for graceful `deinit` and catches `SIGHUP` to log and continue without
  stopping.

## Current Limitations

- **CPO (Co-Packaged Optics):** `--skip_cpo_mgr` is accepted for CLI parity with
  Python `xcvrd`, but CPO tasks (`CpoManagerTask`, `CpoDomInfoUpdateTask`,
  `CpoStateUpdateTask`) are not yet implemented in Rust. On platforms whose
  metadata (`cpo.json` / `sonic_py_common.device_info.get_cpo_data()`) declares
  CPO ports, Rust `xcvrd` logs an error and exits non-zero so Python `xcvrd`
  must be used on CPO platforms.
- **Module TP1/TP4 Precoding (`ModulePrecoding`):** `ModulePrecoding` is
  validated and separated from staged SI settings (preventing spurious Explicit
  Control assertion), and logged as unsupported until a decoder-level precoding
  call is added to `platform-api`.

## Building and Testing

From the repository root (in `sonic-slave-trixie` with `libswsscommon-dev` and
`sonic_platform_api` on `PYTHONPATH`):

```bash
cargo fmt --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo clippy --locked --workspace --all-targets --features parity -- -D warnings
cargo test --locked -p sonic-xcvrd-rs
cargo test --locked -p sonic-xcvrd-rs --features parity
```
