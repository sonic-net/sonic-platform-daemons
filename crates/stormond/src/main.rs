//! stormond, in Rust.  Ports `sonic-stormond/scripts/stormond`.
//!
//! STORAGE_INFO once an hour: each disk's model, firmware, health, temperature,
//! and its lifetime filesystem and block read/write counters.  The counters are
//! the hard part and live in [`fsio`]; everything here is the loop around them.

mod fsio;
#[cfg(all(test, feature = "parity"))]
mod parity;
mod publish;
mod storage;

use std::io::Write;
use std::path::Path;
use std::time::Duration;

use clap::Parser;
#[cfg(test)]
use platform_api::PlatformApi;
use platform_api::StorageDeviceInfo;
use platform_provider::PlatformImpl;
use pmon_common::cycles::{signal_name, Cycles, SignalLog, Tick};
use pmon_common::db::{self, TableLike};
use pmon_common::logging;
use pmon_common::report_once::Latch;

use fsio::{Reconciler, FSIO_RW_JSON_FILE, FSSTATS_SYNC_KEY};
use publish::{publish_dynamic, publish_static};
use storage::{ReadError, StorageSource, StorageWorker};

const SYSLOG_IDENTIFIER: &str = "stormond";

/// The command line, which is one switch.
///
/// Which vendor package gets imported is not here and never was: the image
/// installs one `sonic_platform` and which one is its business.  What is here
/// is which *implementation* of the platform API to open, because a platform
/// with a native Rust one has to be able to say so without a new binary.
#[derive(Parser, Debug)]
#[command(name = "stormond", about = "SONiC storage monitor daemon, in Rust")]
struct Args {
    /// Which platform API implementation to use: `pyo3` or `native`.
    ///
    /// Filled in from `platform_api_stormond` in `pmon_daemon_control.json` by the
    /// supervisord template.  Absent means `pyo3`, which is what every platform
    /// runs today -- an unset switch has to leave a platform on the
    /// implementation it has always had.
    #[arg(long, default_value_t = PlatformImpl::Pyo3)]
    platform_api: PlatformImpl,
}

const STORAGE_DEVICE_TABLE: &str = "STORAGE_INFO";
const CONFIG_DB: &str = "CONFIG_DB";
const STORMOND_CONFIG_TABLE: &str = "STORMOND_CONFIG";
const INTERVALS_KEY: &str = "INTERVALS";

/// `stormond:STORMOND_PERIODIC_STATEDB_SYNC_SECS` and
/// `stormond:STORMOND_SYNC_TO_DISK_SECS`.
const DEFAULT_POLL: Duration = Duration::from_secs(3600);
const DEFAULT_SYNC: Duration = Duration::from_secs(86400);

/// `stormond:STORAGEUTIL_LOAD_ERROR`: what this daemon leaves with when it has
/// no storage utility to read -- the platform API will not open, or will not
/// enumerate the disks.
///
/// Python declares the code and never uses it.  A `StorageDevices()` that will
/// not construct raises out of `stormond:DaemonStorage.__init__`, and the
/// interpreter exits 1.  Kept because it is the code the daemon's own source
/// names for this failure; both are non-zero, which is all
/// `autorestart=unexpected` reads.
const STORAGEUTIL_LOAD_ERROR: i32 = 127;

/// What a daemon that cannot reach STATE_DB leaves with.
///
/// Python has no constant for it because it does not choose: the
/// `db_connect` in `stormond:DaemonStorage.__init__` and the `hset` in
/// `stormond:DaemonStorage.write_sync_time_statedb` are both unwrapped, the
/// exception ends the process, and the interpreter exits 1.  Non-zero is what
/// matters -- supervisord's `autorestart=unexpected` reads the code, and a
/// restart is the only way back to a working connection because `DBConnector`
/// never reconnects.
const ERR_DB_WRITE: i32 = 1;

/// `stormond:DaemonStorage.time_format_string`.
const TIME_FORMAT: &str = "%Y-%m-%d %H:%M:%S";

/// The two periods, which CONFIG_DB may override at any time.
#[derive(Debug, Clone, Copy, PartialEq)]
struct Intervals {
    poll: Duration,
    sync: Duration,
}

impl Default for Intervals {
    fn default() -> Self {
        Self {
            poll: DEFAULT_POLL,
            sync: DEFAULT_SYNC,
        }
    }
}

impl Intervals {
    /// Re-read every cycle, so a change takes effect without a restart -- which
    /// is the point of them being in CONFIG_DB rather than constants.
    ///
    /// Case by case as `stormond:DaemonStorage.get_configdb_intervals` does it:
    ///
    /// * a row or a field that is not there means the default, so deleting an
    ///   override puts the hour and the day back;
    /// * a value that will not parse, or a read that fails, keeps the
    ///   intervals in use and says so -- the operator who set 300 and then
    ///   typo'd it should not silently get an hour.  Python parses the poll
    ///   interval first, so a bad sync interval still lets a good poll
    ///   interval through, and so does this;
    /// * both intervals are announced on every read that succeeds.
    ///
    /// After a failure the intervals reported are the ones now in use.  Python
    /// reports the ones from before the read, which differ in exactly the case
    /// above.  Values are whole seconds: a negative one, which Python would
    /// take and then spin on, is refused like anything else that will not
    /// parse. A zero polling interval is also refused to prevent repeated
    /// smartctl calls without a wait; a zero sync interval remains supported.
    fn reload(self, row: Result<Option<Vec<(String, String)>>, String>) -> Self {
        let row = match row {
            Ok(row) => row.unwrap_or_default(),
            Err(e) => return self.failed(&e),
        };
        let field = |name: &str, default: Duration| match row.iter().find(|(k, _)| k == name) {
            None => Ok(default),
            Some((_, v)) => v
                .trim()
                .parse::<u64>()
                .map_err(|_| format!("invalid literal for int() with base 10: '{v}'"))
                .and_then(|seconds| {
                    if name == "daemon_polling_interval" && seconds == 0 {
                        Err("daemon_polling_interval must be greater than zero".to_string())
                    } else {
                        Ok(Duration::from_secs(seconds))
                    }
                }),
        };
        let poll = match field("daemon_polling_interval", DEFAULT_POLL) {
            Ok(poll) => poll,
            Err(e) => return self.failed(&e),
        };
        let sync = match field("fsstats_sync_interval", DEFAULT_SYNC) {
            Ok(sync) => sync,
            Err(e) => return Self { poll, ..self }.failed(&e),
        };
        pmon_common::notice!("Polling Interval set to {} seconds", poll.as_secs());
        pmon_common::notice!("FSIO JSON file Interval set to {} seconds", sync.as_secs());
        Self { poll, sync }
    }

    /// Say that a reload failed, and carry on with `self`.
    fn failed(self, why: &str) -> Self {
        log::error!("Failed to retrieve CONFIG_DB intervals: {why}");
        pmon_common::notice!(
            "Intervals in use: polling={}, fsstats_sync={}",
            self.poll.as_secs(),
            self.sync.as_secs()
        );
        self
    }
}

/// Disks with current readings. Unavailable discovered disks are still kept
/// in sync_disks so their STATE_DB or previous JSON counters survive a restart.
fn tracked_disks(devices: &[StorageDeviceInfo]) -> Vec<String> {
    devices
        .iter()
        .filter(|d| d.available)
        .map(|d| d.name.clone())
        .collect()
}

fn formatted_time() -> String {
    chrono::Local::now().format(TIME_FORMAT).to_string()
}

/// Whether the next poll would overshoot the sync period.
///
/// Synced early rather than late: waiting for the overshoot puts the file a
/// whole poll interval behind, and on the default hour-and-a-day that is an
/// hour of counters lost to a power cut.
fn sync_due(since_sync: Duration, poll: Duration, sync: Duration) -> bool {
    since_sync + poll >= sync
}

/// Write `bytes` to `path` and wait for them to reach the disk.
///
/// `fs::write` returns once the page cache has the data.  A rename over the
/// old file is then atomic for every reader but not for a power cut: ext4 can
/// commit the rename before the data, and the file comes back empty -- which
/// the loader rejects, costing the baseline the write was there to keep.
fn write_synced(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let mut f = std::fs::File::create(path)?;
    f.write_all(bytes)?;
    f.sync_all()
}

/// Make the rename into `path` durable, as far as can be done.
///
/// The rename is an entry in the parent directory, and only an fsync of the
/// directory commits it.  Best-effort: by now the file is in place for every
/// reader, so a directory that will not sync costs durability across a power
/// cut and nothing else -- reporting the write as failed would be untrue, and
/// the caller would neither record the sync time nor restart its interval.
fn sync_parent_dir(path: &Path) {
    let dir = path
        .parent()
        .filter(|d| !d.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    if let Err(e) = std::fs::File::open(dir).and_then(|d| d.sync_all()) {
        log::warn!(
            "Unable to sync {} after writing {}: {e}",
            dir.display(),
            path.display()
        );
    }
}

/// Write the JSON file and record when, in both places that need to know.
///
/// Returns the time it recorded, so the caller can restart its interval from
/// the write that actually happened rather than from when it asked.  The path
/// is an argument so a test owns the file.
fn sync_to_disk_at(
    path: &Path,
    disks: &[String],
    table: &dyn TableLike,
    has_readable_disk: bool,
) -> Result<Option<String>, String> {
    // Never overwrite the baseline with nothing.  The file's whole job is to
    // carry per-disk lifetime counters across restarts; a document with no
    // disks in it silently resets them to zero, and the next boot has no way
    // of telling that apart from a genuinely fresh switch.
    if disks.is_empty() {
        return Ok(None);
    }
    pmon_common::notice!(
        "Syncing total and latest procfs reads and writes from STATE_DB to JSON file"
    );
    let when = formatted_time();
    // A table that cannot be read writes no file: the baseline already on disk
    // is worth more than one built from nothing.  Python's `sync_fsio_rw_json`
    // reads and dumps inside one `try`, so a failed `hget` skips the dump.
    let previous;
    let missing_counters = if has_readable_disk {
        previous = std::fs::read_to_string(path).ok();
        fsio::MissingCounters::RetainPrevious(previous.as_deref())
    } else {
        fsio::MissingCounters::CopyStateDb
    };
    let doc = match fsio::sync_inventory_document(disks, table, &when, missing_counters) {
        Ok(doc) => doc,
        Err(e) => {
            log::error!("Unable to sync state_db to disk: {e}");
            return Ok(None);
        }
    };

    // Written whole, synced, and then moved into place: a daemon killed
    // mid-write would otherwise leave a half-file, and a power cut an empty
    // one, either of which the loader rejects -- costing the baseline the file
    // exists to preserve.
    let tmp = path.with_extension("json.tmp");
    let written = write_synced(&tmp, doc.as_bytes()).and_then(|()| std::fs::rename(&tmp, path));
    if let Err(e) = written {
        // A file that will not write is what Python's `sync_fsio_rw_json`
        // returning False means: warned about, not fatal.  The counters stay
        // in STATE_DB and the next sync gets another go.
        log::error!("Unable to sync state_db to disk: {e}");
        let _ = std::fs::remove_file(&tmp);
        return Ok(None);
    }
    sync_parent_dir(path);

    // The table write is the one Python does not guard:
    // `stormond:DaemonStorage.write_sync_time_statedb` calls `hset` bare, so a
    // redis that has gone away ends the daemon rather than leaving it running
    // against a dead socket.
    table
        .set(
            FSSTATS_SYNC_KEY,
            &[
                ("successful_sync_time", when.clone()),
                ("boot_id", fsio::boot_id()?),
            ],
        )
        .map_err(|e| format!("Unable to record the sync time: {e}"))?;
    Ok(Some(when))
}

/// The daemon's loop, with everything it needs handed to it.
///
/// Separated from `main` so it can be driven by a test: `main` is the part that
/// cannot be -- it embeds an interpreter and opens a redis -- and this is the
/// part worth being sure of.
///
/// `first` is a reading `start` already took, used by the first cycle in
/// place of its own.  Every `get_storage_devices` runs smartctl once per disk,
/// and the start-up reading is moments old when the first cycle comes round;
/// taking it again would double the slowest thing this daemon does for no
/// newer answer.
#[allow(clippy::too_many_arguments)]
async fn run<S: StorageSource + ?Sized>(
    platform: &mut S,
    table: &dyn TableLike,
    config: Option<&dyn TableLike>,
    reconciler: &Reconciler,
    disks: &[String],
    json_path: &Path,
    mut first: Option<Vec<StorageDeviceInfo>>,
    cycles: &mut Cycles,
) -> i32 {
    let mut sync_disks = disks.to_vec();
    let mut has_readable_disk = !disks.is_empty();
    let mut intervals = Intervals::default();
    let mut last_sync = tokio::time::Instant::now();
    let mut read = Latch::new();

    let code = loop {
        // `stormond:DaemonStorage.get_configdb_intervals`, down to its warning
        // on every cycle when CONFIG_DB never opened.
        intervals = match config {
            Some(c) => intervals.reload(c.get(INTERVALS_KEY)),
            None => {
                log::warn!("CONFIG_DB connection not available, using default intervals");
                intervals
            }
        };

        let devices = match first.take() {
            Some(devices) => Ok(devices),
            None => platform.read_storage(cycles).await,
        };
        match devices {
            Ok(devices) => {
                has_readable_disk = devices.iter().any(|device| device.available);
                for device in &devices {
                    if !sync_disks.contains(&device.name) {
                        sync_disks.push(device.name.clone());
                    }
                }
                pmon_common::recovered!(read, "storage read recovered");
                publish_dynamic(&devices, reconciler, table);
            }
            Err(ReadError::Stopped(code)) => break code,
            Err(ReadError::Backend(e)) => {
                // Same `except` on the Python side, so the same level: the
                // read and the write it guards are one handler in
                // `stormond:DaemonStorage.get_dynamic_fields_update_state_db`.
                pmon_common::fail_once_notice!(
                    read,
                    "get_dynamic_fields_update_state_db() failed with: {e}"
                );
            }
        }

        match platform.next_cycle(cycles, intervals.poll).await {
            Tick::Exit(code) => break code,
            Tick::Cycle => {}
        }

        if !sync_disks.is_empty() && sync_due(last_sync.elapsed(), intervals.poll, intervals.sync) {
            match sync_to_disk_at(json_path, &sync_disks, table, has_readable_disk) {
                Ok(Some(_)) => last_sync = tokio::time::Instant::now(),
                // Not reset, so a sync that did not happen is tried again at
                // the next poll, at the price of these two lines each poll
                // while the file stays unwritable.  Python stamps its sync
                // time before it opens the file
                // (`stormond:DaemonStorage.sync_fsio_rw_json`), so there a
                // file that will not write waits out the whole period, and
                // the baseline on disk ages a day for one failed open.
                Ok(None) => log::warn!("Unable to sync latest and total procfs RW to disk"),
                Err(e) => {
                    log::error!("{e}");
                    break ERR_DB_WRITE;
                }
            }
        }
    };

    // The last thing the daemon does, and the reason a planned reboot does not
    // lose the lifetime totals: STATE_DB does not survive one and this file
    // does.  Note what is *not* here -- the table is left in place, because it
    // is the baseline the next start reads when the switch stayed up.
    //
    // A failure here is only logged, including the table write: the process is
    // already leaving, so there is no connection left to recover by leaving
    // again.
    if !sync_disks.is_empty() {
        match sync_to_disk_at(json_path, &sync_disks, table, has_readable_disk) {
            Ok(Some(_)) => {}
            Ok(None) => log::warn!("Unable to sync latest and total procfs RW to disk"),
            Err(e) => log::warn!("{e}"),
        }
    }
    // `stormond:DaemonStorage.signal_handler` says this once its sync is
    // done, between "Caught signal" and the daemon's own "Shutting down".
    if let Some(name) = signal_name(code) {
        pmon_common::notice!("Exiting with {name}");
    }
    code
}

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let mut cycles =
        Cycles::signals_logged(SignalLog::Notice).expect("failed to install the signal handlers");
    let args = Args::parse();
    logging::init(SYSLOG_IDENTIFIER);
    pmon_common::notice!("Starting Storage Monitoring Daemon");

    let platform = match platform_provider::open(SYSLOG_IDENTIFIER, args.platform_api) {
        Ok(p) => p,
        Err(e) => {
            log::error!("Failed to load the storage utility: {e}");
            std::process::exit(STORAGEUTIL_LOAD_ERROR);
        }
    };

    let mut platform = match StorageWorker::new(platform) {
        Ok(worker) => worker,
        Err(error) => {
            log::error!("Failed to start the storage reader: {error}");
            std::process::exit(STORAGEUTIL_LOAD_ERROR);
        }
    };

    // Signal handling was installed before vendor initialization. The bridge
    // preserves those dispositions when this or another platform handle opens.
    let code = start(
        &mut platform,
        &db::open,
        Path::new(FSIO_RW_JSON_FILE),
        // stormond's own `signal_handler` announces at NOTICE, where the
        // other daemons' `log_info` is dropped.
        &mut cycles,
    )
    .await;

    pmon_common::notice!("Shutting down Storage Monitoring Daemon");
    platform.shutdown().await;
    std::process::exit(code);
}

/// Open the table, read both baselines, publish the static rows, and run.
///
/// The baseline reading is the part worth being able to drive: this daemon
/// exists to carry lifetime counters across a reboot, and both sources of them
/// -- the JSON file and the table the last run left -- are read here, before
/// anything is published over the top.
async fn start<S: StorageSource + ?Sized>(
    platform: &mut S,
    open: db::Opener<'_>,
    json_path: &Path,
    cycles: &mut Cycles,
) -> i32 {
    // A STATE_DB that will not open is a lost redis, not a missing storage
    // utility, and leaves with the code for that.
    let table = match open(db::STATE_DB, STORAGE_DEVICE_TABLE) {
        Ok(t) => t,
        Err(e) => {
            log::error!("Failed to connect to STATE_DB: {e}");
            return ERR_DB_WRITE;
        }
    };
    // Opened once and kept: reconnecting per cycle is what the comment on
    // `stormond:DaemonStorage.config_db` calls out as a resource leak it had.
    // Not fatal, as in Python: without it the intervals stay at their
    // defaults and every cycle says so -- but the reason is said here, once,
    // because no later line carries it.
    let config = match open(CONFIG_DB, STORMOND_CONFIG_TABLE) {
        Ok(c) => {
            pmon_common::notice!("CONFIG_DB connection established successfully");
            Some(c)
        }
        Err(e) => {
            log::error!("Failed to establish CONFIG_DB connection: {e}");
            None
        }
    };

    // A storage constructor failure propagates through the facade, so exit
    // with the reason and let supervisord retry. A successful empty inventory
    // remains valid for a platform with no disks.
    let devices = match platform.read_storage(cycles).await {
        Ok(devices) => devices,
        Err(ReadError::Stopped(code)) => return code,
        Err(ReadError::Backend(e)) => {
            log::error!("Failed to load the storage utility: {e}");
            return STORAGEUTIL_LOAD_ERROR;
        }
    };
    let disks = tracked_disks(&devices);

    // Both baselines are read before anything is published: the STATE_DB one is
    // about to be overwritten by this cycle's own numbers.
    let json_text = Reconciler::read_json_file(json_path);
    let discovered: Vec<String> = devices.iter().map(|d| d.name.clone()).collect();
    if discovered.is_empty() {
        log::warn!("No storage devices discovered; periodic sync is disabled");
    }
    let reconciler =
        Reconciler::load_known(&disks, &discovered, json_text.as_deref(), table.as_ref());
    if reconciler.baseline() == fsio::Baseline::Mixed {
        pmon_common::notice!("Reconciling lifetime counters per disk: mixed baselines; disks without a baseline start from since-boot counters");
    } else {
        log::info!(
            "Reconciling lifetime counters against {:?}",
            reconciler.baseline()
        );
    }

    publish_static(&devices, table.as_ref());

    run(
        platform,
        table.as_ref(),
        config.as_deref(),
        &reconciler,
        &disks,
        json_path,
        Some(devices),
        cycles,
    )
    .await
}

#[cfg(test)]
mod tests {
    use super::*;
    use pmon_common::db::MockTable;

    fn seed_sync_counters(table: &MockTable) {
        table
            .set(
                "sda",
                &[
                    ("latest_fsio_reads", "5".into()),
                    ("latest_fsio_writes", "6".into()),
                    ("total_fsio_reads", "7".into()),
                    ("total_fsio_writes", "8".into()),
                ],
            )
            .unwrap();
    }

    #[test]
    fn sigterm_syncs_while_the_storage_worker_is_blocked() {
        const CHILD: &str = "STORMOND_BLOCKED_READ_CHILD";
        if std::env::var_os(CHILD).is_none() {
            let mut child = std::process::Command::new(std::env::current_exe().unwrap())
                .args([
                    "--exact",
                    "tests::sigterm_syncs_while_the_storage_worker_is_blocked",
                ])
                .env(CHILD, "1")
                .stdout(std::process::Stdio::piped())
                .stderr(std::process::Stdio::piped())
                .spawn()
                .unwrap();
            let deadline = std::time::Instant::now() + Duration::from_secs(8);
            while child.try_wait().unwrap().is_none() {
                if std::time::Instant::now() >= deadline {
                    child.kill().unwrap();
                    let output = child.wait_with_output().unwrap();
                    panic!(
                        "blocked-read shutdown timed out: {}{}",
                        String::from_utf8_lossy(&output.stdout),
                        String::from_utf8_lossy(&output.stderr)
                    );
                }
                std::thread::sleep(Duration::from_millis(10));
            }
            let output = child.wait_with_output().unwrap();
            assert!(
                output.status.success(),
                "{}{}",
                String::from_utf8_lossy(&output.stdout),
                String::from_utf8_lossy(&output.stderr)
            );
            return;
        }

        struct Slow {
            calls: std::sync::atomic::AtomicUsize,
            blocked: std::sync::mpsc::Sender<()>,
            release: std::sync::Mutex<std::sync::mpsc::Receiver<()>>,
            finished: std::sync::Arc<std::sync::atomic::AtomicBool>,
        }
        impl PlatformApi for Slow {
            fn get_storage_devices(
                &self,
            ) -> Result<Vec<StorageDeviceInfo>, platform_api::PlatformError> {
                let call = self.calls.fetch_add(1, std::sync::atomic::Ordering::SeqCst) + 1;
                if call == 2 {
                    self.blocked.send(()).unwrap();
                    self.release.lock().unwrap().recv().unwrap();
                    self.finished
                        .store(true, std::sync::atomic::Ordering::SeqCst);
                }
                Ok(vec![disk("sda")])
            }
        }
        let (blocked, observed) = std::sync::mpsc::channel();
        let (release, wait) = std::sync::mpsc::channel();
        let finished = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let mut worker = StorageWorker::new(Slow {
            calls: std::sync::atomic::AtomicUsize::new(0),
            blocked,
            release: std::sync::Mutex::new(wait),
            finished: std::sync::Arc::clone(&finished),
        })
        .unwrap();
        let table = MockTable::new();
        let config = MockTable::new();
        config
            .set(INTERVALS_KEY, &[("daemon_polling_interval", "1".into())])
            .unwrap();
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("fsio.json");
        let mut cycles = Cycles::signals_logged(SignalLog::Notice).unwrap();
        let signal = std::thread::spawn(move || {
            observed.recv_timeout(Duration::from_secs(3)).unwrap();
            assert!(std::process::Command::new("kill")
                .args(["-TERM", &std::process::id().to_string()])
                .status()
                .unwrap()
                .success());
        });
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap();
        runtime.block_on(async {
            let open = |_: &str, name: &str| -> Result<Box<dyn TableLike>, String> {
                Ok(Box::new(if name == STORAGE_DEVICE_TABLE {
                    table.clone()
                } else {
                    config.clone()
                }))
            };
            let began = std::time::Instant::now();
            assert_eq!(start(&mut worker, &open, &path, &mut cycles).await, 143);
            assert!(
                !finished.load(std::sync::atomic::Ordering::SeqCst),
                "the vendor call is still blocked"
            );
            let saved: serde_json::Value =
                serde_json::from_str(&std::fs::read_to_string(&path).unwrap()).unwrap();
            assert_eq!(
                saved["sda"]["total_fsio_reads"].as_str(),
                table.field("sda", "total_fsio_reads").as_deref()
            );
            assert!(saved["boot_id"].as_str().is_some());
            assert!(table
                .field(FSSTATS_SYNC_KEY, "successful_sync_time")
                .is_some());
            worker.shutdown().await;
            assert!(
                began.elapsed() < Duration::from_secs(3),
                "sync/exit must not wait for vendor completion"
            );
            release.send(()).unwrap();
        });
        signal.join().unwrap();
    }

    fn disk(name: &str) -> StorageDeviceInfo {
        StorageDeviceInfo {
            name: name.to_string(),
            available: true,
            model: "SAMSUNG MZ".to_string(),
            serial: "S3Z".to_string(),
            firmware: "EDA7602Q".to_string(),
            health: "98".to_string(),
            temperature: "31".to_string(),
            disk_io_reads: "100".to_string(),
            disk_io_writes: "200".to_string(),
            reserved_blocks: "1".to_string(),
            fs_io_reads: Some(4242),
            fs_io_writes: Some(2121),
            static_error: None,
            error: None,
        }
    }

    #[test]
    fn the_static_row_is_the_model_and_the_serial() {
        let t = MockTable::new();
        publish_static(&[disk("sda")], &t);
        assert_eq!(
            t.field("sda", "device_model").as_deref(),
            Some("SAMSUNG MZ")
        );
        assert_eq!(t.field("sda", "serial").as_deref(), Some("S3Z"));
    }

    /// A disk whose getter raised costs only itself, as Python's per-device
    /// `except` does: the static half says so at ERR, the dynamic half at
    /// NOTICE, and the other disk is published.
    #[test]
    fn a_disk_whose_getter_raised_is_skipped_with_pythons_line() {
        let log = pmon_common::logging::capture();
        let t = MockTable::new();
        let mut broken = disk("sda");
        broken.static_error = Some("smartctl failed".to_string());
        broken.error = Some("smartctl timed out".to_string());
        publish_static(&[broken.clone(), disk("sdb")], &t);
        publish_dynamic(&[broken, disk("sdb")], &Reconciler::default(), &t);
        assert!(log.logged(
            log::Level::Error,
            "get_static_fields_update_state_db() failed with: smartctl failed"
        ));
        assert!(log.logged(
            log::Level::Info,
            "get_dynamic_fields_update_state_db() failed with: smartctl timed out"
        ));
        assert_eq!(t.row("sda"), None);
        assert_eq!(t.field("sdb", "serial").as_deref(), Some("S3Z"));
        assert_eq!(t.field("sdb", "firmware").as_deref(), Some("EDA7602Q"));
    }

    /// A disk no utility class handles gets no row at all -- not a row of N/A.
    /// `show platform ssdhealth` iterates the table, and an empty row would
    /// print a disk it cannot say anything about.
    #[test]
    fn a_disk_with_no_utility_class_gets_no_row() {
        let t = MockTable::new();
        let mut d = disk("sdb");
        d.available = false;
        publish_static(&[d.clone()], &t);
        publish_dynamic(&[d], &Reconciler::default(), &t);
        assert!(t.is_empty());
    }

    /// A disk no utility class handles is not one whose counters are carried:
    /// it has no row to carry them in.
    #[test]
    fn only_a_readable_disk_is_tracked() {
        let mut sdb = disk("sdb");
        sdb.available = false;
        assert_eq!(tracked_disks(&[disk("sda"), sdb]), vec!["sda".to_string()]);
    }

    /// An unreadable disk beside a readable one leaves both baselines usable.
    /// Tracked, it would fail the STATE_DB row count and put nulls in the file,
    /// and every restart would start the totals over.
    #[test]
    fn an_unreadable_disk_does_not_cost_the_baselines() {
        let mut sdb = disk("sdb");
        sdb.available = false;
        let devices = [disk("sda"), sdb];
        let disks = tracked_disks(&devices);

        // What a previous run left behind: its rows and the sync time.
        let t = MockTable::new();
        publish_static(&devices, &t);
        publish_dynamic(&devices, &Reconciler::default(), &t);
        t.set(
            fsio::FSSTATS_SYNC_KEY,
            &[
                ("successful_sync_time", "x".to_string()),
                ("boot_id", fsio::boot_id().unwrap()),
            ],
        )
        .unwrap();
        assert_eq!(
            Reconciler::load(&disks, None, &t).baseline(),
            fsio::Baseline::StateDb
        );

        // And the file it synced, read with STATE_DB gone.
        let doc = fsio::sync_document(&disks, &t, "now").unwrap();
        let r = Reconciler::load(&disks, Some(&doc), &MockTable::new());
        assert_eq!(r.baseline(), fsio::Baseline::Json);
    }

    /// A table that cannot be read leaves the file as it was.
    #[test]
    fn a_table_that_cannot_be_read_does_not_overwrite_the_file() {
        let d = tempfile::tempdir().unwrap();
        let path = d.path().join("fsio-rw-stats.json");
        std::fs::write(&path, "previous").unwrap();
        let t = MockTable::new();
        t.fail_reads("redis gone");
        assert!(sync_to_disk_at(&path, &["sda".to_string()], &t, true)
            .unwrap()
            .is_none());
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "previous");
    }

    #[test]
    fn the_dynamic_row_carries_the_readings_and_the_reconciled_totals() {
        let t = MockTable::new();
        publish_dynamic(&[disk("sda")], &Reconciler::default(), &t);
        assert_eq!(t.field("sda", "health").as_deref(), Some("98"));
        assert_eq!(t.field("sda", "latest_fsio_reads").as_deref(), Some("4242"));
        // No baseline: this cycle's reading is the total.
        assert_eq!(t.field("sda", "total_fsio_reads").as_deref(), Some("4242"));
        assert!(t.field("sda", "last_sync_time").is_some());
    }

    #[test]
    fn negative_kernel_counters_retain_the_last_published_values() {
        for readings in [(Some(-1), Some(1)), (Some(1), Some(-1))] {
            let table = MockTable::new();
            publish_dynamic(&[disk("sda")], &Reconciler::default(), &table);
            let before: Vec<_> = fsio::SYNC_FIELDS
                .iter()
                .map(|field| table.field("sda", field))
                .collect();
            let mut device = disk("sda");
            device.fs_io_reads = readings.0;
            device.fs_io_writes = readings.1;
            publish_dynamic(&[device], &Reconciler::default(), &table);
            let after: Vec<_> = fsio::SYNC_FIELDS
                .iter()
                .map(|field| table.field("sda", field))
                .collect();
            assert_eq!(before, after);
        }
    }

    /// Both counters at 0 is a failed read (the disk went read-only), so the
    /// last known-good values stay, and the totals never go backwards.
    #[test]
    fn a_failed_counter_read_keeps_the_last_known_good_values() {
        let log = pmon_common::logging::capture();
        let t = MockTable::new();
        t.set(
            "sda",
            &[
                ("latest_fsio_reads", "20706101".to_string()),
                ("latest_fsio_writes", "20706102".to_string()),
                ("total_fsio_reads", "20938935".to_string()),
                ("total_fsio_writes", "20938936".to_string()),
            ],
        )
        .unwrap();
        let mut d = disk("sda");
        d.fs_io_reads = Some(0);
        d.fs_io_writes = Some(0);
        publish_dynamic(&[d], &Reconciler::default(), &t);
        assert_eq!(
            t.field("sda", "latest_fsio_reads").as_deref(),
            Some("20706101")
        );
        assert_eq!(
            t.field("sda", "latest_fsio_writes").as_deref(),
            Some("20706102")
        );
        assert_eq!(
            t.field("sda", "total_fsio_reads").as_deref(),
            Some("20938935")
        );
        assert_eq!(
            t.field("sda", "total_fsio_writes").as_deref(),
            Some("20938936")
        );
        assert_eq!(
            t.field("sda", "health").as_deref(),
            Some("98"),
            "the rest still publishes"
        );
        assert!(log.logged(
            log::Level::Warn,
            "FSIO counters unavailable for sda. Retaining last known-good FSIO values."
        ));
        assert!(
            log.logged(
                log::Level::Info,
                "Latest FSIO Reads: 0, Latest FSIO Writes: 0"
            ),
            "the log still shows the failed read"
        );
    }

    /// With nothing published yet and no baseline there is no last good
    /// value, and Python's `_get_last_fsio_statedb_value` answers "0".
    #[test]
    fn a_failed_counter_read_with_nothing_before_it_publishes_zero() {
        let t = MockTable::new();
        let mut d = disk("sda");
        d.fs_io_reads = Some(0);
        d.fs_io_writes = Some(0);
        publish_dynamic(&[d], &Reconciler::default(), &t);
        assert_eq!(t.field("sda", "latest_fsio_reads").as_deref(), Some("0"));
        assert_eq!(t.field("sda", "total_fsio_writes").as_deref(), Some("0"));
    }

    /// After a cold boot nothing is published yet, but the file baseline holds
    /// the lifetime totals: an idle disk (both counters at 0) keeps them, as
    /// Python's `_get_last_fsio_statedb_value` does, while its latest counters
    /// restarted at 0 with the boot.
    #[test]
    fn a_failed_counter_read_after_a_cold_boot_keeps_the_file_totals() {
        let doc = r#"{"sda": {"latest_fsio_reads": "50", "latest_fsio_writes": "60",
            "total_fsio_reads": "500", "total_fsio_writes": "600"}}"#;
        let t = MockTable::new();
        let r = Reconciler::load(&["sda".to_string()], Some(doc), &t);
        assert_eq!(r.baseline(), fsio::Baseline::Json);
        let mut d = disk("sda");
        d.fs_io_reads = Some(0);
        d.fs_io_writes = Some(0);
        publish_dynamic(&[d], &r, &t);
        assert_eq!(t.field("sda", "latest_fsio_reads").as_deref(), Some("0"));
        assert_eq!(t.field("sda", "latest_fsio_writes").as_deref(), Some("0"));
        assert_eq!(t.field("sda", "total_fsio_reads").as_deref(), Some("500"));
        assert_eq!(t.field("sda", "total_fsio_writes").as_deref(), Some("600"));
    }

    /// One counter at 0 is an idle direction, not a failed read.
    #[test]
    fn one_counter_at_zero_is_reconciled_as_usual() {
        let t = MockTable::new();
        t.set("sda", &[("total_fsio_reads", "999".to_string())])
            .unwrap();
        let mut d = disk("sda");
        d.fs_io_reads = Some(0);
        publish_dynamic(&[d], &Reconciler::default(), &t);
        assert_eq!(t.field("sda", "latest_fsio_reads").as_deref(), Some("0"));
        assert_eq!(t.field("sda", "total_fsio_writes").as_deref(), Some("2121"));
    }

    /// Reading the last good values happens inside Python's per-device try,
    /// so a STATE_DB that will not answer skips the disk with its NOTICE.
    #[test]
    fn a_failed_counter_read_that_cannot_reach_state_db_skips_the_disk() {
        let log = pmon_common::logging::capture();
        let t = MockTable::new();
        t.fail_reads("redis went away");
        let mut d = disk("sda");
        d.fs_io_reads = Some(0);
        d.fs_io_writes = Some(0);
        publish_dynamic(&[d], &Reconciler::default(), &t);
        assert!(
            t.field("sda", "health").is_none(),
            "nothing published for the disk"
        );
        assert!(log.logged(
            log::Level::Info,
            "get_dynamic_fields_update_state_db() failed with: redis went away"
        ));
    }

    /// A counter that could not be read at all is the same case as both at
    /// 0: the last known-good values stay, and the rest of the row publishes.
    #[test]
    fn a_disk_with_no_reading_keeps_the_last_known_good_values() {
        let log = pmon_common::logging::capture();
        let t = MockTable::new();
        publish_dynamic(&[disk("sda")], &Reconciler::default(), &t);
        let mut d = disk("sda");
        d.fs_io_reads = None;
        d.health = "97".to_string();
        publish_dynamic(&[d], &Reconciler::default(), &t);
        assert_eq!(t.field("sda", "latest_fsio_reads").as_deref(), Some("4242"));
        assert_eq!(t.field("sda", "total_fsio_writes").as_deref(), Some("2121"));
        assert_eq!(
            t.field("sda", "health").as_deref(),
            Some("97"),
            "the rest still publishes"
        );
        assert!(
            log.logged(
                log::Level::Info,
                "Latest FSIO Reads: N/A, Latest FSIO Writes: 2121"
            ),
            "the log still shows the reading that failed"
        );
    }

    /// And the reason it has to: these four fields are what both baselines
    /// are read from.  An "N/A" in them would void the STATE_DB one at the
    /// next restart and, once synced, the file -- for every disk at once.
    #[test]
    fn a_disk_with_no_reading_leaves_both_baselines_usable() {
        let disks = ["sda".to_string()];
        let t = MockTable::new();
        publish_dynamic(&[disk("sda")], &Reconciler::default(), &t);
        let mut d = disk("sda");
        d.fs_io_writes = None;
        publish_dynamic(&[d], &Reconciler::default(), &t);
        t.set(
            FSSTATS_SYNC_KEY,
            &[
                ("successful_sync_time", "x".to_string()),
                ("boot_id", fsio::boot_id().unwrap()),
            ],
        )
        .unwrap();

        assert_eq!(
            Reconciler::load(&disks, None, &t).baseline(),
            fsio::Baseline::StateDb
        );
        let doc = fsio::sync_document(&disks, &t, "now").unwrap();
        let r = Reconciler::load(&disks, Some(&doc), &MockTable::new());
        assert_eq!(r.baseline(), fsio::Baseline::Json);
    }

    /// Synced early rather than late: waiting for the overshoot puts the file
    /// a whole poll interval behind, and on the default hour-and-a-day that is
    /// an hour of counters lost to a power cut.
    #[test]
    fn the_sync_fires_before_the_period_would_be_overshot() {
        let (poll, sync) = (Duration::from_secs(3600), Duration::from_secs(86400));
        assert!(!sync_due(Duration::from_secs(0), poll, sync));
        assert!(
            !sync_due(Duration::from_secs(82799), poll, sync),
            "one poll short"
        );
        assert!(
            sync_due(Duration::from_secs(82800), poll, sync),
            "the next poll would overshoot"
        );
        assert!(
            sync_due(Duration::from_secs(90000), poll, sync),
            "and after it, always"
        );
    }

    /// A poll longer than the sync period syncs every cycle, which is the only
    /// thing it can do -- and is what an operator asking for that has asked for.
    #[test]
    fn a_poll_longer_than_the_sync_period_syncs_every_cycle() {
        assert!(sync_due(
            Duration::ZERO,
            Duration::from_secs(600),
            Duration::from_secs(300)
        ));
    }

    /// The file is written whole and moved into place, so a daemon killed
    /// mid-write leaves the previous one rather than half of a new one -- which
    /// the loader would reject, costing the baseline the file exists for.
    #[test]
    fn the_file_is_written_atomically_and_reads_back() {
        let d = tempfile::tempdir().unwrap();
        let path = d.path().join("fsio-rw-stats.json");
        let t = MockTable::new();
        t.set(
            "sda",
            &[
                ("latest_fsio_reads", "5".to_string()),
                ("latest_fsio_writes", "6".to_string()),
                ("total_fsio_reads", "7".to_string()),
                ("total_fsio_writes", "8".to_string()),
            ],
        )
        .unwrap();

        let when = sync_to_disk_at(&path, &["sda".to_string()], &t, true)
            .unwrap()
            .expect("written");
        assert_eq!(
            t.field(FSSTATS_SYNC_KEY, "successful_sync_time").as_deref(),
            Some(when.as_str())
        );
        assert!(
            !path.with_extension("json.tmp").exists(),
            "the temporary file is moved, not left"
        );

        let text = std::fs::read_to_string(&path).unwrap();
        let r = Reconciler::load(&["sda".to_string()], Some(&text), &MockTable::new());
        assert_eq!(
            r.totals("sda", 10, 10),
            (12, 12),
            "same-boot file recovery adds only the unrecorded delta"
        );
    }

    #[test]
    fn missing_or_malformed_counters_leave_the_saved_file_unchanged() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("fsio.json");
        let table = MockTable::new();
        seed_sync_counters(&table);
        assert!(sync_to_disk_at(&path, &["sda".into()], &table, true)
            .unwrap()
            .is_some());
        let saved = std::fs::read(&path).unwrap();
        let stamp = table.field(FSSTATS_SYNC_KEY, "successful_sync_time");
        table.hdel("sda", "latest_fsio_reads").unwrap();
        assert!(sync_to_disk_at(&path, &["sda".into()], &table, true)
            .unwrap()
            .is_none());
        assert_eq!(std::fs::read(&path).unwrap(), saved);
        table
            .set("sda", &[("latest_fsio_reads", "not-a-counter".into())])
            .unwrap();
        assert!(sync_to_disk_at(&path, &["sda".into()], &table, true)
            .unwrap()
            .is_none());
        assert_eq!(std::fs::read(&path).unwrap(), saved);
        assert_eq!(table.field(FSSTATS_SYNC_KEY, "successful_sync_time"), stamp);
        assert!(!path.with_extension("json.tmp").exists());
    }

    /// The directory sync after the rename is best-effort: one that fails is
    /// warned about, and the write it follows has still happened.
    #[test]
    fn a_directory_that_will_not_sync_is_only_warned_about() {
        let log = pmon_common::logging::capture();
        sync_parent_dir(Path::new("/nonexistent/dir/f.json"));
        assert!(log.logged(log::Level::Warn, "Unable to sync /nonexistent/dir"));
    }

    /// A bare file name syncs the current directory, not the empty path --
    /// which `File::open` refuses, and would warn on every sync.
    #[test]
    fn a_bare_file_name_syncs_the_current_directory() {
        let log = pmon_common::logging::capture();
        sync_parent_dir(Path::new("fsio-rw-stats.json"));
        assert!(!log.contains("Unable to sync"));
    }

    /// The synced write leaves exactly the bytes asked for, replacing what
    /// was there rather than appending to it.
    #[test]
    fn a_synced_write_replaces_the_file_with_the_bytes() {
        let d = tempfile::tempdir().unwrap();
        let path = d.path().join("f.json");
        std::fs::write(&path, "an older and longer document").unwrap();
        write_synced(&path, b"{}").unwrap();
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "{}");
    }

    /// A path that cannot be written is reported and not fatal: the daemon
    /// keeps publishing to STATE_DB, which is the baseline that survives a
    /// crash even when the one that survives a reboot cannot be written.
    ///
    /// A real disk is passed: with an empty list the call short-circuits on
    /// the guard below and the unwritable path is never reached, which would
    /// leave this test passing without testing anything.
    #[test]
    fn a_file_that_cannot_be_written_is_not_fatal() {
        let t = MockTable::new();
        seed_sync_counters(&t);
        let disks = vec!["sda".to_string()];
        let path = Path::new("/nonexistent/dir/f.json");
        assert!(sync_to_disk_at(path, &disks, &t, true).unwrap().is_none());
    }

    /// Syncing with no disks would write `{"successful_sync_time": ...}` and
    /// nothing else, wiping the per-disk lifetime counters the file exists to
    /// carry across reboots -- and the next boot cannot tell that apart from a
    /// genuinely fresh switch.  Seen on hardware: the platform facade was
    /// missing `get_storage_devices`, the daemon carried on with no disks, and
    /// the shutdown sync destroyed the baseline.
    #[test]
    fn a_sync_with_no_disks_leaves_the_baseline_alone() {
        let d = tempfile::tempdir().unwrap();
        let path = d.path().join("fsio-rw-stats.json");
        std::fs::write(
            &path,
            r#"{"sda":{"total_fsio_reads":"7"},"successful_sync_time":"then"}"#,
        )
        .unwrap();

        let t = MockTable::new();
        assert!(
            sync_to_disk_at(&path, &[], &t, false).unwrap().is_none(),
            "nothing was written"
        );

        let after = std::fs::read_to_string(&path).unwrap();
        assert!(
            after.contains("\"sda\""),
            "the existing baseline survived: {after}"
        );
    }

    /// A STATE_DB that will not take the sync time is reported as an error,
    /// not folded into the "could not write the file" case.
    ///
    /// The two are not the same failure: an unwritable file costs the reboot
    /// baseline and nothing else, while an unwritable table means redis is
    /// gone -- and since `DBConnector` never reconnects, every later poll
    /// would publish into nothing.  Python separates them the same way, by
    /// guarding the file write and leaving the `hset` bare.
    #[test]
    fn a_table_that_will_not_take_the_sync_time_is_an_error() {
        let d = tempfile::tempdir().unwrap();
        let path = d.path().join("fsio-rw-stats.json");
        let t = MockTable::new();
        seed_sync_counters(&t);
        t.fail_writes("redis is gone");

        let e = sync_to_disk_at(&path, &["sda".to_string()], &t, true)
            .expect_err("a table that will not take the sync time has to be reported");
        assert!(
            e.contains("sync time"),
            "the error says what could not be recorded: {e}"
        );
        assert!(
            path.exists(),
            "the file was still written -- only the table write failed"
        );
    }

    struct FakePlatform {
        devices: Vec<StorageDeviceInfo>,
        fail: bool,
        calls: std::sync::atomic::AtomicUsize,
    }

    impl PlatformApi for FakePlatform {
        fn get_storage_devices(
            &self,
        ) -> Result<Vec<StorageDeviceInfo>, platform_api::PlatformError> {
            self.calls.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            if self.fail {
                return Err(platform_api::PlatformError::Backend(
                    "smartctl missing".into(),
                ));
            }
            Ok(self.devices.clone())
        }
    }

    /// The loop publishes every cycle and syncs on the way out, which is what
    /// makes a planned reboot keep the lifetime totals.
    #[tokio::test]
    async fn the_loop_publishes_each_cycle_and_syncs_on_the_way_out() {
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let path = d.path().join("f.json");
        let t = MockTable::new();
        let mut p = FakePlatform {
            devices: vec![disk("sda")],
            fail: false,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 2,
            code: 143,
        };

        let code = run(
            &mut p,
            &t,
            None,
            &Reconciler::default(),
            &["sda".to_string()],
            &path,
            None,
            &mut cycles,
        )
        .await;
        assert_eq!(code, 143);
        assert_eq!(
            p.calls.load(std::sync::atomic::Ordering::SeqCst),
            3,
            "published before each wait, including the last"
        );
        assert_eq!(t.field("sda", "total_fsio_reads").as_deref(), Some("4242"));
        assert!(
            path.exists(),
            "the shutdown sync is what a reboot depends on"
        );
    }

    /// A daemon stopped by a signal says so once it has synced, in
    /// `stormond:DaemonStorage.signal_handler`'s words; one that stopped for
    /// any other reason has no signal to name.
    #[tokio::test]
    async fn a_signal_is_named_after_the_shutdown_sync() {
        tokio::time::pause();
        let cases = [
            (143, Some("Exiting with SIGTERM")),
            (130, Some("Exiting with SIGINT")),
            (1, None),
        ];
        for (code, said) in cases {
            let log = pmon_common::logging::capture();
            let d = tempfile::tempdir().unwrap();
            let path = d.path().join("f.json");
            let t = MockTable::new();
            let mut p = FakePlatform {
                devices: vec![disk("sda")],
                fail: false,
                calls: Default::default(),
            };
            let mut cycles = Cycles::Fixed { remaining: 0, code };

            run(
                &mut p,
                &t,
                None,
                &Reconciler::default(),
                &["sda".to_string()],
                &path,
                None,
                &mut cycles,
            )
            .await;
            assert!(log.logged(
                log::Level::Info,
                "Syncing total and latest procfs reads and writes from STATE_DB to JSON file"
            ));
            match said {
                Some(line) => assert!(log.logged(log::Level::Info, line), "{code}"),
                None => assert!(!log.contains("Exiting with"), "{code}"),
            }
        }
    }

    /// The table survives: it is the baseline the next start reads when the
    /// switch stayed up and only the daemon restarted.
    #[tokio::test]
    async fn the_loop_does_not_clear_the_table_on_the_way_out() {
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        let mut p = FakePlatform {
            devices: vec![disk("sda")],
            fail: false,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 1,
            code: 0,
        };
        run(
            &mut p,
            &t,
            None,
            &Reconciler::default(),
            &["sda".to_string()],
            &d.path().join("f.json"),
            None,
            &mut cycles,
        )
        .await;
        assert!(!t.is_empty(), "STATE_DB is the crash baseline");
    }

    /// A read that fails publishes nothing and does not blank what is there.
    #[tokio::test]
    async fn a_failing_read_leaves_the_table_as_it_was() {
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        publish_dynamic(&[disk("sda")], &Reconciler::default(), &t);
        let before = t.field("sda", "total_fsio_reads");

        let mut p = FakePlatform {
            devices: vec![],
            fail: true,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 2,
            code: 0,
        };
        run(
            &mut p,
            &t,
            None,
            &Reconciler::default(),
            &["sda".to_string()],
            &d.path().join("f.json"),
            None,
            &mut cycles,
        )
        .await;
        assert_eq!(t.field("sda", "total_fsio_reads"), before);
    }

    /// A platform that retunes CONFIG_DB every time it is read, so each cycle
    /// finds a different polling interval waiting for it.
    struct Retuning {
        config: MockTable,
        calls: std::sync::atomic::AtomicU64,
    }

    impl PlatformApi for Retuning {
        fn get_storage_devices(
            &self,
        ) -> Result<Vec<StorageDeviceInfo>, platform_api::PlatformError> {
            let call = self.calls.fetch_add(1, std::sync::atomic::Ordering::SeqCst) + 1;
            // Read after this cycle's reload, so it is the next cycle's value.
            let next = (60 * (call + 1)).to_string();
            self.config
                .set(INTERVALS_KEY, &[("daemon_polling_interval", next)])
                .unwrap();
            Ok(vec![disk("sda")])
        }
    }

    /// CONFIG_DB is re-read every cycle, so a change takes effect without a
    /// restart -- which is the point of the intervals being there at all.
    ///
    /// The row changes between cycles and each cycle announces the value it
    /// found, so a reload that ran once, or ran but kept the first answer,
    /// shows up as a missing or repeated line.
    #[tokio::test]
    async fn the_intervals_are_re_read_every_cycle() {
        let log = pmon_common::logging::capture();
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        let config = MockTable::new();
        config
            .set(
                INTERVALS_KEY,
                &[("daemon_polling_interval", "60".to_string())],
            )
            .unwrap();
        let mut p = Retuning {
            config: config.clone(),
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 2,
            code: 0,
        };

        run(
            &mut p,
            &t,
            Some(&config),
            &Reconciler::default(),
            &["sda".to_string()],
            &d.path().join("f.json"),
            None,
            &mut cycles,
        )
        .await;
        assert_eq!(
            p.calls.load(std::sync::atomic::Ordering::SeqCst),
            3,
            "three passes"
        );
        for secs in [60, 120, 180] {
            assert!(
                log.logged(
                    log::Level::Info,
                    &format!("Polling Interval set to {secs} seconds")
                ),
                "the pass that found {secs} announced it"
            );
        }
    }

    /// CONFIG_DB set to sync every poll, so every cycle of a test is a sync.
    fn sync_every_cycle() -> MockTable {
        let config = MockTable::new();
        config
            .set(
                INTERVALS_KEY,
                &[
                    ("daemon_polling_interval", "60".to_string()),
                    ("fsstats_sync_interval", "60".to_string()),
                ],
            )
            .unwrap();
        config
    }

    fn sync_times(t: &MockTable) -> usize {
        t.writes()
            .iter()
            .filter(|(key, field)| key == FSSTATS_SYNC_KEY && field == "successful_sync_time")
            .count()
    }

    /// A sync that comes due is done inside the loop, not only on the way out.
    #[tokio::test]
    async fn a_sync_that_comes_due_is_done_in_the_loop() {
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        let config = sync_every_cycle();
        let mut p = FakePlatform {
            devices: vec![disk("sda")],
            fail: false,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 2,
            code: 143,
        };
        let code = run(
            &mut p,
            &t,
            Some(&config),
            &Reconciler::default(),
            &["sda".to_string()],
            &d.path().join("f.json"),
            None,
            &mut cycles,
        )
        .await;
        assert_eq!(code, 143);
        assert_eq!(sync_times(&t), 3, "one per cycle, and one on the way out");
    }

    /// A file that will not write is Python's `sync_fsio_rw_json` returning
    /// False: warned about, and the daemon carries on.
    #[tokio::test]
    async fn a_file_that_will_not_write_does_not_stop_the_daemon() {
        let log = pmon_common::logging::capture();
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        let config = sync_every_cycle();
        let mut p = FakePlatform {
            devices: vec![disk("sda")],
            fail: false,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 2,
            code: 143,
        };
        let code = run(
            &mut p,
            &t,
            Some(&config),
            &Reconciler::default(),
            &["sda".to_string()],
            &d.path().join("no-such-dir").join("f.json"),
            None,
            &mut cycles,
        )
        .await;
        assert_eq!(code, 143, "ran to the end");
        assert_eq!(p.calls.load(std::sync::atomic::Ordering::SeqCst), 3);
        assert_eq!(
            sync_times(&t),
            0,
            "no sync time for a sync that did not happen"
        );
        assert!(log.logged(
            log::Level::Warn,
            "Unable to sync latest and total procfs RW to disk"
        ));
    }

    /// A platform whose third reading also makes the file's directory, so a
    /// sync that failed before then can succeed after.
    /// A sync that did not happen is tried again at the next poll, not a
    /// whole period later.  Polling every 60s against a 150s period, the
    /// second poll's sync fails and the third's succeeds; had the failure
    /// restarted the period, the third would not have been due, and the only
    /// sync would be the one on the way out.
    #[tokio::test]
    async fn a_sync_that_failed_is_tried_again_at_the_next_poll() {
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let dir = d.path().join("stormond");
        let t = MockTable::new();
        seed_sync_counters(&t);
        let config = MockTable::new();
        config
            .set(
                INTERVALS_KEY,
                &[
                    ("daemon_polling_interval", "60".to_string()),
                    ("fsstats_sync_interval", "150".to_string()),
                ],
            )
            .unwrap();
        let last_sync = tokio::time::Instant::now();
        tokio::time::advance(Duration::from_secs(120)).await;
        assert!(sync_due(
            last_sync.elapsed(),
            Duration::from_secs(60),
            Duration::from_secs(150)
        ));
        assert!(
            sync_to_disk_at(&dir.join("f.json"), &["sda".to_string()], &t, true)
                .unwrap()
                .is_none()
        );
        std::fs::create_dir(&dir).unwrap();
        tokio::time::advance(Duration::from_secs(60)).await;
        assert!(sync_due(
            last_sync.elapsed(),
            Duration::from_secs(60),
            Duration::from_secs(150)
        ));
        assert!(
            sync_to_disk_at(&dir.join("f.json"), &["sda".to_string()], &t, true)
                .unwrap()
                .is_some()
        );
    }

    /// The sync time is written bare in Python
    /// (`stormond:DaemonStorage.write_sync_time_statedb`), so a STATE_DB that
    /// will not take it ends the daemon at the first sync.  The device rows it
    /// refused before that are Python's `log_notice`, not a stop.
    #[tokio::test]
    async fn a_table_that_will_not_take_the_sync_time_stops_the_daemon() {
        let log = pmon_common::logging::capture();
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        seed_sync_counters(&t);
        t.fail_writes("redis is gone");
        let config = sync_every_cycle();
        let mut p = FakePlatform {
            devices: vec![disk("sda")],
            fail: false,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 5,
            code: 143,
        };
        let code = run(
            &mut p,
            &t,
            Some(&config),
            &Reconciler::default(),
            &["sda".to_string()],
            &d.path().join("f.json"),
            None,
            &mut cycles,
        )
        .await;
        assert_eq!(code, ERR_DB_WRITE);
        assert_eq!(
            p.calls.load(std::sync::atomic::Ordering::SeqCst),
            1,
            "stopped at the first sync"
        );
        assert!(
            log.logged(
                log::Level::Info,
                "get_dynamic_fields_update_state_db() failed with"
            ),
            "the refused device row is a NOTICE"
        );
        assert!(log.logged(log::Level::Error, "Unable to record the sync time"));
    }

    #[test]
    fn the_intervals_default_to_an_hour_and_a_day() {
        let i = Intervals::default();
        assert_eq!((i.poll.as_secs(), i.sync.as_secs()), (3600, 86400));
    }

    fn row(fields: &[(&str, &str)]) -> Result<Option<Vec<(String, String)>>, String> {
        Ok(Some(
            fields
                .iter()
                .map(|(k, v)| (k.to_string(), v.to_string()))
                .collect(),
        ))
    }

    fn secs(poll: u64, sync: u64) -> Intervals {
        Intervals {
            poll: Duration::from_secs(poll),
            sync: Duration::from_secs(sync),
        }
    }

    #[test]
    fn config_db_overrides_either_interval_on_its_own() {
        let i = Intervals::default().reload(row(&[("daemon_polling_interval", "300")]));
        assert_eq!(i, secs(300, 86400), "the one not set is the default");
    }

    #[test]
    fn a_zero_poll_interval_keeps_the_last_valid_intervals() {
        let log = pmon_common::logging::capture();
        let running = secs(300, 600);
        assert_eq!(
            running.reload(row(&[
                ("daemon_polling_interval", "0"),
                ("fsstats_sync_interval", "120")
            ])),
            running
        );
        assert!(log.logged(log::Level::Error,
            "Failed to retrieve CONFIG_DB intervals: daemon_polling_interval must be greater than zero"));
    }

    #[test]
    fn a_zero_poll_interval_cannot_replace_the_startup_default() {
        assert_eq!(
            Intervals::default().reload(row(&[("daemon_polling_interval", "0")])),
            Intervals::default()
        );
    }

    #[test]
    fn a_zero_sync_interval_still_means_sync_every_poll() {
        assert_eq!(
            secs(300, 600).reload(row(&[
                ("daemon_polling_interval", "120"),
                ("fsstats_sync_interval", "0")
            ])),
            secs(120, 0)
        );
    }

    /// A typo keeps whatever was working.  Falling back to the default would
    /// silently turn a 5-minute poll into an hourly one.
    #[test]
    fn an_unparseable_interval_keeps_the_one_in_use() {
        let log = pmon_common::logging::capture();
        let running = secs(300, 600);
        let i = running.reload(row(&[("daemon_polling_interval", "5 min")]));
        assert_eq!(i, running);
        assert!(log.logged(
            log::Level::Error,
            "Failed to retrieve CONFIG_DB intervals: \
             invalid literal for int() with base 10: '5 min'"
        ));
        assert!(log.logged(
            log::Level::Info,
            "Intervals in use: polling=300, fsstats_sync=600"
        ));
    }

    /// Python parses the poll interval first, so a good one goes through even
    /// when the sync interval beside it does not parse.
    #[test]
    fn a_bad_sync_interval_still_lets_a_good_poll_interval_through() {
        let i = secs(300, 600).reload(row(&[
            ("daemon_polling_interval", "120"),
            ("fsstats_sync_interval", "-1"),
        ]));
        assert_eq!(i, secs(120, 600));
    }

    /// Deleting the override puts the defaults back, as Python's `.get(field,
    /// default)` does.  Keeping the old values would make the override
    /// impossible to remove without a restart.
    #[test]
    fn an_absent_row_puts_the_defaults_back() {
        assert_eq!(secs(300, 600).reload(Ok(None)), Intervals::default());
    }

    #[test]
    fn an_absent_field_puts_its_default_back() {
        let i = secs(300, 600).reload(row(&[("fsstats_sync_interval", "600")]));
        assert_eq!(i, secs(3600, 600));
    }

    #[test]
    fn a_read_that_fails_keeps_the_intervals_in_use() {
        let log = pmon_common::logging::capture();
        assert_eq!(
            secs(300, 600).reload(Err("redis is gone".into())),
            secs(300, 600)
        );
        assert!(log.logged(
            log::Level::Error,
            "Failed to retrieve CONFIG_DB intervals: redis is gone"
        ));
    }

    /// Announced on every read, changed or not, as Python announces them.
    #[test]
    fn every_read_announces_both_intervals() {
        let log = pmon_common::logging::capture();
        let i = secs(300, 600).reload(row(&[
            ("daemon_polling_interval", "300"),
            ("fsstats_sync_interval", "600"),
        ]));
        assert_eq!(i, secs(300, 600));
        assert!(log.logged(log::Level::Info, "Polling Interval set to 300 seconds"));
        assert!(log.logged(
            log::Level::Info,
            "FSIO JSON file Interval set to 600 seconds"
        ));
    }

    // ── the wiring that used to be inside main ───────────────────────────────

    /// A platform that cannot answer the enumeration at all takes the daemon
    /// down.
    ///
    /// Swallowing the error would let the daemon run with an empty disk list
    /// and nothing to publish, with the baseline file only one sync away.
    /// `stormond:DaemonStorage.__init__` constructs StorageDevices() outside
    /// any try/except, so Python dies before it can sync; this has to die in
    /// the same place.
    #[tokio::test]
    async fn a_platform_that_cannot_enumerate_its_disks_stops_before_it_syncs() {
        let log = pmon_common::logging::capture();
        let d = tempfile::tempdir().unwrap();
        let path = d.path().join("fsio-rw-stats.json");
        std::fs::write(&path, r#"{"sda": {"total_fsio_reads": "10"}}"#).unwrap();

        let o = pmon_common::db::MockOpener::new();
        let mut p = FakePlatform {
            devices: vec![],
            fail: true,
            calls: Default::default(),
        };
        let code = start(
            &mut p,
            &|d, t| o.open(d, t),
            &path,
            &mut Cycles::Fixed {
                remaining: 0,
                code: 0,
            },
        )
        .await;

        assert_eq!(code, STORAGEUTIL_LOAD_ERROR);
        assert!(
            std::fs::read_to_string(&path).unwrap().contains("sda"),
            "the baseline must survive a daemon that could not read the disks"
        );
        assert!(log.logged(log::Level::Error, "Failed to load the storage utility"));
    }

    /// An empty-but-successful enumeration is a different thing and stays
    /// allowed: a platform with no disks has nothing to publish and no
    /// baseline to lose.
    #[tokio::test]
    async fn a_platform_with_no_disks_is_not_an_error() {
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let o = pmon_common::db::MockOpener::new();
        let mut p = FakePlatform {
            devices: vec![],
            fail: false,
            calls: Default::default(),
        };
        let code = start(
            &mut p,
            &|db, t| o.open(db, t),
            &d.path().join("f.json"),
            &mut Cycles::Fixed {
                remaining: 1,
                code: 143,
            },
        )
        .await;
        assert_eq!(code, 143);
    }

    /// The table this daemon owns and the config table it reads are on
    /// different databases, and the config one is optional -- a switch that has
    /// never set STORMOND_CONFIG must still start.
    #[tokio::test]
    async fn the_two_tables_are_opened_on_their_own_databases() {
        let log = pmon_common::logging::capture();
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let o = pmon_common::db::MockOpener::failing(STORMOND_CONFIG_TABLE);
        let mut p = FakePlatform {
            devices: vec![disk("sda")],
            fail: false,
            calls: Default::default(),
        };
        let code = start(
            &mut p,
            &|db, t| o.open(db, t),
            &d.path().join("f.json"),
            &mut Cycles::Fixed {
                remaining: 1,
                code: 143,
            },
        )
        .await;
        assert_eq!(code, 143, "a missing STORMOND_CONFIG is not fatal");
        assert!(
            log.logged(
                log::Level::Error,
                "Failed to establish CONFIG_DB connection: "
            ),
            "but its reason is said, once, at start-up"
        );
        assert_eq!(
            o.asked(),
            vec![
                (db::STATE_DB.to_string(), STORAGE_DEVICE_TABLE.to_string()),
                (CONFIG_DB.to_string(), STORMOND_CONFIG_TABLE.to_string()),
            ]
        );
        // The static row goes in before the first cycle: `show platform
        // ssdhealth` must not have to sit through an hour of nothing.
        assert!(o
            .table(STORAGE_DEVICE_TABLE)
            .unwrap()
            .wrote("sda", "device_model"));
    }

    /// The start-up reading is the first cycle's too: each reading runs
    /// smartctl once per disk, and a second one moments after the first would
    /// say nothing new.  Two cycles, so two readings -- not three.
    #[tokio::test]
    async fn the_start_up_reading_serves_the_first_cycle() {
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let o = pmon_common::db::MockOpener::new();
        let mut p = FakePlatform {
            devices: vec![disk("sda")],
            fail: false,
            calls: Default::default(),
        };
        start(
            &mut p,
            &|db, t| o.open(db, t),
            &d.path().join("f.json"),
            &mut Cycles::Fixed {
                remaining: 1,
                code: 143,
            },
        )
        .await;
        assert_eq!(
            p.calls.load(std::sync::atomic::Ordering::SeqCst),
            2,
            "start-up and the second cycle; the first reuses start-up's"
        );
        assert!(
            o.table(STORAGE_DEVICE_TABLE)
                .unwrap()
                .wrote("sda", "total_fsio_reads"),
            "and the first cycle still published from it"
        );
    }

    /// Handed a reading, the loop's first cycle publishes it without asking
    /// the platform; every later cycle asks.
    #[tokio::test]
    async fn a_reading_handed_to_the_loop_is_used_once() {
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        let mut p = FakePlatform {
            devices: vec![disk("sda")],
            fail: false,
            calls: Default::default(),
        };
        let mut handed = disk("sda");
        handed.fs_io_reads = Some(7);
        let mut cycles = Cycles::Fixed {
            remaining: 0,
            code: 143,
        };
        run(
            &mut p,
            &t,
            None,
            &Reconciler::default(),
            &["sda".to_string()],
            &d.path().join("f.json"),
            Some(vec![handed]),
            &mut cycles,
        )
        .await;
        assert_eq!(p.calls.load(std::sync::atomic::Ordering::SeqCst), 0);
        assert_eq!(t.field("sda", "latest_fsio_reads").as_deref(), Some("7"));
    }

    /// And a STATE_DB that will not open stops the daemon rather than leaving
    /// it looping with nowhere to publish -- with the database code, as
    /// Python's unwrapped `db_connect` leaves, not the storage utility's.
    #[tokio::test]
    async fn a_state_db_that_will_not_open_stops_the_daemon() {
        let d = tempfile::tempdir().unwrap();
        let o = pmon_common::db::MockOpener::failing(STORAGE_DEVICE_TABLE);
        let mut p = FakePlatform {
            devices: vec![],
            fail: false,
            calls: Default::default(),
        };
        let code = start(
            &mut p,
            &|db, t| o.open(db, t),
            &d.path().join("f.json"),
            &mut Cycles::Fixed {
                remaining: 0,
                code: 0,
            },
        )
        .await;
        assert_eq!(code, ERR_DB_WRITE);
        assert_eq!(
            p.calls.load(std::sync::atomic::Ordering::SeqCst),
            0,
            "the disks are not even read without somewhere to put them"
        );
    }

    /// The sync period is time, not a count of polls: the reads count too.
    /// Each read here takes 50 s and each wait 60 s.  At the first check
    /// 110 s have passed, and 110 + 60 >= 150 makes the sync due.  Counting
    /// polls gives 60 s, and the sync waits one more cycle.
    #[tokio::test(start_paused = true)]
    async fn slow_reads_count_toward_the_sync_period() {
        struct NoPlatform;
        impl PlatformApi for NoPlatform {}
        struct SlowReads;
        impl StorageSource for SlowReads {
            async fn read_storage(
                &mut self,
                _: &mut Cycles,
            ) -> Result<Vec<StorageDeviceInfo>, ReadError> {
                tokio::time::sleep(Duration::from_secs(50)).await;
                Ok(vec![disk("sda")])
            }
            async fn next_cycle(&mut self, cycles: &mut Cycles, period: Duration) -> Tick {
                cycles.next(period, &mut NoPlatform).await
            }
        }
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        let config = MockTable::new();
        config
            .set(
                INTERVALS_KEY,
                &[
                    ("daemon_polling_interval", "60".to_string()),
                    ("fsstats_sync_interval", "150".to_string()),
                ],
            )
            .unwrap();
        let mut cycles = Cycles::Paced {
            remaining: 1,
            code: 143,
        };
        run(
            &mut SlowReads,
            &t,
            Some(&config),
            &Reconciler::default(),
            &["sda".to_string()],
            &d.path().join("f.json"),
            None,
            &mut cycles,
        )
        .await;
        assert_eq!(
            sync_times(&t),
            2,
            "one in the loop after 110 s, and one on the way out"
        );
    }

    /// With no disk to carry, nothing is due: the loop does not try to sync,
    /// and does not warn, on each poll.
    #[tokio::test]
    async fn a_platform_with_no_disks_does_not_sync_on_each_poll() {
        let log = pmon_common::logging::capture();
        tokio::time::pause();
        let d = tempfile::tempdir().unwrap();
        let t = MockTable::new();
        let config = sync_every_cycle();
        let mut p = FakePlatform {
            devices: vec![],
            fail: false,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 3,
            code: 143,
        };
        run(
            &mut p,
            &t,
            Some(&config),
            &Reconciler::default(),
            &[],
            &d.path().join("f.json"),
            None,
            &mut cycles,
        )
        .await;
        let warnings = log
            .lines()
            .iter()
            .filter(|(_, m)| m.contains("Unable to sync latest and total procfs RW to disk"))
            .count();
        assert!(warnings <= 1, "{warnings} sync warnings for 3 polls");
    }

    #[tokio::test]
    async fn an_unavailable_discovered_disk_keeps_its_published_lifetime_counters() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("fsio.json");
        let table = MockTable::new();
        table
            .set(
                "sdb",
                &[
                    ("latest_fsio_reads", "100".into()),
                    ("latest_fsio_writes", "10".into()),
                    ("total_fsio_reads", "3000".into()),
                    ("total_fsio_writes", "300".into()),
                ],
            )
            .unwrap();
        let mut unavailable = disk("sdb");
        unavailable.available = false;
        let mut platform = FakePlatform {
            devices: vec![unavailable],
            fail: false,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 1,
            code: 143,
        };
        let config = sync_every_cycle();
        run(
            &mut platform,
            &table,
            Some(&config),
            &Reconciler::default(),
            &[],
            &path,
            None,
            &mut cycles,
        )
        .await;
        let saved: serde_json::Value =
            serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
        assert_eq!(saved["sdb"]["total_fsio_reads"].as_str(), Some("3000"));
        assert_eq!(saved["sdb"]["latest_fsio_reads"].as_str(), Some("100"));
    }

    #[test]
    fn unavailable_disks_only_advance_the_sync_time_after_a_successful_write() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("snapshot.json");
        std::fs::write(&path, "old snapshot").unwrap();
        let disks = ["vda".into(), "vdb".into()];
        let table = MockTable::new();
        let log = pmon_common::logging::capture();

        table.fail_reads("redis disconnected");
        assert!(sync_to_disk_at(&path, &disks, &table, false)
            .unwrap()
            .is_none());
        assert_eq!(std::fs::read_to_string(&path).unwrap(), "old snapshot");
        assert_eq!(sync_times(&table), 0);
        assert!(log.logged(log::Level::Error, "failed to read vda"));

        let table = MockTable::new();
        let unwritable = root.path().join("missing-directory/snapshot.json");
        assert!(sync_to_disk_at(&unwritable, &disks, &table, false)
            .unwrap()
            .is_none());
        assert!(!unwritable.exists());
        assert_eq!(sync_times(&table), 0);
    }

    #[tokio::test]
    async fn unavailable_disks_sync_state_db_fields_at_the_interval_and_on_exit() {
        let log = pmon_common::logging::capture();
        tokio::time::pause();
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("snapshot.json");
        let previous = serde_json::json!({"vda": {"latest_fsio_reads":"90", "latest_fsio_writes":"9",
            "total_fsio_reads":"1000", "total_fsio_writes":"10"}});
        std::fs::write(&path, previous.to_string()).unwrap();
        let table = MockTable::new();
        table.set("vda", &[("model", "virtual".into())]).unwrap();
        let mut unavailable = disk("vda");
        unavailable.available = false;
        let mut source = FakePlatform {
            devices: vec![
                unavailable.clone(),
                StorageDeviceInfo {
                    name: "vdb".into(),
                    ..unavailable
                },
            ],
            fail: false,
            calls: Default::default(),
        };
        let mut cycles = Cycles::Fixed {
            remaining: 3,
            code: 143,
        };
        let config = sync_every_cycle();
        let code = run(
            &mut source,
            &table,
            Some(&config),
            &Reconciler::default(),
            &[],
            &path,
            None,
            &mut cycles,
        )
        .await;
        assert_eq!(code, 143);
        let saved: serde_json::Value =
            serde_json::from_slice(&std::fs::read(&path).unwrap()).unwrap();
        for name in ["vda", "vdb"] {
            for field in fsio::SYNC_FIELDS {
                assert_eq!(saved[name].get(field), Some(&serde_json::Value::Null));
            }
        }
        assert_eq!(
            sync_times(&table),
            4,
            "three periodic syncs and one on exit"
        );
        assert_eq!(
            saved["successful_sync_time"].as_str(),
            table
                .field(FSSTATS_SYNC_KEY, "successful_sync_time")
                .as_deref()
        );
        assert!(!log
            .lines()
            .iter()
            .any(|(_, line)| line.contains("Unable to sync")));
    }
}
