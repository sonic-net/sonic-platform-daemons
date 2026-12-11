from collections import namedtuple

try:
    from sonic_py_common import daemon_base, logger
    from sonic_py_common import multi_asic
    from swsscommon import swsscommon
except ImportError as e:
    raise ImportError(str(e) + " - required module not found")

# The latched flag table of a data family together with its metadata tables
FlagTables = namedtuple('FlagTables', ['flag_tbl', 'change_count_tbl', 'set_time_tbl', 'clear_time_tbl'])

SYSLOG_IDENTIFIER = "xcvrd"
helper_logger = logger.Logger(SYSLOG_IDENTIFIER)

TRANSCEIVER_INFO_TABLE = 'TRANSCEIVER_INFO'
TRANSCEIVER_FIRMWARE_INFO_TABLE = 'TRANSCEIVER_FIRMWARE_INFO'
TRANSCEIVER_DOM_SENSOR_TABLE = 'TRANSCEIVER_DOM_SENSOR'
TRANSCEIVER_DOM_FLAG_TABLE = 'TRANSCEIVER_DOM_FLAG'
TRANSCEIVER_DOM_FLAG_CHANGE_COUNT_TABLE = 'TRANSCEIVER_DOM_FLAG_CHANGE_COUNT'
TRANSCEIVER_DOM_FLAG_SET_TIME_TABLE = 'TRANSCEIVER_DOM_FLAG_SET_TIME'
TRANSCEIVER_DOM_FLAG_CLEAR_TIME_TABLE = 'TRANSCEIVER_DOM_FLAG_CLEAR_TIME'
TRANSCEIVER_DOM_THRESHOLD_TABLE = 'TRANSCEIVER_DOM_THRESHOLD'
TRANSCEIVER_DOM_TEMPERATURE_TABLE = 'TRANSCEIVER_DOM_TEMPERATURE'
TRANSCEIVER_STATUS_TABLE = 'TRANSCEIVER_STATUS'
TRANSCEIVER_STATUS_FLAG_TABLE = 'TRANSCEIVER_STATUS_FLAG'
TRANSCEIVER_STATUS_FLAG_CHANGE_COUNT_TABLE = 'TRANSCEIVER_STATUS_FLAG_CHANGE_COUNT'
TRANSCEIVER_STATUS_FLAG_SET_TIME_TABLE = 'TRANSCEIVER_STATUS_FLAG_SET_TIME'
TRANSCEIVER_STATUS_FLAG_CLEAR_TIME_TABLE = 'TRANSCEIVER_STATUS_FLAG_CLEAR_TIME'
TRANSCEIVER_STATUS_SW_TABLE = 'TRANSCEIVER_STATUS_SW'
TRANSCEIVER_VDM_REAL_VALUE_TABLE = 'TRANSCEIVER_VDM_REAL_VALUE'
TRANSCEIVER_VDM_HALARM_THRESHOLD_TABLE = 'TRANSCEIVER_VDM_HALARM_THRESHOLD'
TRANSCEIVER_VDM_LALARM_THRESHOLD_TABLE = 'TRANSCEIVER_VDM_LALARM_THRESHOLD'
TRANSCEIVER_VDM_HWARN_THRESHOLD_TABLE = 'TRANSCEIVER_VDM_HWARN_THRESHOLD'
TRANSCEIVER_VDM_LWARN_THRESHOLD_TABLE = 'TRANSCEIVER_VDM_LWARN_THRESHOLD'
TRANSCEIVER_VDM_HALARM_FLAG = 'TRANSCEIVER_VDM_HALARM_FLAG'
TRANSCEIVER_VDM_LALARM_FLAG = 'TRANSCEIVER_VDM_LALARM_FLAG'
TRANSCEIVER_VDM_HWARN_FLAG = 'TRANSCEIVER_VDM_HWARN_FLAG'
TRANSCEIVER_VDM_LWARN_FLAG = 'TRANSCEIVER_VDM_LWARN_FLAG'
TRANSCEIVER_VDM_HALARM_FLAG_CHANGE_COUNT = 'TRANSCEIVER_VDM_HALARM_FLAG_CHANGE_COUNT'
TRANSCEIVER_VDM_LALARM_FLAG_CHANGE_COUNT = 'TRANSCEIVER_VDM_LALARM_FLAG_CHANGE_COUNT'
TRANSCEIVER_VDM_HWARN_FLAG_CHANGE_COUNT = 'TRANSCEIVER_VDM_HWARN_FLAG_CHANGE_COUNT'
TRANSCEIVER_VDM_LWARN_FLAG_CHANGE_COUNT = 'TRANSCEIVER_VDM_LWARN_FLAG_CHANGE_COUNT'
TRANSCEIVER_VDM_HALARM_FLAG_SET_TIME = 'TRANSCEIVER_VDM_HALARM_FLAG_SET_TIME'
TRANSCEIVER_VDM_LALARM_FLAG_SET_TIME = 'TRANSCEIVER_VDM_LALARM_FLAG_SET_TIME'
TRANSCEIVER_VDM_HWARN_FLAG_SET_TIME = 'TRANSCEIVER_VDM_HWARN_FLAG_SET_TIME'
TRANSCEIVER_VDM_LWARN_FLAG_SET_TIME = 'TRANSCEIVER_VDM_LWARN_FLAG_SET_TIME'
TRANSCEIVER_VDM_HALARM_FLAG_CLEAR_TIME = 'TRANSCEIVER_VDM_HALARM_FLAG_CLEAR_TIME'
TRANSCEIVER_VDM_LALARM_FLAG_CLEAR_TIME = 'TRANSCEIVER_VDM_LALARM_FLAG_CLEAR_TIME'
TRANSCEIVER_VDM_HWARN_FLAG_CLEAR_TIME = 'TRANSCEIVER_VDM_HWARN_FLAG_CLEAR_TIME'
TRANSCEIVER_VDM_LWARN_FLAG_CLEAR_TIME = 'TRANSCEIVER_VDM_LWARN_FLAG_CLEAR_TIME'
TRANSCEIVER_PM_TABLE = 'TRANSCEIVER_PM'

# SI settings sync: counterless APPL_DB PORT_TABLE field xcvrd writes and orchagent gates admin-up on.
SI_SETTINGS_NOTIFICATION_KEY = "si_settings_notification"
SI_SETTINGS_NOTIFIED_VALUE = "SI_SETTINGS_NOTIFIED"   # SI settings published; OA applies serdes then admin-up
SI_SETTINGS_UNAVAIL_VALUE = "SI_SETTINGS_UNAVAIL"     # no SI settings; OA admin-up on default serdes
SI_SETTINGS_DEFAULT_VALUE = "SI_SETTINGS_DEFAULT"     # transceiver removed/reset; OA re-arms its gate

VDM_THRESHOLD_TYPES = ['halarm', 'lalarm', 'hwarn', 'lwarn']

class XcvrTableHelper:
    def __init__(self, namespaces):
        self.int_tbl, self.dom_tbl, self.dom_threshold_tbl, self.status_tbl, self.app_port_tbl, \
		self.cfg_port_tbl, self.state_port_tbl, self.pm_tbl, self.firmware_info_tbl = {}, {}, {}, {}, {}, {}, {}, {}, {}
        self.state_db = {}
        self.appl_db = {}
        self.app_port_read_tbl = {}
        self.cfg_db = {}
        self.dom_temperature_tbl = {}
        self.dom_flag_tbl = {}
        self.dom_flag_change_count_tbl = {}
        self.dom_flag_set_time_tbl = {}
        self.dom_flag_clear_time_tbl = {}
        self.status_flag_tbl = {}
        self.status_flag_change_count_tbl = {}
        self.status_flag_set_time_tbl = {}
        self.status_flag_clear_time_tbl = {}
        self.status_sw_tbl = {}
        self.vdm_real_value_tbl = {}
        VDM_THRESHOLD_TYPES = ['halarm', 'lalarm', 'hwarn', 'lwarn']
        self.vdm_threshold_tbl = {f'vdm_{t}_threshold_tbl': {} for t in VDM_THRESHOLD_TYPES}
        self.vdm_flag_tbl = {f'vdm_{t}_flag_tbl': {} for t in VDM_THRESHOLD_TYPES}
        self.vdm_flag_change_count_tbl = {f'vdm_{t}_flag_change_count_tbl': {} for t in VDM_THRESHOLD_TYPES}
        self.vdm_flag_set_time_tbl = {f'vdm_{t}_flag_set_time_tbl': {} for t in VDM_THRESHOLD_TYPES}
        self.vdm_flag_clear_time_tbl = {f'vdm_{t}_flag_clear_time_tbl': {} for t in VDM_THRESHOLD_TYPES}
        self._gearbox_line_lanes_dict = None
        for namespace in namespaces:
            asic_id = multi_asic.get_asic_index_from_namespace(namespace)
            self.state_db[asic_id] = daemon_base.db_connect("STATE_DB", namespace)
            self.int_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_INFO_TABLE)
            self.dom_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_DOM_SENSOR_TABLE)
            self.dom_flag_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_DOM_FLAG_TABLE)
            self.dom_flag_change_count_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_DOM_FLAG_CHANGE_COUNT_TABLE)
            self.dom_flag_set_time_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_DOM_FLAG_SET_TIME_TABLE)
            self.dom_flag_clear_time_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_DOM_FLAG_CLEAR_TIME_TABLE)
            self.dom_threshold_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_DOM_THRESHOLD_TABLE)
            self.dom_temperature_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_DOM_TEMPERATURE_TABLE)
            self.status_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_STATUS_TABLE)
            self.status_flag_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_STATUS_FLAG_TABLE)
            self.status_flag_change_count_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_STATUS_FLAG_CHANGE_COUNT_TABLE)
            self.status_flag_set_time_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_STATUS_FLAG_SET_TIME_TABLE)
            self.status_flag_clear_time_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_STATUS_FLAG_CLEAR_TIME_TABLE)
            self.status_sw_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_STATUS_SW_TABLE)
            self.pm_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_PM_TABLE)
            self.firmware_info_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_FIRMWARE_INFO_TABLE)
            self.state_port_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], swsscommon.STATE_PORT_TABLE_NAME)
            self.appl_db[asic_id] = daemon_base.db_connect("APPL_DB", namespace)
            self.app_port_tbl[asic_id] = swsscommon.ProducerStateTable(
                self.appl_db[asic_id], swsscommon.APP_PORT_TABLE_NAME
            )
            # Read-side handle on APPL_DB PORT_TABLE (the ProducerStateTable above is write-only);
            # the SI guard reads si_settings_notification from here.
            self.app_port_read_tbl[asic_id] = swsscommon.Table(
                self.appl_db[asic_id], swsscommon.APP_PORT_TABLE_NAME
            )
            self.cfg_db[asic_id] = daemon_base.db_connect("CONFIG_DB", namespace)
            self.cfg_port_tbl[asic_id] = swsscommon.Table(self.cfg_db[asic_id], swsscommon.CFG_PORT_TABLE_NAME)
            self.vdm_real_value_tbl[asic_id] = swsscommon.Table(self.state_db[asic_id], TRANSCEIVER_VDM_REAL_VALUE_TABLE)
            for t in VDM_THRESHOLD_TYPES:
                self.vdm_threshold_tbl[f'vdm_{t}_threshold_tbl'][asic_id] = swsscommon.Table(self.state_db[asic_id], f'TRANSCEIVER_VDM_{t.upper()}_THRESHOLD')
                self.vdm_flag_tbl[f'vdm_{t}_flag_tbl'][asic_id] = swsscommon.Table(self.state_db[asic_id], f'TRANSCEIVER_VDM_{t.upper()}_FLAG')
                self.vdm_flag_change_count_tbl[f'vdm_{t}_flag_change_count_tbl'][asic_id] = swsscommon.Table(self.state_db[asic_id], f'TRANSCEIVER_VDM_{t.upper()}_FLAG_CHANGE_COUNT')
                self.vdm_flag_set_time_tbl[f'vdm_{t}_flag_set_time_tbl'][asic_id] = swsscommon.Table(self.state_db[asic_id], f'TRANSCEIVER_VDM_{t.upper()}_FLAG_SET_TIME')
                self.vdm_flag_clear_time_tbl[f'vdm_{t}_flag_clear_time_tbl'][asic_id] = swsscommon.Table(self.state_db[asic_id], f'TRANSCEIVER_VDM_{t.upper()}_FLAG_CLEAR_TIME')

    def get_intf_tbl(self, asic_id):
        return self.int_tbl[asic_id]

    def get_dom_tbl(self, asic_id):
        return self.dom_tbl[asic_id]

    def get_dom_flag_tbl(self, asic_id):
        return self.dom_flag_tbl[asic_id]

    def get_dom_flag_change_count_tbl(self, asic_id):
        return self.dom_flag_change_count_tbl[asic_id]

    def get_dom_flag_set_time_tbl(self, asic_id):
        return self.dom_flag_set_time_tbl[asic_id]

    def get_dom_flag_clear_time_tbl(self, asic_id):
        return self.dom_flag_clear_time_tbl[asic_id]

    def get_dom_threshold_tbl(self, asic_id):
        return self.dom_threshold_tbl[asic_id]

    def get_dom_temperature_tbl(self, asic_id):
        return self.dom_temperature_tbl[asic_id]

    def get_status_tbl(self, asic_id):
        return self.status_tbl[asic_id]

    def get_status_flag_tbl(self, asic_id):
        return self.status_flag_tbl[asic_id]

    def get_status_flag_change_count_tbl(self, asic_id):
        return self.status_flag_change_count_tbl[asic_id]

    def get_status_flag_set_time_tbl(self, asic_id):
        return self.status_flag_set_time_tbl[asic_id]

    def get_status_flag_clear_time_tbl(self, asic_id):
        return self.status_flag_clear_time_tbl[asic_id]

    def get_status_sw_tbl(self, asic_id):
        return self.status_sw_tbl[asic_id]

    def get_vdm_threshold_tbl(self, asic_id, threshold_type):
        return self.vdm_threshold_tbl[f'vdm_{threshold_type}_threshold_tbl'][asic_id]

    def get_vdm_real_value_tbl(self, asic_id):
        return self.vdm_real_value_tbl[asic_id]

    def get_vdm_flag_tbl(self, asic_id, threshold_type):
        return self.vdm_flag_tbl[f'vdm_{threshold_type}_flag_tbl'][asic_id]

    def get_vdm_flag_change_count_tbl(self, asic_id, threshold_type):
        return self.vdm_flag_change_count_tbl[f'vdm_{threshold_type}_flag_change_count_tbl'][asic_id]

    def get_vdm_flag_set_time_tbl(self, asic_id, threshold_type):
        return self.vdm_flag_set_time_tbl[f'vdm_{threshold_type}_flag_set_time_tbl'][asic_id]

    def get_vdm_flag_clear_time_tbl(self, asic_id, threshold_type):
        return self.vdm_flag_clear_time_tbl[f'vdm_{threshold_type}_flag_clear_time_tbl'][asic_id]

    def get_pm_tbl(self, asic_id):
        return self.pm_tbl[asic_id]

    def get_firmware_info_tbl(self, asic_id):
        return self.firmware_info_tbl[asic_id]

    def get_dom_flag_tables(self, asic_id):
        """Returns the DOM flag table and its metadata tables as a FlagTables group."""
        return FlagTables(self.get_dom_flag_tbl(asic_id),
                          self.get_dom_flag_change_count_tbl(asic_id),
                          self.get_dom_flag_set_time_tbl(asic_id),
                          self.get_dom_flag_clear_time_tbl(asic_id))

    def get_status_flag_tables(self, asic_id):
        """Returns the transceiver status flag table and its metadata tables as a FlagTables group."""
        return FlagTables(self.get_status_flag_tbl(asic_id),
                          self.get_status_flag_change_count_tbl(asic_id),
                          self.get_status_flag_set_time_tbl(asic_id),
                          self.get_status_flag_clear_time_tbl(asic_id))

    def get_vdm_flag_tables(self, asic_id, threshold_type):
        """Returns the VDM flag table of the given threshold type and its metadata tables as a FlagTables group."""
        return FlagTables(self.get_vdm_flag_tbl(asic_id, threshold_type),
                          self.get_vdm_flag_change_count_tbl(asic_id, threshold_type),
                          self.get_vdm_flag_set_time_tbl(asic_id, threshold_type),
                          self.get_vdm_flag_clear_time_tbl(asic_id, threshold_type))

    def get_dom_tables(self, asic_id, include_thresholds):
        """Returns the tables holding DOM data, including PM and firmware info.

        Args:
            asic_id (int): the asic index to get the tables for
            include_thresholds (bool): also include TRANSCEIVER_DOM_THRESHOLD, which
                is owned by SfpStateUpdateTask.
        """
        tables = [
            self.get_dom_tbl(asic_id),
            self.get_dom_temperature_tbl(asic_id),
            self.get_dom_flag_tbl(asic_id),
            self.get_dom_flag_change_count_tbl(asic_id),
            self.get_dom_flag_set_time_tbl(asic_id),
            self.get_dom_flag_clear_time_tbl(asic_id),
            self.get_pm_tbl(asic_id),
            self.get_firmware_info_tbl(asic_id),
        ]
        if include_thresholds:
            tables.append(self.get_dom_threshold_tbl(asic_id))
        return tables

    def get_vdm_tables(self, asic_id, include_thresholds):
        """Returns the tables holding VDM data.

        Args:
            asic_id (int): the asic index to get the tables for
            include_thresholds (bool): also include the TRANSCEIVER_VDM_XXX_THRESHOLD
                tables, which are owned by SfpStateUpdateTask.
        """
        tables = [
            self.get_vdm_real_value_tbl(asic_id),
            *[self.get_vdm_flag_tbl(asic_id, key) for key in VDM_THRESHOLD_TYPES],
            *[self.get_vdm_flag_change_count_tbl(asic_id, key) for key in VDM_THRESHOLD_TYPES],
            *[self.get_vdm_flag_set_time_tbl(asic_id, key) for key in VDM_THRESHOLD_TYPES],
            *[self.get_vdm_flag_clear_time_tbl(asic_id, key) for key in VDM_THRESHOLD_TYPES],
        ]
        if include_thresholds:
            tables.extend(self.get_vdm_threshold_tbl(asic_id, key) for key in VDM_THRESHOLD_TYPES)
        return tables

    def get_status_tables(self, asic_id, include_sw, include_status_tbl=True, include_flags=True):
        """Returns the tables holding transceiver status data.

        Args:
            asic_id (int): the asic index to get the tables for
            include_sw (bool): also include TRANSCEIVER_STATUS_SW, which holds the
                SW-driven status/error fields.
            include_status_tbl (bool): also include TRANSCEIVER_STATUS.
            include_flags (bool): also include TRANSCEIVER_STATUS_FLAG and its metadata tables.
        """
        assert include_sw or include_status_tbl or include_flags
        tables = []
        if include_status_tbl:
            tables.append(self.get_status_tbl(asic_id))
        if include_flags:
            tables.extend(self.get_status_flag_tables(asic_id))
        if include_sw:
            tables.append(self.get_status_sw_tbl(asic_id))
        return tables

    def get_info_tables(self, asic_id):
        """Returns the tables holding static transceiver data (TRANSCEIVER_INFO)."""
        return [
            self.get_intf_tbl(asic_id),
        ]

    def get_app_port_tbl(self, asic_id):
        return self.app_port_tbl[asic_id]

    def get_state_db(self, asic_id):
        return self.state_db[asic_id]

    def get_cfg_port_tbl(self, asic_id):
        return self.cfg_port_tbl[asic_id]

    def get_state_port_tbl(self, asic_id):
        return self.state_port_tbl[asic_id]

    def get_state_db_port_table_val_by_key(self, lport, port_mapping, key):
        """
        Retrieves the value of a key from STATE_DB PORT_TABLE|<lport> for the given logical port
        Args:
            lport:
                logical port name
            port_mapping:
                A PortMapping object
            key:
                key for the corresponding value to be retrieved
        Returns:
            The value of the key if the key is found in STATE_DB PORT_TABLE|<lport>
            None otherwise
        """

        if port_mapping is None:
            helper_logger.log_error("Get value by key from STATE_DB: port_mapping is None "
                                    "for lport {}".format(lport))
            return None

        asic_index = port_mapping.get_asic_id_for_logical_port(lport)
        state_port_table = self.get_state_port_tbl(asic_index)
        if state_port_table is None:
            helper_logger.log_error("Get value by key from STATE_DB: state_db is None with asic_index {} "
                                    "for lport {}".format(asic_index, lport))
            return None

        found, state_port_table_fvs = state_port_table.get(lport)
        if not found:
            helper_logger.log_error("Get value by key from STATE_DB: Unable to find lport {}".format(lport))
            return None

        state_port_table_fvs_dict = dict(state_port_table_fvs)
        if key not in state_port_table_fvs_dict:
            helper_logger.log_error("Get value by key from STATE_DB: Unable to find key {} "
                                    "state_port_table_fvs_dict {} for lport {}".format(key, state_port_table_fvs_dict, lport))
            return None

        return state_port_table_fvs_dict[key]

    def get_app_port_read_tbl(self, asic_id):
        return self.app_port_read_tbl[asic_id]

    def get_si_settings_notification(self, lport, port_mapping):
        """Return the current si_settings_notification value from APPL_DB PORT_TABLE for lport,
        or None if the port/field is absent or unreadable."""
        asic_index = port_mapping.get_asic_id_for_logical_port(lport)
        if asic_index is None:
            return None
        read_tbl = self.app_port_read_tbl.get(asic_index)
        if read_tbl is None:
            return None
        physical_port_list = port_mapping.logical_port_name_to_physical_port_list(lport)
        if not physical_port_list:
            return None
        # Match the publishers' key (common.get_physical_port_name): ganged ports use
        # "<lport>:1 (ganged)", others the bare <lport>. First member suffices.
        port_name = lport if len(physical_port_list) <= 1 else "{}:1 (ganged)".format(lport)
        found, fvs = read_tbl.get(port_name)
        if not found:
            return None
        return dict(fvs).get(SI_SETTINGS_NOTIFICATION_KEY)

    def is_si_settings_update_required(self, lport, port_mapping):
        """SI publish guard: True when xcvrd should publish for lport - APPL_DB has no terminal
        si_settings_notification yet (absent or SI_SETTINGS_DEFAULT). A terminal NOTIFIED/UNAVAIL
        means already notified (this run or a warm-retained one), so skip - keeps warm restart
        hitless since APPL_DB is retained across a warm reboot."""
        val = self.get_si_settings_notification(lport, port_mapping)
        return val is None or val == SI_SETTINGS_DEFAULT_VALUE

    def get_gearbox_line_lanes_dict(self):
        """
        Retrieves the gearbox line lanes dictionary

        The line_lanes represent the number of lanes on the line side (towards the
        optical module) which is the correct count to use for CMIS host lane
        configuration.

        Gearbox line lanes are static configuration published once by gearsyncd, so
        the result is cached after gearsyncd has finished (GearboxConfigDone). Until
        then, APPL_DB is read on every call and the result is not cached.

        Returns:
            dict: A dictionary where:
                - key (str): logical port name (e.g., "Ethernet0")
                - value (int): number of line-side lanes for that port

        Example:
            {"Ethernet0": 2, "Ethernet200": 4}

        Note:
            - Returns empty dict if no gearbox configuration is found
            - Returns None if the read fails, so callers can retry
        """
        if self._gearbox_line_lanes_dict is None:
            config_done = self.is_gearbox_config_done()
            lanes = self._read_gearbox_line_lanes_dict()
            if not config_done or lanes is None:
                return lanes
            self._gearbox_line_lanes_dict = lanes
        return self._gearbox_line_lanes_dict

    def _read_gearbox_line_lanes_dict(self):
        """
        Reads the gearbox line lanes dictionary from APPL_DB

        This method scans all ASICs for gearbox interface configurations and extracts
        the line_lanes count for each logical port.

        Returns:
            dict: logical port name -> number of line-side lanes, or None if the read fails

        Note:
            - Returns empty dict if no gearbox configuration is found
            - Silently skips invalid or malformed entries
            - Only processes keys that start with "interface:"
        """
        gearbox_line_lanes_dict = {}
        try:
            for asic_id in self.appl_db:
                appl_db = self.appl_db[asic_id]
                gearbox_table = swsscommon.Table(appl_db, "_GEARBOX_TABLE")
                interface_keys = gearbox_table.getKeys()
                for key in interface_keys:
                    if key.startswith("interface:"):
                        (found, fvs) = gearbox_table.get(key)
                        if found:
                            fvs_dict = dict(fvs)
                            interface_name = fvs_dict.get('name', '')
                            line_lanes_str = fvs_dict.get('line_lanes', '')
                            if interface_name and line_lanes_str:
                                line_lanes_count = len(line_lanes_str.split(','))
                                gearbox_line_lanes_dict[interface_name] = line_lanes_count
                            else:
                                if not interface_name:
                                    helper_logger.log_warning("get_gearbox_line_lanes_dict: ASIC {}: Interface {} missing 'name' field".format(asic_id, key))
                                if not line_lanes_str:
                                    helper_logger.log_debug("get_gearbox_line_lanes_dict: ASIC {}: Interface {} has empty 'line_lanes' field".format(asic_id, interface_name))
        except Exception as e:
            helper_logger.log_error("Error in get_gearbox_line_lanes_dict: {}".format(str(e)))
            return None

        return gearbox_line_lanes_dict

    def is_gearbox_config_done(self):
        """
        Checks whether gearsyncd has finished publishing gearbox configuration.

        gearsyncd writes _GEARBOX_TABLE:GearboxConfigDone last (after all phy and
        interface entries), so its presence indicates the gearbox line lanes data
        in APPL_DB is complete. GearboxConfigDone is set on every platform
        (including non-gearbox ones), so this returns True once init completes.

        Returns:
            bool: True if GearboxConfigDone is present for all ASICs, else False
        """
        try:
            for asic_id in self.appl_db:
                appl_db = self.appl_db[asic_id]
                gearbox_table = swsscommon.Table(appl_db, "_GEARBOX_TABLE")
                (found, _) = gearbox_table.get("GearboxConfigDone")
                if not found:
                    return False
        except Exception as e:
            helper_logger.log_error("Error in is_gearbox_config_done: {}".format(str(e)))
            return False

        return True
