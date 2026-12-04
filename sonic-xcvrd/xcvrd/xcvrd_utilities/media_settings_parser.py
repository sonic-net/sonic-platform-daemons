"""
This parser is responsible for parsing the ASIC side SerDes custom SI settings.
"""

import json
import os
import ast
import re
from natsort import natsorted

from sonic_py_common import device_info, syslogger
from swsscommon import swsscommon
from xcvrd import xcvrd
from .xcvr_table_helper import *
from . import common
from abc import ABC, abstractmethod

# Constants
LANE_SPEED_KEY_PREFIX = "speed:"
VENDOR_KEY = 'vendor_key'
MEDIA_KEY = 'media_key'
LANE_SPEED_KEY = 'lane_speed_key'
MEDIUM_LANE_SPEED_KEY = 'medium_lane_speed_key'
DEFAULT_KEY = 'Default'
RANGE_SEPARATOR = '-'
COMMA_SEPARATOR = ','
# This is useful if default value is desired when no match is found for lane speed key
LANE_SPEED_DEFAULT_KEY = LANE_SPEED_KEY_PREFIX + DEFAULT_KEY
SYSLOG_IDENTIFIER = "xcvrd"
GLOBAL_MEDIA_SETTINGS_KEY = 'GLOBAL_MEDIA_SETTINGS'
PORT_MEDIA_SETTINGS_KEY = 'PORT_MEDIA_SETTINGS'
CUSTOM_MEDIA_SETTINGS_KEY = 'CUSTOM_MEDIA_SETTINGS'
PHYSICAL_PORT_NOT_EXIST = -1

helper_logger = syslogger.SysLogger(SYSLOG_IDENTIFIER, enable_runtime_config=True)

g_dict = {}

# Parser base and implementations for modular media settings handling
class MediaSettingsParserBase(ABC):
    @abstractmethod
    def parse(self, settings, physical_port, key):
        """Parse the settings and return (result, default_fallback).

        Returns:
            tuple: (result, default_fallback) where *result* is an explicit
                   vendor/media/speed match and *default_fallback* is the
                   Default-key match.  Either element can be {}.
        """
        pass

    @staticmethod
    def get_media_settings(key, media_dict):
        """Look up media settings by vendor key, media key, or medium lane speed key."""
        for dict_key in media_dict.keys():
            if (re.match(dict_key, key[VENDOR_KEY]) or \
                re.match(dict_key, key[VENDOR_KEY].split('-')[0]) or \
                re.match(dict_key, key[MEDIA_KEY])):
                return get_media_settings_for_speed(media_dict[dict_key], key[LANE_SPEED_KEY])
        for dict_key in media_dict.keys():
            if re.match(dict_key, key[MEDIUM_LANE_SPEED_KEY]):
                return get_media_settings_for_speed(media_dict[dict_key], key[LANE_SPEED_KEY])
        return None

    @staticmethod
    def _get_lane_values_str(val_dict, lane_count, subport_num=0):
        """
        Slice per-lane SerDes settings and return them as a comma-separated string.

        Args:
            val_dict: dictionary containing SerDes settings for all lanes of the port
            lane_count: number of lanes for this subport
            subport_num: subport number (1-based), 0 for non-breakout case

        Returns:
            String containing SerDes settings for the given subport, separated by commas.
        """
        start_lane_idx = (subport_num - 1) * lane_count if subport_num else 0
        if start_lane_idx + lane_count > len(val_dict):
            helper_logger.log_notice(
                "start_lane_idx + lane_count ({}) is beyond length of {}, "
                "default start_lane_idx to 0 as a best effort".format(start_lane_idx + lane_count, val_dict)
            )
            start_lane_idx = 0
        val_list = [val_dict[lane_key] for lane_key in natsorted(val_dict)]
        return ','.join(str(val) for val in val_list[start_lane_idx:start_lane_idx + lane_count])

    @staticmethod
    def to_db_value(media_dict, lane_count, subport_num, gearbox_line_lane_count=None):
        """
        Convert traditional media settings to APP DB field/value tuples.

        Args:
            media_dict: dictionary containing traditional media settings
            lane_count: number of lanes for this subport
            subport_num: subport number (1-based), 0 for non-breakout case
            gearbox_line_lane_count: optional gearbox line-side lane count.
                When provided, traditional keys prefixed with ``gb_line`` use
                this width instead of the system-side ``lane_count``.

        Returns:
            List of ``(field, value)`` tuples ready to publish to APP_DB.
        """
        if not media_dict:
            return []

        fvs_list = []

        for media_key, media_value in media_dict.items():
            if isinstance(media_value, dict):
                lane_count_si = lane_count
                if gearbox_line_lane_count is not None and "gb_line" in media_key:
                    lane_count_si = gearbox_line_lane_count
                val_str = MediaSettingsParserBase._get_lane_values_str(
                    media_value, lane_count_si, subport_num
                )
            else:
                val_str = media_value

            fvs_list.append((str(media_key), str(val_str)))

        return fvs_list

class GlobalMediaSettingsParser(MediaSettingsParserBase):
    def parse(self, settings, physical_port, key):
        default_dict = {}
        lane_speed_key = key[LANE_SPEED_KEY]

        for keys in settings:
            media_dict = {}
            if COMMA_SEPARATOR in keys:
                port_list = keys.split(COMMA_SEPARATOR)
                for port in port_list:
                    if RANGE_SEPARATOR in port:
                        if common.check_port_in_range(port, physical_port):
                            media_dict = settings[keys]
                            break
                    elif str(physical_port) == port:
                        media_dict = settings[keys]
                        break
            elif RANGE_SEPARATOR in keys:
                if common.check_port_in_range(keys, physical_port):
                    media_dict = settings[keys]

            if media_dict:
                media_settings = self.get_media_settings(key, media_dict)
                if media_settings is not None:
                    return media_settings, {}
                elif DEFAULT_KEY in media_dict:
                    default_dict = get_media_settings_for_speed(media_dict[DEFAULT_KEY], lane_speed_key)

        return {}, default_dict

class PortMediaSettingsParser(MediaSettingsParserBase):
    def parse(self, settings, physical_port, key):
        media_dict = {}
        lane_speed_key = key[LANE_SPEED_KEY]

        for keys in settings:
            if int(keys) == physical_port:
                media_dict = settings[keys]
                break

        if len(media_dict) == 0:
            return {}, {}

        media_settings = self.get_media_settings(key, media_dict)
        if media_settings is not None:
            return media_settings, {}
        elif DEFAULT_KEY in media_dict:
            return {}, get_media_settings_for_speed(media_dict[DEFAULT_KEY], lane_speed_key)
        return {}, {}

class CustomMediaSettingsParser(MediaSettingsParserBase):
    CUSTOM_SERDES_ATTR_PREFIX = 'CUSTOM:'
    CUSTOM_SERDES_ATTRS_TOP_LEVEL_KEY = 'attributes'
    CUSTOM_SERDES_ATTRS_KEY_IN_DB = 'custom_serdes_attrs'

    @staticmethod
    def is_port_selected(port_selector, physical_port):
        """
        Return True if the port selector matches the given physical_port.

        Supports:
          - Single port: "7"
          - Range: "1-4"
          - List / list-of-ranges: "1,3-4,8"
        Whitespace is ignored. Non-string selectors return False.
        """
        if not isinstance(port_selector, str):
            helper_logger.log_notice("Malformed port selector '{}'".format(port_selector))
            return False

        for token in port_selector.split(COMMA_SEPARATOR):
            token = token.strip()
            if not token:
                helper_logger.log_notice(
                    "Malformed port selector token '' in '{}'".format(port_selector)
                )
                continue

            if RANGE_SEPARATOR in token:
                start_str, end_str = token.split(RANGE_SEPARATOR, 1)
            else:
                start_str = end_str = token

            try:
                start = int(start_str.strip())
                end = int(end_str.strip())
            except ValueError:
                helper_logger.log_notice(
                    "Malformed port selector token '{}' in '{}'".format(token, port_selector)
                )
                continue

            if start <= physical_port <= end:
                return True

        return False

    @staticmethod
    def _get_lane_values(val_dict, lane_count, subport_num):
        """
        Slice per-lane SerDes settings and return them as a list.

        Args:
            val_dict: dictionary containing SerDes settings for all lanes of the port
            lane_count: number of lanes for this subport
            subport_num: subport number (1-based), 0 for non-breakout case

        Returns:
            List containing SerDes settings for the requested subport.
        """
        start_lane_idx = (subport_num - 1) * lane_count if subport_num else 0
        val_list = [val_dict[lane_key] for lane_key in natsorted(val_dict)]
        if start_lane_idx + lane_count > len(val_list):
            start_lane_idx = 0
        return val_list[start_lane_idx:start_lane_idx + lane_count]

    @staticmethod
    def to_db_value(custom_media_dict, lane_count, subport_num):
        """
        Convert custom SerDes attributes to the JSON string used in APP DB.

        Args:
            custom_media_dict: dictionary containing custom SerDes settings for all lanes of the port
            lane_count: number of lanes for this subport
            subport_num: subport number (1-based), 0 for non-breakout case

        Returns:
            JSON string for custom SerDes attributes, or None if no custom attributes are present.
        """
        if not custom_media_dict:
            return None

        attrs_list = []

        for key, value in custom_media_dict.items():
            if not isinstance(key, str) or not key.startswith(CustomMediaSettingsParser.CUSTOM_SERDES_ATTR_PREFIX):
                continue

            attrs_list.append({
                key[len(CustomMediaSettingsParser.CUSTOM_SERDES_ATTR_PREFIX):]: {
                    'value': CustomMediaSettingsParser._get_lane_values(value, lane_count, subport_num)
                }
            })

        if not attrs_list:
            return None

        return json.dumps(
            {CustomMediaSettingsParser.CUSTOM_SERDES_ATTRS_TOP_LEVEL_KEY: attrs_list},
            separators=(',', ':')
        )

    def parse(self, settings, physical_port, key):
        if not isinstance(settings, dict) or not settings:
            return {}, {}

        default_dict = {}
        lane_speed_key = key[LANE_SPEED_KEY]

        for port_selector, media_dict in settings.items():
            if not self.is_port_selected(port_selector, physical_port):
                continue

            media_settings = self.get_media_settings(key, media_dict)
            if media_settings:
                return media_settings, {}
            if DEFAULT_KEY in media_dict and not default_dict:
                default_dict = get_media_settings_for_speed(media_dict[DEFAULT_KEY], lane_speed_key)

        return {}, default_dict


def load_media_settings():
    global g_dict
    (platform_path, hwsku_path) = device_info.get_paths_to_platform_and_hwsku_dirs()

    # Support to fetch media_settings.json both from platform folder and HWSKU folder
    media_settings_file_path_platform = os.path.join(platform_path, "media_settings.json")
    media_settings_file_path_hwsku = os.path.join(hwsku_path, "media_settings.json")

    if os.path.isfile(media_settings_file_path_hwsku):
        media_settings_file_path = media_settings_file_path_hwsku
    elif os.path.isfile(media_settings_file_path_platform):
        media_settings_file_path = media_settings_file_path_platform
    else:
        helper_logger.log_info("xcvrd: No media file exists")
        return {}

    with open(media_settings_file_path, "r") as media_file:
        g_dict = json.load(media_file)


def media_settings_present():
    if g_dict:
        return True
    return False


def get_lane_speed_key(physical_port, port_speed, lane_count):
    """
    Get lane speed key for the given port

    Args:
        physical_port: physical port number for this logical port
        port_speed: logical port speed in Mbps
        lane_count: number of lanes for this logical port

    Returns:
        the lane speed key string, in either host electrical interface format (e.g: 'speed:200GAUI-8')
        or regular format (e.g: 'speed:25G')
        Refer to Table 4-5 of SFF-8024 for different kinds of host electrical interfaces.
    """
    device = common.get_port_device(physical_port)
    api = device.get_xcvr_api()
    
    lane_speed_key = None
    if common.is_cmis_api(api):
        appl_adv_dict = api.get_application_advertisement()
        app_id = common.get_cmis_application_desired(api, lane_count, port_speed)
        if app_id and app_id in appl_adv_dict:
            host_electrical_interface_id = appl_adv_dict[app_id].get('host_electrical_interface_id')
            if host_electrical_interface_id:
                lane_speed_key = LANE_SPEED_KEY_PREFIX + host_electrical_interface_id.split()[0]
    else:
        # Directly calculate lane speed and use it as key, this is especially useful for
        # non-CMIS transceivers which typically have no host_electrical_interface_id
        lane_speed_key = '{}{}G'.format(LANE_SPEED_KEY_PREFIX, port_speed // lane_count // 1000)
    return lane_speed_key


def get_media_settings_key(physical_port, transceiver_dict, port_speed, lane_count):
    sup_compliance_str = '10/40G Ethernet Compliance Code'
    sup_len_str = 'Length Cable Assembly(m)'
    sup_compliance_extended_values = ['Extended', 'Unknown']
    extended_spec_compliance_str = 'Extended Specification Compliance'
    vendor_name_str = transceiver_dict[physical_port]['manufacturer']
    vendor_pn_str = transceiver_dict[physical_port]['model']
    vendor_key = vendor_name_str.upper() + '-' + vendor_pn_str

    media_len = ''
    if transceiver_dict[physical_port]['cable_type'] == sup_len_str:
        media_len = transceiver_dict[physical_port]['cable_length']

    media_compliance_dict_str = transceiver_dict[physical_port]['specification_compliance']
    media_compliance_code = ''
    media_type = ''
    media_key = ''
    media_compliance_dict = {}

    try:
        device = common.get_port_device(physical_port)
        api = device.get_xcvr_api()
        if common.is_cmis_api(api):
            media_compliance_code = media_compliance_dict_str
        else:
            media_compliance_dict = ast.literal_eval(media_compliance_dict_str)
            if sup_compliance_str in media_compliance_dict:
                media_compliance_code = media_compliance_dict[sup_compliance_str]
                # For 100G transceivers, it's usually in extended specification compliance
                if media_compliance_code in sup_compliance_extended_values and \
                        extended_spec_compliance_str in media_compliance_dict:
                    media_compliance_code = media_compliance_dict[extended_spec_compliance_str]
    except ValueError as e:
        helper_logger.log_error("Invalid value for port {} 'specification_compliance': {}".format(physical_port, media_compliance_dict_str))

    media_type = transceiver_dict[physical_port]['type_abbrv_name']

    if len(media_type) != 0:
        media_key += media_type
    if len(media_compliance_code) != 0:
        media_key += '-' + media_compliance_code
        device = common.get_port_device(physical_port)
        api = device.get_xcvr_api()
        if common.is_cmis_api(api):
            if media_compliance_code == "passive_copper_media_interface":
                if media_len != 0:
                    media_key += '-' + str(media_len) + 'M'
        else:
            if media_len != 0:
                media_key += '-' + str(media_len) + 'M'
    else:
        media_key += '-' + '*'

    lane_speed_key = get_lane_speed_key(physical_port, port_speed, lane_count)
    medium = "COPPER" if common.is_copper(physical_port) else "OPTICAL"
    speed = int(int(int(port_speed) /lane_count)/1000)
    medium_lane_speed_key = medium + str(speed)
    # return (vendor_key, media_key, lane_speed_key)
    return {
        VENDOR_KEY: vendor_key,
        MEDIA_KEY: media_key,
        LANE_SPEED_KEY: lane_speed_key,
        MEDIUM_LANE_SPEED_KEY: medium_lane_speed_key
    }


def is_si_per_speed_supported(media_dict):
    return LANE_SPEED_KEY_PREFIX in list(media_dict.keys())[0]


def get_media_settings_for_speed(settings_dict, lane_speed_key):
    """
    Get settings for the given lane speed key

    Args:
        settings_dict: dictionary used to look up the settings for the given lane speed key,
                       its key can also be regular expression pattern string.
                        e.g. {'speed:400GAUI-8': {'idriver': {'lane0': '0x1f', ...}}, ...}
                            or {'idriver': {'lane0': '0x1f', ...}, ...}
                            or {'speed:200GAUI-8|100GAUI-4|25G': {'idriver': {'lane0': '0x1f', ...}}, ...}
        lane_speed_key: the lane speed key either in host electrical interface format (e.g: 'speed:200GAUI-8')
                        or regular format (e.g: 'speed:25G')

    Returns:
        dictionary containing the settings for the given lane speed key if matched, return {} if no match
        If no lane speed key defined in input dictionary, return the input dictionary as is
    """
    if not is_si_per_speed_supported(settings_dict):
        return settings_dict
    if not lane_speed_key:
        return {}
    # Check if lane_speed_key matches any key defined in the input dictionary
    lane_speed_str = lane_speed_key[len(LANE_SPEED_KEY_PREFIX):]
    for candidate_lane_speed_key, value_dict in settings_dict.items():
        lane_speed_pattern = candidate_lane_speed_key[len(LANE_SPEED_KEY_PREFIX):]
        if re.fullmatch(lane_speed_pattern, lane_speed_str):
            return value_dict
    # If no match found, return default settings if present (defined as LANE_SPEED_DEFAULT_KEY)
    return settings_dict.get(LANE_SPEED_DEFAULT_KEY, {})


def get_media_settings_value(physical_port, key):
    """
    Resolve traditional media settings for a physical port.

    Traditional settings are selected from GLOBAL_MEDIA_SETTINGS and
    PORT_MEDIA_SETTINGS using the standard precedence order, and the returned
    value is the raw media-settings dictionary before APP_DB serialization.

    Args:
        physical_port: physical port number for this logical port
        key: media settings key dictionary with vendor/media and lane speed info

    Returns:
        Dictionary containing the matched traditional media settings before
        APP_DB serialization. Returns {} if no traditional settings match.

    Example:
        A matching traditional profile may return:
        {'main': {'lane0': '0x11', 'lane1': '0x12', 'lane2': '0x13',
                  'lane3': '0x14'}}
    """
    global_default = {}

    # Priority order for traditional media settings:
    #   1. GLOBAL explicit match (vendor/media/speed)
    #   2. PORT explicit match
    #   3. PORT Default
    #   4. GLOBAL Default (last-resort fallback)

    # Check global media settings first (can apply to ranges/lists of ports)
    if GLOBAL_MEDIA_SETTINGS_KEY in g_dict:
        result, global_default = GlobalMediaSettingsParser().parse(
            g_dict[GLOBAL_MEDIA_SETTINGS_KEY], physical_port, key)
        if result:
            return result

    # Then check port-specific media settings
    if PORT_MEDIA_SETTINGS_KEY in g_dict:
        result, port_default = PortMediaSettingsParser().parse(
            g_dict[PORT_MEDIA_SETTINGS_KEY], physical_port, key)
        if result:
            return result
        if port_default:
            return port_default

    # Fall back to global default if no explicit or port-default match found
    if global_default:
        return global_default

    return {}


def get_custom_media_settings_value(physical_port, key):
    """
    Resolve custom media settings for a physical port.

    Custom settings are selected only from CUSTOM_MEDIA_SETTINGS and the
    returned value is the raw custom-attribute dictionary before it is
    converted to the APP_DB custom_serdes_attrs payload.

    Args:
        physical_port: physical port number for this logical port
        key: media settings key dictionary with vendor/media and lane speed info

    Returns:
        Dictionary containing the matched custom media settings before they are
        converted to the APP_DB custom_serdes_attrs payload. Returns {} if no
        custom settings match.

    Example:
        A matching custom profile may return:
        {'CUSTOM:ABC': {'lane0': 1, 'lane1': 2, 'lane2': 3, 'lane3': 4}}
    """
    custom_settings = g_dict.get(CUSTOM_MEDIA_SETTINGS_KEY)
    if not isinstance(custom_settings, dict) or not custom_settings:
        return {}

    result, default_dict = CustomMediaSettingsParser().parse(
        custom_settings, physical_port, key)
    if result:
        return result

    return default_dict


def get_speed_lane_count_and_subport(port, cfg_port_tbl):
    port_speed, lane_count, subport_num = 0, 0, 0
    found, port_info = cfg_port_tbl.get(port)
    port_info_dict = dict(port_info)
    if found and 'speed' in port_info_dict and 'lanes' in port_info_dict:
        port_speed = int(port_info_dict['speed'])
        lanes = port_info_dict['lanes']
        lane_count = len(lanes.split(','))
        subport_num = int(port_info_dict.get('subport', subport_num))
    else:
        helper_logger.log_error("No info found for port {} in cfg_port_tbl".format(port))
    return port_speed, lane_count, subport_num


def notify_si_settings_unavailable(logical_port_name, xcvr_table_helper, port_mapping):
    """Publish SI_SETTINGS_UNAVAIL for a port with no media settings: a terminal signal that lets
    orchagent stop deferring and bring the port up on default serdes."""
    if not xcvr_table_helper:
        return
    # Idempotent: if APPL_DB already holds UNAVAIL, don't re-write it - avoids churn on the 60s
    # EEPROM-retry give-up path and keeps warm restart hitless.
    if xcvr_table_helper.get_si_settings_notification(logical_port_name, port_mapping) == SI_SETTINGS_UNAVAIL_VALUE:
        return
    asic_index = port_mapping.get_asic_id_for_logical_port(logical_port_name)
    if asic_index is None:
        return
    physical_port_list = port_mapping.logical_port_name_to_physical_port_list(logical_port_name)
    if physical_port_list is None:
        return

    ganged_port = len(physical_port_list) > 1
    ganged_member_num = 1
    app_port_tbl = xcvr_table_helper.get_app_port_tbl(asic_index)
    for _ in physical_port_list:
        port_name = common.get_physical_port_name(logical_port_name, ganged_member_num, ganged_port)
        ganged_member_num += 1
        app_port_tbl.set(port_name, [(SI_SETTINGS_NOTIFICATION_KEY, SI_SETTINGS_UNAVAIL_VALUE)])
        helper_logger.log_notice("Notify media setting: no SI settings for port {}, "
                                 "publishing SI_SETTINGS_UNAVAIL".format(port_name))


def notify_si_settings_default(logical_port_name, xcvr_table_helper, port_mapping):
    """Publish SI_SETTINGS_DEFAULT on transceiver removal so orchagent re-arms its admin gate and the
    next insert's admin-up waits for the new module's SI."""
    if not xcvr_table_helper:
        return
    asic_index = port_mapping.get_asic_id_for_logical_port(logical_port_name)
    if asic_index is None:
        return
    physical_port_list = port_mapping.logical_port_name_to_physical_port_list(logical_port_name)
    if physical_port_list is None:
        return

    ganged_port = len(physical_port_list) > 1
    ganged_member_num = 1
    app_port_tbl = xcvr_table_helper.get_app_port_tbl(asic_index)
    for _ in physical_port_list:
        port_name = common.get_physical_port_name(logical_port_name, ganged_member_num, ganged_port)
        ganged_member_num += 1
        app_port_tbl.set(port_name, [(SI_SETTINGS_NOTIFICATION_KEY, SI_SETTINGS_DEFAULT_VALUE)])
        helper_logger.log_notice("Notify media setting: transceiver removed for port {}, "
                                 "publishing SI_SETTINGS_DEFAULT".format(port_name))


def notify_media_setting(logical_port_name, transceiver_dict,
                         xcvr_table_helper, port_mapping, is_boot_scan=False):

    if not xcvr_table_helper:
        helper_logger.log_error("Notify media setting: xcvr_table_helper "
                                "not initialized for lport {}".format(logical_port_name))
        return

    # Fire-once (warm-safe). A terminal value means already published (this run or warm-retained):
    # NOTIFIED is hard - never re-publish it, re-publishing on a warm restart could make orchagent
    # reprogram serdes on an up MAC. UNAVAIL is soft - fall through so a later successful read can
    # upgrade the port to NOTIFIED; the UNAVAIL-publishing paths below are no-ops when the field is
    # already UNAVAIL, so this stays warm-safe and churn-free.
    if not xcvr_table_helper.is_si_settings_update_required(logical_port_name, port_mapping):
        if xcvr_table_helper.get_si_settings_notification(logical_port_name, port_mapping) != SI_SETTINGS_UNAVAIL_VALUE:
            helper_logger.log_notice("Notify media setting: SI already notified for lport {}, "
                                     "skipping re-publish".format(logical_port_name))
            return

    # Warm-upgrade guard (one-shot, boot-present ports only): a warm boot from an image that never
    # wrote si_settings_notification (pre-fire-once / NPU_SI) leaves the field absent while the MAC
    # stays up (host_tx_ready 'true', retained in STATE_DB). Publishing NOTIFIED then carries serdes
    # FVs that orchagent would use to reprogram - and bounce - the live MAC. Publish UNAVAIL instead:
    # it releases the gate with no serdes, so no flap. This is decided once at xcvrd start, so it is
    # gated on is_boot_scan (only the boot scan over ports present then passes it). A later SFP insert
    # is never a warm-upgrade retained-up port, so it takes the normal path and gets NOTIFIED - without
    # is_boot_scan the warm-restore flag would stay set for the whole uptime (restore_count clears only
    # on a cold start) and wrongly give every post-reboot insert UNAVAIL. Warm only - a fast reboot
    # re-inits the ASIC (MAC down), so NOTIFIED is safe and required there.
    asic_index = port_mapping.get_asic_id_for_logical_port(logical_port_name)
    if is_boot_scan and asic_index is not None:
        ns = common.get_namespace_from_asic_id(asic_index)
        if (common.is_syncd_warm_restore_complete(ns)
                and not common.is_fast_reboot_enabled(ns)
                and xcvr_table_helper.get_si_settings_notification(logical_port_name, port_mapping) is None
                and xcvr_table_helper.get_state_db_port_table_val_by_key(
                    logical_port_name, port_mapping, 'host_tx_ready') == 'true'):
            helper_logger.log_notice("Notify media setting: warm upgrade, MAC up and no SI field for "
                                     "lport {}; publishing SI_SETTINGS_UNAVAIL to avoid a flap"
                                     .format(logical_port_name))
            notify_si_settings_unavailable(logical_port_name, xcvr_table_helper, port_mapping)
            return

    if not media_settings_present():
        # No media settings: publish UNAVAIL so orchagent brings the port up on default serdes.
        notify_si_settings_unavailable(logical_port_name, xcvr_table_helper, port_mapping)
        return

    port_speed, lane_count, subport_num = get_speed_lane_count_and_subport(logical_port_name, xcvr_table_helper.get_cfg_port_tbl(asic_index))
    gearbox_lanes_dict = xcvr_table_helper.get_gearbox_line_lanes_dict() or {}

    ganged_port = False
    ganged_member_num = 1

    physical_port_list = port_mapping.logical_port_name_to_physical_port_list(logical_port_name)
    if physical_port_list is None:
        helper_logger.log_error("Error: No physical ports found for logical port '{}'".format(logical_port_name))
        return PHYSICAL_PORT_NOT_EXIST

    if len(physical_port_list) > 1:
        ganged_port = True

    for physical_port in physical_port_list:
        if not common._wrapper_get_presence(physical_port):
            helper_logger.log_info("Media {} presence not detected during notify".format(physical_port))
            continue
        if physical_port not in transceiver_dict:
            helper_logger.log_error("Media {} eeprom not populated in transceiver dict".format(physical_port))
            continue

        port_name = common.get_physical_port_name(logical_port_name,
                                           ganged_member_num, ganged_port)
        
        ganged_member_num += 1
        # If the port has a gearbox, then we need to calculate the media settings key based on the number of
        # lanes on the line-side of the gearbox
        gearbox_line_lane_count = gearbox_lanes_dict.get(logical_port_name)
        if gearbox_line_lane_count is not None:
            key = get_media_settings_key(
                physical_port, transceiver_dict, port_speed, gearbox_line_lane_count
            )
        else:
            key = get_media_settings_key(physical_port, transceiver_dict, port_speed, lane_count)
        helper_logger.log_notice("Retrieving media settings for port {} speed {} num_lanes {}, using key {}".format(logical_port_name, port_speed, lane_count, key))
        media_dict = get_media_settings_value(physical_port, key)
        custom_media_dict = get_custom_media_settings_value(physical_port, key)

        if not media_dict and not custom_media_dict:
            helper_logger.log_info("No media setting for {}; publishing SI_SETTINGS_UNAVAIL".format(logical_port_name))
            notify_si_settings_unavailable(logical_port_name, xcvr_table_helper, port_mapping)
            return

        fvs_list = MediaSettingsParserBase.to_db_value(
            media_dict, lane_count, subport_num, gearbox_line_lane_count
        )

        custom_db_value = CustomMediaSettingsParser.to_db_value(
            custom_media_dict, lane_count, subport_num)
        if custom_db_value is not None:
            fvs_list.append((CustomMediaSettingsParser.CUSTOM_SERDES_ATTRS_KEY_IN_DB, custom_db_value))

        if not fvs_list:
            helper_logger.log_info("No media setting for {}; publishing SI_SETTINGS_UNAVAIL".format(logical_port_name))
            notify_si_settings_unavailable(logical_port_name, xcvr_table_helper, port_mapping)
            return

        # Send the notification in the same APPL_DB update as the serdes settings, so orchagent gets
        # both atomically. Counterless, no ack.
        fvs_list.append((SI_SETTINGS_NOTIFICATION_KEY, SI_SETTINGS_NOTIFIED_VALUE))

        fvs = swsscommon.FieldValuePairs(len(fvs_list))

        helper_logger.log_notice("Publishing SI setting for port {} in APP_DB:".format(logical_port_name))
        for index, (media_key, val_str) in enumerate(fvs_list):
            helper_logger.log_notice("{}:({},{}) ".format(index, str(media_key), str(val_str)))
            fvs[index] = (str(media_key), str(val_str))

        xcvr_table_helper.get_app_port_tbl(asic_index).set(port_name, fvs)
        helper_logger.log_notice("Notify media setting: Published SI setting "
                                 "for lport {} in APP_DB".format(logical_port_name))
