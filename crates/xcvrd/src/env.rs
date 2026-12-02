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
pub fn open_platform() -> Result<Platform> {
    Ok(platform_provider::open("xcvrd", PlatformImpl::Pyo3)?)
}

/// Detect whether the current platform configures any CPO (Co-Packaged Optics)
/// ports using static platform metadata (`sonic_py_common.device_info.get_cpo_data()`
/// and `get_platform_json_data()`, with a direct `cpo.json` file fallback under the
/// platform/HWSKU directories).
///
/// This intentionally avoids constructing a second `sonic_platform.Platform().get_chassis()`
/// (the daemon already owns the single PyO3 platform instance via [`open_platform`]).
///
/// Until Rust `xcvrd` supports CPO tasks (`CpoManagerTask`, `CpoDomInfoUpdateTask`,
/// `CpoStateUpdateTask`), startup refuses to run on a platform that has CPO ports.
pub fn detect_cpo_ports(physical_ports: &[usize]) -> Result<Vec<usize>> {
    if physical_ports.is_empty() {
        return Ok(Vec::new());
    }
    let (cpo_data, platform_data) = load_cpo_and_platform_json()?;
    let Some(cpo_data) = cpo_data else {
        return Ok(Vec::new());
    };
    Ok(cpo_ports_from_metadata(
        physical_ports,
        &cpo_data,
        platform_data.as_ref(),
    ))
}

fn load_cpo_and_platform_json() -> Result<(Option<serde_json::Value>, Option<serde_json::Value>)> {
    let from_py = Python::attach(|py| -> PyResult<(Option<String>, Option<String>)> {
        let Ok(device_info) = py.import("sonic_py_common.device_info") else {
            return Ok((None, None));
        };
        let json_mod = py.import("json")?;

        let cpo_json = if device_info.hasattr("get_cpo_data")? {
            match device_info.call_method0("get_cpo_data") {
                Ok(obj) if !obj.is_none() => Some(
                    json_mod
                        .call_method1("dumps", (obj,))?
                        .extract::<String>()?,
                ),
                _ => None,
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
                    _ => None,
                }
            } else {
                None
            };

        Ok((cpo_json, platform_json))
    })
    .map_err(|e| XcvrdError::Bridge(e.to_string()))?;

    let cpo_val = from_py
        .0
        .and_then(|s| serde_json::from_str::<serde_json::Value>(&s).ok())
        .or_else(|| {
            let v = crate::xcvrd_utilities::common::load_json_settings("cpo.json");
            if v.as_object().is_some_and(|m| !m.is_empty()) {
                Some(v)
            } else {
                None
            }
        });
    let platform_val = from_py
        .1
        .and_then(|s| serde_json::from_str::<serde_json::Value>(&s).ok())
        .or_else(|| {
            if cpo_val.is_some() {
                let v = crate::xcvrd_utilities::common::load_json_settings("platform.json");
                if v.as_object().is_some_and(|m| !m.is_empty()) {
                    Some(v)
                } else {
                    None
                }
            } else {
                None
            }
        });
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
        assert!(cpo_ports_from_metadata(&[], &json!({"devices": {"OE1": {}}}), None).is_empty());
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
}
