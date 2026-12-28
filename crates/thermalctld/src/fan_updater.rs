//! Port of FanStatus / FanUpdater.
//!
//! Reads fan and drawer state directly from the `PlatformApi` trait object
//! (Mellanox: sysfs) instead of a gRPC client, then writes FAN_INFO,
//! FAN_DRAWER_INFO and PHYSICAL_ENTITY_INFO to STATE_DB.

use std::collections::HashMap;

use platform_api::{FanDrawerInfo, FanDrawerInfoCols, FanInfo, FanInfoCols, FanKind, PlatformApi};

use crate::db::{StateDb, CHASSIS_INFO_KEY};
use crate::fmt;

const LED_GREEN: platform_api::LedColor = platform_api::LedColor::Green;
const LED_RED: platform_api::LedColor = platform_api::LedColor::Red;

/// Per-cycle tallies — reset at the top of each `update()` call.
#[derive(Default)]
struct BadFanCounters {
    absent: usize,
    faulty: usize,
}

impl BadFanCounters {
    fn total(&self) -> usize {
        self.absent + self.faulty
    }
}

struct FanStatus {
    presence: bool,
    status: bool,
    under_speed: bool,
    over_speed: bool,
    invalid_direction: bool,
    led_initialized: bool,
}

impl Default for FanStatus {
    /// Optimistic defaults so the first bad reading is reported as a change.
    fn default() -> Self {
        Self {
            presence: true,
            status: true,
            under_speed: false,
            over_speed: false,
            invalid_direction: false,
            led_initialized: false,
        }
    }
}

impl FanStatus {
    fn set_presence(
        &mut self,
        presence: bool,
        kind: FanKind,
        counters: &mut BadFanCounters,
    ) -> bool {
        // Only drawer fans count toward "insufficient working fans".
        if !presence && kind == FanKind::Drawer {
            counters.absent += 1;
        }
        if presence == self.presence {
            return false;
        }
        self.presence = presence;
        true
    }

    fn set_fault_status(&mut self, status: bool, counters: &mut BadFanCounters) -> bool {
        if !status {
            counters.faulty += 1;
        }
        if status == self.status {
            return false;
        }
        self.status = status;
        true
    }

    fn set_under_speed(&mut self, is_under_speed: Option<bool>) -> bool {
        let v = match is_under_speed {
            Some(v) => v,
            None => {
                if self.under_speed {
                    log::warn!("Fan under speed threshold check became unavailable");
                }
                false
            }
        };
        let old = self.under_speed;
        self.under_speed = v;
        old != v
    }

    fn set_over_speed(&mut self, is_over_speed: Option<bool>) -> bool {
        let v = match is_over_speed {
            Some(v) => v,
            None => {
                if self.over_speed {
                    log::warn!("Fan over speed threshold check became unavailable");
                }
                false
            }
        };
        let old = self.over_speed;
        self.over_speed = v;
        old != v
    }

    fn is_ok(&self) -> bool {
        self.presence
            && self.status
            && !self.under_speed
            && !self.over_speed
            && !self.invalid_direction
    }
}

/// The `FAN_DRAWER_INFO` row.  Field names and order are part of requirement
/// 1a, so this is built in one place and asserted in the tests.
fn drawer_row(drawer: &FanDrawerInfo) -> [(&'static str, String); 5] {
    [
        ("presence", fmt::bool(drawer.presence)),
        ("model", fmt::opt_str(&drawer.model)),
        ("serial", fmt::opt_str(&drawer.serial)),
        // Python calls get_status() here and gets "N/A" only because
        // DeviceBase raises NotImplementedError on Mellanox.  Pass the
        // vendor's answer through so a platform that has one is not silently
        // dropped; a platform without reports None, which formats as "N/A".
        ("status", fmt::opt_bool(drawer.status)),
        ("is_replaceable", fmt::bool(drawer.is_replaceable)),
    ]
}

/// The `FAN_INFO` row.
///
/// An absent fan reports `N/A` for everything it could not be asked: Python
/// initialises those six fields to NOT_AVAILABLE and only fills them in under
/// `if presence:` in `thermalctld:FanUpdater._refresh_fan_status`, and only
/// aggregates `status` when the fan answered at all
/// (`if fan_fault_status != NOT_AVAILABLE:`).  Writing the vendor's values
/// anyway would put `False` in `status` where Python leaves `N/A`.
///
/// For a *present* fan, `status` is the aggregate health rather than the raw
/// fault bit, so one that is unbroken but over speed reports false.
fn fan_row(fan: &FanInfo, status: &FanStatus, drawer_name: String) -> [(&'static str, String); 12] {
    let na = || fmt::NOT_AVAILABLE.to_string();
    [
        ("presence", fmt::bool(fan.presence)),
        ("drawer_name", drawer_name),
        ("model", fmt::opt_str(&fan.model)),
        ("serial", fmt::opt_str(&fan.serial)),
        (
            "status",
            if fan.presence {
                fmt::bool(status.is_ok())
            } else {
                na()
            },
        ),
        (
            "direction",
            if fan.presence {
                fmt::opt_str(&fan.direction)
            } else {
                na()
            },
        ),
        (
            "speed",
            if fan.presence {
                fmt::number(fan.speed_pct)
            } else {
                na()
            },
        ),
        (
            "speed_target",
            if fan.presence {
                fmt::number(fan.target_speed_pct)
            } else {
                na()
            },
        ),
        (
            "is_under_speed",
            if fan.presence {
                fmt::opt_bool(fan.is_under_speed)
            } else {
                na()
            },
        ),
        (
            "is_over_speed",
            if fan.presence {
                fmt::opt_bool(fan.is_over_speed)
            } else {
                na()
            },
        ),
        ("is_replaceable", fmt::bool(fan.is_replaceable)),
        ("timestamp", fmt::timestamp()),
    ]
}

/// A pending LED write, collected during the pass and flushed afterwards.
struct LedWrite {
    fan_name: String,
    fan_key: platform_api::DeviceKey,
    /// The drawer the fan is in; the writes are only for fans in one.
    drawer_key: Option<platform_api::DeviceKey>,
    /// One of the four colours the base class declares, not a loose string:
    /// the API takes the type, and a typo can no longer reach a platform.
    color: platform_api::LedColor,
}

/// The rows this daemon is the publisher of.
///
/// `get_fans()` carries every fan the platform has, including the ones behind a
/// PDB -- psud walks those (`psud:DaemonPsud._update_psu_fan_data`) and
/// Python's FanUpdater does not (`thermalctld:FanUpdater.update` iterates fan
/// drawers, modules and PSUs, and stops).  Publishing them here would put rows
/// in FAN_INFO that the Python daemon never wrote, and hand two daemons the
/// same key.
fn fans_this_daemon_publishes(fans: Vec<FanInfo>) -> Vec<FanInfo> {
    fans.into_iter()
        .filter(|f| f.kind != FanKind::Pdb)
        .collect()
}

/// Every `FanInfo` column but the LED.  Python reads a fan's LED in a pass of
/// its own, with its own `try` (`thermalctld:FanUpdater._update_led_color`),
/// not in the refresh: a fan whose LED will not read is still published, and
/// its LED is N/A.
const FAN_COLS: FanInfoCols = FanInfoCols::POSITION_IN_PARENT
    .with(FanInfoCols::PRESENCE)
    .with(FanInfoCols::STATUS)
    .with(FanInfoCols::IS_REPLACEABLE)
    .with(FanInfoCols::MODEL)
    .with(FanInfoCols::SERIAL)
    .with(FanInfoCols::SPEED_PCT)
    .with(FanInfoCols::TARGET_SPEED_PCT)
    .with(FanInfoCols::DIRECTION)
    .with(FanInfoCols::IS_UNDER_SPEED)
    .with(FanInfoCols::IS_OVER_SPEED);

pub struct FanUpdater {
    status: HashMap<String, FanStatus>,
    previous_bad_fan_count: usize,
}

/// What went wrong in one update pass, and whether the daemon can stay up.
///
/// A platform that will not answer is logged and the pass moves on; a STATE_DB
/// that will not take a write takes the process down.  Python draws the line
/// less cleanly: `thermalctld:try_get` turns only `NotImplementedError` into a
/// default, and every other exception, from the platform or from redis, goes
/// to whichever `try` is nearest.  Most of those warn; the STATE_DB writes on
/// the drawer and LED paths of `thermalctld:FanUpdater.update` have none, and
/// end the monitor thread (see `main::ERR_DB_WRITE`).  Collapsing the two
/// would either keep a daemon running against a dead redis or take it down
/// because one fan lacks `get_status_led`.
#[derive(Debug)]
pub enum UpdateError {
    /// The platform would not answer.  Logged; the pass moves on.
    Platform(Box<dyn std::error::Error>),
    /// STATE_DB would not take a write.  `DbConnector` does not reconnect, so
    /// the process has to go and be restarted onto a fresh one.
    Db(String),
}

impl std::fmt::Display for UpdateError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Platform(e) => write!(f, "{e}"),
            Self::Db(e) => write!(f, "{e}"),
        }
    }
}

impl From<platform_api::PlatformError> for UpdateError {
    fn from(e: platform_api::PlatformError) -> Self {
        Self::Platform(Box::new(e))
    }
}

/// Only the DB helpers in this file return a bare `String`.
impl From<String> for UpdateError {
    fn from(e: String) -> Self {
        Self::Db(e)
    }
}

impl FanUpdater {
    pub fn new() -> Self {
        Self {
            status: HashMap::new(),
            previous_bad_fan_count: 0,
        }
    }

    /// Synchronous update — called once per polling cycle from `Monitor`.
    ///
    /// `stop` is checked between devices, at the four points Python checks its
    /// stopping event -- once each in `thermalctld:FanUpdater._collect_fans`
    /// and `thermalctld:FanUpdater.update`, and twice in
    /// `thermalctld:FanUpdater._update_led_color` -- so a shutdown does not
    /// have to wait out a pass over every drawer, fan and PSU on a modular
    /// chassis.  An interrupted pass stops where it is and reports nothing
    /// further — including the bad-fan count, which would otherwise be a total
    /// over the devices it happened to reach.
    pub fn update(
        &mut self,
        platform: &mut dyn PlatformApi,
        db: &StateDb,
        stop: &dyn Fn() -> bool,
    ) -> Result<(), UpdateError> {
        let drawers = platform.get_fan_drawers(
            FanDrawerInfoCols::POSITION_IN_PARENT
                .with(FanDrawerInfoCols::PRESENCE)
                .with(FanDrawerInfoCols::STATUS)
                .with(FanDrawerInfoCols::IS_REPLACEABLE)
                .with(FanDrawerInfoCols::MODEL)
                .with(FanDrawerInfoCols::SERIAL),
        )?;
        let fans = fans_this_daemon_publishes(platform.get_fans(FAN_COLS, false)?);
        let mut counters = BadFanCounters::default();
        let mut led_writes: Vec<LedWrite> = Vec::new();

        // Both indices exist only as the fallback for a platform that does not
        // implement `get_position_in_parent`, and Python spells the two
        // differently: a drawer is published with the raw 0-based enumerate
        // index (`thermalctld:FanUpdater.update`,
        // `thermalctld:FanUpdater._refresh_fan_drawer_status`), a fan with its
        // 1-based index *within its own parent*
        // (`thermalctld:FanUpdater._collect_fans`,
        // `thermalctld:FanUpdater._refresh_fan_status`).  Mellanox implements
        // the getter, so neither is reachable there -- which is exactly why
        // getting them wrong would never show up on our hardware.
        for (i, drawer) in drawers.iter().enumerate() {
            if stop() {
                return Ok(());
            }
            // Enumerated over the whole list: Python counts the drawers it skips
            // for being named "N/A" too, because the skip happens after the
            // enumerate.
            self.refresh_drawer(db, drawer, i as i32)?;
        }
        let mut fan_seq: HashMap<&str, i32> = HashMap::new();
        for fan in &fans {
            if stop() {
                return Ok(());
            }
            let seq = {
                let n = fan_seq.entry(fan.parent_name.as_str()).or_insert(0);
                *n += 1;
                *n
            };
            // Swallowed per fan, unlike the drawer above.  Python puts the
            // `try` around the *call* --
            // `thermalctld:FanUpdater._collect_fans` wraps
            // `_refresh_fan_status` and logs a warning for each fan that
            // fails, with `repr(e)` and a prefix naming where the fan sits
            // (`thermalctld:FanUpdater.update`) -- so one fan whose readings
            // failed, or whose row will not write, must not cost the others.
            // A fan whose readings failed gets as far as Python got before
            // the getter that raised.  The row names that getter's column
            // (`error_column`), and the facade reads them in
            // `thermalctld:FanUpdater._refresh_fan_status`'s order:
            //
            // * its name, or its position -- which `update_entity_info` reads:
            //   nothing at all;
            // * any reading up to its direction: its entity row, and its place
            //   among the fans the LED pass colours (`fan_status_dict`), and
            //   nothing else -- the status checks, their logs and the LED come
            //   after every reading;
            // * its model or serial, which are read building the FAN_INFO row:
            //   everything but that row.
            //
            // The drawer path and the LED path, both called bare from
            // `thermalctld:FanUpdater.update`, have no such wrapper, which is
            // why those propagate.
            if let Some(e) = &fan.error_repr {
                match fan.error_column.as_deref() {
                    None | Some("name") | Some("position_in_parent") => {}
                    Some("model") | Some("serial") => {
                        let partial =
                            self.refresh_fan(db, fan, seq, &mut counters, &mut led_writes, false);
                        if let Err(db_err) = partial {
                            log::warn!(
                                "Failed to update {}fan status - {db_err}",
                                error_prefix(fan.kind)
                            );
                            continue;
                        }
                    }
                    Some(_) => {
                        let position = fmt::position(fan.position_in_parent, seq);
                        if let Err(db_err) =
                            db.set_entity_info(&fan.name, &fan.parent_name, &position)
                        {
                            log::warn!(
                                "Failed to update {}fan status - {db_err}",
                                error_prefix(fan.kind)
                            );
                            continue;
                        }
                        self.status.entry(fan.name.clone()).or_default();
                    }
                }
                log::warn!(
                    "Failed to update {}fan status - {e}",
                    error_prefix(fan.kind)
                );
                continue;
            }
            if let Err(e) = self.refresh_fan(db, fan, seq, &mut counters, &mut led_writes, true) {
                log::warn!(
                    "Failed to update {}fan status - {e}",
                    error_prefix(fan.kind)
                );
            }
        }

        // Set LEDs before reading them once, so publication reflects what
        // the hardware accepted without a discarded pre-write I/O read.
        if !led_writes.is_empty() {
            for write in &led_writes {
                // Two calls, not one: `thermalctld:FanUpdater._set_fan_led`
                // sets the fan's LED and then its drawer's with the same
                // colour, tolerating either being unimplemented. Folding them
                // into one call would hide which of the two a platform refused.
                let fan_result = platform.set_fan_led(&write.fan_key, write.color);
                let drawer_result = match &write.drawer_key {
                    Some(drawer) => platform.set_fan_drawer_led(drawer, write.color),
                    None => Ok(None),
                };
                let completed = |result: &Result<Option<bool>, platform_api::PlatformError>| {
                    matches!(
                        result,
                        Ok(_) | Err(platform_api::PlatformError::NotSupported(_))
                    )
                };
                if let Some(status) = self.status.get_mut(&write.fan_name) {
                    status.led_initialized = completed(&fan_result) && completed(&drawer_result);
                }
                for result in [fan_result, drawer_result] {
                    match result {
                        Err(platform_api::PlatformError::NotSupported(e)) => log::warn!(
                            "Failed to set status LED for fan {}, set_status_led not implemented: {}", write.fan_name, e),
                        Err(e) => log::warn!("Failed to set status LED for fan {}: {e}", write.fan_name),
                        Ok(_) => {},
                    }
                }
            }
        }
        let fresh_drawers = platform
            .get_fan_drawers(FanDrawerInfoCols::STATUS_LED)
            .unwrap_or_else(|e| {
                log::warn!("Failed to read fan drawer LEDs: {e}");
                drawers.clone()
            });
        let leds = fans_this_daemon_publishes(platform.get_fans(FanInfoCols::STATUS_LED, false)?);
        self.update_led_color(db, &leds, &fresh_drawers, stop)?;

        let bad_fan_count = counters.total();
        if bad_fan_count > 0 && self.previous_bad_fan_count != bad_fan_count {
            log::warn!(
                "Insufficient number of working fans warning: {} fan{} not working",
                bad_fan_count,
                if bad_fan_count == 1 { " is" } else { "s are" }
            );
        } else if self.previous_bad_fan_count > 0 && bad_fan_count == 0 {
            pmon_common::notice!(
                "Insufficient number of working fans warning cleared: all fans are back to normal"
            );
        }
        self.previous_bad_fan_count = bad_fan_count;

        Ok(())
    }

    fn refresh_drawer(
        &mut self,
        db: &StateDb,
        drawer: &FanDrawerInfo,
        seq: i32,
    ) -> Result<(), String> {
        // A drawer that cannot name itself is not published at all: Python
        // returns before writing either table (the early `return` in
        // `thermalctld:FanUpdater._refresh_fan_drawer_status`).  On Mellanox
        // that is every virtual drawer, whose name is literally "N/A"
        // (`fan_drawer.py:VirtualDrawer.get_name`); writing them would create
        // a row Python never creates, and every virtual drawer would overwrite
        // the last.
        if drawer.name == fmt::NOT_AVAILABLE {
            return Ok(());
        }

        db.set_entity_info(
            &drawer.name,
            CHASSIS_INFO_KEY,
            &fmt::position(drawer.position_in_parent, seq),
        )?;

        let fvs = drawer_row(drawer);
        db.fan_drawer
            .set(&drawer.name, &fvs)
            .map_err(|e| format!("failed to update FAN_DRAWER_INFO for {}: {e}", drawer.name))
    }

    fn refresh_fan(
        &mut self,
        db: &StateDb,
        fan: &FanInfo,
        seq: i32,
        counters: &mut BadFanCounters,
        led_writes: &mut Vec<LedWrite>,
        publish: bool,
    ) -> Result<(), String> {
        let name = fan.name.as_str();
        db.set_entity_info(
            name,
            &fan.parent_name,
            &fmt::position(fan.position_in_parent, seq),
        )?;

        let status = self.status.entry(name.to_string()).or_default();
        let mut set_led = !status.led_initialized;

        if status.set_presence(fan.presence, fan.kind, counters) {
            set_led = true;
            log_status_change(
                status.presence,
                &format!("Fan removed warning cleared: {name} was inserted"),
                &format!(
                    "Fan removed warning: {name} was removed from the system, \
                     potential overheat hazard"
                ),
            );
        }

        if fan.presence {
            if status.set_fault_status(fan.status, counters) {
                set_led = true;
                log_status_change(
                    status.status,
                    &format!("Fan fault warning cleared: {name} is back to normal"),
                    &format!("Fan fault warning: {name} is broken"),
                );
            }

            if status.set_under_speed(fan.is_under_speed) {
                set_led = true;
                log_status_change(
                    !status.under_speed,
                    &format!("Fan low speed warning cleared: {name} speed is back to normal"),
                    &format!(
                        "Fan low speed warning: {} current speed={}, target speed={}",
                        name,
                        fmt::number(fan.speed_pct),
                        fmt::number(fan.target_speed_pct)
                    ),
                );
            }

            if status.set_over_speed(fan.is_over_speed) {
                set_led = true;
                log_status_change(
                    !status.over_speed,
                    &format!("Fan high speed warning cleared: {name} speed is back to normal"),
                    &format!(
                        "Fan high speed warning: {} current speed={}, target speed={}",
                        name,
                        fmt::number(fan.speed_pct),
                        fmt::number(fan.target_speed_pct)
                    ),
                );
            }
        }

        // PSU LEDs are managed by psud; module LEDs by their module owner.
        if set_led && fan.kind == FanKind::Drawer {
            let color = if status.is_ok() { LED_GREEN } else { LED_RED };
            led_writes.push(LedWrite {
                fan_name: name.to_string(),
                fan_key: fan.key.clone(),
                drawer_key: fan.parent_key.clone(),
                color,
            });
            // Mark initialized so we only retry on state changes, not every cycle.
            // The write result, below, decides whether a retry is needed.
        }

        let drawer_name_str = if fan.drawer_name.is_empty() {
            fmt::NOT_AVAILABLE.to_string()
        } else {
            fan.drawer_name.clone()
        };

        // Not when the model or the serial would not read: building this row
        // is where Python reads them (see the caller).
        if !publish {
            return Ok(());
        }
        let fvs = fan_row(fan, status, drawer_name_str);
        db.fan
            .set(name, &fvs)
            .map_err(|e| format!("failed to update FAN_INFO for {name}: {e}"))
    }

    fn update_led_color(
        &self,
        db: &StateDb,
        fans: &[FanInfo],
        drawers: &[FanDrawerInfo],
        stop: &dyn Fn() -> bool,
    ) -> Result<(), String> {
        for fan in fans {
            if stop() {
                return Ok(());
            }
            // The fans Python has a status for, which are the ones its
            // refresh got as far as registering (`fan_status_dict` in
            // `thermalctld:FanUpdater._update_led_color`).
            if !self.status.contains_key(&fan.name) {
                continue;
            }
            // Only the LED is read here, so a row that failed is its LED that
            // failed: Python's own `try` around `get_status_led`, which warns
            // and publishes N/A.
            let led = match &fan.error {
                Some(e) => {
                    log::warn!("Failed to get status LED state for fan {} - {e}", fan.name);
                    fmt::NOT_AVAILABLE.to_string()
                }
                None => fmt::opt_str(&fan.status_led),
            };
            let fvs = [("led_status", led)];
            db.fan.set(&fan.name, &fvs).map_err(|e| {
                format!("Failed to get status LED state for fan {} - {e}", fan.name)
            })?;
        }
        for drawer in drawers {
            if stop() {
                return Ok(());
            }
            // Same skip as refresh_drawer, and Python spells it out again here
            // rather than relying on the earlier one (the `continue` in
            // `thermalctld:FanUpdater._update_led_color`).
            if drawer.name == fmt::NOT_AVAILABLE {
                continue;
            }
            if let Some(error) = &drawer.error {
                log::warn!(
                    "Failed to get status LED state for fan drawer {} - {error}",
                    drawer.name
                );
            }
            let fvs = [("led_status", fmt::opt_str(&drawer.status_led))];
            db.fan_drawer.set(&drawer.name, &fvs).map_err(|e| {
                format!(
                    "Failed to get status LED state for fan drawer {} - {e}",
                    drawer.name
                )
            })?;
        }
        Ok(())
    }
}

fn log_status_change(normal: bool, normal_log: &str, abnormal_log: &str) {
    if normal {
        pmon_common::notice!("{normal_log}");
    } else {
        log::warn!("{abnormal_log}");
    }
}

/// What Python's per-fan warning says the fan is: `_collect_fans`' own
/// `error_prefix`, '' for a drawer's, `'module '` and `'PSU '` for the other
/// two (`thermalctld:FanUpdater.update`).  A PDB's fans are not this daemon's.
fn error_prefix(kind: FanKind) -> &'static str {
    match kind {
        FanKind::Drawer | FanKind::Pdb => "",
        FanKind::Module => "module ",
        FanKind::Psu => "PSU ",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use platform_api::Number;
    use platform_api::{ChassisInfoCols, DeviceKey, FanDrawerInfoCols, FanInfoCols, PlatformError};

    /// A PDB fan belongs to psud.  If this daemon published it too, two writers
    /// would own one FAN_INFO key and the row would flip between their two
    /// field sets every few seconds.
    #[test]
    fn a_pdb_fan_is_not_this_daemons_to_publish() {
        let mut pdb = fan("pdb1 fan1");
        pdb.kind = FanKind::Pdb;
        let kept = fans_this_daemon_publishes(vec![fan("fan1"), pdb]);
        assert_eq!(kept.len(), 1);
        assert_eq!(kept[0].name, "fan1");
    }

    #[test]
    fn absent_drawer_fans_counted_every_cycle() {
        let mut status = FanStatus::default();
        let mut counters = BadFanCounters::default();
        assert!(status.set_presence(false, FanKind::Drawer, &mut counters));
        assert!(!status.set_presence(false, FanKind::Drawer, &mut counters));
        assert_eq!(counters.absent, 2);
    }

    #[test]
    fn psu_fans_do_not_count_toward_bad_fans() {
        let mut status = FanStatus::default();
        let mut counters = BadFanCounters::default();
        status.set_presence(false, FanKind::Psu, &mut counters);
        assert_eq!(counters.absent, 0);
    }

    #[test]
    fn unavailable_speed_check_clears_alarm() {
        let mut status = FanStatus::default();
        assert!(status.set_under_speed(Some(true)));
        assert!(status.under_speed);
        assert!(status.set_under_speed(None));
        assert!(!status.under_speed);
    }

    #[test]
    fn is_ok_requires_every_condition() {
        let mut status = FanStatus::default();
        assert!(status.is_ok());
        status.over_speed = true;
        assert!(!status.is_ok());
    }

    fn drawer(name: &str) -> FanDrawerInfo {
        FanDrawerInfo {
            name: name.to_string(),
            name_text: Some(name.to_string()),
            key: DeviceKey::from("fan_drawers[0]"),
            position_in_parent: Some(1),
            presence: true,
            status: None,
            is_replaceable: true,
            model: None,
            serial: None,
            status_led: None,
            maximum_consumed_power: None,
            ..Default::default()
        }
    }

    /// A fan of the first drawer, at the position its name's number says.
    fn fan(name: &str) -> FanInfo {
        let n: usize = name
            .trim_start_matches(|c: char| !c.is_ascii_digit())
            .parse()
            .unwrap_or(1);
        FanInfo {
            name: name.to_string(),
            key: DeviceKey::from(format!("fan_drawers[0]/fans[{}]", n - 1)),
            parent_key: Some(DeviceKey::from("fan_drawers[0]")),
            kind: FanKind::Drawer,
            drawer_name: "drawer1".to_string(),
            parent_name: "drawer1".to_string(),
            position_in_parent: Some(1),
            presence: true,
            status: true,
            direction: Some("intake".to_string()),
            speed_pct: Some(Number::Int(50)),
            target_speed_pct: Some(Number::Int(50)),
            is_under_speed: Some(false),
            is_over_speed: Some(false),
            is_replaceable: true,
            model: None,
            serial: None,
            status_led: None,
            ..FanInfo::new(FanKind::Drawer)
        }
    }

    fn keys<const N: usize>(row: &[(&'static str, String); N]) -> Vec<&'static str> {
        row.iter().map(|(k, _)| *k).collect()
    }

    fn val<const N: usize>(row: &[(&'static str, String); N], key: &str) -> String {
        row.iter().find(|(k, _)| *k == key).unwrap().1.clone()
    }

    /// Python's row is field names *and* order, so both are asserted.
    #[test]
    fn the_drawer_row_has_the_expected_fields_in_order() {
        assert_eq!(
            keys(&drawer_row(&drawer("drawer1"))),
            ["presence", "model", "serial", "status", "is_replaceable"]
        );
    }

    #[test]
    fn the_fan_row_has_the_expected_fields_in_order() {
        let f = fan("fan1");
        assert_eq!(
            keys(&fan_row(&f, &FanStatus::default(), "drawer1".into())),
            [
                "presence",
                "drawer_name",
                "model",
                "serial",
                "status",
                "direction",
                "speed",
                "speed_target",
                "is_under_speed",
                "is_over_speed",
                "is_replaceable",
                "timestamp"
            ]
        );
    }

    /// A platform that reports no drawer health writes N/A, which is what
    /// Mellanox does - DeviceBase raises NotImplementedError there and Python
    /// falls back to try_get's default.  A platform that does report one has
    /// it published rather than dropped.
    #[test]
    fn the_drawer_status_is_reported_or_not_available() {
        let mut d = drawer("drawer1");
        assert_eq!(val(&drawer_row(&d), "status"), "N/A");
        d.status = Some(false);
        assert_eq!(val(&drawer_row(&d), "status"), "False");
    }

    /// The row a healthy, fully-populated fan publishes — every field, by
    /// value.
    ///
    /// Each case below pins one field going to `N/A`; this pins the baseline
    /// they deviate from, and it is the assertion the others cannot replace. A
    /// field that quietly stopped carrying the hardware's answer — publishing
    /// `N/A` where there was a value — leaves every N/A case green, which is
    /// exactly how the LED colour stayed `N/A` for the whole of development.
    #[test]
    fn a_healthy_fan_publishes_every_field_by_value() {
        let mut f = fan("fan1");
        f.model = Some("MTEF-FANF-A".to_string());
        f.serial = Some("MT1234X00001".to_string());
        f.speed_pct = Some(Number::Int(50));
        f.target_speed_pct = Some(Number::Int(60));
        let row = fan_row(&f, &FanStatus::default(), "drawer1".to_string());

        assert_eq!(val(&row, "presence"), "True");
        assert_eq!(val(&row, "drawer_name"), "drawer1");
        assert_eq!(val(&row, "model"), "MTEF-FANF-A");
        assert_eq!(val(&row, "serial"), "MT1234X00001");
        assert_eq!(val(&row, "status"), "True");
        assert_eq!(val(&row, "direction"), "intake");
        assert_eq!(
            val(&row, "speed"),
            "50",
            "a percentage, with no unit or decimal"
        );
        assert_eq!(val(&row, "speed_target"), "60");
        assert_eq!(val(&row, "is_under_speed"), "False");
        assert_eq!(val(&row, "is_over_speed"), "False");
        assert_eq!(val(&row, "is_replaceable"), "True");
        // The clock moves, so the shape is what can be pinned: Python's
        // `strftime('%Y%m%d %H:%M:%S')`, which downstream parses.
        let ts = val(&row, "timestamp");
        assert_eq!(ts.len(), 17, "{ts:?}");
        assert_eq!(&ts[8..9], " ");
        assert!(ts[..8].chars().all(|c| c.is_ascii_digit()), "{ts:?}");
    }

    /// Booleans are Python's `str(bool)` — capitalised — and not `true`/`1`.
    /// Downstream `show platform fan` compares the strings.
    #[test]
    fn booleans_are_written_the_way_python_spells_them() {
        let mut f = fan("fan1");
        f.is_replaceable = false;
        f.direction = Some("exhaust".to_string());
        let row = fan_row(&f, &FanStatus::default(), "d".to_string());
        assert_eq!(val(&row, "is_replaceable"), "False");
        assert_eq!(
            val(&row, "direction"),
            "exhaust",
            "lower case, unlike the booleans"
        );
    }

    /// The drawer's baseline, for the same reason.
    #[test]
    fn a_healthy_drawer_publishes_every_field_by_value() {
        let mut d = drawer("drawer1");
        d.model = Some("MTEF-FAND".to_string());
        d.serial = Some("MT9999X00002".to_string());
        d.status = Some(true);
        let row = drawer_row(&d);

        assert_eq!(val(&row, "presence"), "True");
        assert_eq!(val(&row, "model"), "MTEF-FAND");
        assert_eq!(val(&row, "serial"), "MT9999X00002");
        assert_eq!(val(&row, "status"), "True");
        assert_eq!(val(&row, "is_replaceable"), "True");
        assert_eq!(keys(&row).len(), 5);
    }

    #[test]
    fn absent_model_and_serial_are_not_available() {
        let row = drawer_row(&drawer("drawer1"));
        assert_eq!(val(&row, "model"), "N/A");
        assert_eq!(val(&row, "serial"), "N/A");
    }

    /// For a *present* fan the status field is the aggregate, so one that is
    /// unbroken but over speed reports false.
    #[test]
    fn a_present_fan_reports_the_aggregate_not_the_fault_bit() {
        let f = fan("fan1");
        let mut st = FanStatus::default();
        assert_eq!(val(&fan_row(&f, &st, "d".into()), "status"), "True");
        st.over_speed = true;
        assert_eq!(val(&fan_row(&f, &st, "d".into()), "status"), "False");
    }

    /// An absent fan reports N/A for everything it could not be asked.  Python
    /// leaves those six at NOT_AVAILABLE because they sit under `if presence:`;
    /// writing the vendor's values would put False in `status` where Python
    /// leaves N/A.
    #[test]
    fn an_absent_fan_reports_nothing_it_could_not_be_asked() {
        let mut f = fan("fan1");
        f.presence = false;
        let row = fan_row(&f, &FanStatus::default(), "drawer1".into());
        for field in [
            "status",
            "direction",
            "speed",
            "speed_target",
            "is_under_speed",
            "is_over_speed",
        ] {
            assert_eq!(
                val(&row, field),
                "N/A",
                "{field} should be N/A on an absent fan"
            );
        }
        // The six that do not depend on the fan answering are still written.
        assert_eq!(val(&row, "presence"), "False");
        assert_eq!(val(&row, "drawer_name"), "drawer1");
        assert_eq!(val(&row, "is_replaceable"), "True");
        assert_eq!(keys(&row).len(), 12, "the field set does not change");
    }

    #[test]
    fn an_unknown_speed_check_is_not_available() {
        let mut f = fan("fan1");
        f.is_under_speed = None;
        f.speed_pct = None;
        let row = fan_row(&f, &FanStatus::default(), "d".into());
        assert_eq!(val(&row, "is_under_speed"), "N/A");
        assert_eq!(val(&row, "speed"), "N/A");
    }

    #[test]
    fn a_faulty_fan_is_counted_once_per_cycle() {
        let mut status = FanStatus::default();
        let mut counters = BadFanCounters::default();
        assert!(status.set_fault_status(false, &mut counters));
        assert!(
            !status.set_fault_status(false, &mut counters),
            "no second transition"
        );
        assert_eq!(
            counters.faulty, 2,
            "but it is counted every cycle it is faulty"
        );
    }

    #[test]
    fn over_speed_behaves_like_under_speed_when_unavailable() {
        let mut status = FanStatus::default();
        assert!(status.set_over_speed(Some(true)));
        assert!(status.set_over_speed(None));
        assert!(!status.over_speed);
    }

    #[test]
    fn recovering_presence_is_a_transition_too() {
        let mut status = FanStatus::default();
        let mut counters = BadFanCounters::default();
        status.set_presence(false, FanKind::Drawer, &mut counters);
        assert!(status.set_presence(true, FanKind::Drawer, &mut counters));
        assert!(status.presence);
    }

    // ── The write path, against a dictionary-backed database ──────────────────

    use crate::db::mock::MockDb;

    #[test]
    fn failed_fan_or_drawer_led_writes_are_retried_until_success() {
        struct Flaky {
            drawer_fails: bool,
            fan_writes: std::sync::atomic::AtomicUsize,
            drawer_writes: std::sync::atomic::AtomicUsize,
        }
        impl PlatformApi for Flaky {
            fn get_fan_drawers(
                &self,
                _: FanDrawerInfoCols,
            ) -> Result<Vec<FanDrawerInfo>, PlatformError> {
                Ok(vec![drawer("drawer1")])
            }
            fn get_fans(&self, _: FanInfoCols, _: bool) -> Result<Vec<FanInfo>, PlatformError> {
                Ok(vec![fan("fan1")])
            }
            fn set_fan_led(
                &self,
                _: &DeviceKey,
                _: platform_api::LedColor,
            ) -> Result<Option<bool>, PlatformError> {
                let w = self
                    .fan_writes
                    .fetch_add(1, std::sync::atomic::Ordering::SeqCst)
                    + 1;
                if !self.drawer_fails && w == 1 {
                    Err(PlatformError::Backend("fan I/O error".into()))
                } else {
                    Ok(Some(true))
                }
            }
            fn set_fan_drawer_led(
                &self,
                _: &DeviceKey,
                _: platform_api::LedColor,
            ) -> Result<Option<bool>, PlatformError> {
                let w = self
                    .drawer_writes
                    .fetch_add(1, std::sync::atomic::Ordering::SeqCst)
                    + 1;
                if self.drawer_fails && w == 1 {
                    Err(PlatformError::Backend("drawer I/O error".into()))
                } else {
                    Ok(Some(true))
                }
            }
        }
        for drawer_fails in [false, true] {
            let mut platform = Flaky {
                drawer_fails,
                fan_writes: std::sync::atomic::AtomicUsize::new(0),
                drawer_writes: std::sync::atomic::AtomicUsize::new(0),
            };
            let db = MockDb::new(false);
            let mut updater = FanUpdater::new();
            for _ in 0..3 {
                updater.update(&mut platform, &db.db, &|| false).unwrap();
            }
            assert_eq!(
                platform
                    .fan_writes
                    .load(std::sync::atomic::Ordering::SeqCst),
                2
            );
            assert_eq!(
                platform
                    .drawer_writes
                    .load(std::sync::atomic::Ordering::SeqCst),
                2
            );
        }
    }

    struct FakePlatform {
        drawers: Vec<FanDrawerInfo>,
        fans: Vec<FanInfo>,
        drawer_led_reads: std::sync::atomic::AtomicUsize,
        led_calls: std::sync::Mutex<Vec<(String, String)>>,
        drawer_led_calls: std::sync::Mutex<Vec<(String, String)>>,
        /// A platform with no software-controllable LED, which is what
        /// Mellanox reports for a virtual drawer.
        led_fails: bool,
        /// A platform that will not report its fans at all, to tell a read
        /// failure apart from a write failure.
        fans_fail: bool,
    }

    impl platform_api::PlatformApi for FakePlatform {
        fn get_chassis_info(
            &self,
            _cols: ChassisInfoCols,
        ) -> Result<platform_api::ChassisInfo, PlatformError> {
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
            _: platform_api::ThermalInfoCols,
            _: &[DeviceKey],
        ) -> Result<Vec<platform_api::ThermalInfo>, PlatformError> {
            Ok(Vec::new())
        }
        fn get_fan_drawers(
            &self,
            cols: FanDrawerInfoCols,
        ) -> Result<Vec<FanDrawerInfo>, PlatformError> {
            if cols.bits() & FanDrawerInfoCols::STATUS_LED.bits() != 0 {
                self.drawer_led_reads
                    .fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            }
            Ok(self.drawers.clone())
        }
        fn get_fans(
            &self,
            _cols: FanInfoCols,
            _absorb: bool,
        ) -> Result<Vec<FanInfo>, PlatformError> {
            if self.fans_fail {
                return Err(PlatformError::Backend("fan read failed".into()));
            }
            Ok(self.fans.clone())
        }
        fn set_fan_led(
            &self,
            fan: &DeviceKey,
            color: platform_api::LedColor,
        ) -> Result<Option<bool>, PlatformError> {
            self.led_calls
                .lock()
                .unwrap()
                .push((fan.to_string(), color.to_string()));
            if self.led_fails {
                return Err(platform_api::PlatformError::NotSupported(
                    "no LED on this drawer".into(),
                ));
            }
            Ok(Some(true))
        }
        fn set_fan_drawer_led(
            &self,
            drawer: &DeviceKey,
            color: platform_api::LedColor,
        ) -> Result<Option<bool>, PlatformError> {
            self.drawer_led_calls
                .lock()
                .unwrap()
                .push((drawer.to_string(), color.to_string()));
            Ok(Some(true))
        }
    }

    /// A pass that is never told to stop, which is every case but the three
    /// at the end of this module.
    fn never_stop() -> bool {
        false
    }

    fn platform(drawers: Vec<FanDrawerInfo>, fans: Vec<FanInfo>) -> FakePlatform {
        FakePlatform {
            drawers,
            fans,
            drawer_led_reads: std::sync::atomic::AtomicUsize::new(0),
            led_calls: std::sync::Mutex::new(Vec::new()),
            drawer_led_calls: std::sync::Mutex::new(Vec::new()),
            led_fails: false,
            fans_fail: false,
        }
    }

    #[test]
    fn drawer_leds_are_read_once_per_pass_after_the_writes() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
        for pass in 1..=3 {
            u.update(&mut p, &m.db, &never_stop).unwrap();
            assert_eq!(
                p.drawer_led_reads.load(std::sync::atomic::Ordering::SeqCst),
                pass
            );
        }
    }

    #[test]
    fn a_fan_and_its_drawer_are_written_with_entity_info() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
        u.update(&mut p, &m.db, &never_stop).unwrap();

        assert_eq!(m.fan.field("fan1", "presence").as_deref(), Some("True"));
        assert_eq!(
            m.fan_drawer.field("drawer1", "status").as_deref(),
            Some("N/A")
        );
        assert_eq!(
            m.physical_entity.field("fan1", "parent_name").as_deref(),
            Some("drawer1")
        );
        assert_eq!(
            m.physical_entity.field("drawer1", "parent_name").as_deref(),
            Some("chassis 1")
        );
    }

    /// What the platform reports the LED is showing has to reach `FAN_INFO`
    /// and `FAN_DRAWER_INFO`, for the fan and for its drawer.
    ///
    /// The case above asserts that `set_fan_led` was *called*; this asserts
    /// what was *published*, and only the second one fails when the vendor
    /// stops reporting a colour.  It did stop, for the whole of development:
    /// every `status_led` was hard-coded `None` and every row said `N/A` while
    /// Python published the real colour.
    #[test]
    fn the_led_colour_the_platform_reports_reaches_the_database() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();

        let mut d = drawer("drawer1");
        d.status_led = Some("green".to_string());
        let mut f = fan("fan1");
        f.status_led = Some("green".to_string());

        let mut p = platform(vec![d], vec![f]);
        u.update(&mut p, &m.db, &never_stop).unwrap();

        assert_eq!(m.fan.field("fan1", "led_status").as_deref(), Some("green"));
        assert_eq!(
            m.fan_drawer.field("drawer1", "led_status").as_deref(),
            Some("green")
        );
    }

    /// A colour outside the four `LedColor` names is published as the
    /// platform spelled it, as Python's `str(try_get(...))` does: mlnx's LEDs
    /// read "orange", and "green_blink" while blinking.
    #[test]
    fn a_vendor_led_colour_is_published_as_the_platform_spelled_it() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();

        let mut d = drawer("drawer1");
        d.status_led = Some("green_blink".to_string());
        let mut f = fan("fan1");
        f.status_led = Some("orange".to_string());

        let mut p = platform(vec![d], vec![f]);
        u.update(&mut p, &m.db, &never_stop).unwrap();

        assert_eq!(m.fan.field("fan1", "led_status").as_deref(), Some("orange"));
        assert_eq!(
            m.fan_drawer.field("drawer1", "led_status").as_deref(),
            Some("green_blink")
        );
    }

    /// A fan direction is published as the platform spelled it, as Python's
    /// `str(try_get(...))` does: PDDF's valmaps answer "INTAKE" and
    /// "UNKNOWN", where the base class spells "intake".
    #[test]
    fn a_vendor_fan_direction_is_published_as_the_platform_spelled_it() {
        for answer in ["INTAKE", "UNKNOWN", "N/A"] {
            let mut f = fan("fan1");
            f.direction = Some(answer.to_string());
            let row = fan_row(&f, &FanStatus::default(), "drawer1".into());
            assert_eq!(val(&row, "direction"), answer);
        }
        let mut f = fan("fan1");
        f.direction = None;
        let row = fan_row(&f, &FanStatus::default(), "drawer1".into());
        assert_eq!(val(&row, "direction"), "N/A", "no answer is try_get's N/A");
    }

    /// A platform with no software-readable LED reports nothing, which is
    /// `N/A` — the same string Python's `try_get` produces.
    #[test]
    fn a_platform_with_no_led_publishes_not_available() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
        u.update(&mut p, &m.db, &never_stop).unwrap();
        assert_eq!(m.fan.field("fan1", "led_status").as_deref(), Some("N/A"));
    }

    /// A failed fan turns its drawer red; a healthy one asks for green.
    #[test]
    fn the_led_colour_follows_the_fan_health() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut bad = fan("fan1");
        bad.status = false;
        let mut p = platform(vec![drawer("drawer1")], vec![bad]);
        u.update(&mut p, &m.db, &never_stop).unwrap();
        let calls = p.led_calls.lock().unwrap().clone();
        let fan = "fan_drawers[0]/fans[0]";
        assert!(
            calls.iter().any(|(f, c)| f == fan && c == "red"),
            "{calls:?}"
        );
        // And its drawer's, at the key the fan's row names as its parent.
        let calls = p.drawer_led_calls.lock().unwrap().clone();
        assert_eq!(
            calls,
            vec![("fan_drawers[0]".to_string(), "red".to_string())]
        );
    }

    /// Unlike TemperatureUpdater, the fan path does not sweep stale keys each
    /// cycle - Python only clears the tables in __del__, because the fan
    /// inventory does not change while the daemon runs.  Reproducing that
    /// matters: a per-cycle sweep here would delete rows Python leaves.
    #[test]
    fn a_vanished_fan_is_left_in_place_as_python_leaves_it() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1"), fan("fan2")]);
        u.update(&mut p, &m.db, &never_stop).unwrap();
        assert_eq!(m.fan.len(), 2);

        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
        u.update(&mut p, &m.db, &never_stop).unwrap();
        assert_eq!(m.fan.keys(), ["fan1", "fan2"]);
    }

    /// A virtual drawer names itself "N/A", and Python returns before writing
    /// either table (`thermalctld:FanUpdater._refresh_fan_drawer_status`, and
    /// again in `thermalctld:FanUpdater._update_led_color` for the LED
    /// refresh).  Writing it would create a row Python never creates, and on a
    /// platform with several virtual drawers each would overwrite the last.
    #[test]
    fn a_drawer_that_cannot_name_itself_is_not_published() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut virtual_drawer = drawer("N/A");
        virtual_drawer.status_led = Some("green".to_string());
        let mut p = platform(vec![virtual_drawer], vec![fan("fan1")]);
        u.update(&mut p, &m.db, &never_stop).unwrap();

        assert!(m.fan_drawer.is_empty(), "no FAN_DRAWER_INFO row");
        assert_eq!(
            m.physical_entity.row("N/A"),
            None,
            "no PHYSICAL_ENTITY_INFO row"
        );
        // The fan itself is still published.
        assert_eq!(m.fan.field("fan1", "presence").as_deref(), Some("True"));
    }

    /// The fans of a drawer that has no name -- every Mellanox platform
    /// without hot-swap fans puts them all in one virtual drawer whose
    /// `get_name()` is "N/A" -- are published under the chassis, as Python publishes them
    /// (`thermalctld:FanUpdater._refresh_fan_status`), and the drawer is not published at all
    /// (`thermalctld:FanUpdater._refresh_fan_drawer_status`).  The facade answers a fan of such a
    /// drawer with `parent_name` "chassis 1" and `drawer_name` "N/A", and the drawer with the name
    /// "N/A".
    #[test]
    fn the_fans_of_a_virtual_drawer_are_published_under_the_chassis() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut f = fan("fan1");
        f.parent_name = CHASSIS_INFO_KEY.to_string();
        f.drawer_name = fmt::NOT_AVAILABLE.to_string();
        let mut p = platform(vec![drawer("N/A")], vec![f]);
        u.update(&mut p, &m.db, &never_stop).unwrap();

        assert_eq!(
            m.physical_entity.field("fan1", "parent_name").as_deref(),
            Some("chassis 1")
        );
        assert_eq!(m.fan.field("fan1", "drawer_name").as_deref(), Some("N/A"));
        assert!(m.fan_drawer.is_empty(), "no FAN_DRAWER_INFO row");
        assert_eq!(
            m.physical_entity.row("N/A"),
            None,
            "nor an entity row for the drawer"
        );
    }

    /// One fan whose readings failed costs only itself, and Python changes
    /// nothing for it: no row, no bad-fan count, no LED
    /// (`thermalctld:FanUpdater._collect_fans`).  The warning carries `repr(e)` and the prefix
    /// Python gives the fan's parent.
    #[test]
    fn a_fan_whose_readings_failed_is_logged_and_passed_over() {
        let log = pmon_common::logging::capture();
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut broken = fan("fan2");
        broken.presence = false;
        broken.error = Some("[Errno 5] Input/output error".into());
        broken.error_repr = Some("OSError(5, 'Input/output error')".into());
        let mut psu_fan = fan("psu1_fan1");
        psu_fan.kind = FanKind::Psu;
        psu_fan.error_repr = Some("OSError(5, 'Input/output error')".into());
        psu_fan.error = Some("[Errno 5] Input/output error".into());
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1"), broken, psu_fan]);
        u.update(&mut p, &m.db, &never_stop).unwrap();

        assert!(log.logged(
            log::Level::Warn,
            "Failed to update fan status - OSError(5, 'Input/output error')"
        ));
        assert!(log.logged(
            log::Level::Warn,
            "Failed to update PSU fan status - OSError(5, 'Input/output error')"
        ));
        assert_eq!(m.fan.row("fan2"), None, "no row for it");
        assert_eq!(m.physical_entity.row("fan2"), None);
        assert!(m.fan.row("fan1").is_some(), "the others are published");
        assert!(
            !log.logged(log::Level::Warn, "Insufficient number of working fans"),
            "an absent reading it never made is not a missing fan"
        );
        assert_eq!(
            p.led_calls
                .lock()
                .unwrap()
                .iter()
                .map(|(k, _)| k.as_str())
                .collect::<Vec<_>>(),
            ["fan_drawers[0]/fans[0]"],
            "and no LED for it"
        );
    }

    #[test]
    fn the_warning_prefix_is_pythons() {
        assert_eq!(error_prefix(FanKind::Drawer), "");
        assert_eq!(error_prefix(FanKind::Module), "module ");
        assert_eq!(error_prefix(FanKind::Psu), "PSU ");
    }

    /// Two virtual drawers must not collapse into one row either.
    #[test]
    fn several_virtual_drawers_do_not_overwrite_each_other() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("N/A"), drawer("N/A")], vec![fan("fan1")]);
        u.update(&mut p, &m.db, &never_stop).unwrap();
        assert!(m.fan_drawer.is_empty());
    }

    /// A FAN_INFO write that fails is logged and the pass carries on.
    ///
    /// The `try` in Python is around the *call*, not inside the function:
    /// `thermalctld:FanUpdater._collect_fans` wraps `_refresh_fan_status` and
    /// warns per fan.  So one fan's row failing is one warning, not the end of
    /// the daemon -- and the drawer written before it stays written.
    #[test]
    fn a_failing_fan_write_does_not_stop_the_pass() {
        let m = MockDb::new(false);
        m.fan.fail_writes("redis is down");
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);

        // The pass does end -- but on the LED write, which is two steps past
        // the fan row.  That is the assertion: had the fan row's failure
        // propagated the way the drawer's does, the error would name
        // FAN_INFO and the LED write would never have been reached.
        match u.update(&mut p, &m.db, &never_stop) {
            Err(UpdateError::Db(e)) => assert!(
                e.contains("status LED"),
                "the pass got past the fan row and failed later: {e}"
            ),
            other => panic!("the LED path still propagates: {other:?}"),
        }
        assert!(m.fan.is_empty());
        assert!(
            !m.fan_drawer.is_empty(),
            "the drawer written before it stays"
        );
    }

    /// And a platform that will not answer is *not* that: it stays a
    /// `Platform` error, which the caller logs and moves past, because Python
    /// reaches those through `try_get` and carries on with a default.
    #[test]
    fn a_platform_read_failure_is_not_a_db_failure() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
        p.fans_fail = true;
        match u.update(&mut p, &m.db, &never_stop) {
            Err(UpdateError::Platform(_)) => {}
            other => panic!("a platform that will not answer is not a lost redis: {other:?}"),
        }
    }

    /// The drawer's LED row is the last write of the pass, and Python writes
    /// it bare, after the `try` in `thermalctld:FanUpdater._update_led_color`:
    /// refused, it stops the pass as a lost STATE_DB, after the rows before it
    /// went through.
    #[test]
    fn a_refusing_drawer_led_row_stops_the_pass() {
        let m = MockDb::new(false);
        // The drawer's own row goes through; its LED row does not.
        m.fan_drawer.fail_writes_after(1, "redis is down");
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
        match u.update(&mut p, &m.db, &never_stop) {
            Err(UpdateError::Db(e)) => assert!(e.contains("fan drawer drawer1"), "{e}"),
            other => panic!("a lost STATE_DB has to surface as Db: {other:?}"),
        }
        assert!(m.fan_drawer.row("drawer1").is_some());
        assert!(
            m.fan.field("fan1", "led_status").is_some(),
            "the fan's LED row came first"
        );
    }

    /// What the loop logs for each kind: the message, and nothing else.
    #[test]
    fn an_update_error_reads_as_its_cause() {
        assert_eq!(
            UpdateError::Db("failed to update FAN_INFO".into()).to_string(),
            "failed to update FAN_INFO"
        );
        let e: UpdateError = PlatformError::Backend("no sysfs".into()).into();
        assert!(e.to_string().contains("no sysfs"), "{e}");
    }

    // ── Transitions ───────────────────────────────────────────────────────

    /// A fan's LED is driven on the cycle its state *changes*, and not on the
    /// cycles either side.  Rewriting it every cycle would put a sysfs write
    /// per fan per cycle on the hot path for no change in what is displayed;
    /// never rewriting it leaves a red LED on a fan that has recovered.
    #[test]
    fn the_led_is_driven_on_a_change_and_not_on_a_steady_cycle() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);

        u.update(&mut p, &m.db, &never_stop).unwrap();
        let after_first = p.led_calls.lock().unwrap().len();
        assert!(after_first > 0, "the first cycle initialises the LED");

        u.update(&mut p, &m.db, &never_stop).unwrap();
        u.update(&mut p, &m.db, &never_stop).unwrap();
        assert_eq!(
            p.led_calls.lock().unwrap().len(),
            after_first,
            "nothing changed, so nothing was written"
        );

        // Now break it.
        p.fans[0].status = false;
        u.update(&mut p, &m.db, &never_stop).unwrap();
        let calls = p.led_calls.lock().unwrap().clone();
        assert!(calls.len() > after_first, "the fault is a change");
        assert_eq!(calls.last().unwrap().1, "red");
    }

    /// Under speed, over speed and presence are each their own transition, and
    /// each drives the LED.  Python logs a warning on the way in and clears it
    /// on the way out; the LED write is the observable half of that.
    #[test]
    fn each_of_the_three_alarms_is_its_own_transition() {
        for change in ["under", "over", "absent"] {
            let m = MockDb::new(false);
            let mut u = FanUpdater::new();
            let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
            u.update(&mut p, &m.db, &never_stop).unwrap();
            let baseline = p.led_calls.lock().unwrap().len();

            match change {
                "under" => p.fans[0].is_under_speed = Some(true),
                "over" => p.fans[0].is_over_speed = Some(true),
                _ => p.fans[0].presence = false,
            }
            u.update(&mut p, &m.db, &never_stop).unwrap();
            assert!(
                p.led_calls.lock().unwrap().len() > baseline,
                "{change} should be a transition"
            );

            // And recovering is a transition too, not a silent return.
            let after = p.led_calls.lock().unwrap().len();
            match change {
                "under" => p.fans[0].is_under_speed = Some(false),
                "over" => p.fans[0].is_over_speed = Some(false),
                _ => p.fans[0].presence = true,
            }
            u.update(&mut p, &m.db, &never_stop).unwrap();
            assert!(
                p.led_calls.lock().unwrap().len() > after,
                "{change} recovery should be a transition"
            );
        }
    }

    /// An absent fan's speed alarms are not evaluated at all — Python guards
    /// them behind `if presence:` — so a fan that is pulled while under speed
    /// does not keep raising the alarm.
    #[test]
    fn an_absent_fan_raises_no_speed_alarm() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut f = fan("fan1");
        f.presence = false;
        f.is_under_speed = Some(true);
        f.is_over_speed = Some(true);
        let mut p = platform(vec![drawer("drawer1")], vec![f]);
        u.update(&mut p, &m.db, &never_stop).unwrap();

        assert_eq!(
            m.fan.field("fan1", "is_under_speed").as_deref(),
            Some("N/A")
        );
        assert_eq!(m.fan.field("fan1", "is_over_speed").as_deref(), Some("N/A"));
    }

    /// A fan in no drawer — a PSU fan — publishes `N/A` for `drawer_name`
    /// rather than an empty string, because that is the field a consumer reads
    /// to decide whether to look for a drawer at all.
    #[test]
    fn a_fan_with_no_drawer_reports_not_available() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut f = fan("psu1_fan1");
        f.kind = platform_api::FanKind::Psu;
        f.drawer_name = String::new();
        f.parent_name = "PSU 1".to_string();

        let mut p = platform(Vec::new(), vec![f]);
        u.update(&mut p, &m.db, &never_stop).unwrap();
        assert_eq!(
            m.fan.field("psu1_fan1", "drawer_name").as_deref(),
            Some("N/A")
        );
    }

    /// A drawer row that cannot be written stops the pass, and the fans behind
    /// it are not published either.
    ///
    /// That is the point rather than a cost: the drawer table and the fan
    /// table are the same redis, so a drawer write that failed means the fan
    /// writes are about to fail too.  Python stops here for the same reason --
    /// `thermalctld:FanUpdater._refresh_fan_drawer_status` leaves its `set`
    /// unwrapped.
    #[test]
    fn a_refusing_drawer_table_stops_the_pass() {
        let m = MockDb::new(false);
        m.fan_drawer.fail_writes("redis is down");

        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
        match u.update(&mut p, &m.db, &never_stop) {
            Err(UpdateError::Db(e)) => assert!(e.contains("FAN_DRAWER_INFO"), "{e}"),
            other => panic!("a lost STATE_DB has to surface as Db: {other:?}"),
        }
        assert!(m.fan_drawer.is_empty());
    }

    /// A platform whose LED cannot be driven says so once per attempt and keeps
    /// going: Mellanox returns NotSupported for a virtual drawer, and that is
    /// the normal case rather than a failure of the cycle.
    #[test]
    fn a_platform_that_refuses_the_led_does_not_stop_the_pass() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut bad = fan("fan1");
        bad.status = false;
        let mut p = platform(vec![drawer("drawer1")], vec![bad]);
        p.led_fails = true;

        u.update(&mut p, &m.db, &never_stop)
            .expect("still not an error");
        assert_eq!(m.fan.field("fan1", "status").as_deref(), Some("False"));
    }

    // ── An interrupted pass ───────────────────────────────────────────────

    /// Told to stop, a pass stops where it is.  Python checks its stopping
    /// event between devices for the same reason: on a modular chassis a pass
    /// over every drawer, fan and PSU is not something a shutdown should have
    /// to wait out.
    #[test]
    fn a_pass_told_to_stop_publishes_nothing() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
        u.update(&mut p, &m.db, &|| true).unwrap();

        assert!(m.fan.is_empty());
        assert!(m.fan_drawer.is_empty());
    }

    /// And it stops *without* running the LED refresh, which would otherwise
    /// read back colours for devices this pass never looked at.
    #[test]
    fn an_interrupted_pass_does_not_refresh_leds() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut f = fan("fan1");
        f.status_led = Some("green".to_string());
        let mut p = platform(vec![drawer("drawer1")], vec![f]);

        u.update(&mut p, &m.db, &|| true).unwrap();
        assert_eq!(m.fan.field("fan1", "led_status"), None);
    }

    /// A stop that arrives during the LED refresh is honoured there too, at
    /// either half of it: after the rows, before the fans' LEDs, and between
    /// the fans' LEDs and the drawers'.
    #[test]
    fn a_stop_during_the_led_refresh_stops_it_where_it_is() {
        use std::cell::Cell;
        // The drawer loop and the fan loop ask once each; the refresh asks
        // before its fans and again before its drawers.
        for (stop_on, fan_led, drawer_led) in [(3, false, false), (4, true, false)] {
            let m = MockDb::new(false);
            let mut u = FanUpdater::new();
            let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);
            let asked = Cell::new(0);
            let stop = || {
                asked.set(asked.get() + 1);
                asked.get() >= stop_on
            };
            u.update(&mut p, &m.db, &stop)
                .expect("a stop is not an error");
            assert_eq!(asked.get(), stop_on, "nothing asked again after the stop");
            assert!(m.fan.row("fan1").is_some(), "the rows were written first");
            assert_eq!(
                m.fan.wrote("fan1", "led_status"),
                fan_led,
                "stop_on={stop_on}"
            );
            assert_eq!(
                m.fan_drawer.wrote("drawer1", "led_status"),
                drawer_led,
                "stop_on={stop_on}"
            );
        }
    }

    /// Stopping partway leaves what was already published in place: the rows
    /// this pass wrote before the signal are still the truth about those
    /// devices.
    #[test]
    fn a_pass_interrupted_after_the_first_cycle_leaves_its_rows() {
        let m = MockDb::new(false);
        let mut u = FanUpdater::new();
        let mut p = platform(vec![drawer("drawer1")], vec![fan("fan1")]);

        u.update(&mut p, &m.db, &never_stop).unwrap();
        assert_eq!(m.fan.field("fan1", "presence").as_deref(), Some("True"));

        u.update(&mut p, &m.db, &|| true).unwrap();
        assert_eq!(
            m.fan.field("fan1", "presence").as_deref(),
            Some("True"),
            "the interrupted pass changed nothing, it did not erase"
        );
    }
}
