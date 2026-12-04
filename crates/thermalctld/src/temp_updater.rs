//! Port of TemperatureStatus / TemperatureUpdater.
//!
//! Reads thermal data directly from `PlatformApi` (Mellanox: sysfs) instead
//! of a gRPC client, then writes TEMPERATURE_INFO and PHYSICAL_ENTITY_INFO
//! to STATE_DB.

use std::collections::{HashMap, HashSet};

use platform_api::{DeviceKey, Number, PlatformApi, ThermalInfo, ThermalInfoCols, ThermalKind};

use std::time::Instant;

use crate::bmc::BmcMirror;
use crate::db::StateDb;
use crate::fmt;
use crate::polling::{PollingGate, PollingIntervals};

/// A jump larger than this between two polls is reported as suspect hardware.
const TEMPERATURE_DIFF_THRESHOLD: f64 = 10.0;

#[derive(Default)]
struct TemperatureStatus {
    /// As the platform answered it: an int is printed as one, as Python's
    /// `format()` of it is.
    temperature: Option<Number>,
    over_temperature: bool,
    under_temperature: bool,
}

impl TemperatureStatus {
    fn set_temperature(&mut self, name: &str, temperature: Option<Number>) {
        let Some(temperature) = temperature else {
            if self.temperature.is_some() {
                log::warn!("Temperature of {name} became unavailable");
                self.temperature = None;
            }
            return;
        };

        if let Some(previous) = self.temperature {
            let diff = (temperature.as_f64() - previous.as_f64()).abs();
            if diff > TEMPERATURE_DIFF_THRESHOLD {
                log::warn!(
                    "Temperature of {} changed too fast, from {} to {}, \
                     please check your hardware",
                    name,
                    fmt::number(Some(previous)),
                    fmt::number(Some(temperature))
                );
            }
        }
        self.temperature = Some(temperature);
    }

    fn check_available(
        &self,
        temperature: Option<Number>,
        threshold: Option<Number>,
        current: bool,
    ) -> bool {
        if temperature.is_none() || threshold.is_none() {
            if current {
                log::warn!(
                    "Thermal temperature or threshold became unavailable, \
                     temperature={}, threshold={}",
                    fmt::number(temperature),
                    fmt::number(threshold)
                );
            }
            return false;
        }
        true
    }

    fn set_over_temperature(
        &mut self,
        temperature: Option<Number>,
        threshold: Option<Number>,
    ) -> bool {
        if !self.check_available(temperature, threshold, self.over_temperature) {
            let old = self.over_temperature;
            self.over_temperature = false;
            return old;
        }
        let status = temperature.unwrap().as_f64() > threshold.unwrap().as_f64();
        if status == self.over_temperature {
            return false;
        }
        self.over_temperature = status;
        true
    }

    fn set_under_temperature(
        &mut self,
        temperature: Option<Number>,
        threshold: Option<Number>,
    ) -> bool {
        if !self.check_available(temperature, threshold, self.under_temperature) {
            let old = self.under_temperature;
            self.under_temperature = false;
            return old;
        }
        let status = temperature.unwrap().as_f64() < threshold.unwrap().as_f64();
        if status == self.under_temperature {
            return false;
        }
        self.under_temperature = status;
        true
    }
}

pub struct TemperatureUpdater {
    status: HashMap<String, TemperatureStatus>,
    /// Names seen in the last cycle; used to remove stale STATE_DB entries.
    known: HashSet<String>,
    /// Every thermal the last cycle answered, by key: what the next cycle
    /// decides is due before it reads, so that one that is not is read in
    /// part.
    seen: HashMap<DeviceKey, (String, ThermalKind)>,
    /// Tracks when each thermal was last refreshed, for platform.json's
    /// per-thermal polling_interval.
    gate: PollingGate,
    /// On the switch host, every row is teed to the BMC's STATE_DB.
    mirror: Option<BmcMirror>,
}

impl TemperatureUpdater {
    pub fn new() -> Self {
        Self::with_mirror(BmcMirror::new(crate::device_env::is_switch_host()))
    }

    /// The same updater with the BMC mirror supplied.
    ///
    /// `new()` decides whether to build one by reading the platform env conf,
    /// an absolute path; taking the answer as an argument is what lets the tee
    /// below — which rows reach the BMC, and when they are removed — be driven
    /// from a test.
    pub fn with_mirror(mirror: Option<BmcMirror>) -> Self {
        Self {
            status: HashMap::new(),
            known: HashSet::new(),
            seen: HashMap::new(),
            gate: PollingGate::new(),
            mirror,
        }
    }

    /// Take this host's rows back off the BMC, on the way out.  Nothing to do
    /// off the switch host, where there is no mirror.  See `BmcMirror::clear`.
    pub fn clear_mirror(&mut self) {
        if let Some(m) = self.mirror.as_mut() {
            m.clear();
        }
    }

    /// Synchronous update — called once per polling cycle from `Monitor`.
    ///
    /// `stop` is checked between sensors, as Python checks its stopping event
    /// in `thermalctld:TemperatureUpdater._collect_thermals`, so a shutdown
    /// does not have to wait out a pass.  An interrupted pass returns
    /// **before** the stale-row sweep below: the sensors it never reached are
    /// not in `available`, and deleting them would empty TEMPERATURE_INFO of
    /// everything after the interruption point.
    pub fn update(
        &mut self,
        platform: &mut dyn PlatformApi,
        db: &StateDb,
        intervals: &PollingIntervals,
        now: Instant,
        stop: &dyn Fn() -> bool,
    ) -> Result<(), Box<dyn std::error::Error>> {
        // PSU *and* PDB thermals share one interval, keyed by parent rather
        // than by sensor: Python decides once per cycle and passes the same
        // `should_update_psu` to both loops
        // (`thermalctld:TemperatureUpdater.update`).
        let psus_due = self.gate.is_due("psu", intervals.psu, now);

        // Decided before the read, so that a thermal that is not due is not
        // read: Python asks one that is not due for its name and its position
        // and nothing else (the readings are behind `_should_update_thermal`
        // in `thermalctld:TemperatureUpdater._collect_thermals`).  A key the
        // last cycle did not answer is not in `skip`, so it is read in full,
        // as a name Python has never timed is due
        // (`thermalctld:TemperatureUpdater._should_update_thermal`).
        let mut due_by_key: HashMap<DeviceKey, bool> = HashMap::with_capacity(self.seen.len());
        let mut skip = Vec::new();
        for (key, (name, kind)) in &self.seen {
            let due = thermal_due(&mut self.gate, name, *kind, psus_due, intervals, now);
            if !due {
                skip.push(key.clone());
            }
            due_by_key.insert(key.clone(), due);
        }

        let thermals = platform.get_thermals(ThermalInfoCols::ALL, &skip)?;

        let mut available = HashSet::with_capacity(thermals.len());
        let mut seen = HashMap::with_capacity(thermals.len());
        // The 1-based index of this thermal within its own parent, which is what
        // `thermalctld:TemperatureUpdater._collect_thermals` passes as the
        // fallback when the platform does not implement
        // `get_position_in_parent`.  Counted per parent, not over the flat
        // list, because Python enumerates each parent's thermals separately --
        // the flatten plan concatenates them in the same order, so walking the
        // flat list and keying on the parent reproduces it.
        let mut seq_by_parent: HashMap<String, i32> = HashMap::new();
        for thermal in &thermals {
            if stop() {
                return Ok(());
            }
            let seq = {
                let n = seq_by_parent
                    .entry(thermal.parent_name.clone())
                    .or_insert(0);
                *n += 1;
                *n
            };
            // Every pass, due or not, and whether or not the readings below
            // fail: Python writes it outside the `try` around the readings
            // (`thermalctld:TemperatureUpdater._collect_thermals`).  Logged
            // and passed over, which is not what Python does: there nothing
            // further up catches, and one refused write ends the monitor
            // thread, so FAN_INFO and TEMPERATURE_INFO stop updating while the
            // daemon stays up.  That is not a behaviour to carry over.
            if let Err(e) = db.set_entity_info(
                &thermal.name,
                &thermal.parent_name,
                &fmt::position(thermal.position_in_parent, seq),
            ) {
                log::warn!("{e}");
            }
            // A thermal that is not due is not refreshed; either way the name
            // stays in `available`, so a throttled sensor is not deleted as
            // stale between refreshes.
            let due = match due_by_key.get(&thermal.key) {
                Some(due) => *due,
                None => thermal_due(
                    &mut self.gate,
                    &thermal.name,
                    thermal.kind,
                    psus_due,
                    intervals,
                    now,
                ),
            };
            if due {
                match &thermal.error_repr {
                    // One thermal's reading failed: Python's per-thermal `try`
                    // logs it and leaves its rows as they were, and the rest of
                    // the pass goes on
                    // (`thermalctld:TemperatureUpdater._refresh_temperature_status`).
                    Some(e) => {
                        log::warn!("Failed to update thermal status for {} - {e}", thermal.name)
                    }
                    None => self.refresh(db, thermal),
                }
            }
            available.insert(thermal.name.clone());
            seen.insert(thermal.key.clone(), (thermal.name.clone(), thermal.kind));
        }
        self.seen = seen;

        for stale in self.known.difference(&available) {
            if let Err(e) = db.temperature.del(stale) {
                log::warn!("failed to remove {stale} from TEMPERATURE_INFO: {e}");
            }
            if let Some(chassis) = db.chassis_temperature.as_ref() {
                let _ = chassis.del(stale);
            }
            if let Some(m) = self.mirror.as_mut() {
                m.del(stale);
            }
            self.status.remove(stale);
        }
        self.gate
            .retain(|name| name == "psu" || available.contains(name));
        self.known = available;

        Ok(())
    }

    fn refresh(&mut self, db: &StateDb, thermal: &ThermalInfo) {
        let name = thermal.name.as_str();
        let status = self.status.entry(name.to_string()).or_default();

        let temperature = thermal.temperature;
        let high_threshold = thermal.high_threshold;
        let low_threshold = thermal.low_threshold;

        let mut warning = false;

        // Python guards the whole block the same way (the
        // `if temperature != NOT_AVAILABLE:` around `set_temperature` in
        // `thermalctld:TemperatureUpdater._refresh_temperature_status`), which
        // makes the `None` arm of `set_temperature` -- and the "became
        // unavailable" warning inside it -- unreachable there too, and leaves
        // the cached reading standing across a gap.  Reproduced rather than
        // corrected: the contract is that the two daemons publish the same
        // rows.
        if temperature.is_some() {
            status.set_temperature(name, temperature);

            if status.set_over_temperature(temperature, high_threshold) {
                log_status_change(
                    !status.over_temperature,
                    &format!(
                        "High temperature warning cleared: {} temperature restored to {}C, \
                         high threshold {}C",
                        name,
                        fmt::number(temperature),
                        fmt::threshold(thermal.high_threshold)
                    ),
                    &format!(
                        "High temperature warning: {} current temperature {}C, \
                         high threshold {}C",
                        name,
                        fmt::number(temperature),
                        fmt::threshold(thermal.high_threshold)
                    ),
                );
            }
            warning |= status.over_temperature;

            if status.set_under_temperature(temperature, low_threshold) {
                log_status_change(
                    !status.under_temperature,
                    &format!(
                        "Low temperature warning cleared: {} temperature restored to {}C, \
                         low threshold {}C",
                        name,
                        fmt::number(temperature),
                        fmt::threshold(thermal.low_threshold)
                    ),
                    &format!(
                        "Low temperature warning: {} current temperature {}C, \
                         low threshold {}C",
                        name,
                        fmt::number(temperature),
                        fmt::threshold(thermal.low_threshold)
                    ),
                );
            }
            warning |= status.under_temperature;
        }

        let fvs = thermal_row(thermal, temperature, warning);

        if let Err(e) = db.temperature.set(name, &fvs) {
            log::warn!("Failed to update thermal status for {name} - {e}");
        }

        // On the switch host the same row is teed to the BMC's STATE_DB.
        if let Some(m) = self.mirror.as_mut() {
            m.set(name, &fvs);
        }

        // On a modular chassis or a SmartSwitch DPU the same row also goes to
        // the slot-suffixed table, alongside the unsuffixed one rather than
        // instead of it.
        if let Some(chassis) = db.chassis_temperature.as_ref() {
            if let Err(e) = chassis.set(name, &fvs) {
                log::warn!("Failed to update chassis thermal status for {name} - {e}");
            }
        }
    }
}

/// Whether a thermal is refreshed this pass.
///
/// A PSU or PDB thermal follows the PSU interval, decided once for the pass
/// (`should_update_psu` in `thermalctld:TemperatureUpdater.update`); every
/// other one -- the chassis', a module's, a module PSU's -- is timed by name
/// (`thermalctld:TemperatureUpdater._should_update_thermal`), and one that
/// named no interval falls back to the cycle the daemon had before
/// platform.json shrank it, but only when some other thermal did name one
/// (`default_thermal_interval` in `thermalctld:ThermalMonitor.__init__`).  Each
/// name is asked once a pass: the gate records the time it says yes.
fn thermal_due(
    gate: &mut PollingGate,
    name: &str,
    kind: ThermalKind,
    psus_due: bool,
    intervals: &PollingIntervals,
    now: Instant,
) -> bool {
    let interval = intervals
        .thermals
        .get(name)
        .copied()
        .or(intervals.default_thermal);
    match kind {
        // Both gates, the PSU one first: Python collects a PSU's (and a
        // PDB's) thermals with `refresh=should_update_psu`, and
        // `_collect_thermals` then asks `refresh and
        // self._should_update_thermal(name)` -- so the thermal's own interval,
        // or the default one, still applies on a pass the PSU interval let
        // through, and is not even asked (nor advanced) on one it did not.
        ThermalKind::Psu | ThermalKind::Pdb => psus_due && gate.is_due(name, interval, now),
        ThermalKind::Chassis | ThermalKind::Module | ThermalKind::ModulePsu => {
            gate.is_due(name, interval, now)
        }
    }
}

/// The `TEMPERATURE_INFO` row.  Field names and order are Python's, and so is
/// the int-versus-float formatting of every reading and threshold.
///
/// A sensor whose temperature could not be read reports `N/A` for everything
/// derived from it.  Python reads the recorded extremes and all four
/// thresholds only under `if temperature != NOT_AVAILABLE:` in
/// `thermalctld:TemperatureUpdater._refresh_temperature_status`, so publishing
/// thresholds beside an unreadable temperature would be a row Python never
/// writes.
fn thermal_row(
    thermal: &ThermalInfo,
    temperature: Option<Number>,
    warning: bool,
) -> [(&'static str, String); 10] {
    let na = || fmt::NOT_AVAILABLE.to_string();
    let readable = temperature.is_some();
    let when = |v: String| if readable { v } else { na() };
    [
        ("temperature", fmt::number(temperature)),
        (
            "minimum_temperature",
            when(fmt::number(thermal.min_recorded)),
        ),
        (
            "maximum_temperature",
            when(fmt::number(thermal.max_recorded)),
        ),
        (
            "high_threshold",
            when(fmt::threshold(thermal.high_threshold)),
        ),
        ("low_threshold", when(fmt::threshold(thermal.low_threshold))),
        ("warning_status", fmt::bool(warning)),
        (
            "critical_high_threshold",
            when(fmt::threshold(thermal.high_critical_threshold)),
        ),
        (
            "critical_low_threshold",
            when(fmt::threshold(thermal.low_critical_threshold)),
        ),
        ("is_replaceable", fmt::bool(thermal.is_replaceable)),
        ("timestamp", fmt::timestamp()),
    ]
}

fn log_status_change(normal: bool, normal_log: &str, abnormal_log: &str) {
    if normal {
        pmon_common::notice!("{normal_log}");
    } else {
        log::warn!("{abnormal_log}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use platform_api::{ChassisInfoCols, FanDrawerInfoCols};

    #[test]
    fn over_temperature_trips_and_clears_once() {
        let mut status = TemperatureStatus::default();
        assert!(status.set_over_temperature(Some(Number::Float(80.0)), Some(Number::Float(70.0))));
        assert!(status.over_temperature);
        assert!(!status.set_over_temperature(Some(Number::Float(85.0)), Some(Number::Float(70.0))));
        assert!(status.set_over_temperature(Some(Number::Float(60.0)), Some(Number::Float(70.0))));
        assert!(!status.over_temperature);
    }

    #[test]
    fn missing_threshold_clears_rather_than_holds() {
        let mut status = TemperatureStatus::default();
        status.set_over_temperature(Some(Number::Float(80.0)), Some(Number::Float(70.0)));
        assert!(status.over_temperature);
        assert!(status.set_over_temperature(Some(Number::Float(80.0)), None));
        assert!(!status.over_temperature);
    }

    #[test]
    fn unavailable_temperature_resets_cached_reading() {
        let mut status = TemperatureStatus::default();
        status.set_temperature("t", Some(Number::Float(40.0)));
        assert_eq!(status.temperature, Some(Number::Float(40.0)));
        status.set_temperature("t", None);
        assert_eq!(status.temperature, None);
    }

    use platform_api::Threshold;

    fn thermal(name: &str) -> ThermalInfo {
        ThermalInfo {
            name: name.to_string(),
            parent_name: "chassis 1".to_string(),
            key: DeviceKey::from(format!("thermals[{name}]")),
            position_in_parent: Some(1),
            temperature: Some(Number::Float(45.0)),
            min_recorded: Some(Number::Float(40.0)),
            max_recorded: Some(Number::Float(50.0)),
            high_threshold: Some(Threshold::Int(105)),
            low_threshold: None,
            high_critical_threshold: Some(Threshold::Int(120)),
            low_critical_threshold: None,
            is_replaceable: false,
            ..ThermalInfo::new(ThermalKind::Chassis)
        }
    }

    /// What the facade answers for a row named in `skip`: the columns that
    /// come from the walk and the unguarded ones, nothing read.
    fn read_in_part(t: &ThermalInfo) -> ThermalInfo {
        ThermalInfo {
            name: t.name.clone(),
            parent_name: t.parent_name.clone(),
            key: t.key.clone(),
            parent_key: t.parent_key.clone(),
            position_in_parent: t.position_in_parent,
            ..ThermalInfo::new(t.kind)
        }
    }

    fn keys(row: &[(&'static str, String); 10]) -> Vec<&'static str> {
        row.iter().map(|(k, _)| *k).collect()
    }

    fn val(row: &[(&'static str, String); 10], key: &str) -> String {
        row.iter().find(|(k, _)| *k == key).unwrap().1.clone()
    }

    #[test]
    fn the_thermal_row_has_the_expected_fields_in_order() {
        assert_eq!(
            keys(&thermal_row(
                &thermal("ASIC"),
                Some(Number::Float(45.0)),
                false
            )),
            [
                "temperature",
                "minimum_temperature",
                "maximum_temperature",
                "high_threshold",
                "low_threshold",
                "warning_status",
                "critical_high_threshold",
                "critical_low_threshold",
                "is_replaceable",
                "timestamp"
            ]
        );
    }

    /// Python's str() distinguishes int from float, and downstream consumers
    /// see the difference: an ASIC default writes "105", a sysfs-derived
    /// threshold "43.0".
    /// The row a healthy sensor publishes — every field, by value.
    ///
    /// The N/A cases below each pin one field going away; this pins what they
    /// deviate from.  It is also where the int/float distinction shows: Python
    /// writes `str(int(105))` as `"105"` and `str(float(45.0))` as `"45.0"`, so
    /// a threshold and a temperature that happen to be equal are still spelled
    /// differently.
    #[test]
    fn a_healthy_sensor_publishes_every_field_by_value() {
        let th = thermal("ASIC");
        let row = thermal_row(&th, Some(Number::Float(45.0)), false);

        assert_eq!(val(&row, "temperature"), "45.0", "a float keeps its point");
        assert_eq!(val(&row, "minimum_temperature"), "40.0");
        assert_eq!(val(&row, "maximum_temperature"), "50.0");
        assert_eq!(
            val(&row, "high_threshold"),
            "105",
            "an int does not gain one"
        );
        assert_eq!(val(&row, "low_threshold"), "N/A");
        assert_eq!(val(&row, "critical_high_threshold"), "120");
        assert_eq!(val(&row, "critical_low_threshold"), "N/A");
        assert_eq!(val(&row, "warning_status"), "False");
        assert_eq!(val(&row, "is_replaceable"), "False");
        let ts = val(&row, "timestamp");
        assert_eq!(ts.len(), 17, "{ts:?}");
        assert_eq!(keys(&row).len(), 10);
    }

    /// A whole degree still carries its decimal point, because Python's
    /// `str(float)` does.  `"45"` and `"45.0"` are different strings to
    /// `show platform temperature`.
    #[test]
    fn a_whole_degree_keeps_its_decimal_point() {
        let mut th = thermal("ASIC");
        th.temperature = Some(Number::Float(45.0));
        th.min_recorded = Some(Number::Float(0.0));
        let row = thermal_row(&th, Some(Number::Float(45.0)), false);
        assert_eq!(val(&row, "temperature"), "45.0");
        assert_eq!(val(&row, "minimum_temperature"), "0.0", "not \"0\"");
    }

    #[test]
    fn an_int_threshold_is_not_written_as_a_float() {
        let mut th = thermal("ASIC");
        assert_eq!(
            val(
                &thermal_row(&th, Some(Number::Float(45.0)), false),
                "high_threshold"
            ),
            "105"
        );
        th.high_threshold = Some(Threshold::Float(43.0));
        assert_eq!(
            val(
                &thermal_row(&th, Some(Number::Float(45.0)), false),
                "high_threshold"
            ),
            "43.0"
        );
    }

    /// A sensor whose temperature could not be read reports N/A for everything
    /// derived from it, even where the threshold files are perfectly readable:
    /// Python reads them only under `if temperature != NOT_AVAILABLE:`.
    #[test]
    fn an_unreadable_sensor_publishes_no_thresholds() {
        let th = thermal("ASIC"); // thresholds and min/max all present
        let row = thermal_row(&th, None, false);
        for field in [
            "temperature",
            "minimum_temperature",
            "maximum_temperature",
            "high_threshold",
            "low_threshold",
            "critical_high_threshold",
            "critical_low_threshold",
        ] {
            assert_eq!(
                val(&row, field),
                "N/A",
                "{field} should be N/A without a temperature"
            );
        }
        assert_eq!(
            val(&row, "is_replaceable"),
            "False",
            "and the rest is still written"
        );
        assert_eq!(keys(&row).len(), 10, "the field set does not change");
    }

    #[test]
    fn an_absent_reading_is_not_available() {
        let mut th = thermal("ASIC");
        th.min_recorded = None;
        let row = thermal_row(&th, None, false);
        assert_eq!(val(&row, "temperature"), "N/A");
        assert_eq!(val(&row, "minimum_temperature"), "N/A");
        assert_eq!(val(&row, "low_threshold"), "N/A");
    }

    #[test]
    fn the_warning_status_comes_from_the_caller_not_the_thresholds() {
        let th = thermal("ASIC");
        assert_eq!(
            val(
                &thermal_row(&th, Some(Number::Float(45.0)), false),
                "warning_status"
            ),
            "False"
        );
        assert_eq!(
            val(
                &thermal_row(&th, Some(Number::Float(200.0)), true),
                "warning_status"
            ),
            "True"
        );
    }

    // ── The write path, against a dictionary-backed database ──────────────────

    use crate::db::mock::MockDb;

    /// A platform that reports exactly the thermals it is given, read in part
    /// where asked to skip them, as the facade does.
    struct FakePlatform {
        thermals: Vec<ThermalInfo>,
    }

    impl platform_api::PlatformApi for FakePlatform {
        fn get_chassis_info(
            &self,
            _cols: ChassisInfoCols,
        ) -> Result<platform_api::ChassisInfo, platform_api::PlatformError> {
            Ok(platform_api::ChassisInfo {
                is_modular_chassis: false,
                is_smartswitch: false,
                is_dpu: false,
                is_liquid_cooled: false,
                ..Default::default()
            })
        }
        fn get_thermals(
            &self,
            _cols: ThermalInfoCols,
            skip: &[DeviceKey],
        ) -> Result<Vec<ThermalInfo>, platform_api::PlatformError> {
            Ok(self
                .thermals
                .iter()
                .map(|t| {
                    if skip.contains(&t.key) {
                        read_in_part(t)
                    } else {
                        t.clone()
                    }
                })
                .collect())
        }
        fn get_fan_drawers(
            &self,
            _cols: FanDrawerInfoCols,
        ) -> Result<Vec<platform_api::FanDrawerInfo>, platform_api::PlatformError> {
            Ok(Vec::new())
        }
        fn get_fans(
            &self,
            _cols: platform_api::FanInfoCols,
            _absorb: bool,
        ) -> Result<Vec<platform_api::FanInfo>, platform_api::PlatformError> {
            Ok(Vec::new())
        }
        fn set_fan_led(
            &self,
            _: &platform_api::DeviceKey,
            _: platform_api::LedColor,
        ) -> Result<Option<bool>, platform_api::PlatformError> {
            Ok(Some(true))
        }
    }

    fn run(
        u: &mut TemperatureUpdater,
        m: &MockDb,
        thermals: Vec<ThermalInfo>,
        intervals: &PollingIntervals,
        now: Instant,
    ) {
        let mut p = FakePlatform { thermals };
        u.update(&mut p, &m.db, intervals, now, &never_stop)
            .unwrap();
    }

    #[test]
    fn a_thermal_is_written_with_its_entity_info() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::new();
        run(
            &mut u,
            &m,
            vec![thermal("ASIC")],
            &PollingIntervals::default(),
            Instant::now(),
        );
        assert_eq!(
            m.temperature.field("ASIC", "temperature").as_deref(),
            Some("45.0")
        );
        assert_eq!(
            m.physical_entity.field("ASIC", "parent_name").as_deref(),
            Some("chassis 1")
        );
    }

    /// A sensor that stops being reported is removed, not left stale.
    #[test]
    fn a_vanished_thermal_is_deleted() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::new();
        let now = Instant::now();
        run(
            &mut u,
            &m,
            vec![thermal("ASIC"), thermal("Ambient")],
            &PollingIntervals::default(),
            now,
        );
        assert_eq!(m.temperature.len(), 2);
        run(
            &mut u,
            &m,
            vec![thermal("ASIC")],
            &PollingIntervals::default(),
            now,
        );
        assert_eq!(m.temperature.keys(), ["ASIC"]);
    }

    /// The slot-suffixed table gets the same row, alongside the unsuffixed one.
    #[test]
    fn the_chassis_table_gets_the_same_row_and_the_same_deletes() {
        let m = MockDb::new(true);
        let mut u = TemperatureUpdater::new();
        let now = Instant::now();
        run(
            &mut u,
            &m,
            vec![thermal("ASIC"), thermal("Ambient")],
            &PollingIntervals::default(),
            now,
        );
        assert_eq!(m.chassis_temperature.row("ASIC"), m.temperature.row("ASIC"));
        run(
            &mut u,
            &m,
            vec![thermal("ASIC")],
            &PollingIntervals::default(),
            now,
        );
        assert_eq!(m.chassis_temperature.keys(), ["ASIC"]);
    }

    /// A throttled sensor is not refreshed, but it must not be deleted either.
    #[test]
    fn a_throttled_thermal_is_kept_but_not_refreshed() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::new();
        let mut intervals = PollingIntervals::default();
        intervals.thermals.insert("ASIC".to_string(), 100.0);
        let t0 = Instant::now();

        run(&mut u, &m, vec![thermal("ASIC")], &intervals, t0);
        assert_eq!(
            m.temperature.field("ASIC", "temperature").as_deref(),
            Some("45.0")
        );

        let mut hot = thermal("ASIC");
        hot.temperature = Some(Number::Float(90.0));
        run(
            &mut u,
            &m,
            vec![hot],
            &intervals,
            t0 + std::time::Duration::from_secs(1),
        );
        assert_eq!(
            m.temperature.field("ASIC", "temperature").as_deref(),
            Some("45.0"),
            "not due, so the row is untouched"
        );
        assert_eq!(m.temperature.len(), 1, "and not deleted as stale");
    }

    /// Python passes the same `should_update_psu` to the PDB loop, so a PDB
    /// sensor is throttled by the PSU interval rather than by its own.
    #[test]
    fn pdb_thermals_share_the_psu_interval() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::new();
        let intervals = PollingIntervals {
            psu: Some(100.0),
            ..Default::default()
        };
        let t0 = Instant::now();
        let mut pdb = thermal("PDB-1 Temp");
        pdb.parent_name = "PDB 1".to_string();
        pdb.kind = ThermalKind::Pdb;

        run(&mut u, &m, vec![pdb.clone()], &intervals, t0);
        let mut hot = pdb.clone();
        hot.temperature = Some(Number::Float(90.0));
        run(
            &mut u,
            &m,
            vec![hot],
            &intervals,
            t0 + std::time::Duration::from_secs(1),
        );
        assert_eq!(
            m.temperature.field("PDB-1 Temp", "temperature").as_deref(),
            Some("45.0")
        );
    }

    #[test]
    fn psu_thermals_share_one_interval() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::new();
        let intervals = PollingIntervals {
            psu: Some(100.0),
            ..Default::default()
        };
        let t0 = Instant::now();
        let mut psu = thermal("PSU 1 Temp");
        psu.parent_name = "PSU 1".to_string();
        psu.kind = ThermalKind::Psu;

        run(&mut u, &m, vec![psu.clone()], &intervals, t0);
        assert_eq!(
            m.temperature.field("PSU 1 Temp", "temperature").as_deref(),
            Some("45.0")
        );

        let mut hot = psu.clone();
        hot.temperature = Some(Number::Float(90.0));
        run(
            &mut u,
            &m,
            vec![hot],
            &intervals,
            t0 + std::time::Duration::from_secs(1),
        );
        assert_eq!(
            m.temperature.field("PSU 1 Temp", "temperature").as_deref(),
            Some("45.0")
        );
    }

    /// A thermal that named no interval of its own runs on the cycle the daemon
    /// had before `platform.json` shrank it — not on the shrunken cycle.  Every
    /// Mellanox device asks for 3 s on the ASIC, so without this every other
    /// sensor would be republished twenty times a minute.
    #[test]
    fn a_thermal_without_its_own_interval_falls_back_to_the_default() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::new();
        let intervals = PollingIntervals {
            thermals: std::collections::HashMap::from([("ASIC".to_string(), 3.0)]),
            default_thermal: Some(60.0),
            ..Default::default()
        };
        let t0 = Instant::now();

        run(&mut u, &m, vec![thermal("Ambient")], &intervals, t0);
        assert_eq!(
            m.temperature.field("Ambient", "temperature").as_deref(),
            Some("45.0")
        );

        // Ten seconds on: due under the 3 s the ASIC asked for, not due under
        // the 60 s this sensor inherits.
        let mut hot = thermal("Ambient");
        hot.temperature = Some(Number::Float(90.0));
        run(
            &mut u,
            &m,
            vec![hot],
            &intervals,
            t0 + std::time::Duration::from_secs(10),
        );
        assert_eq!(
            m.temperature.field("Ambient", "temperature").as_deref(),
            Some("45.0")
        );
    }

    /// What decides the interval is the source a thermal came from, not what
    /// its parent is called: a PSU thermal whose PSU names itself something
    /// other than "PSU n" still follows the PSU interval, and a module PSU's
    /// thermal -- "<module> PSU n" -- is timed by name, as Python times it
    /// (`_collect_thermals` with `refresh` left at True, `thermalctld:TemperatureUpdater.update`).
    #[test]
    fn the_source_not_the_parent_name_picks_the_interval() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::new();
        let intervals = PollingIntervals {
            psu: Some(100.0),
            ..Default::default()
        };
        let t0 = Instant::now();
        let mut psu = thermal("PWR-A Temp");
        psu.parent_name = "PWR-A".to_string();
        psu.kind = ThermalKind::Psu;
        let mut lc = thermal("LC1 PSU 1 Temp");
        lc.parent_name = "LC1 PSU 1".to_string();
        lc.kind = ThermalKind::ModulePsu;

        run(&mut u, &m, vec![psu.clone(), lc.clone()], &intervals, t0);
        psu.temperature = Some(Number::Float(90.0));
        lc.temperature = Some(Number::Float(90.0));
        run(
            &mut u,
            &m,
            vec![psu, lc],
            &intervals,
            t0 + std::time::Duration::from_secs(1),
        );
        assert_eq!(
            m.temperature.field("PWR-A Temp", "temperature").as_deref(),
            Some("45.0"),
            "the PSU interval holds it"
        );
        assert_eq!(
            m.temperature
                .field("LC1 PSU 1 Temp", "temperature")
                .as_deref(),
            Some("90.0"),
            "no interval of its own: refreshed every pass"
        );
    }

    /// A platform that remembers what it was asked to skip.
    struct Recording {
        thermals: Vec<ThermalInfo>,
        skipped: std::sync::Mutex<Vec<Vec<DeviceKey>>>,
    }

    impl platform_api::PlatformApi for Recording {
        fn get_thermals(
            &self,
            _cols: ThermalInfoCols,
            skip: &[DeviceKey],
        ) -> Result<Vec<ThermalInfo>, platform_api::PlatformError> {
            self.skipped.lock().unwrap().push(skip.to_vec());
            Ok(self
                .thermals
                .iter()
                .map(|t| {
                    if skip.contains(&t.key) {
                        read_in_part(t)
                    } else {
                        t.clone()
                    }
                })
                .collect())
        }
    }

    /// A thermal that is not due is not read at all, only named: Python asks
    /// it for its name and position and nothing else
    /// (`thermalctld:TemperatureUpdater._collect_thermals`).  Every Mellanox platform.json asks for
    /// 3 s on the ASIC, which makes the pass 3 s long; reading every other sensor on every one of
    /// those passes, as the daemon used to, is twenty times the hardware traffic Python makes.  A
    /// thermal the last pass did not see is read in full, as a name Python has never timed is due.
    #[test]
    fn a_thermal_that_is_not_due_is_not_read() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::new();
        let intervals = PollingIntervals {
            thermals: std::collections::HashMap::from([("ASIC".to_string(), 3.0)]),
            default_thermal: Some(60.0),
            ..Default::default()
        };
        let t0 = Instant::now();
        let mut p = Recording {
            thermals: vec![thermal("ASIC"), thermal("Ambient")],
            skipped: std::sync::Mutex::new(Vec::new()),
        };
        u.update(&mut p, &m.db, &intervals, t0, &never_stop)
            .unwrap();
        assert_eq!(
            p.skipped.lock().unwrap()[0],
            Vec::<DeviceKey>::new(),
            "nothing is skipped the first time"
        );

        p.thermals.push(thermal("CPU"));
        u.update(
            &mut p,
            &m.db,
            &intervals,
            t0 + std::time::Duration::from_secs(4),
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            p.skipped.lock().unwrap()[1],
            vec![DeviceKey::from("thermals[Ambient]")],
            "the ASIC is due again, Ambient is not, CPU was never seen"
        );
        assert_eq!(
            m.temperature.field("Ambient", "temperature").as_deref(),
            Some("45.0")
        );
        assert_eq!(
            m.temperature.field("CPU", "temperature").as_deref(),
            Some("45.0")
        );
        assert_eq!(
            m.physical_entity.field("Ambient", "parent_name").as_deref(),
            Some("chassis 1"),
            "named every pass, as Python names it"
        );
    }

    /// One thermal whose reading failed costs only itself: Python's `try` is per thermal and logs
    /// `repr(e)` (`thermalctld:TemperatureUpdater._refresh_temperature_status`).  Its rows stay as
    /// the last good pass left them -- neither rewritten with what the failed read did not get, nor
    /// deleted as stale -- and its entity row, written outside that `try`, is still written.
    #[test]
    fn a_thermal_whose_reading_failed_is_logged_and_left_as_it_was() {
        let log = pmon_common::logging::capture();
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let now = Instant::now();
        run(
            &mut u,
            &m,
            vec![thermal("ASIC"), thermal("Ambient")],
            &PollingIntervals::default(),
            now,
        );

        let mut broken = read_in_part(&thermal("ASIC"));
        broken.error = Some("[Errno 5] Input/output error".into());
        broken.error_repr = Some("OSError(5, 'Input/output error')".into());
        let mut hot = thermal("Ambient");
        hot.temperature = Some(Number::Float(50.0));
        run(
            &mut u,
            &m,
            vec![broken, hot],
            &PollingIntervals::default(),
            now,
        );

        assert!(log.logged(
            log::Level::Warn,
            "Failed to update thermal status for ASIC - OSError(5, 'Input/output error')"
        ));
        assert_eq!(
            m.temperature.field("ASIC", "temperature").as_deref(),
            Some("45.0")
        );
        assert_eq!(
            m.temperature.field("ASIC", "high_threshold").as_deref(),
            Some("105")
        );
        assert_eq!(
            m.temperature.field("Ambient", "temperature").as_deref(),
            Some("50.0")
        );
        assert_eq!(m.temperature.len(), 2, "not deleted as stale");

        // The first pass it fails on, it has no rows to keep -- only the
        // entity row, as Python writes it before the `try`.
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let mut broken = read_in_part(&thermal("ASIC"));
        broken.error_repr = Some("OSError(5, 'Input/output error')".into());
        run(&mut u, &m, vec![broken], &PollingIntervals::default(), now);
        assert!(m.temperature.is_empty());
        assert_eq!(
            m.physical_entity.field("ASIC", "parent_name").as_deref(),
            Some("chassis 1")
        );
    }

    // ── Transitions and the BMC tee ───────────────────────────────────────

    use crate::bmc::{BmcMirror, OpenTable};
    use crate::db::mock::MockTable;
    use crate::db::TableLike;

    /// A mirror wired to a table the test can read back.
    fn mirror_to(remote: MockTable) -> BmcMirror {
        let open: OpenTable = Box::new(move |_| Ok(Box::new(remote.clone()) as Box<dyn TableLike>));
        BmcMirror::with_opener("10.0.0.1", open)
    }

    /// Under temperature is its own alarm with its own threshold, not the
    /// inverse of the over-temperature one: a sensor can be below its low
    /// threshold while nowhere near its high one.
    #[test]
    fn an_under_temperature_alarm_tracks_the_low_threshold() {
        let mut st = TemperatureStatus::default();
        // 20 degrees against a low threshold of 25 is under.
        assert!(
            st.set_under_temperature(Some(Number::Float(20.0)), Some(Number::Float(25.0))),
            "entering is a change"
        );
        assert!(st.under_temperature);
        assert!(
            !st.set_under_temperature(Some(Number::Float(20.0)), Some(Number::Float(25.0))),
            "staying is not"
        );

        assert!(
            st.set_under_temperature(Some(Number::Float(30.0)), Some(Number::Float(25.0))),
            "leaving is a change"
        );
        assert!(!st.under_temperature);
    }

    /// A threshold that goes away clears the alarm rather than holding it: the
    /// daemon cannot tell whether the sensor is still cold.
    #[test]
    fn losing_the_low_threshold_clears_the_under_temperature_alarm() {
        let mut st = TemperatureStatus::default();
        st.set_under_temperature(Some(Number::Float(20.0)), Some(Number::Float(25.0)));
        assert!(st.under_temperature);
        assert!(
            st.set_under_temperature(Some(Number::Float(20.0)), None),
            "clearing is a change"
        );
        assert!(!st.under_temperature);
    }

    /// On the switch host every row is teed to the BMC's STATE_DB, with the
    /// same fields — the BMC has no sensors of its own and reads this mirror.
    #[test]
    fn every_row_is_teed_to_the_bmc_mirror() {
        let remote = MockTable::new();
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(Some(mirror_to(remote.clone())));
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC")],
        };

        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            Instant::now(),
            &never_stop,
        )
        .unwrap();

        assert_eq!(remote.field("ASIC", "temperature").as_deref(), Some("45.0"));
        assert_eq!(
            remote.field("ASIC", "high_threshold").as_deref(),
            Some("105"),
            "the mirrored row is the same row, not a summary of it"
        );
    }

    /// A sensor that disappears is removed from the mirror too.  Leaving it
    /// there would have the BMC watching a temperature nothing refreshes —
    /// the same hazard as leaving hw-management-tc running after a stop.
    #[test]
    fn a_vanished_sensor_is_removed_from_the_mirror_too() {
        let remote = MockTable::new();
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(Some(mirror_to(remote.clone())));
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC"), thermal("PSU-1 Temp")],
        };
        let now = Instant::now();

        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(remote.len(), 2);

        p.thermals.retain(|t| t.name == "ASIC");
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            remote.keys(),
            vec!["ASIC"],
            "the PSU sensor is gone from the BMC too"
        );
    }

    /// A platform that is not the switch host has no mirror at all, and the
    /// update path must not care.
    #[test]
    fn an_updater_without_a_mirror_still_writes_locally() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC")],
        };
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            Instant::now(),
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            m.temperature.field("ASIC", "temperature").as_deref(),
            Some("45.0")
        );
    }

    // ── Transitions through the updater, and the write failures ───────────

    /// `warning_status` is the field a consumer watches, and it is the OR of
    /// both alarms: a sensor below its low threshold warns just as one above
    /// its high threshold does.
    #[test]
    fn crossing_either_threshold_raises_the_warning_status() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let mut th = thermal("ASIC");
        th.low_threshold = Some(Threshold::Int(10));
        let now = Instant::now();

        let mut p = FakePlatform {
            thermals: vec![th.clone()],
        };
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            m.temperature.field("ASIC", "warning_status").as_deref(),
            Some("False")
        );

        // Above the high threshold.
        p.thermals[0].temperature = Some(Number::Float(110.0));
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            m.temperature.field("ASIC", "warning_status").as_deref(),
            Some("True")
        );

        // Back into the band.
        p.thermals[0].temperature = Some(Number::Float(45.0));
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            m.temperature.field("ASIC", "warning_status").as_deref(),
            Some("False")
        );

        // Below the low threshold.
        p.thermals[0].temperature = Some(Number::Float(5.0));
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            m.temperature.field("ASIC", "warning_status").as_deref(),
            Some("True"),
            "a cold sensor warns too"
        );
    }

    /// A sensor whose reading jumps further than the sanity threshold in one
    /// cycle is flagged but still published: the daemon does not know which of
    /// the two readings is wrong, and dropping either would hide a real event.
    #[test]
    fn an_implausible_jump_is_reported_and_the_reading_still_published() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let now = Instant::now();
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC")],
        };

        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        p.thermals[0].temperature = Some(Number::Float(200.0));
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();

        assert_eq!(
            m.temperature.field("ASIC", "temperature").as_deref(),
            Some("200.0")
        );
    }

    /// A reading that goes away publishes `N/A`, and a reading that comes back
    /// publishes the new value.
    ///
    /// What it does *not* assert is that the cached reading was cleared: the
    /// guard above (`refresh`, around the `temperature.is_some()` test) means
    /// `set_temperature` never sees `None`, so the pre-gap value survives and
    /// the "changed too fast" check compares against it.  Python does the same,
    /// which is why that is left alone -- but the field this test reads is the
    /// published one, not the cache, and the name used to claim otherwise.
    #[test]
    fn losing_a_reading_publishes_not_available_and_regaining_it_publishes_the_value() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let now = Instant::now();
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC")],
        };

        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        p.thermals[0].temperature = None;
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            m.temperature.field("ASIC", "temperature").as_deref(),
            Some("N/A")
        );

        p.thermals[0].temperature = Some(Number::Float(45.0));
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(
            m.temperature.field("ASIC", "temperature").as_deref(),
            Some("45.0")
        );
    }

    /// A database that refuses writes is logged and the pass carries on: one
    /// unwritable row must not stop the sensors behind it from being published,
    /// and it must not stop the cycle that feeds hw-management-tc.
    #[test]
    fn a_refusing_database_does_not_stop_the_pass() {
        let m = MockDb::new(true);
        m.temperature.fail_writes("redis is down");
        m.chassis_temperature.fail_writes("redis is down");

        let mut u = TemperatureUpdater::with_mirror(None);
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC"), thermal("PSU-1 Temp")],
        };
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            Instant::now(),
            &never_stop,
        )
        .expect("a write failure is not an error the caller sees");

        assert!(m.temperature.is_empty());
        // The entity info goes to a different table, which is still writable.
        assert!(!m.physical_entity.is_empty());
    }

    /// A refused entity row is a warning, and the temperature row behind it is
    /// still published.  Python loses its monitor thread here instead (see
    /// `update`).  The fan path writes the same table bare; the two are not
    /// the same rule.
    #[test]
    fn a_refused_entity_row_is_a_warning_on_the_temperature_path() {
        let log = pmon_common::logging::capture();
        let m = MockDb::new(false);
        m.physical_entity.fail_writes("redis is down");
        let mut u = TemperatureUpdater::with_mirror(None);
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC")],
        };
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            Instant::now(),
            &never_stop,
        )
        .expect("not an error the caller sees");
        assert!(m.temperature.row("ASIC").is_some());
        assert!(log.logged(
            log::Level::Warn,
            "failed to update PHYSICAL_ENTITY_INFO for ASIC"
        ));
    }

    /// Deleting a sensor that has gone is best-effort for the same reason.
    #[test]
    fn a_failing_delete_does_not_stop_the_pass() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let now = Instant::now();
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC"), thermal("PSU-1 Temp")],
        };
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();

        m.temperature.fail_writes("redis is down");
        p.thermals.retain(|t| t.name == "ASIC");
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .expect("a failed delete is not an error either");
    }

    /// A pass that is never told to stop.
    fn never_stop() -> bool {
        false
    }

    // ── An interrupted pass ───────────────────────────────────────────────

    /// The sweep that deletes vanished sensors runs off what this pass reached.
    /// An interrupted pass has reached almost nothing, so running the sweep
    /// would delete every sensor after the interruption point — Python returns
    /// before it for exactly that reason (the early `return`s in
    /// `thermalctld:TemperatureUpdater.update`).
    #[test]
    fn an_interrupted_pass_does_not_delete_the_sensors_it_never_reached() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let now = Instant::now();
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC"), thermal("PSU-1 Temp"), thermal("Ambient")],
        };

        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            now,
            &never_stop,
        )
        .unwrap();
        assert_eq!(m.temperature.len(), 3);

        u.update(&mut p, &m.db, &PollingIntervals::default(), now, &|| true)
            .unwrap();
        assert_eq!(
            m.temperature.len(),
            3,
            "all three are still there: {:?}",
            m.temperature.keys()
        );
    }

    #[test]
    fn a_pass_told_to_stop_publishes_nothing() {
        let m = MockDb::new(false);
        let mut u = TemperatureUpdater::with_mirror(None);
        let mut p = FakePlatform {
            thermals: vec![thermal("ASIC")],
        };
        u.update(
            &mut p,
            &m.db,
            &PollingIntervals::default(),
            Instant::now(),
            &|| true,
        )
        .unwrap();
        assert!(m.temperature.is_empty());
    }
}
