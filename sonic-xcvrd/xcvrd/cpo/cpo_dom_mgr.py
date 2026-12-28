#!/usr/bin/env python3

import datetime

try:
    from swsscommon import swsscommon
    from ..dom.dom_mgr import DomInfoUpdateTask, DomThermalInfoUpdateTask, PORT_UPDATE_EVENT_SELECT_TIMEOUT_FAST_MSECS
    from ..xcvrd_utilities import common
    from ..xcvrd_utilities import port_event_helper
    from .db_utils import CPODOMDBUtils, CPOVDMDBUtils, CPOVDMUtils
    from .xcvr_table_helper import CpoXcvrTableHelper
except ImportError as e:
    raise ImportError(str(e) + " - required module not found")


class CpoDomInfoUpdateTask(DomInfoUpdateTask):
    name = "CpoDomInfoUpdateTask"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.pass_processed_pports = frozenset()

    def create_xcvr_table_helper(self, namespaces) -> CpoXcvrTableHelper:
        return CpoXcvrTableHelper(namespaces)

    def create_dom_db_utils(self, port_obj_dict, port_mapping, xcvr_table_helper,
                            task_stopping_event, logger) -> CPODOMDBUtils:
        return CPODOMDBUtils(port_obj_dict, port_mapping, xcvr_table_helper, task_stopping_event, logger)

    def create_vdm_utils(self, port_obj_dict, logger) -> CPOVDMUtils:
        return CPOVDMUtils(port_obj_dict, logger)

    def create_vdm_db_utils(self, port_obj_dict, port_mapping, xcvr_table_helper,
                            task_stopping_event, logger) -> CPOVDMDBUtils:
        return CPOVDMDBUtils(port_obj_dict, port_mapping, xcvr_table_helper, task_stopping_event, logger)

    def _read_non_banked_oe_data(self, oe_api):
        """Read the module-scope (non-banked) OE diagnostic data, grouped by category."""
        return {
            'firmware_info': oe_api.get_transceiver_info_firmware_versions(),
            'dom': oe_api.get_non_banked_transceiver_dom_real_value(),
            'dom_flags': oe_api.get_non_banked_transceiver_dom_flags(),
            'status': oe_api.get_non_banked_transceiver_status(),
            'status_flags': oe_api.get_non_banked_transceiver_status_flags(),
        }

    def _read_banked_oe_data(self, oe_api):
        """Read the lane-scope (banked) OE diagnostic data, grouped by category."""
        return {
            'dom': oe_api.get_banked_transceiver_dom_real_value(),
            'dom_flags': oe_api.get_banked_transceiver_dom_flags(),
            'status': oe_api.get_banked_transceiver_status(),
            'status_flags': oe_api.get_banked_transceiver_status_flags(),
        }

    def _read_non_banked_elsfp_data(self, elsfp_api):
        """Read the module-scope (non-banked) ELSFP diagnostic data, grouped by category."""
        return {
            'firmware_info': elsfp_api.get_elsfp_info_firmware_versions(),
            'dom': elsfp_api.get_non_banked_elsfp_dom_real_value(),
            'dom_flags': elsfp_api.get_non_banked_elsfp_dom_flags(),
            'status': elsfp_api.get_non_banked_elsfp_status(),
            'status_flags': elsfp_api.get_non_banked_elsfp_status_flags(),
        }

    def _read_banked_elsfp_data(self, elsfp_api):
        """Read the lane-scope (banked) ELSFP diagnostic data, grouped by category.

        The lane fault and warning flags are clear-on-read and also decide which
        lane fault and warning codes the status reports, so they are read once
        and the same snapshot is handed to the status read. If the flag read
        fails, the status reports the codes as they are.
        """
        status_flags = elsfp_api.get_banked_elsfp_status_flags()
        return {
            'dom': elsfp_api.get_banked_elsfp_dom_real_value(),
            'dom_flags': elsfp_api.get_banked_elsfp_dom_flags(),
            'status': elsfp_api.get_banked_elsfp_status(status_flags=status_flags),
            'status_flags': status_flags,
        }

    def _merge_banked_and_non_banked(self, logical_port_name, log_context, non_banked, banked):
        if non_banked is None or banked is None:
            self.log_warning("Failed to read {} for port {}, skipping publish".format(log_context, logical_port_name))
            return None
        return {**non_banked, **banked}

    def _publish_values(self, logical_port_name, table, log_context, non_banked, banked):
        values = self._merge_banked_and_non_banked(logical_port_name, log_context, non_banked, banked)
        if values is not None:
            self.dom_db_utils.post_diagnostic_values_from_dict_to_db(logical_port_name, table, values)

    def _publish_flags(self, logical_port_name, flag_tables, log_context, non_banked, banked):
        flags = self._merge_banked_and_non_banked(logical_port_name, log_context, non_banked, banked)
        if flags is not None:
            self.dom_db_utils.post_flag_values_from_dict_to_db(logical_port_name, flags, flag_tables, log_context)

    def _publish_firmware_info(self, physical_port, logical_port_name, table, log_context, firmware_info):
        if firmware_info is None:
            self.log_warning("Failed to read {} for port {}, skipping publish".format(log_context, logical_port_name))
            return
        fvs = swsscommon.FieldValuePairs([(k, str(v)) for k, v in firmware_info.items()])
        for lport in self.port_mapping.get_physical_to_logical(physical_port):
            table.set(lport, fvs)

    def collect_and_publish_data(self, port_change_observer):
        # Module-scope (non-banked) data read so far in this polling pass, keyed
        # by the first physical port of the corresponding device sharing group
        oe_module_data = {}
        elsfp_module_data = {}
        oe_bank_data = {}
        elsfp_bank_data = {}
        self.pass_processed_pports = set()

        for physical_port in sorted(self.port_obj_dict):
            self.check_port_update(port_change_observer, PORT_UPDATE_EVENT_SELECT_TIMEOUT_FAST_MSECS)
            self.pass_processed_pports.add(physical_port)

            if self.task_stopping_event.is_set():
                self.log_notice("Stop event generated during CPO DOM monitoring loop")
                break

            port_info = self._validate_and_resolve_port(physical_port)
            if port_info is None:
                continue
            cpo_obj, logical_port_name, asic_index = port_info

            try:
                self._collect_and_publish_oe_data(physical_port, cpo_obj, logical_port_name, asic_index,
                                                  oe_module_data, oe_bank_data)
            except (KeyError, TypeError) as e:
                self.log_warning("Got exception {} while processing OE DOM data for port {}, ignored".format(repr(e), logical_port_name))
            try:
                self._collect_and_publish_elsfp_data(physical_port, cpo_obj, logical_port_name, asic_index,
                                                     elsfp_module_data, elsfp_bank_data)
            except (KeyError, TypeError) as e:
                self.log_warning("Got exception {} while processing ELSFP DOM data for port {}, ignored".format(repr(e), logical_port_name))

            # The OE and the ELSFP share one VDM block (joint mode), banked like the
            # OE lanes, so it is read through this port's bank-bound OE API.
            self.publish_vdm_data(physical_port, logical_port_name, asic_index)

        self.pass_processed_pports = frozenset()

    def check_port_update(self, port_change_observer, timeout):
        port_change_observer.handle_port_update_event(timeout)

        for device_key in list(self.link_change_affected_ports.keys()):
            if self.task_stopping_event.is_set():
                self.log_notice("Stop event generated during CPO DOM link change event processing")
                break
            if self.link_change_affected_ports[device_key] > datetime.datetime.now():
                continue
            if self._is_device_mid_pass(device_key):
                continue
            self.log_notice(f"Updating port db diagnostics post link change for {device_key}")
            self.update_port_db_diagnostics_on_link_change(device_key)
            del self.link_change_affected_ports[device_key]

    def _is_device_mid_pass(self, device_key):
        device_pports = common.get_cpo_device_pports(*device_key)
        processed = device_pports & self.pass_processed_pports
        return bool(processed) and processed != device_pports

    def _collect_and_publish_oe_data(self, physical_port, cpo_obj, logical_port_name, asic_index,
                                     oe_module_data, oe_bank_data):
        """Read this port's OE data and publish it to the OE tables.

        oe_module_data caches the module-scope snapshot of each OE for the
        current polling pass, keyed by the OE's first physical port.
        """
        try:
            oe_api = cpo_obj.oe.get_api()
        except ValueError as e:
            # get_api() lazily constructs the API and raises ValueError for an
            # unrecognised OE ID; skip the OE rather than stop DOM polling for
            # every other port.
            self.log_warning("Got exception {} while getting OE API for port {}, ignored".format(repr(e), logical_port_name))
            return

        # Module-scope (non-banked) OE data: read ONCE per OE. Non-banked
        # registers are bank-independent, so the first sibling pport
        # processed in this pass reads them through its own CmisApi and
        # the remaining siblings re-use the snapshot.
        oe_key = min(common.get_oe_sibling_pports(physical_port))
        if oe_key not in oe_module_data:
            oe_module_data[oe_key] = self._read_non_banked_oe_data(oe_api)
        oe_module = oe_module_data[oe_key]

        oe_bank_key = min(common.get_oe_bank_sibling_pports(physical_port))
        if oe_bank_key not in oe_bank_data:
            oe_bank_data[oe_bank_key] = self._read_banked_oe_data(oe_api)
        oe_lane_data = oe_bank_data[oe_bank_key]

        # Publish firmware info to every subport's logical interface and the
        # remaining categories to the first subport's, matching the existing
        # DomInfoUpdateTask convention for breakout groups.
        # TODO: update this logic to publish to all logical interfaces per the CPO xcvrd HLD.
        self._publish_firmware_info(physical_port, logical_port_name,
                                    self.xcvr_table_helper.get_firmware_info_tbl(asic_index),
                                    "Firmware info", oe_module['firmware_info'])
        self._publish_values(logical_port_name, self.xcvr_table_helper.get_dom_tbl(asic_index),
                             "DOM", oe_module['dom'], oe_lane_data['dom'])
        self._publish_flags(logical_port_name, self.xcvr_table_helper.get_dom_flag_tables(asic_index),
                            "DOM flags", oe_module['dom_flags'], oe_lane_data['dom_flags'])
        self._publish_values(logical_port_name, self.xcvr_table_helper.get_status_tbl(asic_index),
                             "Status", oe_module['status'], oe_lane_data['status'])
        self._publish_flags(logical_port_name, self.xcvr_table_helper.get_status_flag_tables(asic_index),
                            "Status flags", oe_module['status_flags'], oe_lane_data['status_flags'])

    def _collect_and_publish_elsfp_data(self, physical_port, cpo_obj, logical_port_name, asic_index,
                                        elsfp_module_data, elsfp_bank_data):
        """Read this port's ELSFP data and publish it to the ELS tables.

        elsfp_module_data caches the module-scope snapshot of each ELSFP for
        the current polling pass, keyed by the ELSFP's first physical port.
        """
        try:
            elsfp_api = cpo_obj.elsfp.get_api()
        except ValueError as e:
            # get_api() lazily constructs the API and raises ValueError for an
            # unrecognised ELSFP ID; skip the ELSFP rather than stop DOM polling
            # for every other port.
            self.log_warning("Got exception {} while getting ELSFP API for port {}, ignored".format(repr(e), logical_port_name))
            return

        # ELSFP module-scope data: read ONCE per ELSFP for the same reason
        # as the OE.
        elsfp_key = min(common.get_elsfp_sibling_pports(physical_port))
        if elsfp_key not in elsfp_module_data:
            elsfp_module_data[elsfp_key] = self._read_non_banked_elsfp_data(elsfp_api)
        elsfp_module = elsfp_module_data[elsfp_key]

        elsfp_bank_key = min(common.get_elsfp_bank_sibling_pports(physical_port))
        if elsfp_bank_key not in elsfp_bank_data:
            elsfp_bank_data[elsfp_bank_key] = self._read_banked_elsfp_data(elsfp_api)
        elsfp_lane_data = elsfp_bank_data[elsfp_bank_key]

        self._publish_firmware_info(physical_port, logical_port_name,
                                    self.xcvr_table_helper.get_els_firmware_info_tbl(asic_index),
                                    "ELS firmware info", elsfp_module['firmware_info'])
        self._publish_values(logical_port_name, self.xcvr_table_helper.get_els_dom_tbl(asic_index),
                             "ELS DOM", elsfp_module['dom'], elsfp_lane_data['dom'])
        self._publish_flags(logical_port_name, self.xcvr_table_helper.get_els_dom_flag_tables(asic_index),
                            "ELS DOM flags", elsfp_module['dom_flags'], elsfp_lane_data['dom_flags'])
        self._publish_values(logical_port_name, self.xcvr_table_helper.get_els_status_tbl(asic_index),
                             "ELS Status", elsfp_module['status'], elsfp_lane_data['status'])
        self._publish_flags(logical_port_name, self.xcvr_table_helper.get_els_status_flag_tables(asic_index),
                            "ELS Status flags", elsfp_module['status_flags'], elsfp_lane_data['status_flags'])

    def on_port_update_event(self, port_change_event):
        """Called when a port change event is received

        A fault on a shared CPO device can flap every port it drives, and its flag
        registers are clear-on-read, so reacting on a per-port basis would leave
        all but the first port reading already-cleared registers. Instead, queue
        one read-and-publish attempt per CPO device driving the flapped port, keyed by
        (device type, device id): the device's flags are then read once and
        published for every port it drives.
        """
        if port_change_event.event_type == port_event_helper.PortChangeEvent.PORT_SET and \
                port_change_event.db_name == 'APPL_DB':
            for device_type in (common.CPO_DEVICE_TYPE_OE, common.CPO_DEVICE_TYPE_ELSFP):
                for device_id in common.get_cpo_devices_of_pport(port_change_event.port_index, device_type):
                    self.link_change_affected_ports[(device_type, device_id)] = (
                                    datetime.datetime.now() +
                                    datetime.timedelta(seconds=self.DIAG_DB_UPDATE_TIME_AFTER_LINK_CHANGE))

    def update_port_db_diagnostics_on_link_change(self, device_key):
        """Read and publish the latched flag families of one CPO device.

        Unlike the base class, link_change_affected_ports entries are keyed by
        (device type, device id) rather than physical port (see
        on_port_update_event), so each handler reads only its own device's
        registers and publishes only its own flag tables.
        """
        if self.task_stopping_event.is_set():
            return

        device_type, device_id = device_key
        if device_type == common.CPO_DEVICE_TYPE_OE:
            self._publish_oe_flags_for_device(device_id)
        elif device_type == common.CPO_DEVICE_TYPE_ELSFP:
            self._publish_elsfp_flags_for_device(device_id)

    def _publish_oe_flags_for_device(self, device_id):
        """Read the OE's latched flags and publish them for every port it drives.

        Module-scope flags are clear-on-read for the whole device, so they are
        read once, through the first pollable member port's API, and the snapshot
        is published for every member.
        """
        oe_module_flags = None
        oe_bank_flags = {}
        for physical_port in sorted(common.get_cpo_device_pports(common.CPO_DEVICE_TYPE_OE, device_id)):
            port_info = self._validate_and_resolve_port(physical_port)
            if port_info is None:
                continue
            cpo_obj, logical_port_name, asic_index = port_info

            try:
                oe_api = cpo_obj.oe.get_api()
            except ValueError as e:
                # get_api() raises ValueError for an unrecognised OE ID; skip the port
                self.log_warning("Got exception {} while getting OE API of {} for port {}, ignored".format(repr(e), device_id, logical_port_name))
                continue

            try:
                if oe_module_flags is None:
                    oe_module_flags = {
                        'dom_flags': oe_api.get_non_banked_transceiver_dom_flags(),
                        'status_flags': oe_api.get_non_banked_transceiver_status_flags(),
                    }
                bank_key = min(common.get_oe_bank_sibling_pports(physical_port))
                if bank_key not in oe_bank_flags:
                    oe_bank_flags[bank_key] = {
                        'dom_flags': oe_api.get_banked_transceiver_dom_flags(),
                        'status_flags': oe_api.get_banked_transceiver_status_flags(),
                    }
                self._publish_flags(logical_port_name, self.xcvr_table_helper.get_dom_flag_tables(asic_index),
                                    "DOM flags", oe_module_flags['dom_flags'],
                                    oe_bank_flags[bank_key]['dom_flags'])
                self._publish_flags(logical_port_name, self.xcvr_table_helper.get_status_flag_tables(asic_index),
                                    "Status flags", oe_module_flags['status_flags'],
                                    oe_bank_flags[bank_key]['status_flags'])
            except (KeyError, TypeError) as e:
                self.log_warning("Got exception {} while processing OE flags of {} for port {}, ignored".format(repr(e), device_id, logical_port_name))

            if self.vdm_utils.is_transceiver_vdm_supported(physical_port):
                try:
                    self.vdm_db_utils.post_port_vdm_flags_to_db(logical_port_name)
                except (KeyError, TypeError) as e:
                    self.log_warning("Got exception {} while processing VDM flags of OE {} for port {}, ignored".format(repr(e), device_id, logical_port_name))

    def _publish_elsfp_flags_for_device(self, device_id):
        """Read the ELSFP's latched flags and publish them for every port it drives.

        Module-scope flags are clear-on-read for the whole device, so they are
        read once, through the first pollable member port's API, and the snapshot
        is published for every member.

        The lane fault and warning flags read here are cleared for the next poll,
        so the status is published too, with its lane codes gated by the same
        snapshot; otherwise the code of a fault seen only here would never be
        reported.
        """
        elsfp_module_flags = None
        elsfp_bank_flags = {}
        for physical_port in sorted(common.get_cpo_device_pports(common.CPO_DEVICE_TYPE_ELSFP, device_id)):
            port_info = self._validate_and_resolve_port(physical_port)
            if port_info is None:
                continue
            cpo_obj, logical_port_name, asic_index = port_info

            try:
                elsfp_api = cpo_obj.elsfp.get_api()
            except ValueError as e:
                # get_api() raises ValueError for an unrecognised ELSFP ID; skip the port
                self.log_warning("Got exception {} while getting ELSFP API of {} for port {}, ignored".format(repr(e), device_id, logical_port_name))
                continue

            try:
                if elsfp_module_flags is None:
                    elsfp_module_flags = {
                        'dom_flags': elsfp_api.get_non_banked_elsfp_dom_flags(),
                        'status': elsfp_api.get_non_banked_elsfp_status(),
                        'status_flags': elsfp_api.get_non_banked_elsfp_status_flags(),
                    }
                bank_key = min(common.get_elsfp_bank_sibling_pports(physical_port))
                if bank_key not in elsfp_bank_flags:
                    status_flags = elsfp_api.get_banked_elsfp_status_flags()
                    elsfp_bank_flags[bank_key] = {
                        'dom_flags': elsfp_api.get_banked_elsfp_dom_flags(),
                        'status': elsfp_api.get_banked_elsfp_status(status_flags=status_flags),
                        'status_flags': status_flags,
                    }
                self._publish_flags(logical_port_name, self.xcvr_table_helper.get_els_dom_flag_tables(asic_index),
                                    "ELS DOM flags", elsfp_module_flags['dom_flags'],
                                    elsfp_bank_flags[bank_key]['dom_flags'])
                self._publish_flags(logical_port_name, self.xcvr_table_helper.get_els_status_flag_tables(asic_index),
                                    "ELS Status flags", elsfp_module_flags['status_flags'],
                                    elsfp_bank_flags[bank_key]['status_flags'])
                self._publish_values(logical_port_name, self.xcvr_table_helper.get_els_status_tbl(asic_index),
                                     "ELS Status", elsfp_module_flags['status'],
                                     elsfp_bank_flags[bank_key]['status'])
            except (KeyError, TypeError) as e:
                self.log_warning("Got exception {} while processing ELSFP flags of {} for port {}, ignored".format(repr(e), device_id, logical_port_name))


class CpoDomThermalInfoUpdateTask(DomThermalInfoUpdateTask):
    name = "CpoDomThermalInfoUpdateTask"

    def create_xcvr_table_helper(self, namespaces) -> CpoXcvrTableHelper:
        return CpoXcvrTableHelper(namespaces)

    def create_dom_db_utils(self, port_obj_dict, port_mapping, xcvr_table_helper,
                            task_stopping_event, logger) -> CPODOMDBUtils:
        return CPODOMDBUtils(port_obj_dict, port_mapping, xcvr_table_helper, task_stopping_event, logger)

    def collect_and_publish_temperature_data(self):
        # Module case temperature keyed by the first physical port sharing the device.
        # The temperature registers are device-wide (bank-independent), so the first
        # port processed in this pass reads them and the remaining ports sharing the
        # device re-use the snapshot.
        oe_temperature = {}
        elsfp_temperature = {}

        for physical_port in sorted(self.port_obj_dict):
            if self.task_stopping_event.is_set():
                self.log_notice("Stop event generated during CPO DOM thermal monitoring loop")
                break

            port_info = self._validate_and_resolve_port(physical_port)
            if port_info is None:
                continue
            cpo_obj, logical_port_name, asic_index = port_info

            self._collect_and_publish_temperature(
                "OE", cpo_obj.oe, common.get_oe_sibling_pports, oe_temperature, physical_port,
                logical_port_name, self.xcvr_table_helper.get_dom_temperature_tbl(asic_index))
            self._collect_and_publish_temperature(
                "ELSFP", cpo_obj.elsfp, common.get_elsfp_sibling_pports, elsfp_temperature, physical_port,
                logical_port_name, self.xcvr_table_helper.get_els_dom_temperature_tbl(asic_index))

    def _collect_and_publish_temperature(self, device_name, device, get_sibling_pports, temperature_cache,
                                         physical_port, logical_port_name, temperature_tbl):
        try:
            api = device.get_api()
        except ValueError as e:
            self.log_warning("Got exception {} while getting {} API for port {}, ignored".format(repr(e), device_name, logical_port_name))
            return

        try:
            device_key = min(get_sibling_pports(physical_port))
            if device_key not in temperature_cache:
                temperature_cache[device_key] = api.get_module_temperature()

            # Publish to the first subport's logical interface, matching the
            # existing DomThermalInfoUpdateTask convention for breakout groups.
            self.dom_db_utils.post_diagnostic_values_from_dict_to_db(
                logical_port_name, temperature_tbl, {'temperature': temperature_cache[device_key]})
        except (KeyError, TypeError) as e:
            self.log_warning("Got exception {} while processing {} temperature for port {}, ignored".format(repr(e), device_name, logical_port_name))
