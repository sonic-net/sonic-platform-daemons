from xcvrd.dom.utilities.db.utils import DBUtils
from xcvrd.dom.utilities.dom_sensor.beautify import DOMBeautifyMixin
from xcvrd.dom.utilities.dom_sensor.utils import DOMUtils


class DOMDBUtils(DOMBeautifyMixin, DBUtils):
    """
    This class provides utility functions for managing DB operations
    related to DOM on transceivers.
    Handles data related to the following tables:
        - TRANSCEIVER_DOM_SENSOR
        - TRANSCEIVER_DOM_FLAG and its corresponding metadata tables (change count, set time, clear time)
        - TRANSCEIVER_DOM_THRESHOLD
    """
    def __init__(self, port_obj_dict, port_mapping, xcvr_table_helper, task_stopping_event, logger):
        super().__init__(port_obj_dict, port_mapping, task_stopping_event, logger)
        self.xcvr_table_helper = xcvr_table_helper
        self.dom_utils = DOMUtils(self.port_obj_dict, logger)
        self.logger = logger

    # DOM temperature flags (same key names for CMIS and SFF-8636 modules)
    # and their descriptions for syslog
    TEMPERATURE_FLAG_DESCRIPTIONS = {
        'tempHAlarm': 'temperature high alarm',
        'tempLAlarm': 'temperature low alarm',
        'tempHWarn': 'temperature high warning',
        'tempLWarn': 'temperature low warning',
    }

    def on_flag_change(self, logical_port_name, flag_key, curr_flag_value,
                       table_name_for_logging, initial=False):
        """
        Raises a syslog when a transceiver temperature alarm/warning flag is set or cleared.
        A set flag is logged as a warning, a cleared flag as a notice.
        """
        description = self.TEMPERATURE_FLAG_DESCRIPTIONS.get(flag_key)
        if description is None:
            return

        if self.is_flag_set(curr_flag_value):
            self.logger.log_warning(f"{logical_port_name}: transceiver {description} set")
        elif not initial:
            self.logger.log_notice(f"{logical_port_name}: transceiver {description} cleared")

    def post_port_dom_temperature_info_to_db(self, logical_port_name, db_cache=None):
        asic_index = self.port_mapping.get_asic_id_for_logical_port(logical_port_name)
        if asic_index is None:
            self.logger.log_error(f"Post port dom sensor info to db failed for {logical_port_name} "
                                  "as no asic index found")
            return

        return self.post_diagnostic_values_to_db(logical_port_name,
                                                 self.xcvr_table_helper.get_dom_temperature_tbl(asic_index),
                                                 self.dom_utils.get_transceiver_dom_temperature,
                                                 db_cache=db_cache,
                                                 beautify_func=self._beautify_dom_info_dict)

    def post_port_dom_sensor_info_to_db(self, logical_port_name, db_cache=None):
        asic_index = self.port_mapping.get_asic_id_for_logical_port(logical_port_name)
        if asic_index is None:
            self.logger.log_error(f"Post port dom sensor info to db failed for {logical_port_name} "
                                  "as no asic index found")
            return

        return self.post_diagnostic_values_to_db(logical_port_name,
                                                 self.xcvr_table_helper.get_dom_tbl(asic_index),
                                                 self.dom_utils.get_transceiver_dom_sensor_real_value,
                                                 db_cache=db_cache,
                                                 beautify_func=self._beautify_dom_info_dict)

    def post_port_dom_flags_to_db(self, logical_port_name, db_cache=None):
        asic_index = self.port_mapping.get_asic_id_for_logical_port(logical_port_name)
        if asic_index is None:
            self.logger.log_error(f"Post port dom flags to db failed for {logical_port_name} "
                                  "as no asic index found")
            return

        return self.post_flag_values_to_db(logical_port_name,
                                           self.dom_utils.get_transceiver_dom_flags,
                                           self.xcvr_table_helper.get_dom_flag_tables(asic_index),
                                           "DOM flags",
                                           db_cache=db_cache,
                                           beautify_func=self._beautify_dom_info_dict)

    def post_port_dom_thresholds_to_db(self, logical_port_name, db_cache=None):
        asic_index = self.port_mapping.get_asic_id_for_logical_port(logical_port_name)
        if asic_index is None:
            self.logger.log_error(f"Post port dom thresholds to db failed for {logical_port_name} "
                                  "as no asic index found")
            return

        return self.post_diagnostic_values_to_db(logical_port_name,
                                                 self.xcvr_table_helper.get_dom_threshold_tbl(asic_index),
                                                 self.dom_utils.get_transceiver_dom_thresholds,
                                                 db_cache=db_cache,
                                                 beautify_func=self._beautify_dom_info_dict)
