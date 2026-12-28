//! Environment seed for the daemon: constructors for the shared platform API
//! provider and SONiC Redis/SWSS database connections.

use platform_provider::{Platform, PlatformImpl};
use pyo3::prelude::*;
use swss_common::DbConnector;

use crate::error::{Result, XcvrdError};

const GLOBAL_DB_CONFIG: &str = "/var/run/redis/sonic-db/database_global.json";

/// SONiC STATE_DB logical index (Redis db number).
pub const STATE_DB: i32 = 6;

/// SONiC CONFIG_DB logical index (Redis db number).
pub const CONFIG_DB: i32 = 4;

/// SONiC APPL_DB logical index (Redis db number). Source of the `PORT_TABLE`
/// `flap_count` field the DOM task watches for link-change flag re-reads.
pub const APPL_DB: i32 = 0;

/// Open the transceiver HAL: PyO3 → `sonic_platform.Platform().get_chassis()`.
///
/// The shared provider owns vendor initialization and Python platform access.
/// Preserves [`platform_api::PlatformError`] so callers can distinguish
/// unrecoverable configuration errors (e.g. `NotSupported` for `--platform-api native`)
/// from transient setup failures.
pub fn open_platform(
    which: PlatformImpl,
) -> std::result::Result<Platform, platform_api::PlatformError> {
    platform_provider::open("xcvrd", which)
}

/// Detect whether the current platform declares CPO (Co-Packaged Optics) topology
/// using static platform metadata (`sonic_py_common.device_info.get_cpo_data()`
/// and `get_platform_json_data()`, with a direct `cpo.json` file fallback under the
/// platform/HWSKU directories).
///
/// Returns `Ok(Some(cpo_ports))` whenever `cpo.json` declares CPO interfaces or
/// devices — even if `physical_ports` is currently empty (e.g. ports deconfigured at
/// startup) so the CPO guard cannot be bypassed by an empty initial CONFIG_DB.
/// Returns `Ok(None)` when the platform has no CPO metadata.
///
/// This intentionally avoids constructing a second `sonic_platform.Platform().get_chassis()`
/// (the daemon already owns the single PyO3 platform instance via [`open_platform`]).
///
/// Until Rust `xcvrd` supports CPO tasks (`CpoManagerTask`, `CpoDomInfoUpdateTask`,
/// `CpoStateUpdateTask`), startup refuses to run on a platform that declares CPO.
pub fn detect_cpo_platform(physical_ports: &[usize]) -> Result<Option<Vec<usize>>> {
    let (cpo_data, platform_data) = load_cpo_and_platform_json()?;
    let Some(cpo_data) = cpo_data else {
        return Ok(None);
    };
    if !cpo_topology_declared(&cpo_data) {
        return Ok(None);
    }
    Ok(Some(cpo_ports_from_metadata(
        physical_ports,
        &cpo_data,
        platform_data.as_ref(),
    )))
}

/// Returns `true` when `cpo.json` declares non-empty CPO `interfaces` or `devices`.
pub(crate) fn cpo_topology_declared(cpo_data: &serde_json::Value) -> bool {
    let has_interfaces = cpo_data
        .get("interfaces")
        .and_then(|v| v.as_object())
        .is_some_and(|m| !m.is_empty());
    let has_devices = cpo_data
        .get("devices")
        .and_then(|v| v.as_object())
        .is_some_and(|m| !m.is_empty());
    has_interfaces || has_devices
}

/// Fallible JSON file lookup under HWSKU/platform directories for CPO detection.
///
/// Distinguishes confirmed absence (`Ok(None)` when neither directory has the file)
/// from read or JSON parse failures (`Err`), so callers can fail closed when CPO
/// metadata is unreadable or malformed.
fn load_json_file_checked(
    filename: &str,
    platform_and_hwsku_dirs: Option<(String, String)>,
) -> Result<Option<serde_json::Value>> {
    let Some((platform_path, hwsku_path)) = platform_and_hwsku_dirs else {
        return Err(XcvrdError::Other(format!(
            "failed to resolve platform/HWSKU directories while checking {filename} for CPO detection"
        )));
    };
    let hwsku_file = std::path::Path::new(&hwsku_path).join(filename);
    let platform_file = std::path::Path::new(&platform_path).join(filename);
    let path = if hwsku_file.exists() {
        hwsku_file
    } else if platform_file.exists() {
        platform_file
    } else {
        return Ok(None);
    };
    let raw = std::fs::read_to_string(&path).map_err(|e| {
        XcvrdError::Other(format!(
            "failed to read {} for CPO detection: {e}",
            path.display()
        ))
    })?;
    let val = serde_json::from_str::<serde_json::Value>(&raw).map_err(|e| {
        XcvrdError::Other(format!(
            "failed to parse {} for CPO detection: {e}",
            path.display()
        ))
    })?;
    Ok(Some(val))
}

fn load_cpo_and_platform_json() -> Result<(Option<serde_json::Value>, Option<serde_json::Value>)> {
    let from_py = Python::attach(|py| -> PyResult<(Option<String>, Option<String>)> {
        let device_info = match py.import("sonic_py_common.device_info") {
            Ok(m) => m,
            Err(e) if e.is_instance_of::<pyo3::exceptions::PyModuleNotFoundError>(py) => {
                return Ok((None, None));
            }
            Err(e) => return Err(e),
        };
        let json_mod = py.import("json")?;

        let cpo_json = if device_info.hasattr("get_cpo_data")? {
            match device_info.call_method0("get_cpo_data") {
                Ok(obj) if !obj.is_none() => Some(
                    json_mod
                        .call_method1("dumps", (obj,))?
                        .extract::<String>()?,
                ),
                Ok(_) => None,
                Err(e)
                    if e.is_instance_of::<pyo3::exceptions::PyFileNotFoundError>(py)
                        || e.is_instance_of::<pyo3::exceptions::PyNotImplementedError>(py) =>
                {
                    None
                }
                Err(e) => return Err(e),
            }
        } else {
            None
        };

        let platform_json =
            if cpo_json.is_some() && device_info.hasattr("get_platform_json_data")? {
                match device_info.call_method0("get_platform_json_data") {
                    Ok(obj) if !obj.is_none() => Some(
                        json_mod
                            .call_method1("dumps", (obj,))?
                            .extract::<String>()?,
                    ),
                    Ok(_) => None,
                    Err(e)
                        if e.is_instance_of::<pyo3::exceptions::PyFileNotFoundError>(py)
                            || e.is_instance_of::<pyo3::exceptions::PyNotImplementedError>(py) =>
                    {
                        None
                    }
                    Err(e) => return Err(e),
                }
            } else {
                None
            };

        Ok((cpo_json, platform_json))
    })
    .map_err(|e| XcvrdError::Bridge(format!("CPO metadata query failed: {e}")))?;

    let cpo_val = match from_py.0 {
        Some(s) => {
            let v = serde_json::from_str::<serde_json::Value>(&s)
                .map_err(|e| XcvrdError::Other(format!("invalid CPO metadata JSON: {e}")))?;
            if v.as_object().is_some_and(|m| !m.is_empty()) {
                Some(v)
            } else {
                None
            }
        }
        None => {
            let dirs = crate::xcvrd_utilities::common::get_paths_to_platform_and_hwsku_dirs();
            match load_json_file_checked("cpo.json", dirs)? {
                Some(v) if v.as_object().is_some_and(|m| !m.is_empty()) => Some(v),
                Some(_) | None => None,
            }
        }
    };

    let platform_val = match from_py.1 {
        Some(s) => {
            let v = serde_json::from_str::<serde_json::Value>(&s)
                .map_err(|e| XcvrdError::Other(format!("invalid platform metadata JSON: {e}")))?;
            if v.as_object().is_some_and(|m| !m.is_empty()) {
                Some(v)
            } else {
                None
            }
        }
        None if cpo_val.is_some() => {
            let dirs = crate::xcvrd_utilities::common::get_paths_to_platform_and_hwsku_dirs();
            match load_json_file_checked("platform.json", dirs)? {
                Some(v) if v.as_object().is_some_and(|m| !m.is_empty()) => Some(v),
                Some(_) | None => None,
            }
        }
        None => None,
    };

    Ok((cpo_val, platform_val))
}

/// Pure helper extracting CPO physical port indices from parsed `cpo.json` and
/// `platform.json` metadata (matching Python `common._build_cpo_topology()`).
///
/// If `cpo.json` declares CPO interfaces or devices, returns the matching physical
/// ports from `physical_ports` (in sorted, deduplicated order). If `cpo.json` is
/// non-empty (has `interfaces` or `devices`) but `platform.json` lacks a matching
/// interface index mapping, falls back to returning `physical_ports` sorted so CPO
/// platforms still fail closed instead of silently running without CPO tasks.
pub(crate) fn cpo_ports_from_metadata(
    physical_ports: &[usize],
    cpo_data: &serde_json::Value,
    platform_data: Option<&serde_json::Value>,
) -> Vec<usize> {
    if physical_ports.is_empty() {
        return Vec::new();
    }
    let cpo_interfaces = cpo_data
        .get("interfaces")
        .and_then(|v| v.as_object())
        .filter(|m| !m.is_empty());
    let cpo_devices = cpo_data
        .get("devices")
        .and_then(|v| v.as_object())
        .filter(|m| !m.is_empty());
    if cpo_interfaces.is_none() && cpo_devices.is_none() {
        return Vec::new();
    }

    let port_set: std::collections::HashSet<usize> = physical_ports.iter().copied().collect();
    let mut matched = std::collections::BTreeSet::new();

    if let (Some(cpo_ifaces), Some(plat_ifaces)) = (
        cpo_interfaces,
        platform_data
            .and_then(|p| p.get("interfaces"))
            .and_then(|v| v.as_object()),
    ) {
        for (ifname, if_data) in cpo_ifaces {
            let has_devices = if_data
                .get("associated_devices")
                .and_then(|v| v.as_array())
                .map(|a| !a.is_empty())
                .unwrap_or(false);
            if !has_devices {
                continue;
            }
            if let Some(pport) = plat_ifaces
                .get(ifname)
                .and_then(|entry| entry.get("index"))
                .and_then(parse_first_physical_index)
            {
                if port_set.contains(&pport) {
                    matched.insert(pport);
                }
            }
        }
    }

    if !matched.is_empty() {
        return matched.into_iter().collect();
    }

    // Fail closed when cpo.json declares CPO topology (interfaces with devices or
    // non-empty devices) even if platform.json is unavailable or uses different
    // interface naming.
    let mut fallback: Vec<usize> = port_set.into_iter().collect();
    fallback.sort_unstable();
    fallback
}

fn parse_first_physical_index(val: &serde_json::Value) -> Option<usize> {
    match val {
        serde_json::Value::Number(n) => n.as_u64().map(|u| u as usize),
        serde_json::Value::String(s) => s.split(',').next()?.trim().parse::<usize>().ok(),
        _ => None,
    }
}

/// Discover front-end namespaces and initialize multi-ASIC DB configuration.
pub fn front_end_namespaces() -> Result<Vec<String>> {
    let (multi_asic, namespaces) = Python::attach(|py| -> PyResult<(bool, Vec<String>)> {
        let multi = py.import("sonic_py_common.multi_asic")?;
        let is_multi = multi.call_method0("is_multi_asic")?.extract::<bool>()?;
        if is_multi {
            py.import("swsscommon.swsscommon")?
                .getattr("SonicDBConfig")?
                .call_method0("initializeGlobalConfig")?;
        }
        Ok((
            is_multi,
            multi.call_method0("get_front_end_namespaces")?.extract()?,
        ))
    })
    .map_err(|e| XcvrdError::Bridge(e.to_string()))?;
    if multi_asic {
        swss_common::sonic_db_config_initialize_global(GLOBAL_DB_CONFIG, false)?;
    }
    for namespace in &namespaces {
        namespace_asic_id(namespace)?;
    }
    Ok(namespaces)
}

/// SONiC ASIC index, including non-contiguous front-end ASICs.
pub fn namespace_asic_id(namespace: &str) -> Result<usize> {
    if namespace.is_empty() {
        return Ok(0);
    }
    namespace
        .strip_prefix("asic")
        .and_then(|index| index.parse().ok())
        .ok_or_else(|| XcvrdError::Other(format!("invalid ASIC namespace {namespace:?}")))
}

fn open_db(db_name: &str, db_id: i32, namespace: &str) -> swss_common::Result<DbConnector> {
    if namespace.is_empty() {
        if let Ok(sock) = std::env::var("REDIS_SOCK") {
            return DbConnector::new_unix(db_id, sock, 0);
        }
        DbConnector::new_named(db_name, false, 0)
    } else {
        DbConnector::new_keyed(db_name, false, 0, "", namespace)
    }
}

/// Open the default namespace's STATE_DB.
pub fn open_state_db() -> swss_common::Result<DbConnector> {
    open_state_db_in_namespace("")
}

/// Open STATE_DB using the namespace's SONiC database configuration.
pub fn open_state_db_in_namespace(namespace: &str) -> swss_common::Result<DbConnector> {
    open_db("STATE_DB", STATE_DB, namespace)
}

/// Open a CONFIG_DB connection over the Redis unix socket.
pub fn open_config_db() -> swss_common::Result<DbConnector> {
    open_config_db_in_namespace("")
}

/// Open CONFIG_DB using the namespace's SONiC database configuration.
pub fn open_config_db_in_namespace(namespace: &str) -> swss_common::Result<DbConnector> {
    open_db("CONFIG_DB", CONFIG_DB, namespace)
}

/// Open an APPL_DB connection over the Redis unix socket.
pub fn open_appl_db() -> swss_common::Result<DbConnector> {
    open_appl_db_in_namespace("")
}

/// Open APPL_DB using the namespace's SONiC database configuration.
pub fn open_appl_db_in_namespace(namespace: &str) -> swss_common::Result<DbConnector> {
    open_db("APPL_DB", APPL_DB, namespace)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn cpo_ports_from_metadata_returns_empty_when_cpo_json_is_empty() {
        assert!(cpo_ports_from_metadata(&[1, 2, 3], &json!({}), None).is_empty());
        assert!(cpo_ports_from_metadata(
            &[1, 2, 3],
            &json!({"devices": {}, "interfaces": {}}),
            None
        )
        .is_empty());
        assert!(cpo_topology_declared(&json!({"devices": {"OE1": {}}})));
        assert!(!cpo_topology_declared(&json!({})));
        assert!(!cpo_topology_declared(
            &json!({"devices": {}, "interfaces": {}})
        ));
    }

    #[test]
    fn open_platform_native_returns_not_supported() {
        match open_platform(PlatformImpl::Native) {
            Err(platform_api::PlatformError::NotSupported(_)) => {}
            Err(e) => panic!("expected NotSupported for native platform API, got {e:?}"),
            Ok(_) => panic!("expected NotSupported for native platform API, got Ok"),
        }
    }

    #[test]
    fn cpo_ports_from_metadata_resolves_physical_ports_via_platform_json() {
        let cpo = json!({
            "devices": {
                "OE1": {"device_type": "optical_engine", "max_banks": 2},
                "ELS1": {"device_type": "external_laser_source", "max_banks": 1}
            },
            "interfaces": {
                "Ethernet0": {"associated_devices": [{"device_id": "OE1", "bank": 0}]},
                "Ethernet8": {"associated_devices": [{"device_id": "OE1", "bank": 1}]}
            }
        });
        let platform = json!({
            "interfaces": {
                "Ethernet0": {"index": "1,1,1,1,1,1,1,1"},
                "Ethernet8": {"index": "2,2,2,2,2,2,2,2"},
                "Ethernet16": {"index": 3}
            }
        });
        assert_eq!(
            cpo_ports_from_metadata(&[1, 2, 3], &cpo, Some(&platform)),
            vec![1, 2]
        );
    }

    #[test]
    fn cpo_ports_from_metadata_fails_closed_when_platform_json_missing() {
        let cpo = json!({
            "devices": {
                "OE1": {"device_type": "optical_engine", "max_banks": 1}
            },
            "interfaces": {
                "Ethernet0": {"associated_devices": [{"device_id": "OE1", "bank": 0}]}
            }
        });
        assert_eq!(
            cpo_ports_from_metadata(&[3, 1, 2], &cpo, None),
            vec![1, 2, 3]
        );
    }

    #[test]
    fn load_json_file_checked_distinguishes_confirmed_absence_presence_and_failure() {
        let dir = tempfile::tempdir().unwrap();
        let plat = dir.path().join("platform");
        let hwsku = dir.path().join("hwsku");
        std::fs::create_dir_all(&plat).unwrap();
        std::fs::create_dir_all(&hwsku).unwrap();
        let dirs = Some((
            plat.to_string_lossy().into_owned(),
            hwsku.to_string_lossy().into_owned(),
        ));

        // Confirmed absence -> Ok(None)
        assert_eq!(
            load_json_file_checked("cpo.json", dirs.clone()).unwrap(),
            None
        );

        // Missing platform/HWSKU directory lookup -> Err (fail closed so setup retries)
        let err = load_json_file_checked("cpo.json", None).unwrap_err();
        assert!(err.to_string().contains("platform/HWSKU directories"));

        // Confirmed CPO presence -> Ok(Some(value))
        let cpo_path = hwsku.join("cpo.json");
        std::fs::write(&cpo_path, r#"{"devices": {"OE1": {"max_banks": 1}}}"#).unwrap();
        let loaded = load_json_file_checked("cpo.json", dirs.clone()).unwrap();
        assert!(loaded.is_some());
        assert_eq!(
            cpo_ports_from_metadata(&[1], loaded.as_ref().unwrap(), None),
            vec![1]
        );

        // Indeterminate parse failure (malformed JSON) -> Err
        std::fs::write(&cpo_path, "{not valid json").unwrap();
        let err = load_json_file_checked("cpo.json", dirs.clone()).unwrap_err();
        assert!(err.to_string().contains("failed to parse"));

        // Indeterminate read failure (directory instead of regular file) -> Err
        std::fs::remove_file(&cpo_path).unwrap();
        std::fs::create_dir(&cpo_path).unwrap();
        let err = load_json_file_checked("cpo.json", dirs).unwrap_err();
        assert!(err.to_string().contains("failed to read"));
    }

    #[test]
    fn detect_cpo_ports_propagates_python_get_cpo_data_error() {
        let _py_guard = crate::hal::PY_SYS_MODULES_LOCK
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        Python::attach(|py| {
            let sys_modules = py.import("sys").unwrap().getattr("modules").unwrap();
            let real_pkg = py.import("sonic_py_common").ok();
            let real_device_info = py.import("sonic_py_common.device_info").ok();

            let (patch, had_real_pkg) = if let Some(ref di) = real_device_info {
                let p = py
                    .import("unittest.mock")
                    .unwrap()
                    .getattr("patch")
                    .unwrap()
                    .getattr("object")
                    .unwrap()
                    .call1((
                        di,
                        "get_cpo_data",
                        py.eval(
                            pyo3::ffi::c_str!(
                                "lambda: (_ for _ in ()).throw(RuntimeError('corrupt cpo metadata'))"
                            ),
                            None,
                            None,
                        )
                        .unwrap(),
                    ))
                    .unwrap();
                (p, true)
            } else {
                let pkg = pyo3::types::PyModule::new(py, "sonic_py_common").unwrap();
                let module = pyo3::types::PyModule::from_code(
                    py,
                    pyo3::ffi::c_str!(
                        r#"
def get_cpo_data():
    raise RuntimeError("corrupt cpo metadata")
"#
                    ),
                    pyo3::ffi::c_str!("fake_device_info.py"),
                    pyo3::ffi::c_str!("sonic_py_common.device_info"),
                )
                .unwrap();
                pkg.setattr("device_info", &module).unwrap();
                let overrides = pyo3::types::PyDict::new(py);
                overrides.set_item("sonic_py_common", &pkg).unwrap();
                overrides
                    .set_item("sonic_py_common.device_info", &module)
                    .unwrap();
                let p = py
                    .import("unittest.mock")
                    .unwrap()
                    .getattr("patch")
                    .unwrap()
                    .call_method1("dict", (&sys_modules, overrides))
                    .unwrap();
                (p, false)
            };
            let _ = (&real_pkg, had_real_pkg);
            patch.call_method0("__enter__").unwrap();

            let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                let err = detect_cpo_platform(&[]).unwrap_err();
                assert!(
                    err.to_string().contains("CPO metadata query failed"),
                    "unexpected error: {err}"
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
