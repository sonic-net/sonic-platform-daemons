#!/usr/bin/env python3

"""
    cmis_manager_task
    CMIS transceiver management task for SONiC
"""

try:
    import queue
    import struct
    import threading
    import time
    import datetime
    import uuid
    from swsscommon import swsscommon
    from sonic_py_common import syslogger, daemon_base
    from sonic_platform_base.sonic_xcvr.api.public.c_cmis import CmisApi
    from sonic_platform_base.sonic_xcvr.fields import consts as xcvr_fields

    from ..xcvrd_utilities import common
    from ..xcvrd_utilities.common import (
        CMIS_STATE_UNKNOWN, CMIS_STATE_INSERTED, CMIS_STATE_DP_PRE_INIT_CHECK,
        CMIS_STATE_DP_DEINIT, CMIS_STATE_AP_CONF, CMIS_STATE_DP_ACTIVATE,
        CMIS_STATE_DP_INIT, CMIS_STATE_DP_TXON, CMIS_STATE_READY,
        CMIS_STATE_REMOVED, CMIS_STATE_FAILED, CMIS_TERMINAL_STATES
    )
    from ..xcvrd_utilities.xcvr_table_helper import XcvrTableHelper
    from ..xcvrd_utilities import port_event_helper
    from ..xcvrd_utilities.port_event_helper import PortChangeObserver
    from ..xcvrd_utilities import media_settings_parser
    from ..xcvrd_utilities import optics_si_parser
    from ..xcvrd_utilities import sfp_status_helper

except ImportError as e:
    raise ImportError(str(e) + " - required module not found")

# Constants
SYSLOG_IDENTIFIER_CMIS = "CmisManagerTask"

# Global logger instance
helper_logger = syslogger.SysLogger(SYSLOG_IDENTIFIER_CMIS, enable_runtime_config=True)

class ModuleLifetimeEnded(Exception):
    """A CMIS write was refused because the SFP task reported the end of the module lifetime."""

# Thread wrapper class for CMIS transceiver management

class CmisManagerTask(threading.Thread):

    CMIS_MAX_RETRIES     = 3
    # After a confirmed insertion, wait this long for a readable xcvr API before skipping CMIS.
    # It covers two of the SFP task's 60 s EEPROM retries, so CMIS does not give up before them.
    CMIS_API_READY_TIMEOUT_SECS = 130
    CMIS_DEF_EXPIRED     = 60 # seconds, default expiration time
    CMIS_MODULE_TYPES    = ['QSFP-DD', 'QSFP_DD', 'OSFP', 'OSFP-8X', 'QSFP+C', 'CPO']
    CMIS_MAX_HOST_LANES    = 8
    CMIS_EXPIRATION_BUFFER_MS = 2

    def __init__(self, namespaces, port_mapping, port_obj_dict, main_thread_stop_event, skip_cmis_mgr=False):
        threading.Thread.__init__(self)
        self.name = "CmisManagerTask"
        self.exc = None
        self.task_stopping_event = threading.Event()
        self.main_thread_stop_event = main_thread_stop_event
        self.port_dict = {}
        self._startup_rows = {}
        for lport, asic_id in port_mapping.logical_to_asic.items():
            entry = {"asic_id": asic_id}
            pports = port_mapping.get_logical_to_physical(lport)
            if pports:
                entry["index"] = pports[0]
            if pports and len(pports) == 1:
                self._startup_rows.setdefault(pports[0], set()).add((lport, asic_id))
            else:
                entry['discovery_config'] = None
            self.port_dict[lport] = entry
        self.decomm_pending_dict = {}
        self._physical_presence_events = queue.SimpleQueue()
        # Physical port -> count of lifetime ends reported by the SFP task. A cage stays
        # blocked from hardware writes until the CMIS worker handles its matching insertion.
        self._lifetime_ends = {}
        self._write_gates = {}
        # Cages whose decoder eviction waits for the write in progress on them.
        self._pending_evictions = set()
        # Cages seen empty without a later lifetime end. A first-sample insertion of such a
        # cage, raw or soaked, is a new lifetime rather than inventory.
        self._absences = set()
        self.isPortInitDone = False
        self.isPortConfigDone = False
        self.skip_cmis_mgr = skip_cmis_mgr
        self.namespaces = namespaces
        self.port_obj_dict = port_obj_dict
        self._boot_id = self._read_boot_id()
        self._adoption_lock = threading.Lock()
        self._startup_modules = self._get_startup_modules()
        self.xcvr_table_helper = XcvrTableHelper(self.namespaces)
        # Cache of gearbox line lanes dict, refreshed once per task_worker iteration.
        self._gearbox_lanes_dict = None
        self.fast_reboot_status = self.initialize_fast_reboot_status()
        self.warm_restart_status = {
            ns: bool(common.is_syncd_warm_restore_complete(ns)) for ns in self.namespaces
        }

    def initialize_fast_reboot_status(self):
        fast_reboot_status = {}
        for namespace in self.namespaces:
            fast_reboot_status[namespace] = bool(common.is_fast_reboot_enabled(namespace))
        return fast_reboot_status

    def log_debug(self, message):
        helper_logger.log_debug(message)

    def log_notice(self, message):
        helper_logger.log_notice(message)

    def log_error(self, message):
        helper_logger.log_error(message)

    def get_asic_id(self, lport):
        return self.port_dict.get(lport, {}).get("asic_id", -1)

    def is_fast_reboot_enabled_for_lport(self, lport):
        asic_id = self.get_asic_id(lport)
        namespace = common.get_namespace_from_asic_id(asic_id) if asic_id >= 0 else ''
        return self.fast_reboot_status.get(namespace, False)

    def is_warm_restart_for_lport(self, lport):
        asic_id = self.get_asic_id(lport)
        namespace = common.get_namespace_from_asic_id(asic_id) if asic_id >= 0 else ''
        return self.warm_restart_status.get(namespace, False)

    def _read_boot_id(self):
        try:
            with open('/proc/sys/kernel/random/boot_id', encoding='ascii') as f:
                text = f.read().strip()
            boot = uuid.UUID(text)
            if not boot.int or str(boot) != text:
                raise ValueError("not a canonical nonzero boot UUID")
            return text
        except (OSError, ValueError) as e:
            self.log_error("Cannot verify boot ID; disabling CMIS default adoption: {}".format(e))
            return None

    def _get_startup_modules(self):
        modules = {}
        for pport, device in self.port_obj_dict.items():
            try:
                present = device.get_presence() is True
            except (AttributeError, IndexError, KeyError, NotImplementedError, OSError, RuntimeError,
                    TypeError, ValueError) as e:
                self.log_notice("Cannot read startup presence on physical port {}: {}".format(pport, repr(e)))
                continue
            if present:
                # Fast restore needs the identity even when adoption has no boot ID.
                modules[pport] = self._probe_identity(pport)
            else:
                self._absences.add(pport)
        return modules

    def _probe_identity(self, pport):
        """Read the module identity through the cage's current xcvr API."""
        try:
            return self._read_module_identity(pport, self.port_obj_dict[pport].get_xcvr_api())
        # Platform API factories can raise decode, parse or short-read errors for one cage.
        except (AttributeError, IndexError, KeyError, NotImplementedError, OSError, RuntimeError,
                TypeError, ValueError) as e:
            self.log_notice("Cannot read startup module on physical port {}: {}".format(pport, repr(e)))
            return None

    def _remove_xcvr_api(self, pport):
        try:
            self.port_obj_dict[pport].remove_xcvr_api()
        except (AttributeError, NotImplementedError) as e:
            self.log_error("Failed to remove xcvr api for physical port {}: {}".format(pport, e))

    def evict_xcvr_api(self, pport, defer=True):
        """Drop the cached decoder so the next get_xcvr_api() decodes the current module.

        Never waits. If a write is in progress on the cage, return False. With defer, the writer
        evicts when it ends; it is the CMIS worker, so this is before it can release the cage.
        Without defer, the caller must not use the cage's decoder and retries later.
        """
        with self._adoption_lock:
            gate = self._write_gate(pport)
            if not gate.acquire(blocking=False):
                if defer:
                    self._pending_evictions.add(pport)
                return False
            try:
                self._pending_evictions.discard(pport)
                self._remove_xcvr_api(pport)
            finally:
                gate.release()
        return True

    def _read_module_identity(self, pport, api):
        if not isinstance(api, CmisApi):
            return None
        # Vendor API getters can cache static fields across a swap. Read OUI
        # through serial in one EEPROM operation, without using those getters.
        try:
            eeprom = api.xcvr_eeprom
            oui_field = eeprom.mem_map.get_field(xcvr_fields.VENDOR_OUI_FIELD)
            serial_field = eeprom.mem_map.get_field(xcvr_fields.VENDOR_SERIAL_NO_FIELD)
            offset = oui_field.get_offset()
            serial_offset = serial_field.get_offset() - offset
            length = serial_offset + serial_field.get_size()
            data = eeprom.read_raw(offset, length, return_raw=True)
            if not isinstance(data, (bytes, bytearray)) or len(data) != length:
                self.log_notice("Missing or incomplete CMIS identity read for physical port {}".format(pport))
                return None
            oui = bytes(data[:oui_field.get_size()])
            serial = data[serial_offset:].decode('ascii').strip()
            if (len(oui) != 3 or oui in (b'\x00' * 3, b'\xff' * 3) or not serial.isprintable()
                    or serial.upper() in ('N/A', 'NA', 'NONE', 'UNKNOWN')
                    or not any(c.isalnum() and c != '0' for c in serial)):
                return None
            return oui, serial
        # The optoe reader raises IndexError when the page-select byte is missing.
        except (AttributeError, IndexError, KeyError, NotImplementedError, OSError, RuntimeError,
                TypeError, ValueError) as e:
            self.log_notice("Cannot read CMIS identity for physical port {}: {}".format(pport, repr(e)))
            return None

    def _revoke_startup_modules(self, pports, tables, port_mapping=None):
        # Caller holds the publication lock and supplies its own Redis connection.
        for pport in pports:
            self._startup_modules.pop(pport, None)
        for pport in pports:
            # Only original rows can receive proof, even if the two tasks see breakout at different times.
            rows = self._startup_rows.get(pport, set())
            if port_mapping is not None:
                rows = rows | {(lport, port_mapping.get_asic_id_for_logical_port(lport))
                               for lport in port_mapping.get_physical_to_logical(pport) or ()}
            for lport, asic_id in rows:
                if asic_id is not None:
                    tables.get_status_sw_tbl(asic_id).hdel(lport, common.CMIS_DEFAULT_ADOPTED_BOOT_ID)

    def _matches_startup_module(self, lport):
        port = self.port_dict[lport]
        pport = port.get('index')
        with self._adoption_lock:
            identity = self._startup_modules.get(pport)
        if identity is None:
            return False
        if self._read_module_identity(pport, port['api']) == identity:
            return True
        self._end_startup_module(pport, lport)
        # The cached decoder can belong to the previous module. Retry this step with a new one.
        # This worker is the only writer: the gate is held at most for another eviction.
        with self._write_gate(pport):
            self._remove_xcvr_api(pport)
        raise ModuleLifetimeEnded(lport)

    def _end_startup_module(self, pport, keep=None):
        """Revoke the cage's startup proof and restart its adopted ports other than keep."""
        with self._adoption_lock:
            self._revoke_startup_modules((pport,), self.xcvr_table_helper)
        for lport, info in self.port_dict.items():
            if info.get('index') == pport:
                if lport != keep and info.get('discovery_config') is not None:
                    self.force_cmis_reinit(lport)
                self._end_discovery(lport)

    def revoke_absent_startup_modules(self, pports, port_mapping, tables):
        """Revoke proof for cages another task observed empty; the CMIS worker restarts adopted ports."""
        with self._adoption_lock:
            self._record_absences(pports)
            absent = [p for p in pports if p in self._startup_modules]
            self._revoke_startup_modules(absent, tables, port_mapping)
            for pport in absent:
                # No REMOVED latch: the module may already be back without a platform edge.
                self._physical_presence_events.put((pport, None, None))

    def _record_absences(self, pports):
        # Caller holds the publication lock.
        self._absences.update(pports)

    def _changed_startup_modules(self, pports):
        """Return the startup cages in pports whose fresh identity differs. Reads hardware; no lock held."""
        with self._adoption_lock:
            startup = {pport: self._startup_modules.get(pport) for pport in pports}
        return {pport for pport, identity in startup.items()
                if identity is not None and self._probe_identity(pport) != identity}

    def end_changed_startup_modules(self, pports, port_mapping, tables):
        """Before the SFP task reads startup inventory, evict decoders of modules changed since the probe."""
        changed = self._changed_startup_modules(pports)
        for pport in sorted(changed):
            self.log_notice("Physical port {}: module changed since startup".format(pport))
            # Before the polling loop: wait for at most the write in progress on this cage.
            with self._write_gate(pport):
                self._remove_xcvr_api(pport)
        with self._adoption_lock:
            changed = {p for p in changed if p in self._startup_modules}
            self._revoke_startup_modules(changed, tables, port_mapping)
            for pport in sorted(changed):
                # No lifetime end: there may be no later platform edge. Restart adopted ports.
                self._physical_presence_events.put((pport, None, None))
        return changed

    def on_physical_presence_events(self, events, port_mapping, tables, inventory=None, soaked=None):
        """Revoke proof and block the cage for the batch, then hand off state changes to the CMIS thread.

        inventory holds the first platform sample's raw insertions; one after a recorded absence is a
        new lifetime. soaked holds matured insertions without a lifetime end, i.e. that inventory; one
        after an absence seen during its soak, or with a changed startup identity, is a new lifetime.
        Return the cages whose lifetime ended. The SFP task evicts their decoders before it reports
        the insertion that releases them.
        """
        removed = {pport for pport, status in events if status == sfp_status_helper.SFP_STATUS_REMOVED}
        soaked = set(soaked or ())
        # Fresh read on the SFP thread, after the insert soak and before it reads the inventory.
        changed = self._changed_startup_modules(soaked)
        with self._adoption_lock:
            gaps = set(inventory or ()) & self._absences
            changed = {p for p in changed if p in self._startup_modules} | (soaked & self._absences)
            changed -= set(self._lifetime_ends)
            for pport in sorted(changed):
                self.log_notice("Physical port {}: module changed since startup".format(pport))
            ended = removed | gaps | changed
            self._absences -= ended
            # Block CMIS writes for the whole batch before proof cleanup can wait on Redis.
            for pport in ended:
                self._lifetime_ends[pport] = self._lifetime_ends.get(pport, 0) + 1
            self._revoke_startup_modules(ended, tables, port_mapping)
            for pport in sorted(gaps | changed):
                self._physical_presence_events.put(
                    (pport, sfp_status_helper.SFP_STATUS_REMOVED, self._lifetime_ends[pport]))
            for pport, status in events:
                # An insertion releases only the lifetime end it follows, not a newer removal.
                self._physical_presence_events.put((pport, status, self._lifetime_ends.get(pport)))
        # A write admitted before the block may still be in progress. Do not wait for it here:
        # the poller must see other cages. Decoder eviction for this cage waits for that write.
        return ended

    def _lifetime_ended(self, lport):
        """Return whether the SFP task reported a lifetime end that the CMIS worker has not released."""
        if self.port_dict[lport].get('index') in self._lifetime_ends:
            self.log_notice("{}: module lifetime ended, skipping hardware update".format(lport))
            return True
        return False

    def _write_gate(self, pport):
        return self._write_gates.setdefault(pport, threading.Lock())

    def _write(self, lport, write, *args, **kwargs):
        """Do one CMIS write unless the module lifetime ended. Only the cage gate is held over the write."""
        pport = self.port_dict[lport].get('index')
        gate = self._write_gate(pport)
        gate.acquire()
        try:
            if self._lifetime_ended(lport):
                raise ModuleLifetimeEnded(lport)
            return write(*args, **kwargs)
        finally:
            # Release under the publication lock so a deferred eviction cannot be missed.
            with self._adoption_lock:
                try:
                    if pport in self._pending_evictions:
                        self._pending_evictions.discard(pport)
                        self._remove_xcvr_api(pport)
                finally:
                    gate.release()

    def _handle_physical_presence_events(self):
        # Inventory DEL/SET also occurs on breakout and can be coalesced by Redis.
        # Only the owning platform event task can establish a new module lifetime.
        while True:
            try:
                pport, status, ends = self._physical_presence_events.get_nowait()
            except queue.Empty:
                return
            if status is None:
                self._end_startup_module(pport)
            elif status == sfp_status_helper.SFP_STATUS_REMOVED:
                self.decomm_pending_dict.pop(pport, None)
                for lport, info in self.port_dict.items():
                    if info.get('index') == pport:
                        info['forced_tx_disabled'] = False
                        info.pop('laser_freq', None)
                        self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_REMOVED)
            elif status == sfp_status_helper.SFP_STATUS_INSERTED and ends is not None:
                with self._adoption_lock:
                    if self._lifetime_ends.get(pport) != ends:
                        continue
                    del self._lifetime_ends[pport]
                deadline = time.monotonic() + self.CMIS_API_READY_TIMEOUT_SECS
                for lport, info in self.port_dict.items():
                    if info.get('index') == pport:
                        # The new module's EEPROM can still be unreadable, and an unchanged
                        # TRANSCEIVER_INFO SET is filtered as a duplicate. Retry the API here.
                        info['api_deadline'] = deadline
                        self.force_cmis_reinit(lport)

    def update_port_transceiver_status_table_sw_cmis_state(self, lport, cmis_state_to_set, *, default_adopted=False):
        """Publish the state and its adoption evidence together. Return whether the state was written."""
        if cmis_state_to_set in self._DISCOVERY_ENDING_STATES:
            self._end_discovery(lport)
        asic_id = self.get_asic_id(lport)
        status_table = self.xcvr_table_helper.get_status_sw_tbl(asic_id)
        if status_table is None:
            helper_logger.log_error("status_table is None while updating "
                                    "sw CMIS state for lport {}".format(lport))
            return False

        publish_adoption = default_adopted and cmis_state_to_set == CMIS_STATE_READY
        boot_id = self._boot_id if publish_adoption else ''
        fvs = swsscommon.FieldValuePairs([('cmis_state', cmis_state_to_set),
                                          (common.CMIS_DEFAULT_ADOPTED_BOOT_ID, boot_id or '')])
        if publish_adoption:
            pport = self.port_dict[lport].get('index')
            # A removal during the preceding hardware reads or inventory refresh
            # must be ordered with the proof write, not just the eligibility check.
            with self._adoption_lock:
                if (boot_id and self._startup_modules.get(pport) is not None
                        and (lport, asic_id) in self._startup_rows.get(pport, ())):
                    status_table.set(lport, fvs)
                    return True
            reason = "startup module removed" if boot_id else "boot ID unavailable"
            self.log_notice("{}: not publishing adopted READY: {}".format(lport, reason))
            return False
        status_table.set(lport, fvs)
        return True

    def on_port_update_event(self, port_change_event):
        if port_change_event.event_type not in [port_change_event.PORT_SET, port_change_event.PORT_DEL]:
            return

        lport = port_change_event.port_name
        pport = port_change_event.port_index

        if lport in ['PortInitDone']:
            self.isPortInitDone = True
            return

        if lport in ['PortConfigDone']:
            self.isPortConfigDone = True
            return

        # Skip if it's not a physical port
        if not lport.startswith('Ethernet'):
            return

        # Skip if the physical index is not available
        if pport is None:
            return

        if port_change_event.port_dict is None:
            return

        owner_pport = pport if pport >= 0 else self.port_dict.get(lport, {}).get('index')
        if owner_pport not in self.port_obj_dict:
            return

        if port_change_event.event_type == port_change_event.PORT_SET:
            if lport not in self.port_dict:
                self.port_dict[lport] = {"asic_id": port_change_event.asic_id, "index": owner_pport,
                                         "forced_tx_disabled": False, "discovery_config": None}
            if pport >= 0:
                if self.port_dict[lport].get('index') != pport:
                    self._end_discovery(lport)
                self.port_dict[lport]['index'] = pport
            if 'speed' in port_change_event.port_dict and port_change_event.port_dict['speed'] != 'N/A':
                self.port_dict[lport]['speed'] = port_change_event.port_dict['speed']
            if 'lanes' in port_change_event.port_dict:
                self.port_dict[lport]['lanes'] = port_change_event.port_dict['lanes']
            if 'host_tx_ready' in port_change_event.port_dict:
                self.port_dict[lport]['host_tx_ready'] = port_change_event.port_dict['host_tx_ready']
            if 'admin_status' in port_change_event.port_dict:
                self.port_dict[lport]['admin_status'] = port_change_event.port_dict['admin_status']
            if 'laser_freq' in port_change_event.port_dict:
                self.port_dict[lport]['laser_freq'] = int(port_change_event.port_dict['laser_freq'])
            if 'tx_power' in port_change_event.port_dict:
                self.port_dict[lport]['tx_power'] = float(port_change_event.port_dict['tx_power'])
            if 'subport' in port_change_event.port_dict:
                self.port_dict[lport]['subport'] = int(port_change_event.port_dict['subport'])

            self.force_cmis_reinit(lport, 0)

        elif port_change_event.event_type == port_change_event.PORT_DEL:
            # In handling the DEL event, the following two scenarios must be considered:
            # 1. PORT_DEL event due to transceiver plug-out
            # 2. PORT_DEL event due to Dynamic Port Breakout (DPB)
            #
            # Scenario 1 is simple, as only a STATE_DB|TRANSCEIVER_INFO PORT_DEL event occurs,
            # so we just need to set SW_CMIS_STATE to CMIS_STATE_REMOVED.
            #
            # Scenario 2 is a bit more complex. First, for the port(s) before DPB, a CONFIG_DB|PORT PORT_DEL
            # and a STATE_DB|PORT_TABLE PORT_DEL event occur. Next, for the port(s) after DPB,
            # a CONFIG_DB|PORT PORT_SET and a STATE_DB|PORT_TABLE PORT_SET event occur.
            # After that (after a short delay), a STATE_DB|TRANSCEIVER_INFO PORT_DEL event
            # occurs for the port(s) before DPB, and finally, a STATE_DB|TRANSCEIVER_INFO
            # PORT_SET event occurs for the port(s) after DPB.
            #
            # Below is the event sequence when configuring Ethernet0 from "2x200G" to "1x400G"
            # (based on actual logs).
            #
            # 1.  SET Ethernet0 CONFIG_DB|PORT
            # 2.  DEL Ethernet2 CONFIG_DB|PORT
            # 3.  DEL Ethernet0 CONFIG_DB|PORT
            # 4.  DEL Ethernet0 STATE_DB|PORT_TABLE
            # 5.  DEL Ethernet2 STATE_DB|PORT_TABLE
            # 6.  SET Ethernet0 CONFIG_DB|PORT
            # 7.  SET Ethernet0 STATE_DB|PORT_TABLE
            # 8.  SET Ethernet0 STATE_DB|PORT_TABLE
            # 9.  DEL Ethernet2 STATE_DB|TRANSCEIVER_INFO
            # 10. DEL Ethernet0 STATE_DB|TRANSCEIVER_INFO
            # 11. SET Ethernet0 STATE_DB|TRANSCEIVER_INFO
            #
            # To handle both scenarios, if the lport exists in port_dict for any DEL EVENT,
            # set SW_CMIS_STATE to REMOVED. Additionally, for DEL EVENTS from CONFIG_DB due to DPB,
            # remove the lport from port_dict.
            if lport in self.port_dict:
                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_REMOVED)
                if port_change_event.db_name == 'CONFIG_DB' and port_change_event.table_name == 'PORT':
                    self.clear_decomm_pending(lport)
                    self.port_dict.pop(lport)

    def get_cmis_dp_init_duration_secs(self, api):
        return api.get_datapath_init_duration()/1000

    def get_cmis_dp_deinit_duration_secs(self, api):
        return api.get_datapath_deinit_duration()/1000

    def get_cmis_dp_tx_turnoff_duration_secs(self, api):
        return api.get_datapath_tx_turnoff_duration()/1000

    def get_cmis_dp_tx_turnon_duration_secs(self, api):
        return api.get_datapath_tx_turnon_duration()/1000

    def get_cmis_module_power_up_duration_secs(self, api):
        return api.get_module_pwr_up_duration()/1000

    def get_cmis_module_power_down_duration_secs(self, api):
        return api.get_module_pwr_down_duration()/1000

    def get_host_lane_count(self, lport, port_config_lanes):
        """
        Get host lane count from gearbox configuration if available, otherwise from port config

        Args:
            lport: logical port name (e.g., "Ethernet0")
            port_config_lanes: lanes string from port config (e.g., "25,26,27,28")

        Returns:
            Integer: number of host lanes
        """
        # First try to get from gearbox configuration cache (refreshed each task_worker iteration)
        gearbox_host_lane_count = (self._gearbox_lanes_dict or {}).get(lport, 0)
        if gearbox_host_lane_count > 0:
            self.log_debug("{}: Using gearbox line lanes count: {}".format(lport, gearbox_host_lane_count))
            return gearbox_host_lane_count

        # Fallback to port config lanes
        host_lane_count = len(port_config_lanes.split(','))
        self.log_debug("{}: Using port config lanes count: {}".format(lport, host_lane_count))
        return host_lane_count

    def get_cmis_max_host_lanes_mask(self, api):
        """
        Get maximum host lanes mask based on module type
        """
        module_type = api.get_module_type_abbreviation()

        # QSFP+C has 4 lanes, all others have 8
        return 0x0f if module_type == 'QSFP+C' else 0xff

    def get_cmis_host_lanes_mask(self, api, appl, host_lane_count, subport):
        """
        Retrieves mask of active host lanes based on appl, host lane count and subport

        Args:
            api:
                XcvrApi object
            appl:
                Integer, the transceiver-specific application code
            host_lane_count:
                Integer, number of lanes on the host side
            subport:
                Integer, 1-based logical port number of the physical port after breakout
                         0 means port is a non-breakout port

        Returns:
            Integer, a mask of the active lanes on the host side
            e.g. 0x3 for lane 0 and lane 1.
        """
        host_lanes_mask = 0

        if appl is None or host_lane_count <= 0 or subport < 0:
            self.log_error("Invalid input to get host lane mask - appl {} host_lane_count {} "
                            "subport {}!".format(appl, host_lane_count, subport))
            return host_lanes_mask

        host_lane_assignment_option = api.get_host_lane_assignment_option(appl)
        host_lane_start_bit = (host_lane_count * (0 if subport == 0 else subport - 1))
        if host_lane_assignment_option & (1 << host_lane_start_bit):
            host_lanes_mask = ((1 << host_lane_count) - 1) << host_lane_start_bit
        else:
            self.log_error("Unable to find starting host lane - host_lane_assignment_option {}"
                            " host_lane_start_bit {} host_lane_count {} subport {} appl {}!".format(
                            host_lane_assignment_option, host_lane_start_bit, host_lane_count,
                            subport, appl))

        return host_lanes_mask

    def get_cmis_media_lanes_mask(self, api, appl, lport, subport):
        """
        Retrieves mask of active media lanes based on appl, lport and subport

        Args:
            api:
                XcvrApi object
            appl:
                Integer, the transceiver-specific application code
            lport:
                String, logical port name
            subport:
                Integer, 1-based logical port number of the physical port after breakout
                         0 means port is a non-breakout port

        Returns:
            Integer, a mask of the active lanes on the media side
            e.g. 0xf for lane 0, lane 1, lane 2 and lane 3.
        """
        media_lanes_mask = 0
        media_lane_count = self.port_dict[lport]['media_lane_count']
        media_lane_assignment_option = self.port_dict[lport]['media_lane_assignment_options']

        if appl < 1 or media_lane_count <= 0 or subport < 0:
            self.log_error("Invalid input to get media lane mask - appl {} media_lane_count {} "
                            "lport {} subport {}!".format(appl, media_lane_count, lport, subport))
            return media_lanes_mask

        media_lane_start_bit = (media_lane_count * (0 if subport == 0 else subport - 1))
        if media_lane_assignment_option & (1 << media_lane_start_bit):
            media_lanes_mask = ((1 << media_lane_count) - 1) << media_lane_start_bit
        else:
            self.log_error("Unable to find starting media lane - media_lane_assignment_option {}"
                            " media_lane_start_bit {} media_lane_count {} lport {} subport {} appl {}!".format(
                            media_lane_assignment_option, media_lane_start_bit, media_lane_count,
                            lport, subport, appl))

        return media_lanes_mask

    def clear_decomm_pending(self, lport):
        """
        Clear the decommission pending status for the entire physical port this logical port belongs to.

        Args:
            lport:
                String, logical port name
        """
        self.decomm_pending_dict.pop(self.port_dict.get(lport, {}).get('index'), None)

    def set_decomm_pending(self, lport):
        """
        Set the decommission pending status.

        Args:
            lport:
                String, logical port name
        """
        physical_port_idx = self.port_dict[lport]['index']
        if physical_port_idx in self.decomm_pending_dict:
            # only one logical port can be the lead logical port doing the
            # decommission state machine.
            return
        self.decomm_pending_dict[physical_port_idx] = lport
        self._end_startup_module(physical_port_idx, lport)
        self.log_notice("{}: DECOMMISSION: setting decomm_pending for physical port "
                        "{}".format(lport, physical_port_idx))

    def is_decomm_lead_lport(self, lport):
        """
        Check if this is the lead logical port doing the decommission state machine.

        Args:
            lport:
                String, logical port name
        Returns:
            Boolean, True if decommission pending, False otherwise
        """
        return self.decomm_pending_dict.get(self.port_dict[lport]['index']) == lport

    def is_decomm_pending(self, lport):
        """
        Get the decommission pending status for the physical port the given logical port belongs to.

        Args:
            lport:
                String, logical port name
        Returns:
            Boolean, True if decommission pending, False otherwise
        """
        return self.port_dict[lport]['index'] in self.decomm_pending_dict

    def is_decomm_failed(self, lport):
        """
        Get the decommission failed status for the physical port the given logical port belongs to.

        Args:
            lport:
                String, logical port name
        Returns:
            Boolean, True if decommission failed, False otherwise
        """
        physical_port_idx = self.port_dict[lport]['index']
        lead_logical_port = self.decomm_pending_dict.get(physical_port_idx)
        if lead_logical_port is None:
            return False
        return (
            common.get_cmis_state_from_state_db(
                lead_logical_port,
                self.xcvr_table_helper.get_status_sw_tbl(
                    self.get_asic_id(lead_logical_port)
                )
            )
            == CMIS_STATE_FAILED
        )

    def get_sibling_port_configs(self, lport):
        """
        Fetch sibling logical port configurations sharing the same physical port
        as lport from the CONFIG_DB PORT table.

        Args:
            lport:
                String, logical port name triggering this check

        Returns:
            list of dicts, one per sibling logical port on the same physical port,
            each with keys: 'lport' (str), 'subport' (int), 'speed' (int),
            'host_lane_count' (int).
        """
        siblings = []
        pport = self.port_dict[lport].get('index')
        cfg_port_tbl = self.xcvr_table_helper.get_cfg_port_tbl(self.get_asic_id(lport))
        if cfg_port_tbl is None:
            self.log_error("{}: cfg_port_tbl is None while fetching sibling port configs".format(lport))
            return siblings

        for sibling_lport in cfg_port_tbl.getKeys():
            # Single read per key: use full hash and derive index from fields.
            found, port_info = cfg_port_tbl.get(sibling_lport)
            if not found:
                continue
            port_info_dict = dict(port_info)

            sibling_pport = port_info_dict.get('index')
            if sibling_pport is None:
                continue

            try:
                if int(sibling_pport) != pport:
                    continue
            except (TypeError, ValueError):
                self.log_error("{}: invalid index value for sibling port {}: {}".format(
                    lport, sibling_lport, sibling_pport))
                continue

            sibling_speed_raw = port_info_dict.get('speed', 0)
            sibling_subport_raw = port_info_dict.get('subport', 0)

            try:
                sibling_speed = int(sibling_speed_raw)
                sibling_subport = int(sibling_subport_raw)
            except (TypeError, ValueError):
                self.log_error("{}: invalid speed or subport value for sibling port {}: speed={}, subport={}".format(
                    lport, sibling_lport, sibling_speed_raw, sibling_subport_raw))
                continue

            sibling_lanes = port_info_dict.get('lanes', '')

            if not sibling_speed or not sibling_lanes:
                continue

            sibling_host_lane_count = self.get_host_lane_count(sibling_lport, sibling_lanes)

            siblings.append({
                'lport': sibling_lport,
                'subport': sibling_subport,
                'speed': sibling_speed,
                'host_lane_count': sibling_host_lane_count,
            })

        return siblings

    def get_desired_app_map(self, api, lport):
        """
        Build a per-lane desired application code map for all lanes of the
        physical port that lport belongs to, using sibling logical port
        configurations fetched from the CONFIG_DB PORT table.

        Args:
            api:
                XcvrApi object
            lport:
                String, logical port name triggering this check

        Returns:
            list of CMIS_MAX_HOST_LANES integers, desired app code per lane
            (0 = unused/unassigned)
        """
        desired_map = [0] * self.CMIS_MAX_HOST_LANES
        for sibling in self.get_sibling_port_configs(lport):
            sibling_appl = common.get_cmis_application_desired(
                api, sibling['host_lane_count'], sibling['speed'])
            if sibling_appl is None:
                continue

            sibling_mask = self.get_cmis_host_lanes_mask(
                api, sibling_appl, sibling['host_lane_count'], sibling['subport'])
            for lane in range(self.CMIS_MAX_HOST_LANES):
                if (1 << lane) & sibling_mask:
                    desired_map[lane] = sibling_appl

        return desired_map

    def is_decommission_required(self, api, lport):
        """
        Check if CMIS decommission (reset AppSel to 0 for all lanes of the
        physical port) is required. Per CMIS spec, a DP's lane width can only
        be changed while in DPDeactivated state, so decommission is needed when
        any currently active lane needs a different application code.

        Lanes that are currently unused (AppSel=0) are ignored — adding new DPs
        on unused lanes does not require decommission.

        If all staged AppSel values are 0, skip decommission even when active
        AppSel has not changed, allowing initialization after rejected decommission.

        Args:
            api:
                XcvrApi object
            lport:
                String, logical port name triggering the check
        Returns:
            True, if decommission is required
            False, if decommission is not required
        """
        if all(api.get_application(lane) == 0 for lane in range(self.CMIS_MAX_HOST_LANES)):
            self.log_notice("{}: all staged AppSel values are 0, skipping decommission".format(lport))
            return False

        desired_map = self.get_desired_app_map(api, lport)
        active_apsel = api.get_active_apsel_hostlane()
        current_map = []
        for lane in range(self.CMIS_MAX_HOST_LANES):
            lane_key = 'ActiveAppSelLane{}'.format(lane + 1)
            if lane_key not in active_apsel:
                self.log_error("{}: missing ActiveAppSel key: {}".format(lport, lane_key))
                return True
            lane_value = active_apsel[lane_key]
            try:
                current_map.append(int(lane_value))
            except (TypeError, ValueError):
                self.log_error("{}: invalid ActiveAppSel value for {}: {}".format(lport, lane_key, lane_value))
                return True

        self.log_notice("{}: current app map {}, desired app map {}".format(lport, current_map, desired_map))

        for lane in range(self.CMIS_MAX_HOST_LANES):
            if current_map[lane] != 0 and current_map[lane] != desired_map[lane]:
                return True

        return False

    def get_active_config_status(self, api, app_new, host_lanes_mask):
        """Return the common ConfigStatus only for activated lanes staged for the desired application."""
        if api.is_flat_memory() or app_new <= 0 or not 0 < host_lanes_mask < (1 << self.CMIS_MAX_HOST_LANES):
            self.log_error("Invalid CMIS application {} or lane mask {:#x} for paged module".format(
                app_new, host_lanes_mask))
            return None
        lanes = [lane for lane in range(self.CMIS_MAX_HOST_LANES) if (1 << lane) & host_lanes_mask]
        if any(api.get_application(lane) != app_new for lane in lanes):
            return None
        dp = api.get_datapath_state()
        status = api.get_config_datapath_hostlane_status()
        if not isinstance(dp, dict) or not isinstance(status, dict):
            return None
        first_status = status.get('ConfigStatusLane{}'.format(lanes[0] + 1))
        if all(dp.get('DP{}State'.format(i + 1)) == 'DataPathActivated' and
               status.get('ConfigStatusLane{}'.format(i + 1)) == first_status for i in lanes):
            return first_status
        return None

    def _default_datapath_rejection(self, lport, restoring):
        """Return why the verified default cannot be kept, or None if it can."""
        port = self.port_dict[lport]
        api = port['api']
        mask = port['host_lanes_mask']
        if port.get('admin_status') != 'up' or port.get('host_tx_ready') != 'true':
            return "port admin or host TX is not ready"
        if self.is_decomm_pending(lport):
            return "decommission is pending"
        try:
            major, minor = api.get_cmis_rev().split('.')
            if major != '5' or not minor.isdecimal():
                return "unsupported CMIS revision"
            if not self.check_module_state(api, ['ModuleReady']):
                return "module is not ready"

            if port.get('tx_power') and port['tx_power'] != api.get_tx_config_power():
                return "configured TX power does not match"
            if not restoring and optics_si_parser.optics_si_load_failed():
                return "module optics SI settings failed to load"
            if not restoring and optics_si_parser.optics_si_present():
                lane_speed = port['speed'] // 1000 // port['host_lane_count']
                vendor = optics_si_parser.get_module_vendor_key(port['pport'], port['sfp'])
                # A blank part number gives a key of just the vendor name and a dash.
                if not vendor or not all(vendor) or vendor[0] == vendor[1] + '-':
                    return "module identity unavailable for optics SI lookup"
                settings = optics_si_parser.get_optics_si_settings_value(port['pport'], lane_speed, *vendor)
                if not isinstance(settings, dict):
                    return "module optics SI settings unavailable"
                if settings:
                    return "module optics SI or precoding is configured"

            first = (mask & -mask).bit_length() - 1
            count = port['host_lane_count']
            if mask != ((1 << count) - 1) << first:
                return "host lanes do not form the desired datapath"
            pending = api.get_dpinit_pending()
            if not isinstance(pending, dict) or any(pending.get('DPInitPending{}'.format(i + 1)) is not False
                                                    for i in range(first, first + count)):
                return "DPInitPending is set or unavailable"

            # AppSel alone omits DataPathID and ExplicitControl. Compare the full
            # DPConfigLane bytes in staged set 0 and the active set (CMIS 5.2).
            expected = bytes([(port['appl'] << 4) | (first << 1)]) * count
            eeprom = api.xcvr_eeprom
            for field in ('{}_0_{}'.format(xcvr_fields.STAGED_CTRL_APSEL_FIELD, first + 1),
                          '{}{}'.format(xcvr_fields.ACTIVE_APSEL_HOSTLANE, first + 1)):
                offset = eeprom.mem_map.get_field(field).get_offset()
                if eeprom.read_raw(offset, count, return_raw=True) != expected:
                    return "{} controls do not match the desired datapath".format(field)

            # A silent peer can squelch host Rx. Require readable status on both
            # sides, but only muted media Tx rules out adoption at cold discovery.
            if 'discovery_config' not in port:
                for side, lanes, read in (('Rx', mask, api.get_rx_output_status),
                                          ('Tx', port['media_lanes_mask'], api.get_tx_output_status)):
                    if not 0 < lanes < (1 << self.CMIS_MAX_HOST_LANES):
                        return "invalid {} output lane mask".format(side)
                    outputs = read()
                    for lane in range(self.CMIS_MAX_HOST_LANES):
                        if lanes & (1 << lane):
                            key = '{}OutputStatus{}'.format(side, lane + 1)
                            value = outputs.get(key) if isinstance(outputs, dict) else None
                            if not isinstance(value, bool):
                                return "{} readback unavailable or malformed".format(key)
                            if side == 'Tx' and not value and not restoring:
                                return "{} muted or invalid at cold discovery".format(key)
            return None
        # Short reads raise IndexError (optoe page select) or struct.error (fixed-size string fields).
        except (AttributeError, IndexError, KeyError, NotImplementedError, OSError, TypeError, ValueError,
                struct.error) as e:
            return "unable to verify default CMIS datapath: {}".format(str(e) or type(e).__name__)

    @staticmethod
    def _api_supports_module_precoding(api):
        """
        Check if the xcvr API supports module-wide TP1/TP4 precoding control

        Args:
            api:
                XcvrApi object

        Returns:
            Boolean, true if supported (false with an older sonic-platform-common)
        """
        check = getattr(api, 'is_module_precoding_supported', None)
        try:
            return check() is True if callable(check) else False
        except Exception:
            return False

    def is_module_precoding_update_required(self, lport):
        """
        Check if the module precoding configured in optics_si_settings.json
        differs from the value currently programmed in the module

        Args:
            lport:
                String, logical port name

        Returns:
            Boolean, true if the module precoding needs to be re-applied
        """
        port_info = self.port_dict[lport]
        api = port_info.get('api')
        if not optics_si_parser.optics_si_present() or not self._api_supports_module_precoding(api):
            return False

        try:
            lane_speed = int(port_info['speed'] / 1000) // port_info['host_lane_count']
            optics_si_dict = optics_si_parser.fetch_optics_si_setting(port_info['pport'], lane_speed,
                                                                      port_info['sfp'])
            _, desired, error = optics_si_parser.split_module_precoding(optics_si_dict)
            if error:
                self.log_error("{}: {}".format(lport, error))
            if not desired:
                return False
            current = api.get_module_precoding()
        except Exception as e:
            self.log_error("{}: unable to check module precoding: {}".format(lport, e))
            return False

        if current is None:
            self.log_notice("{}: unable to read module precoding, skip check".format(lport))
            return False

        if any(current.get(key) != bool(value) for key, value in desired.items()):
            self.log_notice("{}: module precoding {} differs from configured {}".format(lport, current, desired))
            return True
        return False

    def force_cmis_reinit(self, lport, retries=0):
        """
        Try to force the restart of CMIS state machine
        """
        self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_INSERTED)
        self.port_dict[lport]['cmis_retries'] = retries
        self.port_dict[lport]['cmis_expired'] = None # No expiration
        if retries:
            self._end_discovery(lport)

    # These states mean xcvrd reset or lost the datapath. A later check must not
    # treat the port as its original startup discovery.
    _DISCOVERY_ENDING_STATES = (CMIS_STATE_DP_DEINIT, CMIS_STATE_REMOVED, CMIS_STATE_FAILED)

    def _end_discovery(self, lport):
        """Make lport permanently ineligible for default adoption in this daemon lifetime."""
        if lport in self.port_dict:
            self.port_dict[lport]['discovery_config'] = None

    def _is_fast_restore(self, lport):
        # A first-poll replacement looks like the startup module; only a fresh identity match proves it.
        return self.is_fast_reboot_enabled_for_lport(lport) and self._matches_startup_module(lport)

    def check_module_state(self, api, states):
        """
        Check if the CMIS module is in the specified state

        Args:
            api:
                XcvrApi object
            states:
                List, a string list of states

        Returns:
            Boolean, true if it's in the specified state, otherwise false
        """
        return api.get_module_state() in states

    def check_config_error(self, api, host_lanes_mask, states):
        """
        Check if the CMIS configuration states are in the specified state

        Args:
            api:
                XcvrApi object
            host_lanes_mask:
                Integer, a bitmask of the lanes on the host side
                e.g. 0x5 for lane 0 and lane 2.
            states:
                List, a string list of states

        Returns:
            Boolean, true if all lanes are in the specified state, otherwise false
        """
        done = True
        cerr = api.get_config_datapath_hostlane_status()
        for lane in range(self.CMIS_MAX_HOST_LANES):
            if ((1 << lane) & host_lanes_mask) == 0:
                continue
            key = "ConfigStatusLane{}".format(lane + 1)
            if cerr[key] not in states:
                done = False
                break

        return done

    def check_datapath_init_pending(self, api, host_lanes_mask):
        """
        Check if the CMIS datapath init is pending

        Args:
            api:
                XcvrApi object
            host_lanes_mask:
                Integer, a bitmask of the lanes on the host side
                e.g. 0x5 for lane 0 and lane 2.

        Returns:
            Boolean, true if all lanes are pending datapath init, otherwise false
        """
        pending = True
        dpinit_pending_dict = api.get_dpinit_pending()
        for lane in range(self.CMIS_MAX_HOST_LANES):
            if ((1 << lane) & host_lanes_mask) == 0:
                continue
            key = "DPInitPending{}".format(lane + 1)
            if not dpinit_pending_dict[key]:
                pending = False
                break

        return pending

    def check_datapath_state(self, api, host_lanes_mask, states):
        """
        Check if the CMIS datapath states are in the specified state

        Args:
            api:
                XcvrApi object
            host_lanes_mask:
                Integer, a bitmask of the lanes on the host side
                e.g. 0x5 for lane 0 and lane 2.
            states:
                List, a string list of states

        Returns:
            Boolean, true if all lanes are in the specified state, otherwise false
        """
        done = True
        dpstate = api.get_datapath_state()
        for lane in range(self.CMIS_MAX_HOST_LANES):
            if ((1 << lane) & host_lanes_mask) == 0:
                continue
            key = "DP{}State".format(lane + 1)
            if dpstate[key] not in states:
                done = False
                break

        return done

    def get_configured_laser_freq_from_db(self, lport):
        """
           Return the Tx power configured by user in CONFIG_DB's PORT table
        """
        port_tbl = self.xcvr_table_helper.get_cfg_port_tbl(self.get_asic_id(lport))

        found, laser_freq = port_tbl.hget(lport, 'laser_freq')
        return int(laser_freq) if found else 0

    def get_configured_tx_power_from_db(self, lport):
        """
           Return the Tx power configured by user in CONFIG_DB's PORT table
        """
        port_tbl = self.xcvr_table_helper.get_cfg_port_tbl(self.get_asic_id(lport))

        found, power = port_tbl.hget(lport, 'tx_power')
        return float(power) if found else 0

    def get_host_tx_status(self, lport):
        state_port_tbl = self.xcvr_table_helper.get_state_port_tbl(self.get_asic_id(lport))

        found, host_tx_ready = state_port_tbl.hget(lport, 'host_tx_ready')
        return host_tx_ready if found else 'false'

    def get_port_admin_status(self, lport):
        cfg_port_tbl = self.xcvr_table_helper.get_cfg_port_tbl(self.get_asic_id(lport))

        found, admin_status = cfg_port_tbl.hget(lport, 'admin_status')
        return admin_status if found else 'down'

    def configure_tx_output_power(self, api, lport, tx_power):
        min_p, max_p = api.get_supported_power_config()
        if tx_power < min_p:
           self.log_error("{} configured tx power {} < minimum power {} supported".format(lport, tx_power, min_p))
        if tx_power > max_p:
           self.log_error("{} configured tx power {} > maximum power {} supported".format(lport, tx_power, max_p))
        return self._write(lport, api.set_tx_power, tx_power)

    def validate_frequency_and_grid(self, api, lport, freq, grid=75):
        supported_grid, _,  _, lowf, highf = api.get_supported_freq_config()
        if freq < lowf:
            self.log_error("{} configured freq:{} GHz is lower than the supported freq:{} GHz".format(lport, freq, lowf))
            return False
        if freq > highf:
            self.log_error("{} configured freq:{} GHz is higher than the supported freq:{} GHz".format(lport, freq, highf))
            return False
        if grid == 75:
            if (supported_grid >> 7) & 0x1 != 1:
                self.log_error("{} configured freq:{}GHz supported grid:{} 75GHz is not supported".format(lport, freq, supported_grid))
                return False
            chan = int(round((freq - 193100)/25))
            if chan % 3 != 0:
                self.log_error("{} configured freq:{}GHz is NOT in 75GHz grid".format(lport, freq))
                return False
        elif grid == 100:
            if (supported_grid >> 5) & 0x1 != 1:
                self.log_error("{} configured freq:{}GHz 100GHz is not supported".format(lport, freq))
                return False
        else:
            self.log_error("{} configured freq:{}GHz {}GHz is not supported".format(lport, freq, grid))
            return False
        return True

    def configure_laser_frequency(self, api, lport, freq, grid=75):
        if api.get_tuning_in_progress():
            self.log_error("{} Tuning in progress, subport selection may fail!".format(lport))
        return self._write(lport, api.set_laser_freq, freq, grid)

    def post_port_active_apsel_to_db(self, api, lport, host_lanes_mask, reset_apsel=False):
        if reset_apsel == False:
            try:
                act_apsel = api.get_active_apsel_hostlane()
                appl_advt = api.get_application_advertisement()
            except NotImplementedError:
                helper_logger.log_error("Required feature is not implemented")
                return

        tuple_list = []
        for lane in range(self.CMIS_MAX_HOST_LANES):
            if ((1 << lane) & host_lanes_mask) == 0:
                tuple_list.append(('active_apsel_hostlane{}'.format(lane + 1), 'N/A'))
                continue
            if reset_apsel == False:
                act_apsel_lane = act_apsel.get('ActiveAppSelLane{}'.format(lane + 1), 'N/A')
                tuple_list.append(('active_apsel_hostlane{}'.format(lane + 1),
                                   str(act_apsel_lane)))
            else:
                tuple_list.append(('active_apsel_hostlane{}'.format(lane + 1), 'N/A'))

        # also update host_lane_count and media_lane_count
        if len(tuple_list) > 0:
            if reset_apsel == False:
                appl_advt_act = appl_advt.get(act_apsel_lane)
                host_lane_count = appl_advt_act.get('host_lane_count', 'N/A') if appl_advt_act else 'N/A'
                tuple_list.append(('host_lane_count', str(host_lane_count)))
                media_lane_count = appl_advt_act.get('media_lane_count', 'N/A') if appl_advt_act else 'N/A'
                tuple_list.append(('media_lane_count', str(media_lane_count)))
            else:
                tuple_list.append(('host_lane_count', 'N/A'))
                tuple_list.append(('media_lane_count', 'N/A'))

        intf_tbl = self.xcvr_table_helper.get_intf_tbl(self.get_asic_id(lport))
        if not intf_tbl:
            helper_logger.log_warning("Active ApSel db update: TRANSCEIVER_INFO table not found for {}".format(lport))
            return
        found, _ = intf_tbl.get(lport)
        if not found:
            helper_logger.log_warning("Active ApSel db update: {} not found in INTF_TABLE".format(lport))
            return
        fvs = swsscommon.FieldValuePairs(tuple_list)
        intf_tbl.set(lport, fvs)
        self.log_notice("{}: updated TRANSCEIVER_INFO_TABLE {}".format(lport, tuple_list))

    def post_port_info_after_power_up_to_db(self, api, lport):
        """
        Read the TRANSCEIVER_INFO fields that are only reliable once the module
        has powered up, and post those that changed. Must be called before the
        port is moved to CMIS_STATE_READY, so the DOM threads do not poll the
        module concurrently. Errors are logged and never fail the CMIS state machine.
        """
        try:
            read_info = getattr(api, 'get_transceiver_info_after_power_up', None)
            if read_info is None:
                return
            try:
                info = read_info()
            except NotImplementedError:
                return
            if info is None:
                helper_logger.log_warning("{}: failed to read the TRANSCEIVER_INFO fields after power up".format(lport))
                return
            if not info:
                return

            intf_tbl = self.xcvr_table_helper.get_intf_tbl(self.get_asic_id(lport))
            if not intf_tbl:
                return
            found, fvs = intf_tbl.get(lport)
            if not found:
                return

            current = dict(fvs)
            changed = [(key, str(value)) for key, value in info.items() if current.get(key) != str(value)]
            if changed:
                intf_tbl.set(lport, swsscommon.FieldValuePairs(changed))
                self.log_notice("{}: updated TRANSCEIVER_INFO_TABLE after power up {}".format(lport, changed))
        except Exception as e:
            self.log_error("{}: failed to update TRANSCEIVER_INFO_TABLE after power up: {}".format(lport, e))

    def wait_for_port_config_done(self, namespace):
        # Connect to APPL_DB and subscribe to PORT table notifications
        appl_db = daemon_base.db_connect("APPL_DB", namespace=namespace)

        sel = swsscommon.Select()
        port_tbl = swsscommon.SubscriberStateTable(appl_db, swsscommon.APP_PORT_TABLE_NAME)
        sel.addSelectable(port_tbl)

        # Make sure this daemon started after all port configured
        while not self.task_stopping_event.is_set():
            (state, c) = sel.select(port_event_helper.SELECT_TIMEOUT_MSECS)
            if state == swsscommon.Select.TIMEOUT:
                continue
            if state != swsscommon.Select.OBJECT:
                self.log_warning("sel.select() did not return swsscommon.Select.OBJECT")
                continue

            (key, op, fvp) = port_tbl.pop()
            if key in ["PortConfigDone", "PortInitDone"]:
                break

    def update_cmis_state_expiration_time(self, lport, duration_seconds):
        """
        Set the CMIS expiration time for the given logical port
        in the port dictionary.
        Args:
            lport: Logical port name
            duration_seconds: Duration in seconds for the expiration
        """
        self.port_dict[lport]['cmis_expired'] = datetime.datetime.now() + \
                                                datetime.timedelta(seconds=duration_seconds) + \
                                                datetime.timedelta(milliseconds=self.CMIS_EXPIRATION_BUFFER_MS)

    def is_timer_expired(self, expired_time, current_time=None):
        """
        Check if the given expiration time has passed.

        Args:
            expired_time (datetime): The expiration time to check.
            current_time (datetime, optional): The current time. Defaults to now.

        Returns:
            bool: True if expired_time is not None and has passed, False otherwise.
        """
        if expired_time is None:
            return False

        if current_time is None:
            current_time = datetime.datetime.now()

        return expired_time <= current_time

    def handle_cmis_inserted_state(self, lport):
        """
        Handle the CMIS_STATE_INSERTED state for a logical port.

        Args:
            lport: Logical port name

        Returns:
            Boolean: True if state machine should continue to next state,
                     False if processing should stop (return from caller)
        """
        port_info = self.port_dict[lport]
        api = port_info.get('api')
        host_lane_count = port_info.get('host_lane_count')
        speed = port_info.get('speed')
        subport = port_info.get('subport')
        appl = port_info.get('appl', 0)

        self.port_dict[lport]['appl'] = common.get_cmis_application_desired(api, host_lane_count, speed)
        if self.port_dict[lport]['appl'] is None:
            self.log_error("{}: no suitable app for the port appl {} host_lane_count {} "
                            "host_speed {}".format(lport, appl, host_lane_count, speed))
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)
            return False
        appl = self.port_dict[lport]['appl']
        self.log_notice("{}: Setting appl={}".format(lport, appl))

        self.port_dict[lport]['max_host_lanes_mask'] = self.get_cmis_max_host_lanes_mask(api)
        self.port_dict[lport]['host_lanes_mask'] = self.get_cmis_host_lanes_mask(api,
                                                        appl, host_lane_count, subport)
        if self.port_dict[lport]['host_lanes_mask'] <= 0:
            self.log_error("{}: Invalid lane mask received - host_lane_count {} subport {} "
                            "appl {}!".format(lport, host_lane_count, subport, appl))
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)
            return False
        host_lanes_mask = self.port_dict[lport]['host_lanes_mask']
        self.log_notice("{}: Setting host_lanemask=0x{:x}".format(lport, host_lanes_mask))

        self.port_dict[lport]['media_lane_count'] = int(api.get_media_lane_count(appl))
        self.port_dict[lport]['media_lane_assignment_options'] = int(api.get_media_lane_assignment_option(appl))
        media_lane_count = self.port_dict[lport]['media_lane_count']
        media_lane_assignment_options = self.port_dict[lport]['media_lane_assignment_options']
        self.port_dict[lport]['max_media_lanes_mask'] = self.port_dict[lport]['max_host_lanes_mask']
        self.port_dict[lport]['media_lanes_mask'] = self.get_cmis_media_lanes_mask(api,
                                                        appl, lport, subport)
        if self.port_dict[lport]['media_lanes_mask'] <= 0:
            self.log_error("{}: Invalid media lane mask received - media_lane_count {} "
                            "media_lane_assignment_options {} subport {}"
                            " appl {}!".format(lport, media_lane_count, media_lane_assignment_options, subport, appl))
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)
            return False
        media_lanes_mask = self.port_dict[lport]['media_lanes_mask']
        self.log_notice("{}: Setting media_lanemask=0x{:x}".format(lport, media_lanes_mask))

        if self.is_decommission_required(api, lport):
            self.set_decomm_pending(lport)

        if self.is_decomm_lead_lport(lport):
            # Set all the DP lanes AppSel to unused(0) when non default app code needs to be configured
            self.port_dict[lport]['appl'] = appl = 0
            self.port_dict[lport]['host_lanes_mask'] = self.port_dict[lport]['max_host_lanes_mask']
            self.port_dict[lport]['media_lanes_mask'] = self.port_dict[lport]['max_media_lanes_mask']
            self.log_notice("{}: DECOMMISSION: setting appl={} and "
                            "host_lanes_mask={:#x},media_lanes_mask={:#x}".format(lport, appl, self.port_dict[lport]['max_host_lanes_mask'], self.port_dict[lport]['max_media_lanes_mask']))
            # Skip rest of the deinit/pre-init when this is the lead logical port for decommission
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_DP_DEINIT)
            return False
        elif self.is_decomm_pending(lport):
            if self.is_decomm_failed(lport):
                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)
                decomm_status_str = "failed"
            else:
                decomm_status_str = "waiting for completion"
            self.log_notice("{}: DECOMMISSION: decommission has already started for this physical port, "
                            "{}".format(lport, decomm_status_str))
            return False

        if self.port_dict[lport]['host_tx_ready'] != 'true' or \
                self.port_dict[lport]['admin_status'] != 'up':
            if self._is_fast_restore(lport) and self.check_datapath_state(api, host_lanes_mask, ['DataPathActivated']):
                self.log_notice("{} Skip datapath re-init in fast-reboot".format(lport))
            else:
                self._end_discovery(lport)
                self.log_notice("{} DEINIT datapath".format(lport))
                self._write(lport, api.set_datapath_deinit, host_lanes_mask)
                self.log_notice("{} Forcing Tx laser OFF".format(lport))
                # Force DataPath re-init
                self._write(lport, api.tx_disable_channel, media_lanes_mask, True)
                self.port_dict[lport]['forced_tx_disabled'] = True
                txoff_duration = self.get_cmis_dp_tx_turnoff_duration_secs(api)
                self.port_dict[lport]['txoff_duration'] = txoff_duration
                self.log_notice("{}: Tx turn off duration {} secs".format(lport, txoff_duration))
                self.update_cmis_state_expiration_time(lport, txoff_duration)
                self.post_port_active_apsel_to_db(api, lport, host_lanes_mask, reset_apsel=True)
            self.post_port_info_after_power_up_to_db(api, lport)
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_READY)
            return False
        # Arm timer for CMIS_STATE_DP_PRE_INIT_CHECK state
        if self.port_dict[lport].get('forced_tx_disabled', False):
            txoff_duration = self.port_dict[lport].get('txoff_duration', 0)
            self.update_cmis_state_expiration_time(lport, txoff_duration)
        self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_DP_PRE_INIT_CHECK)
        return True

    def handle_cmis_dp_pre_init_check_state(self, lport):
        """
        Handle the CMIS_STATE_DP_PRE_INIT_CHECK state for a logical port.

        Args:
            lport: Logical port name

        Returns:
            Boolean: True if state machine should continue to next state,
                     False if processing should stop (return from caller)
        """
        port_info = self.port_dict[lport]
        api = port_info.get('api')
        host_lanes_mask = port_info.get('host_lanes_mask', 0)
        appl = port_info.get('appl', 0)
        expired = port_info.get('cmis_expired')
        retries = port_info.get('cmis_retries', 0)

        if self.port_dict[lport].get('forced_tx_disabled', False):
            # Ensure that Tx is OFF
            # Transceiver will remain in DataPathDeactivated state while it is in Low Power Mode (even if Tx is disabled)
            # Transceiver will enter DataPathInitialized state if Tx was disabled after CMIS initialization was completed
            if not self.check_datapath_state(api, host_lanes_mask, ['DataPathDeactivated', 'DataPathInitialized']):
                if self.is_timer_expired(expired):
                    self.log_notice("{}: timeout for 'DataPathDeactivated/DataPathInitialized'".format(lport))
                    self.force_cmis_reinit(lport, retries + 1)
                return False
            self.port_dict[lport]['forced_tx_disabled'] = False
            self.log_notice("{}: Tx laser is successfully turned OFF".format(lport))

        # Configure the target output power if ZR module
        if api.is_coherent_module():
            tx_power = self.port_dict[lport]['tx_power']
            # Prevent configuring same tx power multiple times
            if 0 != tx_power and tx_power != api.get_tx_config_power():
                if 1 != self.configure_tx_output_power(api, lport, tx_power):
                    self.log_error("{} failed to configure Tx power = {}".format(lport, tx_power))
                else:
                    self.log_notice("{} Successfully configured Tx power = {}".format(lport, tx_power))

        # A duplicate PORT or TRANSCEIVER_INFO SET restarts the check. Recheck
        # an adopted default only for the same configuration. Once we take
        # control, a SET must not turn a retry into a fresh discovery.
        config = (port_info.get('pport'), port_info.get('lanes'), port_info.get('speed'),
                  port_info.get('subport'), appl, host_lanes_mask, port_info.get('media_lanes_mask'))
        status = self.get_active_config_status(api, appl, host_lanes_mask)
        fast_restore = self._is_fast_restore(lport)
        reason = None
        if status == 'ConfigUndefined':
            if not self._boot_id:
                reason = "boot ID unavailable"
            elif retries or port_info.get('discovery_config', config) != config:
                reason = "not initial discovery of the same datapath"
            elif not (fast_restore or self._matches_startup_module(lport)):
                reason = "startup module identity unavailable or changed"
            else:
                restoring = self.is_warm_restart_for_lport(lport) or fast_restore
                reason = self._default_datapath_rejection(lport, restoring)
        elif status != 'ConfigSuccess':
            reason = status or "selected lanes do not confirm the desired active application and configuration status"

        # For ZR module, Datapath needs to be re-initialized on new channel selection
        if api.is_coherent_module():
            freq = self.port_dict[lport]['laser_freq']
            # If user requested frequency is NOT the same as configured on the module
            # force datapath re-initialization
            if 0 != freq and freq != api.get_laser_config_freq():
                if self.validate_frequency_and_grid(api, lport, freq):
                    reason = reason or "configured laser frequency does not match"
                else:
                    # clear setting of invalid frequency config
                    self.port_dict[lport]['laser_freq'] = 0

        # Module precoding is applied at AP_CONF whenever the datapath is initialized. If the application
        # is already active (e.g. first rollout or a JSON change), re-initialize when the module value differs.
        # A warm upgrade can change precoding. Defer only while restoring a startup module on fast reboot.
        if (reason is None and not fast_restore
                and self.is_module_precoding_update_required(lport)):
            reason = "module precoding update required"

        adopted = status == 'ConfigUndefined' and reason is None
        self._end_discovery(lport)
        if reason is None:
            # No application updates
            # As part of xcvrd restart, the TRANSCEIVER_INFO table is deleted and
            # created with default value of 'N/A' for all the active apsel fields.
            # The below (post_port_active_apsel_to_db) will ensure that the
            # active apsel fields are updated correctly in the DB since
            # the CMIS state remains unchanged during xcvrd restart
            self.post_port_active_apsel_to_db(api, lport, host_lanes_mask)
            self.post_port_info_after_power_up_to_db(api, lport)
            if adopted and not self._matches_startup_module(lport):
                reason = "cannot revalidate startup module identity"
            else:
                if self.update_port_transceiver_status_table_sw_cmis_state(
                        lport, CMIS_STATE_READY, default_adopted=adopted):
                    if adopted:
                        port_info['discovery_config'] = config
                        self.log_notice("{}: keeping active CMIS default datapath".format(lport))
                    self.log_notice("{}: no CMIS application update required...READY".format(lport))
                return False
        self.log_notice("{}: force Datapath reinit: {}".format(lport, reason))
        self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_DP_DEINIT)
        # A removal queued during final validation must run before any hardware write.
        return not adopted

    def handle_cmis_dp_deinit_state(self, lport):
        """
        Handle the CMIS_STATE_DP_DEINIT state for a logical port.

        Args:
            lport: Logical port name

        Returns:
            Boolean: True if state machine should continue to next state,
                     False if processing should stop (return from caller)
        """
        port_info = self.port_dict[lport]
        api = port_info.get('api')
        retries = port_info.get('cmis_retries', 0)
        deinit_host_lanes_mask = port_info.get('host_lanes_mask', 0)
        disable_media_lanes_mask = port_info['media_lanes_mask']
        # Deinit and disable all lanes if we are in ModuleLowPwr to avoid unintentional
        # initialization of other datapaths during transition to ModuleReady
        if self.check_module_state(api, ['ModuleLowPwr']):
            self.log_notice("{}: ModuleLowPwr detected, set datapath deinit and disable Tx output for all lanes".format(lport))
            self._end_startup_module(port_info.get('index'), lport)
            deinit_host_lanes_mask = self.port_dict[lport]['max_host_lanes_mask']
            disable_media_lanes_mask = self.port_dict[lport]['max_media_lanes_mask']

        # D.2.2 Software Deinitialization
        self._write(lport, api.set_datapath_deinit, deinit_host_lanes_mask)

        # D.1.3 Software Configuration and Initialization
        if not self._write(lport, api.tx_disable_channel, disable_media_lanes_mask, True):
            self.log_notice("{}: unable to turn off tx power with host_lanes_mask {} media_lanes_mask {}".format(lport, deinit_host_lanes_mask, disable_media_lanes_mask))
            self.port_dict[lport]['cmis_retries'] = retries + 1
            return False

        # Sets module to high power mode and doesn't impact datapath if module is already in high power mode
        self._write(lport, api.set_lpmode, False, wait_state_change=False)
        self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_AP_CONF)
        dpDeinitDuration = self.get_cmis_dp_deinit_duration_secs(api)
        modulePwrUpDuration = self.get_cmis_module_power_up_duration_secs(api)
        self.log_notice("{}: DpDeinit duration {} secs, modulePwrUp duration {} secs".format(lport, dpDeinitDuration, modulePwrUpDuration))
        self.update_cmis_state_expiration_time(lport, max(modulePwrUpDuration, dpDeinitDuration))
        return True

    def process_cmis_state_machine(self, lport):
        port_info = self.port_dict[lport]
        state = common.get_cmis_state_from_state_db(lport, self.xcvr_table_helper.get_status_sw_tbl(self.get_asic_id(lport)))
        speed = port_info.get('speed')
        api = port_info.get('api')
        host_lane_count = port_info.get('host_lane_count')
        subport = port_info.get('subport')
        pport = port_info.get('pport')
        sfp = port_info.get('sfp')

        # CMIS expiration and retries
        #
        # A retry should always start over at INSETRTED state, while the
        # expiration will reset the state to INSETRTED and advance the
        # retry counter
        expired = self.port_dict[lport].get('cmis_expired')
        retries = self.port_dict[lport].get('cmis_retries', 0)
        host_lanes_mask = self.port_dict[lport].get('host_lanes_mask', 0)
        appl = self.port_dict[lport].get('appl', 0)
        # appl can be 0 if this lport is in decommission state machine, which should not be considered as failed case.
        if state != CMIS_STATE_INSERTED and not self.is_decomm_lead_lport(lport) and (host_lanes_mask <= 0 or appl < 1):
            self.log_error("{}: Unexpected value for host_lanes_mask {} or appl {} in "
                            "{} state".format(lport, host_lanes_mask, appl, state))
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)
            return

        self.log_notice("{}: {}G, lanemask=0x{:x}, CMIS state={}{}, Module state={}, DP state={}, appl {} host_lane_count {} "
                        "retries={}".format(lport, int(speed/1000), host_lanes_mask, state,
                        "(decommission" + ("*" if self.is_decomm_lead_lport(lport) else "") + ")"
                            if self.is_decomm_pending(lport) else "",
                        api.get_module_state(), api.get_datapath_state(), appl, host_lane_count, retries))
        if retries > self.CMIS_MAX_RETRIES:
            self.log_error("{}: FAILED".format(lport))
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)
            return

        try:
            # CMIS state transitions
            if state == CMIS_STATE_INSERTED:
                if not self.handle_cmis_inserted_state(lport):
                    return
            if state == CMIS_STATE_DP_PRE_INIT_CHECK:
                if not self.handle_cmis_dp_pre_init_check_state(lport):
                    return
            elif state == CMIS_STATE_DP_DEINIT:
                if not self.handle_cmis_dp_deinit_state(lport):
                    return
            elif state == CMIS_STATE_AP_CONF:
                # Explicit control bit to apply custom Host SI settings.
                # It will be set to 1 and applied via set_application if
                # custom SI settings is applicable
                ec = 0

                # TODO: Use fine grained time when the CMIS memory map is available
                if not self.check_module_state(api, ['ModuleReady']):
                    if self.is_timer_expired(expired):
                        self.log_notice("{}: timeout for 'ModuleReady'".format(lport))
                        self.force_cmis_reinit(lport, retries + 1)
                    return

                if not self.check_datapath_state(api, host_lanes_mask, ['DataPathDeactivated']):
                    if self.is_timer_expired(expired):
                        self.log_notice("{}: timeout for 'DataPathDeactivated state'".format(lport))
                        self.force_cmis_reinit(lport, retries + 1)
                    return

                # Skip rest if it's in decommission state machine
                if not self.is_decomm_pending(lport):
                    if api.is_coherent_module():
                        # For ZR module, configure the laser frequency when Datapath is in Deactivated state
                        freq = self.port_dict[lport]['laser_freq']
                        if 0 != freq:
                            if 1 != self.configure_laser_frequency(api, lport, freq):
                                self.log_error("{} failed to configure laser frequency {} GHz".format(lport, freq))
                            else:
                                self.log_notice("{} configured laser frequency {} GHz".format(lport, freq))

                    if optics_si_parser.optics_si_load_failed():
                        # Applying without the profile would treat it as empty.
                        self.log_error("{}: optics SI settings failed to load, not applying "
                                       "application".format(lport))
                        self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)
                        return
                    # Stage custom SI settings
                    if optics_si_parser.optics_si_present():
                        optics_si_dict = {}
                        # Apply module SI settings if applicable
                        lane_speed = int(speed/1000)//host_lane_count
                        optics_si_dict = optics_si_parser.fetch_optics_si_setting(pport, lane_speed, sfp)
                        # ModulePrecoding is a module-wide control, written directly rather than staged
                        optics_si_dict, module_precoding, precoding_error = \
                            optics_si_parser.split_module_precoding(optics_si_dict)
                        if precoding_error:
                            self.log_error("{}: {}".format(lport, precoding_error))

                        self.log_debug("Read SI parameters for port {} from optics_si_settings.json vendor file:".format(lport))
                        for key, sub_dict in optics_si_dict.items():
                            self.log_debug("{}".format(key))
                            for sub_key, value in sub_dict.items():
                                self.log_debug("{}: {}".format(sub_key, str(value)))

                        if optics_si_dict:
                            self.log_notice("{}: Apply Optics SI found for Vendor: {}  PN: {} lane speed: {}G".
                                            format(lport, api.get_manufacturer(), api.get_model(), lane_speed))
                            if not self._write(lport, api.stage_custom_si_settings, host_lanes_mask, optics_si_dict):
                                self.log_notice("{}: unable to stage custom SI settings ".format(lport))
                                self.force_cmis_reinit(lport, retries + 1)
                                return

                            # Set Explicit control bit to apply Custom Host SI settings
                            ec = 1

                        if module_precoding:
                            if not self._api_supports_module_precoding(api):
                                self.log_notice("{}: module precoding {} configured but not supported "
                                                "by the xcvr API".format(lport, module_precoding))
                            elif not self._write(lport, api.set_module_precoding, module_precoding):
                                self.log_error("{}: failed to apply module precoding {}".format(
                                    lport, module_precoding))
                                self.force_cmis_reinit(lport, retries + 1)
                                return
                            else:
                                self.log_notice("{}: applied module precoding settings {}".format(
                                    lport, module_precoding))

                # D.1.3 Software Configuration and Initialization
                # After a host Apply, only ConfigSuccess can confirm the datapath.
                self._end_discovery(lport)
                self._write(lport, api.set_application, host_lanes_mask, appl, ec)
                if not self._write(lport, api.scs_apply_datapath_init, host_lanes_mask):
                    self.log_notice("{}: unable to set application and stage DP init".format(lport))
                    self.force_cmis_reinit(lport, retries + 1)
                    return

                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_DP_INIT)
            elif state == CMIS_STATE_DP_INIT:
                if not self.check_config_error(api, host_lanes_mask, ['ConfigSuccess']):
                    if self.is_timer_expired(expired):
                        self.log_notice("{}: timeout for 'ConfigSuccess', current ConfigStatus: "
                                        "{}".format(lport, list(api.get_config_datapath_hostlane_status().values())))
                        if self.is_decomm_pending(lport):
                            self.log_notice("{}: DECOMMISSION: failed for physical port {}".format(
                                                lport, self.port_dict[lport]['index']))
                            self.clear_decomm_pending(lport)
                        self.force_cmis_reinit(lport, retries + 1)
                    return

                # Clear decommission status and invoke CMIS reinit so that normal CMIS initialization can begin
                if self.is_decomm_pending(lport):
                    self.log_notice("{}: DECOMMISSION: done for physical port {}".format(
                                        lport, self.port_dict[lport]['index']))
                    self.clear_decomm_pending(lport)
                    self.force_cmis_reinit(lport)
                    return

                if hasattr(api, 'get_cmis_rev'):
                    # Check datapath init pending on module that supports CMIS 5.x
                    majorRev = int(api.get_cmis_rev().split('.')[0])
                    if majorRev >= 5 and not self.check_datapath_init_pending(api, host_lanes_mask):
                        self.log_notice("{}: datapath init not pending".format(lport))
                        self.force_cmis_reinit(lport, retries + 1)
                        return

                # Ensure the Datapath is NOT Activated unless the host Tx siganl is good.
                # NOTE: Some CMIS compliant modules may have 'auto-squelch' feature where
                # the module won't take datapaths to Activated state if host tries to enable
                # the datapaths while there is no good Tx signal from the host-side.
                if self.port_dict[lport]['admin_status'] != 'up' or \
                        self.port_dict[lport]['host_tx_ready'] != 'true':
                    self.log_notice("{} waiting for host tx ready...".format(lport))
                    return

                # D.1.3 Software Configuration and Initialization
                self._write(lport, api.set_datapath_init, host_lanes_mask)
                dpInitDuration = self.get_cmis_dp_init_duration_secs(api)
                self.log_notice("{}: DpInit duration {} secs".format(lport, dpInitDuration))
                self.update_cmis_state_expiration_time(lport, dpInitDuration)
                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_DP_TXON)
            elif state == CMIS_STATE_DP_TXON:
                if not self.check_datapath_state(api, host_lanes_mask, ['DataPathInitialized']):
                    if self.is_timer_expired(expired):
                        self.log_notice("{}: timeout for 'DataPathInitialized'".format(lport))
                        self.force_cmis_reinit(lport, retries + 1)
                    return

                # Turn ON the laser
                media_lanes_mask = self.port_dict[lport]['media_lanes_mask']
                self._write(lport, api.tx_disable_channel, media_lanes_mask, False)
                self.log_notice("{}: Turning ON tx power".format(lport))

                # Arm timer for DP_ACTIVATE state using max(dpInitDuration, dpTxTurnOnDuration)
                # for backward compatibility with older modules that may not properly
                # populate DPTxTurnOnDuration and break with new sonic
                dpInitDuration = self.get_cmis_dp_init_duration_secs(api)
                dpTxTurnOnDuration = self.get_cmis_dp_tx_turnon_duration_secs(api)
                dpActivateDuration = max(dpInitDuration, dpTxTurnOnDuration)
                self.log_notice("{}: DpActivate duration {} secs, DpTxTurnOn duration {} secs".format(
                    lport, dpActivateDuration, dpTxTurnOnDuration))
                self.update_cmis_state_expiration_time(lport, dpActivateDuration)
                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_DP_ACTIVATE)
            elif state == CMIS_STATE_DP_ACTIVATE:
                if not self.check_datapath_state(api, host_lanes_mask, ['DataPathActivated']):
                    if self.is_timer_expired(expired):
                        self.log_notice("{}: timeout for 'DataPathActivated'".format(lport))
                        self.force_cmis_reinit(lport, retries + 1)
                    return

                self.post_port_info_after_power_up_to_db(api, lport)
                self.log_notice("{}: READY".format(lport))
                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_READY)
                self.post_port_active_apsel_to_db(api, lport, host_lanes_mask)

        except ModuleLifetimeEnded:
            # The queued presence event moves the port to REMOVED or restarts it.
            return
        except Exception as e:
            self.log_error("{}: internal errors due to {}".format(lport, e))
            common.log_exception_traceback()
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)

    def process_single_lport(self, lport, info):
        state = common.get_cmis_state_from_state_db(lport, self.xcvr_table_helper.get_status_sw_tbl(self.get_asic_id(lport)))
        if state in CMIS_TERMINAL_STATES or state == CMIS_STATE_UNKNOWN:
            if state != CMIS_STATE_READY:
                self.port_dict[lport]['appl'] = 0
                self.port_dict[lport]['host_lanes_mask'] = 0
            return

        # Handle the case when Xcvrd was NOT running when 'host_tx_ready' or 'admin_status'
        # was updated or this is the first run so reconcile the above two attributes
        if 'host_tx_ready' not in self.port_dict[lport]:
            self.port_dict[lport]['host_tx_ready'] = self.get_host_tx_status(lport)

        if 'admin_status' not in self.port_dict[lport]:
            self.port_dict[lport]['admin_status'] = self.get_port_admin_status(lport)

        pport = int(info.get('index', "-1"))
        speed = int(info.get('speed', "0"))
        lanes = info.get('lanes', "").strip()
        subport = info.get('subport', 0)
        if pport < 0 or speed == 0 or len(lanes) < 1 or subport < 0:
            return

        if pport not in self.port_obj_dict:
            return

        host_lane_count = self.get_host_lane_count(lport, lanes)

        # double-check the HW presence before moving forward
        sfp = self.port_obj_dict[pport]
        present = sfp.get_presence()
        if present is not True:
            self._end_startup_module(pport, lport)
            with self._adoption_lock:
                self._record_absences((pport,))
        if not present or pport in self._lifetime_ends:
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_REMOVED)
            return
        try:
            # Skip if XcvrApi is not supported
            api = sfp.get_xcvr_api()
            deadline = self.port_dict[lport].pop('api_deadline', None)
            if api is None:
                if deadline is not None and time.monotonic() < deadline:
                    self.port_dict[lport]['api_deadline'] = deadline
                    return
                self.log_error("{}: skipping CMIS state machine since no xcvr api!!!".format(lport))
                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_READY)
                return

            # Skip if it's not a paged memory device
            if api.is_flat_memory():
                self.log_notice("{}: skipping CMIS state machine for flat memory xcvr".format(lport))
                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_READY)
                return

            # Skip if it's not a CMIS module
            type = api.get_module_type_abbreviation()
            if (type is None) or (type not in self.CMIS_MODULE_TYPES):
                self.log_notice("{}: skipping CMIS state machine for non-CMIS module with type {}".format(lport, type))
                self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_READY)
                return

            if api.is_coherent_module():
                if 'tx_power' not in self.port_dict[lport]:
                    self.port_dict[lport]['tx_power'] = self.get_configured_tx_power_from_db(lport)
                if 'laser_freq' not in self.port_dict[lport]:
                    self.port_dict[lport]['laser_freq'] = self.get_configured_laser_freq_from_db(lport)

            # Store port information in port_dict for use by process_cmis_state_machine
            self.port_dict[lport]['pport'] = pport
            self.port_dict[lport]['speed'] = speed
            self.port_dict[lport]['subport'] = subport
            self.port_dict[lport]['host_lane_count'] = host_lane_count
            self.port_dict[lport]['api'] = api
            self.port_dict[lport]['sfp'] = sfp
        except AttributeError:
            # Skip if these essential routines are not available
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_READY)
            return
        except Exception as e:
            self.log_error("{}: Exception in xcvr api: {}".format(lport, e))
            common.log_exception_traceback()
            self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_FAILED)
            return

        self.process_cmis_state_machine(lport)

    def task_worker(self):
        # APPL_DB for CONFIG updates, and STATE_DB for insertion/removal
        port_change_observer = PortChangeObserver(self.namespaces, helper_logger,
                                                  self.task_stopping_event,
                                                  self.on_port_update_event)

        while not self.task_stopping_event.is_set():
            # Handle port change event from main thread
            port_change_observer.handle_port_update_event()
            self._handle_physical_presence_events()

            # Cache gearbox line lanes dictionary once per iteration over all ports
            self._gearbox_lanes_dict = self.xcvr_table_helper.get_gearbox_line_lanes_dict()

            for lport, info in self.port_dict.items():
                if self.task_stopping_event.is_set():
                    break

                if lport not in self.port_dict:
                    continue

                self.process_single_lport(lport, info)

        self.log_notice("Stopped")

    def run(self):
        if not self.port_obj_dict:
            self.log_notice("No SFP objects are available, stopping...")
            return

        if self.skip_cmis_mgr:
            self.log_notice("Skipping CMIS Task Manager")
            return

        try:

            for lport in self.port_dict.keys():
                if self.port_dict[lport].get('index') in self.port_obj_dict:
                    self.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_UNKNOWN)

            self.log_notice("Waiting for PortConfigDone...")
            for namespace in self.namespaces:
                self.wait_for_port_config_done(namespace)

            self.task_worker()
        except Exception as e:
            helper_logger.log_error("Exception occured at {} thread due to {}".format(threading.current_thread().name, repr(e)))
            common.log_exception_traceback()
            self.exc = e
            self.main_thread_stop_event.set()

    def join(self):
        self.task_stopping_event.set()
        if not self.skip_cmis_mgr:
            threading.Thread.join(self)
            if self.exc:
                raise self.exc
