//! Mockable daemon HAL over sonic-platform-common's generated platform API.
//! Platform access and Python marshalling belong to the shared provider; this
//! adapter translates physical port indices to `DeviceKey`s and declared
//! operations into the daemon seams.

use std::collections::{BTreeMap, HashMap};
use std::sync::{Arc, RwLock};

use platform_api::{DeviceKey, PlatformApi};
use platform_provider::Platform;
use serde_json::Value;

use crate::error::{Result, XcvrdError};

/// The transceiver groups from a shared platform change-event batch.
#[derive(Debug, Clone, Default)]
pub struct ChangeEvent {
    pub status: bool,
    pub sfp: BTreeMap<String, String>,
    pub sfp_error: BTreeMap<String, String>,
}

/// The transceiver plant: physical-port-indexed `get_sfp(i)` and `get_change_event(t)`.
pub trait Hal: Send + Sync {
    /// Pre-populate or refresh physical port keys (e.g. at boot or on CONFIG_DB port changes).
    /// Default is a no-op for mocks whose slots are static.
    fn sync_physical_ports(&self, _indices: &[usize]) -> Result<()> {
        Ok(())
    }
    /// `chassis.get_sfp(physical_index)` → a per-module handle.
    fn sfp(&self, index: usize) -> Result<Box<dyn SfpHandle>>;
    /// `chassis.get_change_event(timeout_ms)`.
    fn get_change_event(&self, timeout_ms: u64) -> Result<ChangeEvent>;
}

/// A single transceiver slot, backed by a `DeviceKey` in the shared API.
pub trait SfpHandle {
    fn get_presence(&self) -> Result<bool>;
    fn is_replaceable(&self) -> Result<bool>;
    fn get_reset_status(&self) -> Result<bool>;
    fn sfp_type(&self) -> Result<String>;
    fn get_error_description(&self) -> Result<Option<String>>;
    fn get_transceiver_info(&self) -> Result<Value>;
    fn get_transceiver_dom_real_value(&self) -> Result<Value>;
    fn get_transceiver_status(&self) -> Result<Value>;
    fn get_transceiver_threshold_info(&self) -> Result<Value>;
    fn get_lpmode(&self) -> Result<bool>;
    fn set_lpmode(&self, on: bool) -> Result<bool>;
    /// Decoder-level `set_lpmode(on)` without waiting for state transitions on CMIS
    /// modules (`CmisApi.set_lpmode(on, wait_state_change=False)`). Returns `Ok(None)`
    /// when the slot has no decoder (`get_xcvr_api() is None`).
    fn set_xcvr_lpmode(&self, on: bool) -> Result<Option<bool>> {
        self.set_lpmode(on).map(Some)
    }
    fn reset(&self) -> Result<bool>;
    /// Whether this slot uses the legacy PM interface (`get_transceiver_pm` without
    /// `is_transceiver_vdm_supported`), matching Python `dom_mgr.py`.
    fn uses_legacy_pm(&self) -> Result<bool> {
        Ok(false)
    }
    /// Read one of the declared status/DOM/PM/VDM operations as JSON.
    fn call_json(&self, method: &str) -> Result<Value>;
    /// `SfpOptoeBase.read_eeprom(offset, num_bytes)` — read raw transceiver EEPROM at
    /// the flat linear `offset`. Returns `Ok(None)` on a plugin read miss.
    fn read_eeprom(&self, offset: usize, num_bytes: usize) -> Result<Option<Vec<u8>>>;
    /// A declared direct decoder read, avoiding an expensive aggregate read.
    /// Mocks without this seam retain the aggregate-derived fallback.
    fn xcvr_api_call_json(&self, _method: &str) -> Result<Value> {
        Err(XcvrdError::Bridge("xcvr api seam unavailable".to_string()))
    }
    /// `SfpOptoeBase.write_eeprom(offset, num_bytes, buf)` — write raw transceiver
    /// EEPROM at the flat linear `offset`.
    fn write_eeprom(&self, offset: usize, data: &[u8]) -> Result<bool>;
}

/// Real HAL: all reads and change events share one platform chassis and a cache mapping
/// physical port index (`SfpInfo.index`) to its `DeviceKey`.
pub struct PlatformHal {
    platform: Arc<Platform>,
    /// Physical port index (from `CONFIG_DB PORT.index`) -> `DeviceKey`.
    keys: RwLock<HashMap<usize, DeviceKey>>,
}

impl PlatformHal {
    /// Import the plugin + build the chassis (see `env::open_platform`).
    pub fn new() -> Result<Self> {
        Ok(Self::from_platform(Arc::new(crate::env::open_platform(
            platform_provider::PlatformImpl::Pyo3,
        )?)))
    }

    /// Adopt an already-opened shared platform provider.
    pub fn from_platform(platform: Arc<Platform>) -> Self {
        Self {
            platform,
            keys: RwLock::new(HashMap::new()),
        }
    }

    fn resolve_key(&self, index: usize) -> Result<DeviceKey> {
        if let Some(key) = self
            .keys
            .read()
            .unwrap_or_else(|e| e.into_inner())
            .get(&index)
            .cloned()
        {
            return Ok(key);
        }
        let idx = api_index(index)?;
        let rows = match self.platform.get_sfps(&[idx]) {
            Ok(rows) => rows,
            Err(platform_api::PlatformError::NotFound(_)) => {
                return Err(XcvrdError::PhysicalPortNotExist);
            }
            Err(e) => return Err(e.into()),
        };
        let mut found = None;
        let mut guard = self.keys.write().unwrap_or_else(|e| e.into_inner());
        for row in rows {
            let phys = row.index as usize;
            if phys == index {
                found = Some(row.key.clone());
            }
            guard.insert(phys, row.key);
        }
        found.ok_or(XcvrdError::PhysicalPortNotExist)
    }
}

impl Hal for PlatformHal {
    fn sync_physical_ports(&self, indices: &[usize]) -> Result<()> {
        if indices.is_empty() {
            return Ok(());
        }
        let api_indices: Vec<u32> = indices
            .iter()
            .copied()
            .map(api_index)
            .collect::<Result<Vec<_>>>()?;
        let rows = self.platform.get_sfps(&api_indices)?;
        let mut guard = self.keys.write().unwrap_or_else(|e| e.into_inner());
        for row in rows {
            guard.insert(row.index as usize, row.key);
        }
        Ok(())
    }

    fn sfp(&self, index: usize) -> Result<Box<dyn SfpHandle>> {
        let key = self.resolve_key(index)?;
        Ok(Box::new(PlatformSfp {
            platform: Arc::clone(&self.platform),
            key,
        }))
    }

    fn get_change_event(&self, timeout_ms: u64) -> Result<ChangeEvent> {
        let batch = self.platform.get_change_event(api_integer(timeout_ms)?)?;
        let mut result = ChangeEvent {
            status: batch.ok,
            ..ChangeEvent::default()
        };
        for event in batch.events {
            match event.device_type.as_str() {
                "sfp" => result.sfp.insert(event.device_id, event.status),
                "sfp_error" => result.sfp_error.insert(event.device_id, event.status),
                _ => None,
            };
        }
        Ok(result)
    }
}

/// Real SFP handle: thin delegation to the shared platform's SFP.
pub struct PlatformSfp {
    platform: Arc<Platform>,
    key: DeviceKey,
}

fn api_index(value: usize) -> Result<u32> {
    u32::try_from(value).map_err(|_| XcvrdError::Other("platform API index overflow".into()))
}

fn api_integer(value: impl TryInto<i64>) -> Result<i64> {
    value
        .try_into()
        .map_err(|_| XcvrdError::Other("platform API integer overflow".into()))
}

fn required_bool(value: Option<bool>) -> Result<bool> {
    value.ok_or_else(|| XcvrdError::Bridge("platform returned no boolean value".into()))
}

fn json_value(value: String) -> Result<Value> {
    serde_json::from_str(&value).map_err(|e| XcvrdError::Bridge(e.to_string()))
}

impl SfpHandle for PlatformSfp {
    fn get_presence(&self) -> Result<bool> {
        required_bool(self.platform.sfp_get_presence(&self.key)?)
    }
    fn is_replaceable(&self) -> Result<bool> {
        required_bool(self.platform.sfp_is_replaceable(&self.key)?)
    }
    fn get_reset_status(&self) -> Result<bool> {
        required_bool(self.platform.sfp_get_reset_status(&self.key)?)
    }
    fn sfp_type(&self) -> Result<String> {
        Ok(self.platform.sfp_get_type(&self.key)?)
    }
    fn get_error_description(&self) -> Result<Option<String>> {
        Ok(self.platform.sfp_get_error_description(&self.key)?)
    }
    fn get_transceiver_info(&self) -> Result<Value> {
        json_value(self.platform.sfp_get_transceiver_info(&self.key)?)
    }
    fn get_transceiver_dom_real_value(&self) -> Result<Value> {
        json_value(
            self.platform
                .sfp_get_transceiver_dom_real_value(&self.key)?,
        )
    }
    fn get_transceiver_status(&self) -> Result<Value> {
        json_value(self.platform.sfp_get_transceiver_status(&self.key)?)
    }
    fn get_transceiver_threshold_info(&self) -> Result<Value> {
        json_value(
            self.platform
                .sfp_get_transceiver_threshold_info(&self.key)?,
        )
    }
    fn get_lpmode(&self) -> Result<bool> {
        required_bool(self.platform.sfp_get_lpmode(&self.key)?)
    }
    fn set_lpmode(&self, on: bool) -> Result<bool> {
        required_bool(self.platform.sfp_set_lpmode(&self.key, on)?)
    }
    fn set_xcvr_lpmode(&self, on: bool) -> Result<Option<bool>> {
        Ok(self.platform.sfp_set_xcvr_lpmode(&self.key, on)?)
    }
    fn reset(&self) -> Result<bool> {
        required_bool(self.platform.sfp_reset(&self.key)?)
    }
    fn uses_legacy_pm(&self) -> Result<bool> {
        Ok(self.platform.sfp_uses_legacy_pm(&self.key)?)
    }
    fn call_json(&self, method: &str) -> Result<Value> {
        let api = self.platform.as_ref();
        let key = &self.key;
        let value = match method {
            "get_transceiver_info_firmware_versions" => {
                api.sfp_get_transceiver_info_firmware_versions(key)?
            }
            "get_transceiver_status_flags" => api.sfp_get_transceiver_status_flags(key)?,
            "get_transceiver_dom_flags" => api.sfp_get_transceiver_dom_flags(key)?,
            "get_temperature" => {
                return Ok(match api.sfp_get_temperature(key)? {
                    Some(n) => serde_json::json!(n.as_f64()),
                    None => Value::Null,
                })
            }
            "get_transceiver_pm" => api.sfp_get_transceiver_pm(key)?,
            "get_transceiver_vdm_real_value_basic" => {
                api.sfp_get_transceiver_vdm_real_value_basic(key)?
            }
            "get_transceiver_vdm_real_value_statistic" => {
                api.sfp_get_transceiver_vdm_real_value_statistic(key)?
            }
            "get_transceiver_vdm_flags" => api.sfp_get_transceiver_vdm_flags(key)?,
            "get_transceiver_vdm_thresholds" => api.sfp_get_transceiver_vdm_thresholds(key)?,
            "is_transceiver_vdm_supported" => {
                return Ok(serde_json::json!(api.sfp_is_transceiver_vdm_supported(key)?))
            }
            "is_vdm_statistic_supported" => {
                return Ok(serde_json::json!(api.sfp_is_vdm_statistic_supported(key)?))
            }
            "get_vdm_freeze_status" => {
                return Ok(serde_json::json!(api.sfp_get_vdm_freeze_status(key)?))
            }
            "get_vdm_unfreeze_status" => {
                return Ok(serde_json::json!(api.sfp_get_vdm_unfreeze_status(key)?))
            }
            "freeze_vdm_stats" => return Ok(serde_json::json!(api.sfp_freeze_vdm_stats(key)?)),
            "unfreeze_vdm_stats" => return Ok(serde_json::json!(api.sfp_unfreeze_vdm_stats(key)?)),
            "remove_xcvr_api" => {
                api.sfp_remove_xcvr_api(key)?;
                return Ok(Value::Null);
            }
            _ => return Err(XcvrdError::NotImplemented),
        };
        json_value(value)
    }
    fn xcvr_api_call_json(&self, method: &str) -> Result<Value> {
        let api = self.platform.as_ref();
        let key = &self.key;
        let value = match method {
            "is_flat_memory" => return Ok(serde_json::json!(api.sfp_is_flat_memory(key)?)),
            "is_coherent_module" => return Ok(serde_json::json!(api.sfp_is_coherent_module(key)?)),
            "get_module_type_abbreviation" => {
                return Ok(serde_json::json!(api.sfp_get_module_type_abbreviation(key)?))
            }
            "get_module_state" => return Ok(serde_json::json!(api.sfp_get_module_state(key)?)),
            "get_cmis_rev" => return Ok(serde_json::json!(api.sfp_get_cmis_rev(key)?)),
            "get_application_advertisement" => api.sfp_get_application_advertisement(key)?,
            "get_datapath_state" => api.sfp_get_datapath_state(key)?,
            "get_config_datapath_hostlane_status" => {
                api.sfp_get_config_datapath_hostlane_status(key)?
            }
            "get_dpinit_pending" => api.sfp_get_dpinit_pending(key)?,
            _ => return Err(XcvrdError::NotImplemented),
        };
        json_value(value)
    }
    fn read_eeprom(&self, offset: usize, num_bytes: usize) -> Result<Option<Vec<u8>>> {
        Ok(self.platform.sfp_read_eeprom(
            &self.key,
            api_integer(offset)?,
            api_integer(num_bytes)?,
        )?)
    }
    fn write_eeprom(&self, offset: usize, data: &[u8]) -> Result<bool> {
        required_bool(
            self.platform
                .sfp_write_eeprom(&self.key, api_integer(offset)?, data)?,
        )
    }
}

#[cfg(test)]
pub(crate) static PY_SYS_MODULES_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dom::utilities::db::value_to_py_str;
    use pyo3::prelude::*;
    use pyo3::types::PyDict;
    use serde_json::json;

    #[test]
    fn physical_index_one_based_and_sparse_and_decoder_invalidation() {
        let _py_guard = PY_SYS_MODULES_LOCK
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        Python::attach(|py| {
            let module = PyModule::from_code(
                py,
                pyo3::ffi::c_str!(
                    r#"
class Decoder:
    def __init__(self, cage, generation):
        self.cage = cage
        self.generation = generation
        self.lpmode_calls = []
    def thresholds(self):
        return {"temphighalarm": self.generation, "rxpowerlowalarm": float("-inf")}
    def get_module_state(self):
        return "cage %d gen %d" % (self.cage, self.generation)
    def set_lpmode(self, on, wait_state_change=True):
        self.lpmode_calls.append((on, wait_state_change))
        return True

class Sfp:
    def __init__(self, cage):
        self.cage = cage
        self.generation = 1
        self._xcvr_api = None
    def get_xcvr_api(self):
        if self._xcvr_api is None:
            self._xcvr_api = Decoder(self.cage, self.generation)
        return self._xcvr_api
    def get_transceiver_threshold_info(self):
        return self.get_xcvr_api().thresholds()
    def get_transceiver_info(self):
        return {"cage": self.cage, "generation": self.get_xcvr_api().generation}
    def get_transceiver_dom_flags(self):
        return {"temperature": True}
    def get_transceiver_status_flags(self):
        return {"txfault": False}
    def get_temperature(self):
        return 42.5
    def freeze_vdm_stats(self):
        return False
    def remove_xcvr_api(self):
        self._xcvr_api = None

class Chassis:
    def __init__(self):
        # 1-based sparse physical indices: 1 and 3 (index 2 missing, index 0 absent)
        self.sfps = {1: Sfp(1), 3: Sfp(3)}
        self.get_sfp_calls = 0
    def get_sfp(self, index):
        self.get_sfp_calls += 1
        return self.sfps.get(index)
    def get_change_event(self, timeout):
        self.sfps[1].generation += 1
        self.sfps[1]._xcvr_api = None
        return False, {"sfp": {1: "0"}, "sfp_error": {1: "vendor error"}, "fan": {1: "1"}}

class Platform:
    instances = 0
    def __init__(self):
        Platform.instances += 1
        self.chassis = Chassis()
    def get_chassis(self):
        return self.chassis
"#
                ),
                pyo3::ffi::c_str!("hal_test.py"),
                pyo3::ffi::c_str!("sonic_platform.platform"),
            )
            .unwrap();
            let modules = py.import("sys").unwrap().getattr("modules").unwrap();
            let overrides = PyDict::new(py);
            overrides.set_item("sonic_platform", &module).unwrap();
            overrides
                .set_item("sonic_platform.platform", &module)
                .unwrap();
            let patch = py
                .import("unittest.mock")
                .unwrap()
                .getattr("patch")
                .unwrap()
                .call_method1("dict", (modules, overrides))
                .unwrap();
            patch.call_method0("__enter__").unwrap();
            let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                let hal = PlatformHal::new().unwrap();
                hal.sync_physical_ports(&[1, 2, 3]).unwrap();

                assert!(matches!(hal.sfp(0), Err(XcvrdError::PhysicalPortNotExist)));
                assert!(matches!(hal.sfp(2), Err(XcvrdError::PhysicalPortNotExist)));

                let sfp1 = hal.sfp(1).unwrap();
                let sfp3 = hal.sfp(3).unwrap();
                assert_eq!(sfp1.get_transceiver_info().unwrap()["cage"], json!(1));
                assert_eq!(sfp3.get_transceiver_info().unwrap()["cage"], json!(3));

                let thresholds = sfp1.get_transceiver_threshold_info().unwrap();
                assert_eq!(thresholds["temphighalarm"], json!(1));
                assert_eq!(value_to_py_str(&thresholds["rxpowerlowalarm"]), "-inf");
                assert_eq!(sfp1.call_json("get_temperature").unwrap(), json!(42.5));
                assert_eq!(sfp1.set_xcvr_lpmode(false).unwrap(), Some(true));

                let events = hal.get_change_event(1).unwrap();
                assert!(!events.status);
                assert_eq!(events.sfp, BTreeMap::from([("1".into(), "0".into())]));
                assert_eq!(
                    events.sfp_error,
                    BTreeMap::from([("1".into(), "vendor error".into())])
                );
                assert_eq!(sfp1.get_transceiver_info().unwrap()["generation"], json!(2));
                assert_eq!(
                    sfp1.xcvr_api_call_json("get_module_state").unwrap(),
                    json!("cage 1 gen 2")
                );
                assert_eq!(
                    sfp1.call_json("get_transceiver_dom_flags").unwrap(),
                    json!({"temperature": true})
                );
                assert_eq!(
                    sfp1.call_json("get_transceiver_status_flags").unwrap(),
                    json!({"txfault": false})
                );
                assert_eq!(sfp1.call_json("freeze_vdm_stats").unwrap(), json!(false));
                assert_eq!(sfp1.call_json("remove_xcvr_api").unwrap(), Value::Null);
                assert!(matches!(
                    sfp1.call_json("unlisted_method"),
                    Err(XcvrdError::NotImplemented)
                ));
                assert_eq!(
                    module
                        .getattr("Platform")
                        .unwrap()
                        .getattr("instances")
                        .unwrap()
                        .extract::<usize>()
                        .unwrap(),
                    1
                );
            }));
            patch
                .call_method1("__exit__", (py.None(), py.None(), py.None()))
                .unwrap();
            if let Err(payload) = result {
                std::panic::resume_unwind(payload);
            }
        });
    }
}
