#from unittest.mock import DEFAULT
from xcvrd.xcvrd_utilities.port_event_helper import *
from xcvrd.xcvrd_utilities.sfp_status_helper import *
from xcvrd.xcvrd_utilities.media_settings_parser import *
from xcvrd.xcvrd_utilities.optics_si_parser import *
from xcvrd.xcvrd_utilities import common, media_settings_parser
from xcvrd.dom.dom_mgr import *
from xcvrd.xcvrd import *
from xcvrd.cmis import CmisManagerTask
from xcvrd.cmis.cmis_manager_task import ModuleLifetimeEnded
from xcvrd.xcvrd_utilities.common import (
    CMIS_STATE_UNKNOWN, CMIS_STATE_INSERTED, CMIS_STATE_DP_PRE_INIT_CHECK,
    CMIS_STATE_DP_DEINIT, CMIS_STATE_AP_CONF, CMIS_STATE_DP_ACTIVATE,
    CMIS_STATE_DP_INIT, CMIS_STATE_DP_TXON, CMIS_STATE_READY,
    CMIS_STATE_REMOVED, CMIS_STATE_FAILED, is_syncd_warm_restore_complete
)
from xcvrd.sff_mgr import *
from xcvrd.xcvrd_utilities.xcvr_table_helper import *
from xcvrd.dom.utilities.db.utils import DBUtils
from xcvrd.dom.utilities.dom_sensor.utils import DOMUtils
from xcvrd.dom.utilities.status.utils import StatusUtils
import pytest
import copy
import os
import sys
import struct
import time

if sys.version_info >= (3, 3):
    from unittest.mock import MagicMock, mock_open, patch
else:
    from mock import MagicMock, patch

from sonic_py_common import daemon_base
from swsscommon import swsscommon
from sonic_platform_base.sfp_base import SfpBase
from .mock_swsscommon import Table
from unittest.mock import call


daemon_base.db_connect = MagicMock()
swsscommon.Table = MagicMock()
swsscommon.ProducerStateTable = MagicMock()
swsscommon.SubscriberStateTable = MagicMock()
swsscommon.SonicDBConfig = MagicMock()
#swsscommon.Select = MagicMock()

test_path = os.path.dirname(os.path.abspath(__file__))
modules_path = os.path.dirname(test_path)
scripts_path = os.path.join(modules_path, "xcvrd")
sys.path.insert(0, modules_path)
DEFAULT_NAMESPACE = ['']

os.environ["XCVRD_UNIT_TESTING"] = "1"

with open(os.path.join(test_path, 'media_settings.json'), 'r') as f:
    media_settings_dict = json.load(f)

with open(os.path.join(test_path, 'gearbox_media_settings.json'), 'r') as f:
    gearbox_media_settings_dict = json.load(f)

media_settings_with_comma_dict = copy.deepcopy(media_settings_dict)
global_media_settings = media_settings_with_comma_dict['GLOBAL_MEDIA_SETTINGS'].pop('1-32')
media_settings_with_comma_dict['GLOBAL_MEDIA_SETTINGS']['1-5,6,7-20,21-32'] = global_media_settings

media_settings_with_regular_expression_dict = copy.deepcopy(media_settings_dict)
media_settings_with_regular_expression_dict['GLOBAL_MEDIA_SETTINGS']['1-32'] = {}
# Generate regular expression patterns for QSFP28-40GBASE-CR4-xxM and QSFP+-40GBASE-CR4-xxM that have the same pre-emphasis value
media_settings_with_regular_expression_dict['GLOBAL_MEDIA_SETTINGS']['1-32']['QSFP(\\+|28)-40GBASE-CR4-1M'] = global_media_settings['QSFP28-40GBASE-CR4-1M']
media_settings_with_regular_expression_dict['GLOBAL_MEDIA_SETTINGS']['1-32']['QSFP(\\+|28)-40GBASE-CR4-2M'] = global_media_settings['QSFP28-40GBASE-CR4-2M']
media_settings_with_regular_expression_dict['GLOBAL_MEDIA_SETTINGS']['1-32']['QSFP(\\+|28)-40GBASE-CR4-(3|4|5|7|10)M'] = global_media_settings['QSFP28-40GBASE-CR4-3M']

with open(os.path.join(test_path, 'optics_si_settings.json'), 'r') as fn:
    optics_si_settings_dict = json.load(fn)
port_optics_si_settings = {}
optics_si_settings_with_comma_dict = copy.deepcopy(optics_si_settings_dict)
global_optics_si_settings = optics_si_settings_with_comma_dict['GLOBAL_MEDIA_SETTINGS'].pop('0-31')
port_optics_si_settings['PORT_MEDIA_SETTINGS'] = optics_si_settings_with_comma_dict.pop('PORT_MEDIA_SETTINGS')
optics_si_settings_with_comma_dict['GLOBAL_MEDIA_SETTINGS']['0-5,6,7-20,21-31'] = global_optics_si_settings

with open(os.path.join(test_path, 'media_settings_extended_format.json'), 'r') as f:
    media_settings_extended_format_dict = json.load(f)


# Define some example keys/values of media_settings.json for testing purposes
asic_serdes_si_value_dict = {'lane' + str(i): '0x0000000d' for i in range(4)}
asic_serdes_si_value_dict2 = {'lane' + str(i): '0x0000000a' for i in range(4)}
asic_serdes_si_value_dict3 = {'lane' + str(i): '0x0000000b' for i in range(8)}
asic_serdes_si_value_dict4 = {'lane' + str(i): '0x00000003' for i in range(8)}
asic_serdes_si_value_dict5 = {'lane' + str(i): '0x00000004' for i in range(8)}
asic_serdes_si_settings_example = {
    'idriver': asic_serdes_si_value_dict,
    'pre1': asic_serdes_si_value_dict,
    'ob_m2lp': asic_serdes_si_value_dict,
}
asic_serdes_si_settings_example2 = {'idriver': asic_serdes_si_value_dict2}
asic_serdes_si_settings_example3 = {'main': asic_serdes_si_value_dict3}
asic_serdes_si_settings_example4 = {'main': asic_serdes_si_value_dict4}
asic_serdes_si_settings_example5 = {'idriver': asic_serdes_si_value_dict5}
asic_serdes_si_settings_example3_expected_value_in_db = \
    {attr: ','.join(value_dict.values()) for attr, value_dict in asic_serdes_si_settings_example3.items()}
asic_serdes_si_settings_example3_expected_value_in_db_4_lanes = \
    {attr: ','.join(list(value_dict.values())[:4]) for attr, value_dict in asic_serdes_si_settings_example3.items()}
asic_serdes_si_settings_example4_expected_value_in_db = \
    {attr: ','.join(list(value_dict.values())) for attr, value_dict in asic_serdes_si_settings_example4.items()}
asic_serdes_si_settings_example4_expected_value_in_db_4_lanes = \
    {attr: ','.join(list(value_dict.values())[:4]) for attr, value_dict in asic_serdes_si_settings_example4.items()}
asic_serdes_si_settings_example5_expected_value_in_db = \
    {attr: ','.join(value_dict.values()) for attr, value_dict in asic_serdes_si_settings_example5.items()}

# Creating instances of media_settings.json for testing purposes
# Each instance represents a different possible structure for media_settings.json.
media_settings_global_range_media_key_lane_speed_si = copy.deepcopy(media_settings_extended_format_dict)

media_settings_global_medium_lane_key = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_medium_lane_key['GLOBAL_MEDIA_SETTINGS']['0-31']['COPPER50'] = {'idriver': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}, 'pre1': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}, 'ob_m2lp': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}}

media_settings_global_range_media_key_si = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_range_media_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['QSFP-DD-sm_media_interface'] = media_settings_global_range_media_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['QSFP-DD-sm_media_interface'].pop('speed:400GAUI-8')
media_settings_global_range_media_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['QSFP-DD-active_cable_media_interface'] = media_settings_global_range_media_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['QSFP-DD-active_cable_media_interface'].pop('speed:100GAUI-2')

media_settings_global_range_vendor_key_lane_speed_si = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_range_vendor_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-1234'] = media_settings_global_range_vendor_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-31'].pop('QSFP-DD-sm_media_interface')
media_settings_global_range_vendor_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-5678'] = media_settings_global_range_vendor_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-31'].pop('QSFP-DD-active_cable_media_interface')

media_settings_global_range_vendor_key_si = copy.deepcopy(media_settings_global_range_vendor_key_lane_speed_si)
media_settings_global_range_vendor_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-1234'] = media_settings_global_range_vendor_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-1234'].pop('speed:400GAUI-8')
media_settings_global_range_vendor_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-5678'] = media_settings_global_range_vendor_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-5678'].pop('speed:100GAUI-2')

media_settings_global_range_generic_vendor_key_lane_speed_si = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_range_generic_vendor_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-1234'] = media_settings_global_range_generic_vendor_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-31'].pop('QSFP-DD-sm_media_interface')
media_settings_global_range_generic_vendor_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-31']['GENERIC_VENDOR'] = media_settings_global_range_generic_vendor_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-31'].pop('QSFP-DD-active_cable_media_interface')

media_settings_global_range_generic_vendor_key_si = copy.deepcopy(media_settings_global_range_generic_vendor_key_lane_speed_si)
media_settings_global_range_generic_vendor_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-1234'] = media_settings_global_range_generic_vendor_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['AMPHANOL-1234'].pop('speed:400GAUI-8')
media_settings_global_range_generic_vendor_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['GENERIC_VENDOR'] = media_settings_global_range_generic_vendor_key_si['GLOBAL_MEDIA_SETTINGS']['0-31']['GENERIC_VENDOR'].pop('speed:100GAUI-2')

media_settings_global_list_media_key_lane_speed_si = copy.deepcopy(media_settings_extended_format_dict)
new_key = str(','.join([str(i) for i in range(32)]))
media_settings_global_list_media_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS'][new_key] = media_settings_global_list_media_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS'].pop('0-31')

media_settings_global_list_media_key_si = copy.deepcopy(media_settings_global_range_media_key_si)
media_settings_global_list_media_key_si['GLOBAL_MEDIA_SETTINGS'][new_key] = media_settings_global_list_media_key_si['GLOBAL_MEDIA_SETTINGS'].pop('0-31')

media_settings_global_list_of_ranges_media_key_lane_speed_si = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_list_of_ranges_media_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']['0-15,16-31'] = media_settings_global_list_of_ranges_media_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS'].pop('0-31')

media_settings_global_list_of_ranges_media_key_si = copy.deepcopy(media_settings_global_range_media_key_si)
media_settings_global_list_of_ranges_media_key_si['GLOBAL_MEDIA_SETTINGS']['0-15,16-31'] = media_settings_global_list_of_ranges_media_key_si['GLOBAL_MEDIA_SETTINGS'].pop('0-31')

media_settings_global_list_of_ranges_media_key_lane_speed_si_with_default_section = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_list_of_ranges_media_key_lane_speed_si_with_default_section['GLOBAL_MEDIA_SETTINGS']['0-31']['Default'] = asic_serdes_si_settings_example

media_settings_port_media_key_lane_speed_si = copy.deepcopy(media_settings_extended_format_dict)
media_settings_port_media_key_lane_speed_si['PORT_MEDIA_SETTINGS'] = {'7': media_settings_port_media_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS'].pop('0-31')}
del media_settings_port_media_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS']

media_settings_port_media_key_si = copy.deepcopy(media_settings_port_media_key_lane_speed_si)
media_settings_port_media_key_si['PORT_MEDIA_SETTINGS']['7']["QSFP-DD-sm_media_interface"] = media_settings_port_media_key_si['PORT_MEDIA_SETTINGS']['7']["QSFP-DD-sm_media_interface"].pop("speed:400GAUI-8")
media_settings_port_media_key_si['PORT_MEDIA_SETTINGS']['7']["QSFP-DD-active_cable_media_interface"] = media_settings_port_media_key_si['PORT_MEDIA_SETTINGS']['7']["QSFP-DD-active_cable_media_interface"].pop("speed:100GAUI-2")

media_settings_port_vendor_key_lane_speed_si = copy.deepcopy(media_settings_port_media_key_lane_speed_si)
media_settings_port_vendor_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-1234'] = media_settings_port_vendor_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7'].pop('QSFP-DD-sm_media_interface')
media_settings_port_vendor_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-5678'] = media_settings_port_vendor_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7'].pop('QSFP-DD-active_cable_media_interface')

media_settings_port_vendor_key_si = copy.deepcopy(media_settings_port_vendor_key_lane_speed_si)
media_settings_port_vendor_key_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-1234'] = media_settings_port_vendor_key_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-1234'].pop('speed:400GAUI-8')
media_settings_port_vendor_key_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-5678'] = media_settings_port_vendor_key_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-5678'].pop('speed:100GAUI-2')

media_settings_port_medium_lane_key = copy.deepcopy(media_settings_port_vendor_key_lane_speed_si)
media_settings_port_medium_lane_key['PORT_MEDIA_SETTINGS']['7']['COPPER25'] = {'idriver': {'lane0': '0x0000000f', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}, 'pre1': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}, 'ob_m2lp': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}}

# Test data for regex matching on MEDIUM_LANE_SPEED_KEY
# Test data 1: Regex pattern matching any COPPER speed
media_settings_global_medium_lane_regex_any_copper = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_medium_lane_regex_any_copper['GLOBAL_MEDIA_SETTINGS']['0-31']['COPPER[0-9]+'] = {'idriver': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}, 'pre1': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}, 'ob_m2lp': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}}
# Test data 2: Regex pattern matching COPPER or OPTICAL with specific speed
media_settings_global_medium_lane_regex_copper_or_optical = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_medium_lane_regex_copper_or_optical['GLOBAL_MEDIA_SETTINGS']['0-31']['(COPPER|OPTICAL)50'] = {'idriver': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}, 'pre1': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}, 'ob_m2lp': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}}
# Test data 3: Regex pattern matching specific speed ranges
media_settings_global_medium_lane_regex_speed_range = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_medium_lane_regex_speed_range['GLOBAL_MEDIA_SETTINGS']['0-31']['COPPER(25|50|100)'] = {'idriver': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}, 'pre1': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}, 'ob_m2lp': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}}
# Test data 4: Multiple regex patterns with priority (first match wins)
media_settings_global_medium_lane_regex_multiple = copy.deepcopy(media_settings_extended_format_dict)
media_settings_global_medium_lane_regex_multiple['GLOBAL_MEDIA_SETTINGS']['0-31']['COPPER50'] = {'idriver': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}, 'pre1': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}, 'ob_m2lp': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}}
media_settings_global_medium_lane_regex_multiple['GLOBAL_MEDIA_SETTINGS']['0-31']['COPPER[0-9]+'] = {'idriver': {'lane0': '0x00000066', 'lane1': '0x00000066', 'lane2': '0x00000066', 'lane3': '0x00000066'}, 'pre1': {'lane0': '0x00000066', 'lane1': '0x00000066', 'lane2': '0x00000066', 'lane3': '0x00000066'}, 'ob_m2lp': {'lane0': '0x00000066', 'lane1': '0x00000066', 'lane2': '0x00000066', 'lane3': '0x00000066'}}

media_settings_port_media_key_si = copy.deepcopy(media_settings_port_media_key_lane_speed_si)
media_settings_port_media_key_si['PORT_MEDIA_SETTINGS']['7']["QSFP-DD-sm_media_interface"] = media_settings_port_media_key_si['PORT_MEDIA_SETTINGS']['7']["QSFP-DD-sm_media_interface"].pop("speed:400GAUI-8")
media_settings_port_media_key_si['PORT_MEDIA_SETTINGS']['7']["QSFP-DD-active_cable_media_interface"] = media_settings_port_media_key_si['PORT_MEDIA_SETTINGS']['7']["QSFP-DD-active_cable_media_interface"].pop("speed:100GAUI-2")

# Test data for vendor key prioritization over medium lane speed key
# Test that vendor-specific settings take priority over generic medium lane speed settings
media_settings_vendor_priority_over_medium_lane_global = copy.deepcopy(media_settings_extended_format_dict)
media_settings_vendor_priority_over_medium_lane_global['GLOBAL_MEDIA_SETTINGS']['0-31']['VENDOR1-MODEL1'] = {'idriver': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}, 'pre1': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}, 'ob_m2lp': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}}
media_settings_vendor_priority_over_medium_lane_global['GLOBAL_MEDIA_SETTINGS']['0-31']['OPTICAL100'] = {'idriver': {'lane0': '0x000000bb', 'lane1': '0x000000bb', 'lane2': '0x000000bb', 'lane3': '0x000000bb'}, 'pre1': {'lane0': '0x000000bb', 'lane1': '0x000000bb', 'lane2': '0x000000bb', 'lane3': '0x000000bb'}, 'ob_m2lp': {'lane0': '0x000000bb', 'lane1': '0x000000bb', 'lane2': '0x000000bb', 'lane3': '0x000000bb'}}

media_settings_vendor_priority_over_medium_lane_port = copy.deepcopy(media_settings_extended_format_dict)
media_settings_vendor_priority_over_medium_lane_port['PORT_MEDIA_SETTINGS'] = {
    '7': {
        'VENDOR2-MODEL2': {'idriver': {'lane0': '0x000000cc', 'lane1': '0x000000cc', 'lane2': '0x000000cc', 'lane3': '0x000000cc'}, 'pre1': {'lane0': '0x000000cc', 'lane1': '0x000000cc', 'lane2': '0x000000cc', 'lane3': '0x000000cc'}, 'ob_m2lp': {'lane0': '0x000000cc', 'lane1': '0x000000cc', 'lane2': '0x000000cc', 'lane3': '0x000000cc'}},
        'COPPER50': {'idriver': {'lane0': '0x000000dd', 'lane1': '0x000000dd', 'lane2': '0x000000dd', 'lane3': '0x000000dd'}, 'pre1': {'lane0': '0x000000dd', 'lane1': '0x000000dd', 'lane2': '0x000000dd', 'lane3': '0x000000dd'}, 'ob_m2lp': {'lane0': '0x000000dd', 'lane1': '0x000000dd', 'lane2': '0x000000dd', 'lane3': '0x000000dd'}}
    }
}

# Test data for vendor name (without model) prioritization over medium lane speed key
media_settings_vendor_name_priority_over_medium_lane_global = copy.deepcopy(media_settings_extended_format_dict)
media_settings_vendor_name_priority_over_medium_lane_global['GLOBAL_MEDIA_SETTINGS']['0-31']['VENDOR3'] = {'idriver': {'lane0': '0x000000ee', 'lane1': '0x000000ee', 'lane2': '0x000000ee', 'lane3': '0x000000ee'}, 'pre1': {'lane0': '0x000000ee', 'lane1': '0x000000ee', 'lane2': '0x000000ee', 'lane3': '0x000000ee'}, 'ob_m2lp': {'lane0': '0x000000ee', 'lane1': '0x000000ee', 'lane2': '0x000000ee', 'lane3': '0x000000ee'}}
media_settings_vendor_name_priority_over_medium_lane_global['GLOBAL_MEDIA_SETTINGS']['0-31']['COPPER25'] = {'idriver': {'lane0': '0x000000ff', 'lane1': '0x000000ff', 'lane2': '0x000000ff', 'lane3': '0x000000ff'}, 'pre1': {'lane0': '0x000000ff', 'lane1': '0x000000ff', 'lane2': '0x000000ff', 'lane3': '0x000000ff'}, 'ob_m2lp': {'lane0': '0x000000ff', 'lane1': '0x000000ff', 'lane2': '0x000000ff', 'lane3': '0x000000ff'}}

# Test data for media key prioritization over medium lane speed key
media_settings_media_priority_over_medium_lane_global = copy.deepcopy(media_settings_extended_format_dict)
media_settings_media_priority_over_medium_lane_global['GLOBAL_MEDIA_SETTINGS']['0-31']['QSFP28-100GBASE-SR4'] = {'idriver': {'lane0': '0x00000011', 'lane1': '0x00000022', 'lane2': '0x00000033', 'lane3': '0x00000044'}, 'pre1': {'lane0': '0x00000011', 'lane1': '0x00000022', 'lane2': '0x00000033', 'lane3': '0x00000044'}, 'ob_m2lp': {'lane0': '0x00000011', 'lane1': '0x00000022', 'lane2': '0x00000033', 'lane3': '0x00000044'}}
media_settings_media_priority_over_medium_lane_global['GLOBAL_MEDIA_SETTINGS']['0-31']['OPTICAL25'] = {'idriver': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}, 'pre1': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}, 'ob_m2lp': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}}

media_settings_media_priority_over_medium_lane_port = copy.deepcopy(media_settings_extended_format_dict)
media_settings_media_priority_over_medium_lane_port['PORT_MEDIA_SETTINGS'] = {
    '7': {
        'QSFP-DD-400GBASE-DR4': {'idriver': {'lane0': '0x00000066', 'lane1': '0x00000077', 'lane2': '0x00000088', 'lane3': '0x00000099'}, 'pre1': {'lane0': '0x00000066', 'lane1': '0x00000077', 'lane2': '0x00000088', 'lane3': '0x00000099'}, 'ob_m2lp': {'lane0': '0x00000066', 'lane1': '0x00000077', 'lane2': '0x00000088', 'lane3': '0x00000099'}},
        'COPPER100': {'idriver': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}, 'pre1': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}, 'ob_m2lp': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}}
    }
}

media_settings_port_generic_vendor_key_lane_speed_si = copy.deepcopy(media_settings_port_media_key_lane_speed_si)
media_settings_port_generic_vendor_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-1234'] = media_settings_port_generic_vendor_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7'].pop('QSFP-DD-sm_media_interface')
media_settings_port_generic_vendor_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7']['GENERIC_VENDOR'] = media_settings_port_generic_vendor_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7'].pop('QSFP-DD-active_cable_media_interface')

media_settings_port_generic_vendor_key_si = copy.deepcopy(media_settings_port_generic_vendor_key_lane_speed_si)
media_settings_port_generic_vendor_key_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-1234'] = media_settings_port_generic_vendor_key_si['PORT_MEDIA_SETTINGS']['7']['AMPHANOL-1234'].pop('speed:400GAUI-8')
media_settings_port_generic_vendor_key_si['PORT_MEDIA_SETTINGS']['7']['GENERIC_VENDOR'] = media_settings_port_generic_vendor_key_si['PORT_MEDIA_SETTINGS']['7']['GENERIC_VENDOR'].pop('speed:100GAUI-2')

media_settings_global_default_port_media_key_lane_speed_si = copy.deepcopy(media_settings_extended_format_dict)
port_media_settings_data = {'7': media_settings_global_default_port_media_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS'].pop('0-31')}
media_settings_global_default_port_media_key_lane_speed_si['GLOBAL_MEDIA_SETTINGS'] = {'0-31': {'Default': asic_serdes_si_settings_example}}
media_settings_global_default_port_media_key_lane_speed_si['PORT_MEDIA_SETTINGS'] = port_media_settings_data

# Fixture: PORT_MEDIA_SETTINGS vendor match should override GLOBAL_MEDIA_SETTINGS Default
# for the same port. GLOBAL has only Default; PORT has a specific vendor entry.
media_settings_port_overrides_global_default = {
    'GLOBAL_MEDIA_SETTINGS': {
        '0-31': {
            'Default': asic_serdes_si_settings_example
        }
    },
    'PORT_MEDIA_SETTINGS': {
        '7': {
            'AMPHANOL-5678': {
                'speed:100GAUI-2': asic_serdes_si_settings_example2
            }
        }
    }
}

media_settings_port_default_media_key_lane_speed_si = copy.deepcopy(media_settings_port_media_key_lane_speed_si)
media_settings_port_default_media_key_lane_speed_si['PORT_MEDIA_SETTINGS']['7']['Default'] = {
    LANE_SPEED_DEFAULT_KEY: asic_serdes_si_settings_example,
    'speed:400GAUI-8': asic_serdes_si_settings_example2,
}

media_settings_optic_copper_si = {
    'GLOBAL_MEDIA_SETTINGS': {
        '0-31': {
            '(SFP|QSFP(\\+|28|-DD)*)-(?!.*((40|100)GBASE-CR|100G ACC|Active Copper Cable|passive_copper_media_interface)).*': {
                'speed:400GAUI-8': asic_serdes_si_settings_example4,
                'speed:200GAUI-8|100GAUI-4|50GAUI-2|25G': asic_serdes_si_settings_example3,
            },
            '(SFP|QSFP(\\+|28|-DD)*)-((40|100)GBASE-CR|100G ACC|Active Copper Cable|passive_copper_media_interface).*': {
                'speed:400GAUI-8|200GAUI-4|100GAUI-2': asic_serdes_si_settings_example3,
                'speed:25G': asic_serdes_si_settings_example4,
                LANE_SPEED_DEFAULT_KEY: asic_serdes_si_settings_example5,
            },
        },
        '32-63': {
            'INNOLIGHT': asic_serdes_si_settings_example5,
            'Default': {
                'speed:400GAUI-8': asic_serdes_si_settings_example3,
                LANE_SPEED_DEFAULT_KEY: asic_serdes_si_settings_example4,
            }
        },
    }
}

media_settings_empty = {}

custom_serdes_attrs_xyz_10 = {'lane0': 10, 'lane1': 11, 'lane2': 12, 'lane3': 13}
custom_serdes_attrs_xyz_20 = {'lane0': 20, 'lane1': 21, 'lane2': 22, 'lane3': 23}
custom_serdes_attrs_abc_mode = {'lane0': 'mode_a', 'lane1': 'mode_b', 'lane2': 'mode_c', 'lane3': 'mode_d'}

media_settings_custom_attrs = {
    'CUSTOM_MEDIA_SETTINGS': {
        '1, 3-4, 8': {
            'QSFP-DD-active_cable_media_interface': {
                'speed:100GAUI-2': {
                    'CUSTOM:XYZ': custom_serdes_attrs_xyz_10,
                    'CUSTOM:ABC': custom_serdes_attrs_abc_mode,
                },
            },
            'Default': {
                'speed:100GAUI-2': {
                    'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
                },
            },
        },
        '7-9': {
            'Default': {
                'speed:100GAUI-2': {
                    'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
                },
            },
        },
    }
}

media_settings_custom_attrs_no_space = {
    'CUSTOM_MEDIA_SETTINGS': {
        '1,3-4,8': {
            'QSFP-DD-active_cable_media_interface': {
                'speed:100GAUI-2': {
                    'CUSTOM:XYZ': custom_serdes_attrs_xyz_10,
                },
            },
        },
    }
}

media_settings_custom_attrs_non_string_selector = {
    'CUSTOM_MEDIA_SETTINGS': {
        9: {
            'Default': {
                'speed:100GAUI-2': {
                    'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
                },
            },
        },
    }
}

media_settings_custom_attrs_with_port_and_global = copy.deepcopy(media_settings_port_media_key_lane_speed_si)
media_settings_custom_attrs_with_port_and_global['CUSTOM_MEDIA_SETTINGS'] = media_settings_custom_attrs['CUSTOM_MEDIA_SETTINGS']
media_settings_custom_attrs_with_port_and_global['GLOBAL_MEDIA_SETTINGS'] = {
    '0-31': {
        'NO_MATCH': {
            'speed:100GAUI-2': {
                'pre1': {'lane0': '0x000000ff'},
            },
        },
    },
}

media_settings_custom_attrs_medium_lane = {
    'CUSTOM_MEDIA_SETTINGS': {
        '7-9': {
            'COPPER50': {
                'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
            },
        },
    }
}

media_settings_custom_attrs_empty_explicit_then_default = {
    'CUSTOM_MEDIA_SETTINGS': {
        '7-9': {
            'QSFP-DD-active_cable_media_interface': {
                'speed:200GAUI-4': {
                    'CUSTOM:XYZ': custom_serdes_attrs_xyz_10,
                },
            },
            'Default': {
                'speed:100GAUI-2': {
                    'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
                },
            },
        },
    }
}

def gen_cmis_lanes_dict(key_format_str, value, one_based=True):
    start_idx = 1 if one_based else 0
    lanes_dict = {}
    for lane_idx in range(start_idx, start_idx + CmisManagerTask.CMIS_MAX_HOST_LANES):
        lanes_dict[key_format_str.format(lane_idx)] = value
    return lanes_dict

def gen_cmis_dp_state_dict(value):
    return gen_cmis_lanes_dict('DP{}State', value)

def gen_cmis_config_status_dict(value):
    return gen_cmis_lanes_dict('ConfigStatusLane{}', value)

def gen_cmis_dpinit_pending_dict(value):
    return gen_cmis_lanes_dict('DPInitPending{}', value)

def gen_cmis_active_app_sel_dict(value):
    return gen_cmis_lanes_dict('ActiveAppSelLane{}', value)

class TestXcvrdThreadException(object):

    @patch('xcvrd.sff_mgr.PortChangeObserver', MagicMock(side_effect=NotImplementedError))
    def test_SffManagerTask_task_run_with_exception(self):
        stop_event = threading.Event()
        sff_mgr = SffManagerTask(DEFAULT_NAMESPACE, stop_event, MagicMock(), helper_logger)
        exception_received = None
        trace = None
        try:
            sff_mgr.start()
            sff_mgr.join()
        except Exception as e1:
            exception_received = e1
            trace = traceback.format_exc()

        assert not sff_mgr.is_alive()
        assert(type(exception_received) == NotImplementedError)
        assert("NotImplementedError" in str(trace) and "effect" in str(trace))
        assert("sonic-xcvrd/xcvrd/sff_mgr.py" in str(trace))
        assert("PortChangeObserver" in str(trace))

    @patch('xcvrd.xcvrd.platform_chassis', MagicMock())
    def test_CmisManagerTask_task_run_with_exception(self):
        port_mapping = PortMapping()
        stop_event = threading.Event()
        cmis_manager = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        cmis_manager.wait_for_port_config_done = MagicMock(side_effect = NotImplementedError)
        exception_received = None
        trace = None
        try:
            cmis_manager.start()
            cmis_manager.join()
        except Exception as e1:
            exception_received = e1
            trace = traceback.format_exc()

        assert not cmis_manager.is_alive()
        assert(type(exception_received) == NotImplementedError)
        assert("NotImplementedError" in str(trace) and "effect" in str(trace))
        assert("sonic-xcvrd/xcvrd/cmis/cmis_manager_task.py" in str(trace))
        assert("wait_for_port_config_done" in str(trace))

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        port_mapping.handle_port_change_event(port_change_event)
        cmis_manager = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        cmis_manager.wait_for_port_config_done = MagicMock() #no-op
        cmis_manager.update_port_transceiver_status_table_sw_cmis_state = MagicMock(side_effect = NotImplementedError)
        exception_received = None
        trace = None
        try:
            cmis_manager.start()
            cmis_manager.join()
        except Exception as e1:
            exception_received = e1
            trace = traceback.format_exc()

        assert not cmis_manager.is_alive()
        assert(type(exception_received) == NotImplementedError)
        assert("NotImplementedError" in str(trace) and "effect" in str(trace))
        assert("sonic-xcvrd/xcvrd/cmis/cmis_manager_task.py" in str(trace))
        assert("update_port_transceiver_status_table_sw_cmis_state" in str(trace))

    @patch('xcvrd.cmis.cmis_manager_task.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.cmis.CmisManagerTask.wait_for_port_config_done', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', MagicMock(side_effect=KeyError))
    @patch('xcvrd.xcvrd_utilities.common.log_exception_traceback')
    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd.XcvrTableHelper.get_state_port_tbl')
    def test_CmisManagerTask_get_xcvr_api_exception(self, mock_get_state_port_tbl, mock_get_status_sw_tbl, mock_log_exception_traceback):
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        mock_get_state_port_tbl.return_value = Table("APPL_DB", 'PORT_TABLE')
        mock_sfp = MagicMock()
        mock_sfp.get_presence.return_value = True
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.get_cfg_port_tbl = MagicMock()
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'speed':'400000', 'lanes':'1,2,3,4,5,6,7,8',
                                             'admin_status':'up', 'host_tx_status':'true'})

        # Case 1: get_xcvr_api() raises an exception
        task.on_port_update_event(port_change_event)
        mock_sfp.get_xcvr_api = MagicMock(side_effect=NotImplementedError)
        task.task_worker()
        assert mock_log_exception_traceback.call_count == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_FAILED

        # Case 2: is_flat_memory() raises AttributeError. In this case, CMIS SM should transition to READY state
        mock_xcvr_api = MagicMock()
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)
        mock_xcvr_api.is_flat_memory = MagicMock(side_effect=AttributeError)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.on_port_update_event(port_change_event)
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_READY

        # Case 2.5: get_module_type_abbreviation() returns unsupported module type. In this case, CMIS SM should transition to READY state
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='SFP')
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.on_port_update_event(port_change_event)
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_READY

        # Case 3: get_cmis_application_desired() raises an exception
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=False)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.on_port_update_event(port_change_event)
        task.get_cmis_host_lanes_mask = MagicMock()
        task.task_worker()
        assert mock_log_exception_traceback.call_count == 2
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_FAILED
        assert task.get_cmis_host_lanes_mask.call_count == 0

    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(side_effect = NotImplementedError))
    def test_DomInfoUpdateTask_task_run_with_exception(self):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        dom_info_update = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        exception_received = None
        trace = None
        try:
            dom_info_update.start()
            dom_info_update.join()
        except Exception as e1:
            exception_received = e1
            trace = traceback.format_exc()

        assert not dom_info_update.is_alive()
        assert(type(exception_received) == NotImplementedError)
        assert("NotImplementedError" in str(trace) and "effect" in str(trace))
        assert("sonic-xcvrd/xcvrd/dom/dom_mgr.py" in str(trace))
        assert("subscribe_port_config_change" in str(trace))

    @patch('xcvrd.xcvrd.SfpStateUpdateTask.init', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(side_effect = NotImplementedError))
    def test_SfpStateUpdateTask_task_run_with_exception(self):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        sfp_state_update = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        exception_received = None
        trace = None
        try:
            sfp_state_update.start()
            sfp_state_update.join()
        except Exception as e1:
            exception_received = e1
            trace = traceback.format_exc()

        assert not sfp_state_update.is_alive()
        assert(type(exception_received) == NotImplementedError)
        assert("NotImplementedError" in str(trace) and "effect" in str(trace))
        assert("sonic-xcvrd/xcvrd/xcvrd.py" in str(trace))
        assert("subscribe_port_config_change" in str(trace))

    @patch('xcvrd.xcvrd.SfpStateUpdateTask.is_alive', MagicMock(return_value = False))
    @patch('xcvrd.xcvrd.DomInfoUpdateTask.is_alive', MagicMock(return_value = False))
    @patch('xcvrd.xcvrd.DomThermalInfoUpdateTask.is_alive', MagicMock(return_value = False))
    @patch('xcvrd.cmis.CmisManagerTask.is_alive', MagicMock(return_value = False))
    @patch('xcvrd.xcvrd.SffManagerTask.is_alive', MagicMock(return_value=False))
    @patch('xcvrd.cmis.CmisManagerTask.join', MagicMock(side_effect=NotImplementedError))
    @patch('xcvrd.cmis.CmisManagerTask.start', MagicMock())
    @patch('xcvrd.xcvrd.SffManagerTask.start', MagicMock())
    @patch('xcvrd.xcvrd.DomInfoUpdateTask.start', MagicMock())
    @patch('xcvrd.xcvrd.DomThermalInfoUpdateTask.start', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.start', MagicMock())
    @patch('xcvrd.xcvrd.DaemonXcvrd.deinit', MagicMock())
    @patch('os.kill')
    @patch('xcvrd.xcvrd.DaemonXcvrd.init')
    @patch('xcvrd.xcvrd.DomInfoUpdateTask.join')
    @patch('xcvrd.xcvrd.DomThermalInfoUpdateTask.join')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.join')
    @patch('xcvrd.xcvrd.SffManagerTask.join')
    def test_DaemonXcvrd_run_with_exception(self, mock_task_join_sff, mock_task_join_sfp,
                                            mock_task_join_dom, mock_task_join_dom_thermal,
                                            mock_init, mock_os_kill):
        mock_init.return_value = PortMapping()
        xcvrd = DaemonXcvrd(SYSLOG_IDENTIFIER)
        xcvrd.enable_sff_mgr = True
        xcvrd.dom_temperature_poll_interval = 10
        xcvrd.load_feature_flags = MagicMock()
        xcvrd.stop_event.wait = MagicMock()
        # init() is mocked out, so populate the pluggable port dict directly.
        # CmisManagerTask is only created when there is at least one pluggable port.
        xcvrd.sfp_obj_dict = {1: MagicMock()}
        xcvrd.run()

        assert len(xcvrd.threads) == 5
        assert mock_init.call_count == 1
        assert mock_task_join_sff.call_count == 1
        assert mock_task_join_sfp.call_count == 1
        assert mock_task_join_dom.call_count == 1
        assert mock_task_join_dom_thermal.call_count == 1
        assert mock_os_kill.call_count == 1

class TestXcvrdScript(object):

    from sonic_platform_base.sonic_xcvr.api.public.c_cmis import CCmisApi
    from sonic_platform_base.sonic_xcvr.api.public.sff8636 import Sff8636Api
    from sonic_platform_base.sonic_xcvr.api.public.sff8436 import Sff8436Api
    @pytest.mark.parametrize("mock_class, expected_return_value", [
        (CmisApi, True),
        (CCmisApi, True),
        (Sff8636Api, False),
        (Sff8436Api, False)
    ])
    def test_is_cmis_api(self, mock_class, expected_return_value):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.__class__ = mock_class
        assert common.is_cmis_api(mock_xcvr_api) == expected_return_value

    def test_get_state_db_port_table_val_by_key(self):
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        port_mapping = PortMapping()

        assert xcvr_table_helper.get_state_db_port_table_val_by_key("Ethernet0", None, NPU_SI_SETTINGS_SYNC_STATUS_KEY) == None

        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        xcvr_table_helper.get_state_port_tbl = MagicMock(return_value=None)
        assert xcvr_table_helper.get_state_db_port_table_val_by_key("Ethernet0", port_mapping, NPU_SI_SETTINGS_SYNC_STATUS_KEY) == None

        mock_state_port_table = MagicMock()
        xcvr_table_helper.get_state_port_tbl = MagicMock(return_value=mock_state_port_table)
        mock_state_port_table.get = MagicMock(return_value=(None, None))
        assert xcvr_table_helper.get_state_db_port_table_val_by_key("Ethernet0", port_mapping, NPU_SI_SETTINGS_SYNC_STATUS_KEY) == None

        mock_state_port_table.get = MagicMock(return_value=(True, {'A' : 'B'}))
        assert xcvr_table_helper.get_state_db_port_table_val_by_key("Ethernet0", port_mapping, NPU_SI_SETTINGS_SYNC_STATUS_KEY) == None
        mock_state_port_table.get = MagicMock(return_value=(True, {NPU_SI_SETTINGS_SYNC_STATUS_KEY : NPU_SI_SETTINGS_DEFAULT_VALUE}))
        assert xcvr_table_helper.get_state_db_port_table_val_by_key("Ethernet0", port_mapping, NPU_SI_SETTINGS_SYNC_STATUS_KEY) == NPU_SI_SETTINGS_DEFAULT_VALUE

    def test_is_npu_si_settings_update_required(self):
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        port_mapping = PortMapping()
        xcvr_table_helper.get_state_db_port_table_val_by_key = MagicMock(side_effect=[None, NPU_SI_SETTINGS_NOTIFIED_VALUE])
        assert xcvr_table_helper.is_npu_si_settings_update_required("Ethernet0", port_mapping)
        assert not xcvr_table_helper.is_npu_si_settings_update_required("Ethernet0", port_mapping)

    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_transceiver_firmware_info', MagicMock(return_value={'active_firmware': '2.1.1',
                                                                              'inactive_firmware': '1.2.4'}))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_is_flat_memory', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence')
    def test_post_port_sfp_firmware_info_to_db(self, mock_get_presence):
        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_physical_to_logical = MagicMock(return_value=["Ethernet0", "Ethernet4"])
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        dom_info_update = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        firmware_info_tbl = Table("STATE_DB", TRANSCEIVER_FIRMWARE_INFO_TABLE)

        # Test 1: stop_event is set - should not update table
        stop_event.set()
        dom_info_update.post_port_sfp_firmware_info_to_db(logical_port_name, port_mapping, firmware_info_tbl, stop_event)
        assert firmware_info_tbl.get_size() == 0

        # Test 2: transceiver not present - should not update table
        stop_event.clear()
        mock_get_presence.return_value = False
        dom_info_update.post_port_sfp_firmware_info_to_db(logical_port_name, port_mapping, firmware_info_tbl, stop_event)
        assert firmware_info_tbl.get_size() == 0

        # Test 3: transceiver present - should update table for both logical ports
        mock_get_presence.return_value = True
        dom_info_update.post_port_sfp_firmware_info_to_db(logical_port_name, port_mapping, firmware_info_tbl, stop_event)
        # Verify firmware info is posted for Ethernet0 (2 entries: active + inactive firmware)
        assert firmware_info_tbl.get_size_for_key(logical_port_name) == 2
        # Verify firmware info is also posted for Ethernet4 (2 entries: active + inactive firmware)
        assert firmware_info_tbl.get_size_for_key("Ethernet4") == 2
        # Verify total table has 2 logical ports (keys)
        assert firmware_info_tbl.get_size() == 2

    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_transceiver_firmware_info', MagicMock(return_value={'active_firmware': '2.1.1',
                                                                              'inactive_firmware': '1.2.4'}))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_is_flat_memory', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence')
    def test_post_port_sfp_firmware_info_to_db_lport_list_None(self, mock_get_presence):
        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_physical_to_logical = MagicMock(return_value=None)
        port_mapping.logical_port_name_to_physical_port_list = MagicMock(return_value=[0])
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        dom_info_update = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        firmware_info_tbl = MagicMock()
        firmware_info_tbl.get_size.return_value = 0
        stop_event.set()
        dom_info_update.post_port_sfp_firmware_info_to_db(logical_port_name, port_mapping, firmware_info_tbl, stop_event)
        assert firmware_info_tbl.get_size() == 0
        stop_event.clear()
        mock_get_presence.return_value = False
        dom_info_update.post_port_sfp_firmware_info_to_db(logical_port_name, port_mapping, firmware_info_tbl, stop_event)
        assert firmware_info_tbl.get_size() == 0
        mock_get_presence.return_value = True
        dom_info_update.post_port_sfp_firmware_info_to_db(logical_port_name, port_mapping, firmware_info_tbl, stop_event)
        assert firmware_info_tbl.set.call_count == 0

    @pytest.mark.parametrize(
        "restore_count, system_enabled, expected",
        [
            (1, None, True),
            (0, None, False),
            ("2", None, True),
            ("0", None, False),
            (None, "true", True),
            (None, "false", False),
            (None, None, False),
        ]
    )
    def test_is_syncd_warm_restore_complete_valid_cases(self, restore_count, system_enabled, expected):
        mock_db = MagicMock()
        mock_db.hget.side_effect = lambda table, key: (
            restore_count if "WARM_RESTART_TABLE|syncd" in table else system_enabled
        )

        with patch("xcvrd.xcvrd_utilities.common.daemon_base.db_connect", return_value=mock_db):
            assert is_syncd_warm_restore_complete() == expected

    def test_is_syncd_warm_restore_complete_invalid_restore_count(self):
        # restore_count = "abc" triggers ValueError in int("abc")
        mock_db = MagicMock()
        mock_db.hget.side_effect = lambda table, key: (
            "abc" if "WARM_RESTART_TABLE|syncd" in table else None
        )

        with patch("xcvrd.xcvrd_utilities.common.daemon_base.db_connect", return_value=mock_db):
            result = is_syncd_warm_restore_complete()
            assert result is False

    @pytest.mark.parametrize(
        "namespace, restore_count, expected",
        [
            ('', 1, True),              # Default namespace
            ('asic0', 1, True),         # Multi-ASIC namespace asic0
            ('asic1', 1, True),         # Multi-ASIC namespace asic1
            ('asic0', 0, False),        # No warm restore for asic0
            ('asic1', 0, False),        # No warm restore for asic1
        ]
    )
    def test_is_syncd_warm_restore_complete_with_namespace(self, namespace, restore_count, expected):
        """Test is_syncd_warm_restore_complete with different namespaces for multi-ASIC support"""
        mock_db = MagicMock()
        mock_db.hget.side_effect = lambda table, key: (
            restore_count if "WARM_RESTART_TABLE|syncd" in table else None
        )

        with patch("xcvrd.xcvrd_utilities.common.daemon_base.db_connect", return_value=mock_db) as mock_connect:
            result = is_syncd_warm_restore_complete(namespace)
            assert result == expected
            # Verify db_connect was called with the correct namespace
            mock_connect.assert_called_with("STATE_DB", namespace=namespace)

    def test_post_port_dom_sensor_info_to_db(self):
        def mock_get_transceiver_dom_sensor_real_value(physical_port):
            return {
                'temperature': '22.75',
                'voltage': '0.5',
                'rx1power': '0.7',
                'rx2power': '0.7',
                'rx3power': '0.7',
                'rx4power': '0.7',
                'rx5power': '0.7',
                'rx6power': '0.7',
                'rx7power': '0.7',
                'rx8power': '0.7',
                'tx1bias': '0.7',
                'tx2bias': '0.7',
                'tx3bias': '0.7',
                'tx4bias': '0.7',
                'tx5bias': '0.7',
                'tx6bias': '0.7',
                'tx7bias': '0.7',
                'tx8bias': '0.7',
                'tx1power': '0.7',
                'tx2power': '0.7',
                'tx3power': '0.7',
                'tx4power': '0.7',
                'tx5power': '0.7',
                'tx6power': '0.7',
                'tx7power': '0.7',
                'tx8power': '0.7',
            }

        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_logical_to_physical = MagicMock(return_value=[0])
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        mock_sfp_obj_dict = {0 : MagicMock()}

        dom_db_utils = DOMDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, helper_logger)
        dom_db_utils.dom_utils = MagicMock()
        dom_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=False)
        dom_db_utils.xcvrd_utils.is_transceiver_flat_memory = MagicMock(return_value=False)
        dom_tbl = Table("STATE_DB", TRANSCEIVER_DOM_SENSOR_TABLE)
        dom_db_utils.xcvr_table_helper.get_dom_tbl = MagicMock(return_value=dom_tbl)
        dom_db_utils.dom_utils.get_transceiver_dom_sensor_real_value = MagicMock(return_value=None)
        assert dom_tbl.get_size() == 0

        # Ensure table is empty asic_index is None
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=None)
        dom_db_utils.post_port_dom_sensor_info_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0

        # Set asic_index to 0
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)

        # Ensure table is empty if stop_event is set
        stop_event.set()
        dom_db_utils.post_port_dom_sensor_info_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0
        stop_event.clear()

        # Ensure table is empty if transceiver is not present
        dom_db_utils.post_port_dom_sensor_info_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0
        dom_db_utils.return_value = True

        # Ensure table is empty if get_values_func returns None
        dom_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=True)
        dom_db_utils.post_port_dom_sensor_info_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0

        # Ensure table is populated if get_values_func returns valid values
        db_cache = {}
        dom_db_utils.dom_utils.get_transceiver_dom_sensor_real_value = MagicMock(side_effect=mock_get_transceiver_dom_sensor_real_value)
        dom_db_utils.post_port_dom_sensor_info_to_db(logical_port_name, db_cache=db_cache)
        assert dom_tbl.get_size_for_key(logical_port_name) == 27

        # Ensure db_cache is populated correctly
        assert db_cache.get(0) is not None
        dom_db_utils.dom_utils.get_transceiver_dom_sensor_real_value = MagicMock(return_value=None)
        dom_db_utils.post_port_dom_sensor_info_to_db(logical_port_name, db_cache=db_cache)
        assert dom_tbl.get_size_for_key(logical_port_name) == 27

    def test_post_port_dom_temperature_info_to_db(self):
        def mock_get_transceiver_dom_temperature(physical_port):
            return {
                'temperature': '68.75',
            }

        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_logical_to_physical = MagicMock(return_value=[0])
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        mock_sfp_obj_dict = {0 : MagicMock()}

        dom_db_utils = DOMDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, helper_logger)
        dom_db_utils.dom_utils = MagicMock()
        dom_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=False)
        dom_db_utils.xcvrd_utils.is_transceiver_flat_memory = MagicMock(return_value=False)
        dom_tbl = Table("STATE_DB", TRANSCEIVER_DOM_TEMPERATURE_TABLE)
        dom_db_utils.xcvr_table_helper.get_dom_temperature_tbl = MagicMock(return_value=dom_tbl)
        dom_db_utils.dom_utils.get_transceiver_dom_temperature = MagicMock(return_value=None)
        assert dom_tbl.get_size() == 0

        # Ensure table is empty asic_index is None
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=None)
        dom_db_utils.post_port_dom_temperature_info_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0

        # Set asic_index to 0
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)

        # Ensure table is empty if stop_event is set
        stop_event.set()
        dom_db_utils.post_port_dom_temperature_info_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0
        stop_event.clear()

        # Ensure table is empty if transceiver is not present
        dom_db_utils.post_port_dom_temperature_info_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0
        dom_db_utils.return_value = True

        # Ensure table is empty if get_values_func returns None
        dom_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=True)
        dom_db_utils.post_port_dom_temperature_info_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0

        # Ensure table is populated if get_values_func returns valid values
        db_cache = {}
        dom_db_utils.dom_utils.get_transceiver_dom_temperature = MagicMock(side_effect=mock_get_transceiver_dom_temperature)
        dom_db_utils.post_port_dom_temperature_info_to_db(logical_port_name, db_cache=db_cache)
        assert dom_tbl.get_size_for_key(logical_port_name) == 2

        # Ensure db_cache is populated correctly
        assert db_cache.get(0) is not None
        dom_db_utils.dom_utils.get_transceiver_dom_temperature = MagicMock(return_value=None)
        dom_db_utils.post_port_dom_temperature_info_to_db(logical_port_name, db_cache=db_cache)
        assert dom_tbl.get_size_for_key(logical_port_name) == 2

    def test_post_port_dom_flags_to_db(self):
        def mock_get_transceiver_dom_flags(physical_port):
            return {
                "temphighalarm": "False",
                "templowalarm": "False",
                "temphighwarning": "False",
                "templowwarning": "False",
                "vcchighalarm": "False",
                "vcclowalarm": "False",
                "vcchighwarning": "False",
                "vcclowwarning": "False",
                "lasertemphighalarm": "False",
                "lasertemplowalarm": "False",
                "lasertemphighwarning": "False",
                "lasertemplowwarning": "False",
                "tx1powerHAlarm": "False",
                "tx1powerLAlarm": "False",
                "tx1powerHWarning": "False",
                "tx1powerLWarning": "False",
                "tx2powerHAlarm": "False",
                "tx2powerLAlarm": "False",
                "tx2powerHWarning": "False",
                "tx2powerLWarning": "False"
            }

        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_logical_to_physical = MagicMock(return_value=[0])
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        mock_sfp_obj_dict = {0 : MagicMock()}

        dom_db_utils = DOMDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, helper_logger)
        dom_db_utils.dom_utils = MagicMock()
        dom_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=False)
        dom_db_utils.xcvrd_utils.is_transceiver_flat_memory = MagicMock(return_value=False)
        dom_tbl = Table("STATE_DB", TRANSCEIVER_DOM_FLAG_TABLE)
        dom_db_utils.xcvr_table_helper.get_dom_flag_tbl = MagicMock(return_value=dom_tbl)
        dom_db_utils.dom_utils.get_transceiver_dom_flags = MagicMock(return_value=None)
        dom_db_utils._update_flag_metadata_tables = MagicMock()
        assert dom_tbl.get_size() == 0

        # Ensure table is empty asic_index is None
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=None)
        dom_db_utils.post_port_dom_flags_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0

        # Set asic_index to 0
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)

        # Ensure table is empty if stop_event is set
        stop_event.set()
        dom_db_utils.post_port_dom_flags_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0
        stop_event.clear()

        # Ensure table is empty if transceiver is not present
        dom_db_utils.post_port_dom_flags_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0
        dom_db_utils.return_value = True

        # Ensure table is empty if get_values_func returns None
        dom_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=True)
        dom_db_utils.post_port_dom_flags_to_db(logical_port_name)
        assert dom_tbl.get_size() == 0

        # Ensure table is populated if get_values_func returns valid values
        db_cache = {}
        dom_db_utils.dom_utils.get_transceiver_dom_flags = MagicMock(side_effect=mock_get_transceiver_dom_flags)
        dom_db_utils.post_port_dom_flags_to_db(logical_port_name, db_cache=db_cache)
        assert dom_tbl.get_size_for_key(logical_port_name) == 21
        assert dom_db_utils._update_flag_metadata_tables.call_count == 1

        # Reset the mock to clear the call count
        dom_db_utils._update_flag_metadata_tables.reset_mock()

        # Ensure db_cache is populated correctly
        assert db_cache.get(0) is not None
        dom_db_utils.dom_utils.get_transceiver_dom_flags = MagicMock(return_value=None)
        dom_db_utils.post_port_dom_flags_to_db(logical_port_name, db_cache=db_cache)
        assert dom_tbl.get_size_for_key(logical_port_name) == 21
        assert dom_db_utils._update_flag_metadata_tables.call_count == 0

    @pytest.mark.parametrize("flag_value_table, flag_value_table_found, current_value, expected_change_count, expected_set_time, expected_clear_time", [
        (None, False, 'N/A', None, None, None),
        (MagicMock(), False, 'N/A', '0', 'never', 'never'),
        (MagicMock(), False, True, '0', 'never', 'never'),
        (MagicMock(), False, False, '0', 'never', 'never'),
        (MagicMock(), True, 'N/A', 0, 'never', 'never'),
        (MagicMock(), True, True, '2', 'Thu Jan 09 21:50:24 2025', None),
        (MagicMock(), True, False, '2', None, 'Thu Jan 09 21:50:24 2025')
    ])
    @patch('xcvrd.xcvrd.helper_logger')
    def test_update_flag_metadata_tables(self, mock_logger, flag_value_table, flag_value_table_found, current_value, expected_change_count, expected_set_time, expected_clear_time):
        def field_value_pairs_to_dict(fvp):
            return {k: v for k, v in fvp}

        logical_port_name = "Ethernet0"
        field_name = "test_field"
        flag_values_dict_update_time = "Thu Jan 09 21:50:24 2025"
        table_name_for_logging = "test_table"

        # Mock the tables
        flag_change_count_table = MagicMock()
        flag_last_set_time_table = MagicMock()
        flag_last_clear_time_table = MagicMock()

        if flag_value_table is not None:
            # Mock the return values for get
            flag_value_table.get.return_value = (flag_value_table_found, {field_name: '0'} if flag_value_table_found else {})
        flag_change_count_table.get.return_value = (True, {field_name: '1'})
        mock_curr_flag_dict = {field_name: current_value}

        mock_sfp_obj_dict = MagicMock()
        port_mapping = PortMapping()
        stop_event = threading.Event()
        db_utils = DBUtils(mock_sfp_obj_dict, port_mapping, stop_event, mock_logger)
        # Call the function
        db_utils._update_flag_metadata_tables(logical_port_name, mock_curr_flag_dict,
                                            flag_values_dict_update_time, flag_value_table,
                                            flag_change_count_table, flag_last_set_time_table,
                                            flag_last_clear_time_table, table_name_for_logging)

        if flag_value_table is None:
            mock_logger.log_error.assert_called_once_with(f"flag_value_table {table_name_for_logging} is None for port {logical_port_name}")
        elif not flag_value_table_found:
            flag_change_count_table.set.assert_called_once()
            flag_last_set_time_table.set.assert_called_once()
            flag_last_clear_time_table.set.assert_called_once()
            assert field_value_pairs_to_dict(flag_change_count_table.set.call_args[0][1]) == {field_name: '0'}
            assert field_value_pairs_to_dict(flag_last_set_time_table.set.call_args[0][1]) == {field_name: 'never'}
            assert field_value_pairs_to_dict(flag_last_clear_time_table.set.call_args[0][1]) == {field_name: 'never'}
        else:
            if current_value == 'N/A':
                flag_change_count_table.set.assert_not_called()
                flag_last_set_time_table.set.assert_not_called()
                flag_last_clear_time_table.set.assert_not_called()
            else:
                flag_change_count_table.set.assert_called_once()
                if current_value:
                    flag_last_set_time_table.set.assert_called_once()
                    assert field_value_pairs_to_dict(flag_change_count_table.set.call_args[0][1]) == {field_name: expected_change_count}
                    assert field_value_pairs_to_dict(flag_last_set_time_table.set.call_args[0][1]) == {field_name: expected_set_time}
                else:
                    flag_last_clear_time_table.set.assert_called_once()
                    assert field_value_pairs_to_dict(flag_change_count_table.set.call_args[0][1]) == {field_name: expected_change_count}
                    assert field_value_pairs_to_dict(flag_last_clear_time_table.set.call_args[0][1]) == {field_name: expected_clear_time}

    def test_post_flag_values_from_dict_to_db(self):
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        db_utils = DBUtils({1: MagicMock()}, port_mapping, threading.Event(), MagicMock())
        flag_tables = FlagTables(
            flag_tbl=Table('STATE_DB', 'flag_tbl'),
            change_count_tbl=Table('STATE_DB', 'change_count_tbl'),
            set_time_tbl=Table('STATE_DB', 'set_time_tbl'),
            clear_time_tbl=Table('STATE_DB', 'clear_time_tbl'),
        )

        # Emulate first publish from the DOM polling, setting the baseline to False.
        db_utils.post_flag_values_from_dict_to_db('Ethernet0', {'tx1fault': False}, flag_tables, 'DOM flags')
        assert dict(flag_tables.flag_tbl.get('Ethernet0')[1])['tx1fault'] == 'False'
        assert dict(flag_tables.change_count_tbl.get('Ethernet0')[1]) == {'tx1fault': '0'}
        assert dict(flag_tables.set_time_tbl.get('Ethernet0')[1]) == {'tx1fault': db_utils.NEVER}
        assert dict(flag_tables.clear_time_tbl.get('Ethernet0')[1]) == {'tx1fault': db_utils.NEVER}

        # Test flag being set
        set_time = 'Wed Nov 11 00:00:00 2026'
        with patch.object(db_utils, 'get_current_time', return_value=set_time):
            db_utils.post_flag_values_from_dict_to_db('Ethernet0', {'tx1fault': True}, flag_tables, 'DOM flags')

        assert dict(flag_tables.flag_tbl.get('Ethernet0')[1])['tx1fault'] == 'True'
        assert dict(flag_tables.change_count_tbl.get('Ethernet0')[1]) == {'tx1fault': '1'}
        assert dict(flag_tables.set_time_tbl.get('Ethernet0')[1]) == {'tx1fault': set_time}
        assert dict(flag_tables.clear_time_tbl.get('Ethernet0')[1]) == {'tx1fault': db_utils.NEVER}

        # Test flag being cleared
        clear_time = 'Wed Nov 11 00:01:00 2026'
        with patch.object(db_utils, 'get_current_time', return_value=clear_time):
            db_utils.post_flag_values_from_dict_to_db('Ethernet0', {'tx1fault': False}, flag_tables, 'DOM flags')

        assert dict(flag_tables.flag_tbl.get('Ethernet0')[1])['tx1fault'] == 'False'
        assert dict(flag_tables.change_count_tbl.get('Ethernet0')[1]) == {'tx1fault': '2'}
        assert dict(flag_tables.set_time_tbl.get('Ethernet0')[1]) == {'tx1fault': set_time}
        assert dict(flag_tables.clear_time_tbl.get('Ethernet0')[1]) == {'tx1fault': clear_time}

    def test_post_port_dom_thresholds_to_db(self):
        def mock_get_transceiver_dom_thresholds(physical_port):
            return {
                "temphighalarm": "75.0",
                "templowalarm": "-5.0",
                "temphighwarning": "72.0",
                "templowwarning": "-2.0",
                "vcchighalarm": "3.63",
                "vcclowalarm": "2.97",
                "vcchighwarning": "3.465",
                "vcclowwarning": "3.135",
                "rxpowerhighalarm": "6.2",
                "rxpowerlowalarm": "-11.198",
                "rxpowerhighwarning": "4.2",
                "rxpowerlowwarning": "-9.201",
            }

        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_logical_to_physical = MagicMock(return_value=[0])
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        mock_sfp_obj_dict = {0 : MagicMock()}

        dom_db_utils = DOMDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, helper_logger)
        dom_db_utils.dom_utils = MagicMock()
        dom_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=False)
        dom_db_utils.xcvrd_utils.is_transceiver_flat_memory = MagicMock(return_value=False)
        dom_threshold_tbl = Table("STATE_DB", TRANSCEIVER_DOM_THRESHOLD_TABLE)
        dom_db_utils.xcvr_table_helper.get_dom_threshold_tbl = MagicMock(return_value=dom_threshold_tbl)
        dom_db_utils.dom_utils.get_transceiver_dom_thresholds = MagicMock(return_value=None)
        assert dom_threshold_tbl.get_size() == 0

        # Ensure table is empty asic_index is None
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=None)
        dom_db_utils.post_port_dom_thresholds_to_db(logical_port_name)
        assert dom_threshold_tbl.get_size() == 0

        # Set asic_index to 0
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)

        # Ensure table is empty if stop_event is set
        stop_event.set()
        dom_db_utils.post_port_dom_thresholds_to_db(logical_port_name)
        assert dom_threshold_tbl.get_size() == 0
        stop_event.clear()

        # Ensure table is empty if transceiver is not present
        dom_db_utils.post_port_dom_thresholds_to_db(logical_port_name)
        assert dom_threshold_tbl.get_size() == 0
        dom_db_utils.return_value = True

        # Ensure table is empty if get_values_func returns None
        dom_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=True)
        dom_db_utils.post_port_dom_thresholds_to_db(logical_port_name)
        assert dom_threshold_tbl.get_size() == 0

        # Ensure table is populated if get_values_func returns valid values
        db_cache = {}
        dom_db_utils.dom_utils.get_transceiver_dom_thresholds = MagicMock(side_effect=mock_get_transceiver_dom_thresholds)
        dom_db_utils.post_port_dom_thresholds_to_db(logical_port_name, db_cache=db_cache)
        assert dom_threshold_tbl.get_size_for_key(logical_port_name) == 13

        # Ensure db_cache is populated correctly
        assert db_cache.get(0) is not None
        dom_db_utils.dom_utils.get_transceiver_dom_thresholds = MagicMock(return_value=None)
        dom_db_utils.post_port_dom_thresholds_to_db(logical_port_name, db_cache=db_cache)
        assert dom_threshold_tbl.get_size_for_key(logical_port_name) == 13

    def test_post_port_vdm_thresholds_to_db(self):
        def mock_get_vdm_threshold_values_func(physical_port):
            return {
                f'laser_temperature_media_{i}_halarm': 90.0 for i in range(1, 9)
            } | {
                f'laser_temperature_media_{i}_lalarm': -5.0 for i in range(1, 9)
            } | {
                f'laser_temperature_media_{i}_hwarn': 85.0 for i in range(1, 9)
            } | {
                f'laser_temperature_media_{i}_lwarn': 0.0 for i in range(1, 9)
            }

        VDM_THRESHOLD_TABLES = {f'vdm_{t}_threshold_tbl': {} for t in VDM_THRESHOLD_TYPES}
        for t in VDM_THRESHOLD_TYPES:
            VDM_THRESHOLD_TABLES[f'vdm_{t}_threshold_tbl'][0] = Table("STATE_DB", f'TRANSCEIVER_VDM_{t.upper()}_THRESHOLD')
        def mock_get_vdm_threshold_table_func(asic_id, threshold_type):
            return VDM_THRESHOLD_TABLES[f'vdm_{threshold_type}_threshold_tbl'][0]

        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_logical_to_physical = MagicMock(return_value=[0])
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        for t in VDM_THRESHOLD_TYPES:
            assert VDM_THRESHOLD_TABLES[f'vdm_{t}_threshold_tbl'][0].get_size() == 0

        # Ensure table is empty if stop_event is set
        stop_event.set()
        mock_sfp_obj_dict = {0 : MagicMock()}
        vdm_db_utils = VDMDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, helper_logger)
        vdm_db_utils.vdm_utils = MagicMock()  # Ensure vdm_utils is a mock object
        vdm_db_utils.xcvr_table_helper.get_vdm_threshold_tbl = MagicMock(side_effect=mock_get_vdm_threshold_table_func)
        vdm_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=False)

        vdm_db_utils.post_port_vdm_thresholds_to_db(logical_port_name)
        for t in VDM_THRESHOLD_TYPES:
            assert VDM_THRESHOLD_TABLES[f'vdm_{t}_threshold_tbl'][0].get_size() == 0

        stop_event.clear()

        # Ensure table is empty if transceiver is not present
        vdm_db_utils.post_port_vdm_thresholds_to_db(logical_port_name)
        for t in VDM_THRESHOLD_TYPES:
            assert VDM_THRESHOLD_TABLES[f'vdm_{t}_threshold_tbl'][0].get_size() == 0

        vdm_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=True)

        # Ensure table is empty if transceiver is flat memory
        vdm_db_utils.xcvrd_utils.is_transceiver_flat_memory = MagicMock(return_value=True)
        vdm_db_utils.post_port_vdm_thresholds_to_db(logical_port_name)
        for t in VDM_THRESHOLD_TYPES:
            assert VDM_THRESHOLD_TABLES[f'vdm_{t}_threshold_tbl'][0].get_size() == 0
        vdm_db_utils.xcvrd_utils.is_transceiver_flat_memory = MagicMock(return_value=False)

        # Ensure table is empty if get_vdm_values_func returns None
        vdm_db_utils.vdm_utils.get_vdm_thresholds = MagicMock(return_value=None)
        vdm_db_utils.post_port_vdm_thresholds_to_db(logical_port_name)
        for t in VDM_THRESHOLD_TYPES:
            assert VDM_THRESHOLD_TABLES[f'vdm_{t}_threshold_tbl'][0].get_size() == 0

        # Ensure table is populated if get_vdm_values_func returns valid values
        db_cache = {}
        vdm_db_utils.vdm_utils.get_vdm_thresholds = MagicMock(side_effect=mock_get_vdm_threshold_values_func)
        vdm_db_utils.post_port_vdm_thresholds_to_db(logical_port_name, db_cache=db_cache)
        for t in VDM_THRESHOLD_TYPES:
           assert VDM_THRESHOLD_TABLES[f'vdm_{t}_threshold_tbl'][0].get_size_for_key(logical_port_name) == 9

        # Ensure db_cache is populated correctly
        assert db_cache.get(0) is not None
        vdm_db_utils.post_port_vdm_thresholds_to_db(logical_port_name, db_cache=db_cache)
        for t in VDM_THRESHOLD_TYPES:
            assert VDM_THRESHOLD_TABLES[f'vdm_{t}_threshold_tbl'][0].get_size_for_key(logical_port_name) == 9

    def test_post_port_vdm_real_values_from_dict_to_db(self):
        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_logical_to_physical = MagicMock(return_value=[0])
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        mock_sfp_obj_dict = {0 : MagicMock()}
        mock_sfp_obj_dict[0].get_presence.return_value = True
        mock_sfp_obj_dict[0].get_xcvr_api.return_value.is_flat_memory.return_value = False

        vdm_db_utils = VDMDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, helper_logger)
        diagnostic_tbl = Table("STATE_DB", TRANSCEIVER_VDM_REAL_VALUE_TABLE)
        vdm_db_utils.xcvr_table_helper.get_vdm_real_value_tbl = MagicMock(return_value=diagnostic_tbl)
        assert diagnostic_tbl.get_size() == 0

        # Ensure table is empty if asic_index is None
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=None)
        vdm_real_values = {
            f'laser_temperature_media{i}': 38 if i <= 4 else 'N/A' for i in range(1, 9)
        } | {
            f'esnr_media_input{i}': 23.1171875 for i in range(1, 9)
        }
        vdm_db_utils.post_port_vdm_real_values_from_dict_to_db(logical_port_name, vdm_real_values)
        assert diagnostic_tbl.get_size() == 0

        # Set asic_index to 0
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)

        # Ensure table is empty if vdm_real_values_dict is None
        vdm_db_utils.post_port_vdm_real_values_from_dict_to_db(logical_port_name, None)
        assert diagnostic_tbl.get_size() == 0

        # Ensure table is empty if vdm_real_values_dict is empty
        vdm_db_utils.post_port_vdm_real_values_from_dict_to_db(logical_port_name, {})
        assert diagnostic_tbl.get_size() == 0

        # Ensure table is populated if vdm_real_values_dict has valid values
        vdm_db_utils.post_port_vdm_real_values_from_dict_to_db(logical_port_name, vdm_real_values)
        assert diagnostic_tbl.get_size_for_key(logical_port_name) == 17

        # Ensure table is updated with new values
        vdm_real_values_updated = {
            'laser_temperature_media1': 40,
            'esnr_media_input1': 25.0
        }
        vdm_db_utils.post_port_vdm_real_values_from_dict_to_db(logical_port_name, vdm_real_values_updated)
        assert diagnostic_tbl.get_size_for_key(logical_port_name) == 3

    def test_post_port_transceiver_hw_status_to_db(self):
        def mock_get_transceiver_status(physical_port):
            return {
                "cmis_state": "READY",
                "module_state": "ModuleReady",
                "module_fault_cause": "No Fault detected",
                "DP1State": "DataPathActivated",
                "DP2State": "DataPathActivated",
                "DP3State": "DataPathActivated",
                "DP4State": "DataPathActivated",
                "DP5State": "DataPathActivated",
                "DP6State": "DataPathActivated",
                "DP7State": "DataPathActivated",
                "DP8State": "DataPathActivated"
            }

        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_logical_to_physical = MagicMock(return_value=[0])
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        mock_sfp_obj_dict = {0 : MagicMock()}

        status_db_utils = StatusDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, helper_logger)
        status_db_utils.status_utils = MagicMock()
        status_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=False)
        status_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_TABLE)
        status_db_utils.xcvr_table_helper.get_status_tbl = MagicMock(return_value=status_tbl)
        status_db_utils.status_utils.get_transceiver_status = MagicMock(return_value=None)
        assert status_tbl.get_size() == 0

        # Ensure table is empty asic_index is None
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=None)
        status_db_utils.post_port_transceiver_hw_status_to_db(logical_port_name)
        assert status_tbl.get_size() == 0

        # Set asic_index to 0
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)

        # Ensure table is empty if stop_event is set
        stop_event.set()
        status_db_utils.post_port_transceiver_hw_status_to_db(logical_port_name)
        assert status_tbl.get_size() == 0
        stop_event.clear()

        # Ensure table is empty if transceiver is not present
        status_db_utils.post_port_transceiver_hw_status_to_db(logical_port_name)
        assert status_tbl.get_size() == 0
        status_db_utils.return_value = True

        # Ensure table is empty if get_values_func returns None
        status_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=True)
        status_db_utils.post_port_transceiver_hw_status_to_db(logical_port_name)
        assert status_tbl.get_size() == 0

        # Ensure table is populated if get_values_func returns valid values
        db_cache = {}
        status_db_utils.status_utils.get_transceiver_status = MagicMock(side_effect=mock_get_transceiver_status)
        status_db_utils.xcvrd_utils.is_transceiver_flat_memory = MagicMock(return_value=False)
        status_db_utils.post_port_transceiver_hw_status_to_db(logical_port_name, db_cache=db_cache)
        assert status_db_utils.xcvrd_utils.is_transceiver_flat_memory.call_count == 0
        assert status_tbl.get_size_for_key(logical_port_name) == 12

        # Ensure db_cache is populated correctly
        assert db_cache.get(0) is not None
        status_db_utils.status_utils.get_transceiver_status = MagicMock(return_value=None)
        status_db_utils.post_port_transceiver_hw_status_to_db(logical_port_name, db_cache=db_cache)
        assert status_tbl.get_size_for_key(logical_port_name) == 12

    def test_post_port_transceiver_hw_status_flags_to_db(self):
        def mock_get_transceiver_status_flags(physical_port):
            return {
                "datapath_firmware_fault": "False",
                "module_firmware_fault": "False",
                "module_state_changed": "False",
                "tx1fault": "N/A",
                "tx2fault": "N/A",
                "tx3fault": "N/A",
                "tx4fault": "N/A",
                "tx5fault": "N/A",
                "tx6fault": "N/A",
                "tx7fault": "N/A",
                "tx8fault": "N/A"
            }

        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        port_mapping.get_logical_to_physical = MagicMock(return_value=[0])
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        mock_sfp_obj_dict = {0 : MagicMock()}

        status_db_utils = StatusDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, helper_logger)
        status_db_utils.status_utils = MagicMock()
        status_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=False)
        status_db_utils.xcvrd_utils.is_transceiver_flat_memory = MagicMock(return_value=False)
        status_flag_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_FLAG_TABLE)
        status_db_utils.xcvr_table_helper.get_status_flag_tbl = MagicMock(return_value=status_flag_tbl)
        status_db_utils.status_utils.get_transceiver_status_flags = MagicMock(return_value=None)
        status_db_utils._update_flag_metadata_tables = MagicMock()
        assert status_flag_tbl.get_size() == 0

        # Ensure table is empty asic_index is None
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=None)
        status_db_utils.post_port_transceiver_hw_status_flags_to_db(logical_port_name)
        assert status_flag_tbl.get_size() == 0

        # Set asic_index to 0
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)

        # Ensure table is empty if stop_event is set
        stop_event.set()
        status_db_utils.post_port_transceiver_hw_status_flags_to_db(logical_port_name)
        assert status_flag_tbl.get_size() == 0
        stop_event.clear()

        # Ensure table is empty if transceiver is not present
        status_db_utils.post_port_transceiver_hw_status_flags_to_db(logical_port_name)
        assert status_flag_tbl.get_size() == 0
        status_db_utils.return_value = True

        # Ensure table is empty if get_values_func returns None
        status_db_utils.xcvrd_utils.get_transceiver_presence = MagicMock(return_value=True)
        status_db_utils.post_port_transceiver_hw_status_flags_to_db(logical_port_name)
        assert status_flag_tbl.get_size() == 0

        # Ensure table is populated if get_values_func returns valid values
        db_cache = {}
        status_db_utils.status_utils.get_transceiver_status_flags = MagicMock(side_effect=mock_get_transceiver_status_flags)
        status_db_utils.post_port_transceiver_hw_status_flags_to_db(logical_port_name, db_cache=db_cache)
        assert status_flag_tbl.get_size_for_key(logical_port_name) == 12
        assert status_db_utils._update_flag_metadata_tables.call_count == 1

        # Reset the mock to clear the call count
        status_db_utils._update_flag_metadata_tables.reset_mock()

        # Ensure db_cache is populated correctly
        assert db_cache.get(0) is not None
        status_db_utils.status_utils.get_transceiver_status_flags = MagicMock(return_value=None)
        status_db_utils.post_port_transceiver_hw_status_flags_to_db(logical_port_name, db_cache=db_cache)
        assert status_flag_tbl.get_size_for_key(logical_port_name) == 12
        assert status_db_utils._update_flag_metadata_tables.call_count == 0

    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_transceiver_pm', MagicMock(return_value={'prefec_ber_avg': '0.0003407240007014899',
                                                                              'prefec_ber_min': '0.0006814479342250317',
                                                                              'prefec_ber_max': '0.0006833674050752236',
                                                                              'uncorr_frames_avg': '0.0',
                                                                              'uncorr_frames_min': '0.0',
                                                                              'uncorr_frames_max': '0.0', }))
    def test_post_port_pm_info_to_db(self):
        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        dom_info_update = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        pm_tbl = Table("STATE_DB", TRANSCEIVER_PM_TABLE)
        assert pm_tbl.get_size() == 0
        dom_info_update.post_port_pm_info_to_db(logical_port_name, port_mapping, pm_tbl, stop_event)
        assert pm_tbl.get_size_for_key(logical_port_name) == 6

    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    def test_del_port_sfp_dom_info_from_db(self):
        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        dom_tbl = Table("STATE_DB", TRANSCEIVER_DOM_SENSOR_TABLE)
        dom_threshold_tbl = Table("STATE_DB", TRANSCEIVER_DOM_THRESHOLD_TABLE)
        init_tbl = Table("STATE_DB", TRANSCEIVER_INFO_TABLE)
        pm_tbl = Table("STATE_DB", TRANSCEIVER_PM_TABLE)
        firmware_info_tbl = Table("STATE_DB", TRANSCEIVER_FIRMWARE_INFO_TABLE)
        common.del_port_sfp_dom_info_from_db(logical_port_name, port_mapping, [init_tbl, dom_tbl, dom_threshold_tbl, pm_tbl, firmware_info_tbl])
        assert dom_tbl.get_size() == 0

    @pytest.mark.parametrize("mock_found, mock_state, expected_cmis_state", [
        (True, CMIS_STATE_INSERTED, CMIS_STATE_INSERTED),
        (False, None, CMIS_STATE_UNKNOWN)
    ])
    def test_get_cmis_state_from_state_db(self, mock_found, mock_state, expected_cmis_state):
        status_tbl = MagicMock()
        status_tbl.hget.return_value = (mock_found, mock_state)
        assert common.get_cmis_state_from_state_db("Ethernet0", status_tbl) == expected_cmis_state

    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._wrapper_is_replaceable', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd._wrapper_get_transceiver_info', MagicMock(return_value={'type': '22.75',
                                                                                'vendor_rev': '0.5',
                                                                                'serial': '0.7',
                                                                                'manufacturer': '0.7',
                                                                                'model': '0.7',
                                                                                'vendor_oui': '0.7',
                                                                                'vendor_date': '0.7',
                                                                                'connector': '0.7',
                                                                                'encoding': '0.7',
                                                                                'ext_identifier': '0.7',
                                                                                'ext_rateselect_compliance': '0.7',
                                                                                'cable_type': '0.7',
                                                                                'cable_length': '0.7',
                                                                                'specification_compliance': '0.7',
                                                                                'nominal_bit_rate': '0.7',
                                                                                'application_advertisement': '0.7',
                                                                                'is_replaceable': '0.7',
                                                                                'dom_capability': '0.7',
                                                                                'active_firmware': '1.1',
                                                                                'inactive_firmware': '1.0',
                                                                                'hardware_rev': '1.0',
                                                                                'media_interface_code': '0.1',
                                                                                'host_electrical_interface': '0.1',
                                                                                'host_lane_count': 8,
                                                                                'media_lane_count': 1,
                                                                                'host_lane_assignment_option': 1,
                                                                                'media_lane_assignment_option': 1,
                                                                                'active_apsel_hostlane1': 1,
                                                                                'active_apsel_hostlane2': 1,
                                                                                'active_apsel_hostlane3': 1,
                                                                                'active_apsel_hostlane4': 1,
                                                                                'active_apsel_hostlane5': 1,
                                                                                'active_apsel_hostlane6': 1,
                                                                                'active_apsel_hostlane7': 1,
                                                                                'active_apsel_hostlane8': 1,
                                                                                'media_interface_technology': '1',
                                                                                'cmis_rev': '5.0',
                                                                                'supported_max_tx_power': 1.0,
                                                                                'supported_min_tx_power': -15.0,
                                                                                'supported_max_laser_freq': 196100,
                                                                                'supported_min_laser_freq': 191300}))
    def test_post_port_info_to_db(self):
        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        dom_tbl = Table("STATE_DB", TRANSCEIVER_DOM_SENSOR_TABLE)
        transceiver_dict = {}
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task.post_port_info_to_db(logical_port_name, port_mapping, dom_tbl, transceiver_dict, stop_event)

    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=False))
    def test_post_port_info_to_db_with_sfp_not_present(self):
        logical_port_name = "Ethernet0"
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        intf_tbl = Table("STATE_DB", TRANSCEIVER_INFO_TABLE)
        transceiver_dict = {}
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task.post_port_info_to_db(logical_port_name, port_mapping, intf_tbl , transceiver_dict, stop_event)
        assert common._wrapper_get_presence.call_count == 1

    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd.platform_sfputil', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._wrapper_is_replaceable', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd._wrapper_get_transceiver_info', MagicMock(return_value={'type': '22.75',
                                                                                'vendor_rev': '0.5',
                                                                                'serial': '0.7',
                                                                                'manufacturer': '0.7',
                                                                                'model': '0.7',
                                                                                'vendor_oui': '0.7',
                                                                                'vendor_date': '0.7',
                                                                                'connector': '0.7',
                                                                                'encoding': '0.7',
                                                                                'ext_identifier': '0.7',
                                                                                'ext_rateselect_compliance': '0.7',
                                                                                'cable_type': '0.7',
                                                                                'cable_length': '0.7',
                                                                                'specification_compliance': '0.7',
                                                                                'nominal_bit_rate': '0.7',
                                                                                'application_advertisement': '0.7',
                                                                                'is_replaceable': '0.7',
                                                                                'dom_capability': '0.7', }))
    @patch('swsscommon.swsscommon.WarmStart', MagicMock())
    def test_post_port_sfp_info_and_dom_thr_to_db_once(self):
        port_mapping = PortMapping()
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        port_mapping.handle_port_change_event(port_change_event)
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task._post_port_sfp_info_and_dom_thr_to_db_once(port_mapping, xcvr_table_helper, stop_event)

    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortMapping.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd.platform_sfputil', MagicMock(return_value=[0]))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._wrapper_is_replaceable', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    def test_init_port_sfp_status_sw_tbl(self):
        port_mapping = PortMapping()
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        port_mapping.handle_port_change_event(port_change_event)
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task._init_port_sfp_status_sw_tbl(port_mapping, xcvr_table_helper, stop_event)

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.common.update_port_transceiver_status_table_sw')
    def test_init_port_sfp_status_sw_tbl_no_physical_port_found(self, mock_update_status):
        """
        Test that when a logical port has no physical port, we successfully mark the transceiver
        as removed and move on to the next logical port.
        """
        port_mapping = PortMapping()
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        port_mapping.handle_port_change_event(port_change_event)
        # Simulate the "no physical ports found" condition
        port_mapping.logical_port_name_to_physical_port_list = MagicMock(return_value=None)
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task._init_port_sfp_status_sw_tbl(port_mapping, xcvr_table_helper, stop_event)

        # The port with no physical mapping should be marked REMOVED
        mock_update_status.assert_called_once()
        assert mock_update_status.call_args.args[0] == 'Ethernet0'
        assert mock_update_status.call_args.args[2] == SFP_STATUS_REMOVED

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.common.update_port_transceiver_status_table_sw')
    def test_init_port_sfp_status_sw_tbl_unowned_port_skipped(self, mock_update_status):
        """
        Test that a logical port whose physical ports belong to another task is skipped without
        touching TRANSCEIVER_STATUS_SW.
        """
        port_mapping = PortMapping()
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        port_mapping.handle_port_change_event(port_change_event)
        # Physical port 1 is mapped but not in this task's port dict, so another task owns it
        mock_sfp_obj_dict = {2: MagicMock()}
        stop_event = threading.Event()
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task._init_port_sfp_status_sw_tbl(port_mapping, xcvr_table_helper, stop_event)

        mock_update_status.assert_not_called()

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._wrapper_is_replaceable', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd._wrapper_get_transceiver_info', MagicMock(return_value=None))
    @pytest.mark.parametrize('startup_pass', ['info', 'status'])
    def test_startup_inventory_revokes_each_absent_cage_before_next(self, startup_pass):
        port_mapping = PortMapping()
        for lport, pport in (('Ethernet0', 1), ('Ethernet8', 2)):
            port_mapping.handle_port_change_event(PortChangeEvent(lport, pport, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock(), 2: MagicMock()},
                                  stop_event, threading.Event())
        log = []
        task.cmis_absence_callback = MagicMock(side_effect=lambda pports, *_: log.append(('revoke', *pports)))

        def presence(pport):
            log.append(('presence', pport))
            return pport == 2

        with patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', side_effect=presence), \
                patch('xcvrd.xcvrd.common.update_port_transceiver_status_table_sw',
                      side_effect=lambda lport, *_: log.append(('status', lport))):
            if startup_pass == 'info':
                task.post_port_info_to_db('Ethernet0', port_mapping, MagicMock(), {}, stop_event)
                task.post_port_info_to_db('Ethernet8', port_mapping, MagicMock(), {}, stop_event)
            else:
                task._init_port_sfp_status_sw_tbl(port_mapping, task.xcvr_table_helper, stop_event)
        # Cage 1 loses its proof as soon as it reads empty, before its status write or the next cage.
        assert log[:2] == [('presence', 1), ('revoke', 1)]
        assert ('revoke', 2) not in log
        task.cmis_absence_callback.assert_called_once_with((1,), port_mapping, task.xcvr_table_helper)

    @patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs', MagicMock(return_value=('/invalid/path', '/invalid/path')))
    def test_load_media_settings_missing_file(self):
        assert media_settings_parser.load_media_settings() == {}

    @patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs', MagicMock(return_value=('/invalid/path', '/invalid/path')))
    def test_load_optical_si_settings_missing_file(self):
        assert optics_si_parser.load_optics_si_settings() == {}

    @patch('xcvrd.xcvrd_utilities.common.is_cmis_api')
    @pytest.mark.parametrize('is_cpo', [False, True])
    def test_get_media_settings_key(self, mock_is_cmis_api, monkeypatch, is_cpo):
        mock_chassis = MagicMock()
        mock_chassis.get_cpo.return_value = None
        monkeypatch.setattr(common, "platform_chassis", mock_chassis)
        mock_sfp = MagicMock()
        if is_cpo:
            mock_chassis.get_cpo.return_value = mock_sfp
            mock_chassis.get_sfp.side_effect = AssertionError('CPO port accessed through get_sfp')
        else:
            mock_chassis.get_sfp.return_value = mock_sfp
        mock_api = MagicMock()
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_api)
        mock_is_cmis_api.return_value = False

        xcvr_info_dict = {
            0: {
                'manufacturer': 'Molex',
                'model': '1064141421',
                'cable_type': 'Length Cable Assembly(m)',
                'cable_length': '255',
                'specification_compliance': "{'10/40G Ethernet Compliance Code': '10GBase-SR'}",
                'type_abbrv_name': 'QSFP+'
            }
        }

        # Test a good 'specification_compliance' value
        result = media_settings_parser.get_media_settings_key(0, xcvr_info_dict, 100000, 2)
        assert result == { 'vendor_key': 'MOLEX-1064141421', 'media_key': 'QSFP+-10GBase-SR-255M', 'lane_speed_key': 'speed:50G', 'medium_lane_speed_key': 'COPPER50'}

        # Test a bad 'specification_compliance' value
        xcvr_info_dict[0]['specification_compliance'] = 'N/A'
        result = media_settings_parser.get_media_settings_key(0, xcvr_info_dict, 100000, 2)
        assert result == { 'vendor_key': 'MOLEX-1064141421', 'media_key': 'QSFP+-*', 'lane_speed_key': 'speed:50G', 'medium_lane_speed_key': 'COPPER50'}
        # TODO: Ensure that error message was logged

        xcvr_info_dict_for_qsfp28 = {
            0: {
                "type": "QSFP28 or later",
                "type_abbrv_name": "QSFP28",
                "vendor_rev": "05",
                "serial": "AAABBBCCCDDD",
                "manufacturer": "AVAGO",
                "model": "XXX-YYY-ZZZ",
                "connector": "MPO 1x12",
                "encoding": "64B/66B",
                "ext_identifier": "Power Class 4 Module (3.5W max.), CLEI code present in Page 02h, CDR present in TX, CDR present in RX",
                "ext_rateselect_compliance": "Unknown",
                "cable_type": "Length Cable Assembly(m)",
                "cable_length": 50.0,
                "nominal_bit_rate": 255,
                "specification_compliance": "{'10/40G Ethernet Compliance Code': 'Unknown', 'SONET Compliance Codes': 'Unknown', 'SAS/SATA Compliance Codes': 'Unknown', 'Gigabit Ethernet Compliant Codes': 'Unknown', 'Fibre Channel Link Length': 'Unknown', 'Fibre Channel Transmitter Technology': 'Unknown', 'Fibre Channel Transmission Media': 'Unknown', 'Fibre Channel Speed': 'Unknown', 'Extended Specification Compliance': '100GBASE-SR4 or 25GBASE-SR'}",
                "vendor_date": "2020-11-11",
                "vendor_oui": "00-77-7a",
                "application_advertisement": "N/A",
            }
        }
        result = media_settings_parser.get_media_settings_key(
            0, xcvr_info_dict_for_qsfp28, 100000, 4
        )
        assert result == {
            "vendor_key": "AVAGO-XXX-YYY-ZZZ",
            "media_key": "QSFP28-100GBASE-SR4 or 25GBASE-SR-50.0M",
            "lane_speed_key": "speed:25G",
            "medium_lane_speed_key": "COPPER25",
        }

        mock_is_cmis_api.return_value = True
        xcvr_info_dict = {
            0: {
                'manufacturer': 'Molex',
                'model': '1064141421',
                'cable_type': 'Length Cable Assembly(m)',
                'cable_length': '255',
                'specification_compliance': "sm_media_interface",
                'type_abbrv_name': 'QSFP-DD'
            }
        }

        mock_app_adv_value ={
        1: {'host_electrical_interface_id': '400G CR8', 'module_media_interface_id': 'Copper cable', 'media_lane_count': 8, 'host_lane_count': 8, 'host_lane_assignment_options': 1},
        2: {'host_electrical_interface_id': '200GBASE-CR4 (Clause 136)', 'module_media_interface_id': 'Copper cable', 'media_lane_count': 4, 'host_lane_count': 4, 'host_lane_assignment_options': 17},
        3: {'host_electrical_interface_id': '100GBASE-CR2 (Clause 136)', 'module_media_interface_id': 'Copper cable', 'media_lane_count': 2, 'host_lane_count': 2, 'host_lane_assignment_options': 85},
        4: {'host_electrical_interface_id': '100GBASE-CR4 (Clause 92)', 'module_media_interface_id': 'Copper cable', 'media_lane_count': 4, 'host_lane_count': 4, 'host_lane_assignment_options': 17},
        5: {'host_electrical_interface_id': '50GBASE-CR (Clause 126)', 'module_media_interface_id': 'Copper cable', 'media_lane_count': 1, 'host_lane_count': 1, 'host_lane_assignment_options': 255},
        6: {'host_electrical_interface_id': '40GBASE-CR4 (Clause 85)', 'module_media_interface_id': 'Copper cable', 'media_lane_count': 4, 'host_lane_count': 4, 'host_lane_assignment_options': 17},
        7: {'host_electrical_interface_id': '25GBASE-CR CA-N (Clause 110)', 'module_media_interface_id': 'Copper cable', 'media_lane_count': 1, 'host_lane_count': 1, 'host_lane_assignment_options': 255},
        8: {'host_electrical_interface_id': '1000BASE -CX(Clause 39)', 'module_media_interface_id': 'Copper cable', 'media_lane_count': 1, 'host_lane_count': 1, 'host_lane_assignment_options': 255}
        }

        mock_api.get_application_advertisement = MagicMock(return_value=mock_app_adv_value)
        result = media_settings_parser.get_media_settings_key(0, xcvr_info_dict, 100000, 2)
        assert result == { 'vendor_key': 'MOLEX-1064141421', 'media_key': 'QSFP-DD-sm_media_interface', 'lane_speed_key': 'speed:100GBASE-CR2', 'medium_lane_speed_key': 'COPPER50' }
        if is_cpo:
            mock_chassis.get_sfp.assert_not_called()
        else:
            mock_chassis.get_sfp.assert_called_with(0)

    def test_media_settings_missing_device_retains_error(self, monkeypatch):
        chassis = MagicMock()
        chassis.get_cpo.return_value = None
        chassis.get_sfp.return_value = None
        monkeypatch.setattr(common, 'platform_chassis', chassis)
        with pytest.raises(AttributeError):
            media_settings_parser.get_lane_speed_key(1, 400000, 4)

    @pytest.mark.parametrize("data_found, data, expected", [
        (True, [('speed', '400000'), ('lanes', '1,2,3,4,5,6,7,8'), ('mtu', '9100')], (400000, 8, 0)),
        (True, [('speed', '25000'), ('lanes', '1'), ('mtu', '9100'), ('subport', '1')], (25000, 1, 1)),
        (True, [('lanes', '1,2,3,4,5,6,7,8'), ('mtu', '9100')], (0, 0, 0)),
        (True, [('speed', '400000'), ('mtu', '9100')], (0, 0, 0)),
        (False, [], (0, 0, 0))
    ])
    def test_get_speed_lane_count_and_subport(self, data_found, data, expected):
        cfg_port_tbl = MagicMock()
        cfg_port_tbl.get = MagicMock(return_value=(data_found, data))
        port = MagicMock()

        assert media_settings_parser.get_speed_lane_count_and_subport(port, cfg_port_tbl) == expected

    def test_is_si_per_speed_supported(self):
        media_dict = {
            'speed:400G-GAUI-4':{
            'main':{
                    'lane0': '0x00000000',
                    'lane1': '0x00000000',
                    'lane2': '0x00000000',
                    'lane3': '0x00000000',
                    'lane4': '0x00000000',
                    'lane5': '0x00000000',
                    'lane6': '0x00000000',
                    'lane7': '0x00000000'
                }
            },
            'speed:400GAUI-8':{
                'post1':{
                    'lane0': '0x00000000',
                    'lane1': '0x00000000',
                    'lane2': '0x00000000',
                    'lane3': '0x00000000',
                    'lane4': '0x00000000',
                    'lane5': '0x00000000',
                    'lane6': '0x00000000',
                    'lane7': '0x00000000'
                }
            }
        }
        result = is_si_per_speed_supported(media_dict)
        assert result == True

        media_dict = {
            'main':{
                'lane0': '0x00000000',
                'lane1': '0x00000000',
                'lane2': '0x00000000',
                'lane3': '0x00000000',
                'lane4': '0x00000000',
                'lane5': '0x00000000',
                'lane6': '0x00000000',
                'lane7': '0x00000000'
            },
            'post1':{
                'lane0': '0x00000000',
                'lane1': '0x00000000',
                'lane2': '0x00000000',
                'lane3': '0x00000000',
                'lane4': '0x00000000',
                'lane5': '0x00000000',
                'lane6': '0x00000000',
                'lane7': '0x00000000'
            }
        }
        result = is_si_per_speed_supported(media_dict)
        assert result == False

    @pytest.mark.parametrize("media_settings_dict, port, key, expected", [
    (media_settings_global_range_media_key_lane_speed_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_range_media_key_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_range_vendor_key_lane_speed_si, 7, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_range_vendor_key_lane_speed_si, 7, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'UNKNOWN'}, {}),
    (media_settings_global_range_vendor_key_si, 7, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_range_generic_vendor_key_lane_speed_si, 7, {'vendor_key': 'GENERIC_VENDOR-1234', 'media_key': 'UNKOWN', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_range_generic_vendor_key_lane_speed_si, 7, {'vendor_key': 'GENERIC_VENDOR-1234', 'media_key': 'UNKOWN', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'UNKNOWN'}, {}),
    (media_settings_global_range_generic_vendor_key_si, 7, {'vendor_key': 'GENERIC_VENDOR-1234', 'media_key': 'UNKOWN', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_list_media_key_lane_speed_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_list_media_key_lane_speed_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'UNKNOWN'}, {}),
    (media_settings_global_list_media_key_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_list_of_ranges_media_key_lane_speed_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_list_of_ranges_media_key_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_global_default_port_media_key_lane_speed_si, 6, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, asic_serdes_si_settings_example),
    (media_settings_port_vendor_key_lane_speed_si, -1, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'speed:100GAUI-2'}, {}),
    (media_settings_port_media_key_lane_speed_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_port_media_key_lane_speed_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'UNKNOWN'}, {}),
    (media_settings_port_media_key_si, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_port_vendor_key_lane_speed_si, 7, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_port_vendor_key_lane_speed_si, 7, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'UNKNOWN'}, {}),
    (media_settings_port_generic_vendor_key_lane_speed_si, 7, {'vendor_key': 'GENERIC_VENDOR-1234', 'media_key': 'UNKOWN', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_port_generic_vendor_key_lane_speed_si, 7, {'vendor_key': 'GENERIC_VENDOR-1234', 'media_key': 'UNKOWN', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'UNKNOWN'}, {}),
    (media_settings_port_vendor_key_si, 7, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'UNKOWN','medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_port_generic_vendor_key_si, 7, {'vendor_key': 'GENERIC_VENDOR-1234', 'media_key': 'UNKOWN', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'UNKNOWN'}, {'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'}, 'main': {'lane0': '0x00000020', 'lane1': '0x00000020'}, 'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'}, 'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'}}),
    (media_settings_port_default_media_key_lane_speed_si, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, asic_serdes_si_settings_example),
    (media_settings_global_default_port_media_key_lane_speed_si, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'UNKNOWN'}, asic_serdes_si_settings_example),
    (media_settings_port_overrides_global_default, 7, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'UNKOWN', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}, asic_serdes_si_settings_example2),
    (media_settings_port_overrides_global_default, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'UNKNOWN'}, asic_serdes_si_settings_example),
    (media_settings_global_list_of_ranges_media_key_lane_speed_si_with_default_section, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, asic_serdes_si_settings_example),
    (media_settings_empty, 7, {'vendor_key': 'AMPHANOL-5678', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'COPPER50'}, {}),
    (media_settings_with_regular_expression_dict, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP28-40GBASE-CR4-1M', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'UNKNOWN'}, {'preemphasis': {'lane0': '0x16440A', 'lane1': '0x16440A', 'lane2': '0x16440A', 'lane3': '0x16440A'}}),
    (media_settings_with_regular_expression_dict, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP+-40GBASE-CR4-2M', 'lane_speed_key': 'UNKOWN','medium_lane_speed_key': 'COPPER50'}, {'preemphasis': {'lane0': '0x18420A', 'lane1': '0x18420A', 'lane2': '0x18420A', 'lane3': '0x18420A'}}),
    (media_settings_with_regular_expression_dict, 7, {'vendor_key': 'UNKOWN', 'media_key': 'QSFP+-40GBASE-CR4-10M', 'lane_speed_key': 'UNKOWN', 'medium_lane_speed_key': 'COPPER50'}, {'preemphasis': {'lane0': '0x1A400A', 'lane1': '0x1A400A', 'lane2': '0x1A400A', 'lane3': '0x1A400A'}}),
    (media_settings_global_medium_lane_key, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, {'idriver': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}, 'pre1': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}, 'ob_m2lp': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}}),
   (media_settings_port_medium_lane_key, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER25'}, {'idriver': {'lane0': '0x0000000f', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}, 'pre1': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}, 'ob_m2lp': {'lane0': '0x0000000d', 'lane1': '0x0000000d', 'lane2': '0x0000000d', 'lane3': '0x0000000d'}}),
    # Test cases for regex matching on MEDIUM_LANE_SPEED_KEY
    # Test 1: Regex pattern COPPER[0-9]+ should match COPPER50
    (media_settings_global_medium_lane_regex_any_copper, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, {'idriver': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}, 'pre1': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}, 'ob_m2lp': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}}),
    # Test 2: Regex pattern COPPER[0-9]+ should match COPPER25
    (media_settings_global_medium_lane_regex_any_copper, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER25'}, {'idriver': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}, 'pre1': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}, 'ob_m2lp': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}}),
    # Test 3: Regex pattern COPPER[0-9]+ should match COPPER100
    (media_settings_global_medium_lane_regex_any_copper, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER100'}, {'idriver': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}, 'pre1': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}, 'ob_m2lp': {'lane0': '0x00000011', 'lane1': '0x00000011', 'lane2': '0x00000011', 'lane3': '0x00000011'}}),
    # Test 4: Regex pattern COPPER[0-9]+ should NOT match OPTICAL50
    (media_settings_global_medium_lane_regex_any_copper, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'OPTICAL50'}, {}),
    # Test 5: Regex pattern (COPPER|OPTICAL)50 should match COPPER50
    (media_settings_global_medium_lane_regex_copper_or_optical, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, {'idriver': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}, 'pre1': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}, 'ob_m2lp': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}}),
    # Test 6: Regex pattern (COPPER|OPTICAL)50 should match OPTICAL50
    (media_settings_global_medium_lane_regex_copper_or_optical, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'OPTICAL50'}, {'idriver': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}, 'pre1': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}, 'ob_m2lp': {'lane0': '0x00000022', 'lane1': '0x00000022', 'lane2': '0x00000022', 'lane3': '0x00000022'}}),
    # Test 7: Regex pattern (COPPER|OPTICAL)50 should NOT match COPPER25
    (media_settings_global_medium_lane_regex_copper_or_optical, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER25'}, {}),
    # Test 8: Regex pattern COPPER(25|50|100) should match COPPER25
    (media_settings_global_medium_lane_regex_speed_range, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER25'}, {'idriver': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}, 'pre1': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}, 'ob_m2lp': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}}),
    # Test 9: Regex pattern COPPER(25|50|100) should match COPPER50
    (media_settings_global_medium_lane_regex_speed_range, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, {'idriver': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}, 'pre1': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}, 'ob_m2lp': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}}),
    # Test 10: Regex pattern COPPER(25|50|100) should match COPPER100
    (media_settings_global_medium_lane_regex_speed_range, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER100'}, {'idriver': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}, 'pre1': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}, 'ob_m2lp': {'lane0': '0x00000033', 'lane1': '0x00000033', 'lane2': '0x00000033', 'lane3': '0x00000033'}}),
    # Test 11: Regex pattern COPPER(25|50|100) should NOT match COPPER200
    (media_settings_global_medium_lane_regex_speed_range, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER200'}, {}),
    # Test 12: Check that we return the settings for the first key we match against
    (media_settings_global_medium_lane_regex_multiple, 7, {'vendor_key': 'MISSING', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, {'idriver': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}, 'pre1': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}, 'ob_m2lp': {'lane0': '0x00000055', 'lane1': '0x00000055', 'lane2': '0x00000055', 'lane3': '0x00000055'}}),
    # Test cases for vendor key prioritization over medium lane speed key
    # Test 13: Vendor key should be prioritized over medium lane speed key in GLOBAL_MEDIA_SETTINGS
    (media_settings_vendor_priority_over_medium_lane_global, 7, {'vendor_key': 'VENDOR1-MODEL1', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'OPTICAL100'}, {'idriver': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}, 'pre1': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}, 'ob_m2lp': {'lane0': '0x000000aa', 'lane1': '0x000000aa', 'lane2': '0x000000aa', 'lane3': '0x000000aa'}}),
    # Test 14: Medium lane speed key should match when vendor key doesn't match in GLOBAL_MEDIA_SETTINGS
    (media_settings_vendor_priority_over_medium_lane_global, 7, {'vendor_key': 'VENDOR_NOMATCH', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'OPTICAL100'}, {'idriver': {'lane0': '0x000000bb', 'lane1': '0x000000bb', 'lane2': '0x000000bb', 'lane3': '0x000000bb'}, 'pre1': {'lane0': '0x000000bb', 'lane1': '0x000000bb', 'lane2': '0x000000bb', 'lane3': '0x000000bb'}, 'ob_m2lp': {'lane0': '0x000000bb', 'lane1': '0x000000bb', 'lane2': '0x000000bb', 'lane3': '0x000000bb'}}),
    # Test 15: Vendor key should be prioritized over medium lane speed key in PORT_MEDIA_SETTINGS
    (media_settings_vendor_priority_over_medium_lane_port, 7, {'vendor_key': 'VENDOR2-MODEL2', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, {'idriver': {'lane0': '0x000000cc', 'lane1': '0x000000cc', 'lane2': '0x000000cc', 'lane3': '0x000000cc'}, 'pre1': {'lane0': '0x000000cc', 'lane1': '0x000000cc', 'lane2': '0x000000cc', 'lane3': '0x000000cc'}, 'ob_m2lp': {'lane0': '0x000000cc', 'lane1': '0x000000cc', 'lane2': '0x000000cc', 'lane3': '0x000000cc'}}),
    # Test 16: Medium lane speed key should match when vendor key doesn't match in PORT_MEDIA_SETTINGS
    (media_settings_vendor_priority_over_medium_lane_port, 7, {'vendor_key': 'VENDOR_NOMATCH', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER50'}, {'idriver': {'lane0': '0x000000dd', 'lane1': '0x000000dd', 'lane2': '0x000000dd', 'lane3': '0x000000dd'}, 'pre1': {'lane0': '0x000000dd', 'lane1': '0x000000dd', 'lane2': '0x000000dd', 'lane3': '0x000000dd'}, 'ob_m2lp': {'lane0': '0x000000dd', 'lane1': '0x000000dd', 'lane2': '0x000000dd', 'lane3': '0x000000dd'}}),
    # Test 17: Vendor name (without model) should be prioritized over medium lane speed key in GLOBAL_MEDIA_SETTINGS
    (media_settings_vendor_name_priority_over_medium_lane_global, 7, {'vendor_key': 'VENDOR3-ANYMODEL', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER25'}, {'idriver': {'lane0': '0x000000ee', 'lane1': '0x000000ee', 'lane2': '0x000000ee', 'lane3': '0x000000ee'}, 'pre1': {'lane0': '0x000000ee', 'lane1': '0x000000ee', 'lane2': '0x000000ee', 'lane3': '0x000000ee'}, 'ob_m2lp': {'lane0': '0x000000ee', 'lane1': '0x000000ee', 'lane2': '0x000000ee', 'lane3': '0x000000ee'}}),
    # Test 18: Medium lane speed key should match when vendor name doesn't match in GLOBAL_MEDIA_SETTINGS
    (media_settings_vendor_name_priority_over_medium_lane_global, 7, {'vendor_key': 'VENDOR_NOMATCH-MODEL', 'media_key': 'MISSING', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER25'}, {'idriver': {'lane0': '0x000000ff', 'lane1': '0x000000ff', 'lane2': '0x000000ff', 'lane3': '0x000000ff'}, 'pre1': {'lane0': '0x000000ff', 'lane1': '0x000000ff', 'lane2': '0x000000ff', 'lane3': '0x000000ff'}, 'ob_m2lp': {'lane0': '0x000000ff', 'lane1': '0x000000ff', 'lane2': '0x000000ff', 'lane3': '0x000000ff'}}),
    # Test cases for media key prioritization over medium lane speed key
    # Test 19: Media key should be prioritized over medium lane speed key in GLOBAL_MEDIA_SETTINGS
    (media_settings_media_priority_over_medium_lane_global, 7, {'vendor_key': 'VENDOR_NOMATCH', 'media_key': 'QSFP28-100GBASE-SR4', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'OPTICAL25'}, {'idriver': {'lane0': '0x00000011', 'lane1': '0x00000022', 'lane2': '0x00000033', 'lane3': '0x00000044'}, 'pre1': {'lane0': '0x00000011', 'lane1': '0x00000022', 'lane2': '0x00000033', 'lane3': '0x00000044'}, 'ob_m2lp': {'lane0': '0x00000011', 'lane1': '0x00000022', 'lane2': '0x00000033', 'lane3': '0x00000044'}}),
    # Test 20: Media key should be prioritized over medium lane speed key in PORT_MEDIA_SETTINGS
    (media_settings_media_priority_over_medium_lane_port, 7, {'vendor_key': 'VENDOR_NOMATCH', 'media_key': 'QSFP-DD-400GBASE-DR4', 'lane_speed_key': 'MISSING', 'medium_lane_speed_key': 'COPPER100'}, {'idriver': {'lane0': '0x00000066', 'lane1': '0x00000077', 'lane2': '0x00000088', 'lane3': '0x00000099'}, 'pre1': {'lane0': '0x00000066', 'lane1': '0x00000077', 'lane2': '0x00000088', 'lane3': '0x00000099'}, 'ob_m2lp': {'lane0': '0x00000066', 'lane1': '0x00000077', 'lane2': '0x00000088', 'lane3': '0x00000099'}})
    ])
    def test_get_media_settings_value(self, media_settings_dict, port, key, expected):
        with patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict', media_settings_dict):
            result = media_settings_parser.get_media_settings_value(port, key)
            assert result == expected

    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    @pytest.mark.parametrize('failure', ['missing_device', 'missing_api', 'unsupported'])
    def test_is_copper_exception(self, mock_chassis, failure):
        mock_chassis.get_cpo.return_value = None
        mock_sfp = MagicMock()
        mock_chassis.get_sfp.return_value = mock_sfp
        if failure == 'missing_device':
            mock_chassis.get_sfp.return_value = None
            with pytest.raises(
                    LookupError,
                    match='No transceiver device found for physical port 0'):
                common.is_copper(0)
            return
        if failure == 'missing_api':
            mock_sfp.get_xcvr_api.return_value = None
        else:
            mock_sfp.get_xcvr_api.return_value.is_copper.side_effect = NotImplementedError
        with patch.object(common.helper_logger, 'log_debug') as log:
            result = common.is_copper(0)
        log.assert_called_once_with('No is_copper() defined for xcvr api on physical port 0, assuming Copper')
        assert result == True

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.XcvrTableHelper.get_cfg_port_tbl', MagicMock())
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict', media_settings_optic_copper_si)
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key',
           MagicMock(return_value={'vendor_key': 'INNOLIGHT-X-DDDDD-NNN', 'media_key': 'QSFP-DD-sm_media_interface', 'lane_speed_key': 'speed:400GAUI-8', 'medium_lane_speed_key': 'UNKNOWN'}))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_speed_lane_count_and_subport', MagicMock(return_value=(400000, 8, 0)))
    def test_notify_media_setting(self):
        # Test matching 400G optical transceiver (lane speed 50G)
        self._check_notify_media_setting(1, True, asic_serdes_si_settings_example4_expected_value_in_db)

        # Test matching 100G optical transceiver (lane speed 25G), via regular expression lane speed pattern
        with patch.multiple('xcvrd.xcvrd_utilities.media_settings_parser',
                            get_media_settings_key=MagicMock(return_value={'vendor_key':'INNOLIGHT-X-DDDDD-NNN', 'media_key': 'QSFP28-100GBASE-SR4', 'lane_speed_key': 'speed:25G', 'medium_lane_speed_key': 'UNKNOWN'}),
                            get_speed_lane_count_and_subport=MagicMock(return_value=(100000, 4, 0))):
            self._check_notify_media_setting(1, True, asic_serdes_si_settings_example3_expected_value_in_db_4_lanes)

        # Test matching 100G copper transceiver (lane speed 25G)
        with patch.multiple('xcvrd.xcvrd_utilities.media_settings_parser',
                            get_media_settings_key=MagicMock(return_value={'vendor_key':'INNOLIGHT-X-DDDDD-NNN', 'media_key': 'QSFP28-100GBASE-CR4, 25GBASE-CR CA-25G-L or 50GBASE-CR2 with RS-1.0M', 'lane_speed_key': 'speed:25G', 'medium_lane_speed_key': 'UNKNOWN'}),
                            get_speed_lane_count_and_subport=MagicMock(return_value=(100000, 4, 0))):
            self._check_notify_media_setting(1, True, asic_serdes_si_settings_example4_expected_value_in_db_4_lanes)

        # Test with lane speed None
        with patch.multiple('xcvrd.xcvrd_utilities.media_settings_parser',
                            get_media_settings_key=MagicMock(return_value={'vendor_key':'INNOLIGHT-X-DDDDD-NNN', 'media_key': 'QSFP28-100GBASE-CR4', 'lane_speed_key': None, 'medium_lane_speed_key': 'UNKNOWN'}),
                            get_speed_lane_count_and_subport=MagicMock(return_value=(100000, 4, 0))):
            self._check_notify_media_setting(1)

        # Test default value in the case of no matched lane speed for 800G copper transceiver (lane speed 100G)
        with patch.multiple('xcvrd.xcvrd_utilities.media_settings_parser',
                            get_media_settings_key=MagicMock(return_value={'vendor_key':'INNOLIGHT-X-DDDDD-NNN', 'media_key': 'QSFP-DD-passive_copper_media_interface', 'lane_speed_key': 'speed:800G-ETC-CR8', 'medium_lane_speed_key': 'UNKNOWN'}),
                            get_speed_lane_count_and_subport=MagicMock(return_value=(800000, 8, 0))):
            self._check_notify_media_setting(1, True, asic_serdes_si_settings_example5_expected_value_in_db)

        # Test lane speed matching under 'Default' vendor/media for 400G transceiver (lane speed 50G)
        with patch.multiple('xcvrd.xcvrd_utilities.media_settings_parser',
                            get_media_settings_key=MagicMock(return_value={'vendor_key':'Molex', 'media_key': 'QSFP-DD-passive_copper_media_interface', 'lane_speed_key': 'speed:400GAUI-8', 'medium_lane_speed_key': 'UNKNOWN'}),
                            get_speed_lane_count_and_subport=MagicMock(return_value=(400000, 8, 0))):
            self._check_notify_media_setting(41, True, asic_serdes_si_settings_example3_expected_value_in_db)

        # Test with empty xcvr_info_dict
        self._check_notify_media_setting(1, False, None, {})

        # Test with sfp not present
        with patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=False)):
            self._check_notify_media_setting(1)

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.XcvrTableHelper.get_cfg_port_tbl', MagicMock())
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict', media_settings_with_comma_dict)
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key', MagicMock(return_value={ 'vendor_key': 'MOLEX-1064141421', 'media_key': 'QSFP+-10GBase-SR-255M', 'lane_speed_key': 'speed:100GBASE-CR2', 'medium_lane_speed_key': 'UNKNOWN' }))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_speed_lane_count_and_subport', MagicMock(return_value=(100000, 2, 0)))
    def test_notify_media_setting_with_comma(self):
        self._check_notify_media_setting(1, True, {'preemphasis': ','.join(['0x164509'] * 2)})
        self._check_notify_media_setting(6, True, {'preemphasis': ','.join(['0x124A08'] * 2)})

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.media_settings_present', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key',
           MagicMock(return_value={'vendor_key': 'MOLEX-1064141421', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_speed_lane_count_and_subport', MagicMock(return_value=(100000, 2, 1)))
    def test_notify_media_setting_custom_only(self):
        custom_media_dict = {
            'CUSTOM:XYZ': {'lane0': 10, 'lane1': 11, 'lane2': 12, 'lane3': 13},
        }
        expected = '{"attributes":[{"XYZ":{"value":[10,11]}}]}'

        xcvr_table_helper = MagicMock()
        xcvr_table_helper.is_npu_si_settings_update_required = MagicMock(return_value=True)
        xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=MagicMock())
        xcvr_table_helper.get_gearbox_line_lanes_dict = MagicMock(return_value={})
        app_port_tbl = MagicMock()
        xcvr_table_helper.get_app_port_tbl = MagicMock(return_value=app_port_tbl)
        state_port_tbl = MagicMock()
        xcvr_table_helper.get_state_port_tbl = MagicMock(return_value=state_port_tbl)

        port_mapping = MagicMock()
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        port_mapping.logical_port_name_to_physical_port_list = MagicMock(return_value=[1])

        transceiver_dict = {
            1: {
                'manufacturer': 'Molex',
                'model': '1064141421',
                'cable_type': 'Length Cable Assembly(m)',
                'cable_length': '255',
                'specification_compliance': "{'10/40G Ethernet Compliance Code': '10GBase-SR'}",
                'type_abbrv_name': 'QSFP+'
            }
        }
        with patch.multiple('xcvrd.xcvrd_utilities.media_settings_parser',
                            get_media_settings_value=MagicMock(return_value={}),
                            get_custom_media_settings_value=MagicMock(return_value=custom_media_dict)):
            media_settings_parser.notify_media_setting('Ethernet0', transceiver_dict, xcvr_table_helper, port_mapping)

        assert app_port_tbl.set.called
        set_key, fvs = app_port_tbl.set.call_args[0]
        assert set_key == 'Ethernet0'
        result_dict = dict(fvs)
        assert result_dict == {
            media_settings_parser.CustomMediaSettingsParser.CUSTOM_SERDES_ATTRS_KEY_IN_DB: expected
        }

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.media_settings_present', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key',
           MagicMock(return_value={'vendor_key': 'MOLEX-1064141421', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_speed_lane_count_and_subport', MagicMock(return_value=(100000, 2, 1)))
    def test_notify_media_setting_empty_serialized_payload(self):
        custom_media_dict = {
            'NOT_CUSTOM': {'lane0': 10, 'lane1': 11, 'lane2': 12, 'lane3': 13},
        }

        xcvr_table_helper = MagicMock()
        xcvr_table_helper.is_npu_si_settings_update_required = MagicMock(return_value=True)
        xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=MagicMock())
        xcvr_table_helper.get_gearbox_line_lanes_dict = MagicMock(return_value={})
        app_port_tbl = MagicMock()
        xcvr_table_helper.get_app_port_tbl = MagicMock(return_value=app_port_tbl)
        state_port_tbl = MagicMock()
        xcvr_table_helper.get_state_port_tbl = MagicMock(return_value=state_port_tbl)

        port_mapping = MagicMock()
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        port_mapping.logical_port_name_to_physical_port_list = MagicMock(return_value=[1])

        transceiver_dict = {
            1: {
                'manufacturer': 'Molex',
                'model': '1064141421',
                'cable_type': 'Length Cable Assembly(m)',
                'cable_length': '255',
                'specification_compliance': "{'10/40G Ethernet Compliance Code': '10GBase-SR'}",
                'type_abbrv_name': 'QSFP+'
            }
        }
        with patch.multiple('xcvrd.xcvrd_utilities.media_settings_parser',
                            get_media_settings_value=MagicMock(return_value={}),
                            get_custom_media_settings_value=MagicMock(return_value=custom_media_dict)):
            media_settings_parser.notify_media_setting('Ethernet0', transceiver_dict, xcvr_table_helper, port_mapping)

        assert not app_port_tbl.set.called
        assert not state_port_tbl.set.called

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.media_settings_present', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key',
           MagicMock(return_value={'vendor_key': 'UNKOWN', 'media_key': 'QSFP-DD-active_cable_media_interface', 'lane_speed_key': 'speed:100GAUI-2', 'medium_lane_speed_key': 'UNKNOWN'}))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_speed_lane_count_and_subport', MagicMock(return_value=(100000, 2, 1)))
    def test_notify_media_setting_mixed_settings(self):
        expected_custom = '{"attributes":[{"XYZ":{"value":[20,21]}}]}'
        xcvr_table_helper = MagicMock()
        xcvr_table_helper.is_npu_si_settings_update_required = MagicMock(return_value=True)
        xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=MagicMock())
        xcvr_table_helper.get_gearbox_line_lanes_dict = MagicMock(return_value={})
        app_port_tbl = MagicMock()
        xcvr_table_helper.get_app_port_tbl = MagicMock(return_value=app_port_tbl)
        state_port_tbl = MagicMock()
        xcvr_table_helper.get_state_port_tbl = MagicMock(return_value=state_port_tbl)

        port_mapping = MagicMock()
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        port_mapping.logical_port_name_to_physical_port_list = MagicMock(return_value=[7])

        transceiver_dict = {
            7: {
                'manufacturer': 'Molex',
                'model': '1064141421',
                'cable_type': 'Length Cable Assembly(m)',
                'cable_length': '255',
                'specification_compliance': "{'10/40G Ethernet Compliance Code': '10GBase-SR'}",
                'type_abbrv_name': 'QSFP+'
            }
        }

        with patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict',
                   media_settings_custom_attrs_with_port_and_global):
            media_settings_parser.notify_media_setting('Ethernet0', transceiver_dict, xcvr_table_helper, port_mapping)

        set_key, fvs = app_port_tbl.set.call_args[0]
        assert set_key == 'Ethernet0'
        result_dict = dict(fvs)
        assert result_dict == {
            'pre1': '0x00000002,0x00000002',
            'main': '0x00000020,0x00000020',
            'post1': '0x00000006,0x00000006',
            'regn_bfm1n': '0x000000aa,0x000000aa',
            media_settings_parser.CustomMediaSettingsParser.CUSTOM_SERDES_ATTRS_KEY_IN_DB: expected_custom,
        }

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.XcvrTableHelper.get_cfg_port_tbl', MagicMock())
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict', gearbox_media_settings_dict)
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.get_speed_lane_count_and_subport', MagicMock(return_value=(400000, 4, 0)))
    def test_notify_media_setting_with_gearbox(self):
        """
        Test notify_media_setting() with gearbox media settings.

        This test verifies that the notify_media_setting() function correctly handles
        gearbox-specific media settings from gearbox_media_settings.json. The test covers:
        - COPPER50 settings with 8 line lanes and 4 system lanes
        - OPTICAL50 settings with 8 line lanes and 4 system lanes
        - COPPER25 settings with 4 line lanes and 4 system lanes
        - OPTICAL25 settings with 4 line lanes and 4 system lanes

        The gearbox settings include both line-side (gb_line_*) and system-side (gb_system_*)
        SerDes parameters that need to be correctly extracted and formatted.
        """
        # Test COPPER50 with gearbox (8 line lanes, 4 system lanes)
        with patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key',
                   MagicMock(return_value={'vendor_key': 'TEST-VENDOR', 'media_key': 'TEST-MEDIA',
                                          'lane_speed_key': 'speed:50G', 'medium_lane_speed_key': 'COPPER50'})):
            self._check_notify_media_setting_with_gearbox(1, 8, 4)

        # Test OPTICAL50 with gearbox (8 line lanes, 4 system lanes)
        with patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key',
                   MagicMock(return_value={'vendor_key': 'TEST-VENDOR', 'media_key': 'TEST-MEDIA',
                                          'lane_speed_key': 'speed:50G', 'medium_lane_speed_key': 'OPTICAL50'})):
            self._check_notify_media_setting_with_gearbox(1, 8, 4)

        # Test COPPER25 with gearbox (4 line lanes, 4 system lanes)
        with patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key',
                   MagicMock(return_value={'vendor_key': 'TEST-VENDOR', 'media_key': 'TEST-MEDIA',
                                          'lane_speed_key': 'speed:25G', 'medium_lane_speed_key': 'COPPER25'})):
            self._check_notify_media_setting_with_gearbox(1, 4, 4)

        # Test OPTICAL25 with gearbox (4 line lanes, 4 system lanes)
        with patch('xcvrd.xcvrd_utilities.media_settings_parser.get_media_settings_key',
                   MagicMock(return_value={'vendor_key': 'TEST-VENDOR', 'media_key': 'TEST-MEDIA',
                                          'lane_speed_key': 'speed:25G', 'medium_lane_speed_key': 'OPTICAL25'})):
            self._check_notify_media_setting_with_gearbox(1, 4, 4)

    def _check_notify_media_setting(self, index, expected_found=False, expected_value=None, xcvr_info_dict=None):
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        cfg_port_tbl = MagicMock()
        mock_cfg_table = xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)

        logical_port_name = 'Ethernet0'
        xcvr_info_dict = {
            index: {
                'manufacturer': 'Molex',
                'model': '1064141421',
                'cable_type': 'Length Cable Assembly(m)',
                'cable_length': '255',
                'specification_compliance': "{'10/40G Ethernet Compliance Code': '10GBase-SR'}",
                'type_abbrv_name': 'QSFP+'
            }
        } if xcvr_info_dict is None else xcvr_info_dict
        app_port_tbl = Table("APPL_DB", 'PORT_TABLE')
        xcvr_table_helper.get_app_port_tbl = MagicMock(return_value=app_port_tbl)
        xcvr_table_helper.is_npu_si_settings_update_required = MagicMock(return_value=True)
        port_mapping = PortMapping()
        port_change_event = PortChangeEvent('Ethernet0', index, 0, PortChangeEvent.PORT_ADD)
        port_mapping.handle_port_change_event(port_change_event)
        media_settings_parser.notify_media_setting(logical_port_name, xcvr_info_dict, xcvr_table_helper, port_mapping)
        found, result = app_port_tbl.get(logical_port_name)
        result_dict = dict(result) if result else None
        assert found == expected_found
        assert result_dict == expected_value

    @pytest.mark.parametrize("media_dict, lane_count, subport_num, expected", [
        (
            {
                'CUSTOM:XYZ': {'lane0': 10, 'lane1': 11, 'lane2': 12, 'lane3': 13},
                'CUSTOM:ABC': {'lane0': 1, 'lane1': 2, 'lane2': 3, 'lane3': 4},
                'main': {'lane0': '0x11', 'lane1': '0x12', 'lane2': '0x13', 'lane3': '0x14'},
            },
            2, 2,
            '{"attributes":[{"XYZ":{"value":[12,13]}},{"ABC":{"value":[3,4]}}]}',
        ),
        (
            {
                'CUSTOM:XYZ': {'lane0': 'ADAPTIVE', 'lane1': 'ADAPTIVE', 'lane2': 'ADAPTIVE', 'lane3': 'ADAPTIVE'},
                'CUSTOM:ABC': {'lane0': 1, 'lane1': 2, 'lane2': 3, 'lane3': 4},
            },
            2, 2,
            '{"attributes":[{"XYZ":{"value":["ADAPTIVE","ADAPTIVE"]}},{"ABC":{"value":[3,4]}}]}',
        ),
        (
            {'main': {'lane0': '0x11', 'lane1': '0x12', 'lane2': '0x13', 'lane3': '0x14'}},
            2, 2,
            None,
        ),
    ])
    def test_custom_media_settings_to_db_value(self, media_dict, lane_count, subport_num, expected):
        assert expected == media_settings_parser.CustomMediaSettingsParser.to_db_value(
            media_dict, lane_count, subport_num)

    def test_custom_media_settings_get_lane_values(self):
        lane_dict = {'lane0': 1, 'lane1': 2, 'lane2': 3, 'lane3': 4}
        lane_values = media_settings_parser.CustomMediaSettingsParser._get_lane_values(
            lane_dict, 2, 2
        )
        assert lane_values == [3, 4]

        lane_values = media_settings_parser.CustomMediaSettingsParser._get_lane_values(
            lane_dict, 2, 3
        )
        assert lane_values == [1, 2]

    def test_custom_media_settings_is_port_selected(self):
        assert media_settings_parser.CustomMediaSettingsParser.is_port_selected('1, 3-4, 8', 8)
        assert media_settings_parser.CustomMediaSettingsParser.is_port_selected('1,3-4,8', 4)
        assert media_settings_parser.CustomMediaSettingsParser.is_port_selected('01', 1)
        assert media_settings_parser.CustomMediaSettingsParser.is_port_selected('1 - 3', 2)
        assert not media_settings_parser.CustomMediaSettingsParser.is_port_selected('1,3-4,8', 2)
        assert not media_settings_parser.CustomMediaSettingsParser.is_port_selected('   ', 1)
        assert not media_settings_parser.CustomMediaSettingsParser.is_port_selected('1,,3', 2)
        assert not media_settings_parser.CustomMediaSettingsParser.is_port_selected('1-a', 1)
        assert not media_settings_parser.CustomMediaSettingsParser.is_port_selected('1-2-3', 2)
        assert not media_settings_parser.CustomMediaSettingsParser.is_port_selected('a', 2)
        assert not media_settings_parser.CustomMediaSettingsParser.is_port_selected(123, 1)

    def test_get_custom_media_settings_value(self):
        key = {
            'vendor_key': 'UNKOWN',
            'media_key': 'QSFP-DD-active_cable_media_interface',
            'lane_speed_key': 'speed:100GAUI-2',
            'medium_lane_speed_key': 'UNKNOWN',
        }
        with patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict', media_settings_custom_attrs):
            result = media_settings_parser.get_custom_media_settings_value(8, key)
            assert result == {
                'CUSTOM:XYZ': custom_serdes_attrs_xyz_10,
                'CUSTOM:ABC': custom_serdes_attrs_abc_mode,
            }

            result = media_settings_parser.get_custom_media_settings_value(7, key)
            assert result == {
                'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
            }

            key_no_match = copy.deepcopy(key)
            key_no_match['media_key'] = 'UNMATCHED_MEDIA'
            result = media_settings_parser.get_custom_media_settings_value(8, key_no_match)
            assert result == {
                'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
            }

        with patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict', media_settings_custom_attrs_no_space):
            result = media_settings_parser.get_custom_media_settings_value(4, key)
            assert result == {
                'CUSTOM:XYZ': custom_serdes_attrs_xyz_10,
            }

        with patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict', media_settings_custom_attrs_non_string_selector):
            result = media_settings_parser.get_custom_media_settings_value(9, key)
            assert result == {}

        with patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict',
                   media_settings_custom_attrs_empty_explicit_then_default):
            result = media_settings_parser.get_custom_media_settings_value(8, key)
            assert result == {
                'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
            }

    def test_custom_media_settings_mixed_with_port_and_global(self):
        key = {
            'vendor_key': 'UNKOWN',
            'media_key': 'QSFP-DD-active_cable_media_interface',
            'lane_speed_key': 'speed:100GAUI-2',
            'medium_lane_speed_key': 'UNKNOWN',
        }
        with patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict',
                   media_settings_custom_attrs_with_port_and_global):
            result = media_settings_parser.get_media_settings_value(7, key)
            assert result == {
                'pre1': {'lane0': '0x00000002', 'lane1': '0x00000002'},
                'main': {'lane0': '0x00000020', 'lane1': '0x00000020'},
                'post1': {'lane0': '0x00000006', 'lane1': '0x00000006'},
                'regn_bfm1n': {'lane0': '0x000000aa', 'lane1': '0x000000aa'},
            }

            result = media_settings_parser.get_custom_media_settings_value(7, key)
            assert result == {
                'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
            }

    def test_custom_media_settings_medium_lane_key(self):
        key = {
            'vendor_key': 'UNKOWN',
            'media_key': 'UNMATCHED_MEDIA',
            'lane_speed_key': 'speed:100GAUI-2',
            'medium_lane_speed_key': 'COPPER50',
        }
        with patch('xcvrd.xcvrd_utilities.media_settings_parser.g_dict',
                   media_settings_custom_attrs_medium_lane):
            result = media_settings_parser.get_custom_media_settings_value(7, key)
            assert result == {
                'CUSTOM:XYZ': custom_serdes_attrs_xyz_20,
            }

    @pytest.mark.parametrize("settings", [{}, [], None])
    def test_custom_media_settings_parser_empty_or_invalid_settings(self, settings):
        key = {
            'vendor_key': 'UNKOWN',
            'media_key': 'UNMATCHED_MEDIA',
            'lane_speed_key': 'speed:100GAUI-2',
            'medium_lane_speed_key': 'COPPER50',
        }
        parser = media_settings_parser.CustomMediaSettingsParser()
        assert parser.parse(settings, 7, key) == ({}, {})

    @pytest.mark.parametrize("media_dict, lane_count, subport_num, gearbox_line_lane_count, expected", [
        (
            {'main': {'lane0': '0x11', 'lane1': '0x12', 'lane2': '0x13', 'lane3': '0x14'}},
            2, 2, None,
            [('main', '0x13,0x14')],
        ),
        (
            {'main': {'lane0': '0x11', 'lane1': '0x12'}, 'los_thresh': '7'},
            2, 0, None,
            [('main', '0x11,0x12'), ('los_thresh', '7')],
        ),
        (
            {},
            2, 2, None,
            [],
        ),
        (
            {
                'gb_line_main': {
                    'lane0': '0x10', 'lane1': '0x11', 'lane2': '0x12', 'lane3': '0x13',
                    'lane4': '0x14', 'lane5': '0x15', 'lane6': '0x16', 'lane7': '0x17',
                },
                'gb_system_main': {
                    'lane0': '0x20', 'lane1': '0x21', 'lane2': '0x22', 'lane3': '0x23',
                },
            },
            4, 0, 8,
            [
                ('gb_line_main', '0x10,0x11,0x12,0x13,0x14,0x15,0x16,0x17'),
                ('gb_system_main', '0x20,0x21,0x22,0x23'),
            ],
        ),
    ])
    def test_media_settings_to_db_value(self, media_dict, lane_count, subport_num,
                                        gearbox_line_lane_count, expected):
        assert expected == media_settings_parser.MediaSettingsParserBase.to_db_value(
            media_dict, lane_count, subport_num, gearbox_line_lane_count)

    def _check_notify_media_setting_with_gearbox(self, index, gearbox_line_lanes, system_lanes, xcvr_info_dict=None):
        """
        Helper method to test notify_media_setting with gearbox configuration.

        Args:
            index: Physical port index
            gearbox_line_lanes: Number of gearbox line lanes
            system_lanes: Number of system lanes
            xcvr_info_dict: Optional transceiver info dictionary
        """
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        cfg_port_tbl = MagicMock()
        mock_cfg_table = xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)

        logical_port_name = 'Ethernet0'
        xcvr_info_dict = {
            index: {
                'manufacturer': 'TestVendor',
                'model': 'TestModel',
                'cable_type': 'Length Cable Assembly(m)',
                'cable_length': '1',
                'specification_compliance': "passive_copper_media_interface",
                'type_abbrv_name': 'QSFP-DD'
            }
        } if xcvr_info_dict is None else xcvr_info_dict

        app_port_tbl = Table("APPL_DB", 'PORT_TABLE')
        xcvr_table_helper.get_app_port_tbl = MagicMock(return_value=app_port_tbl)
        xcvr_table_helper.is_npu_si_settings_update_required = MagicMock(return_value=True)

        # Mock gearbox_line_lanes_dict to simulate gearbox configuration
        gearbox_lanes_dict = {logical_port_name: gearbox_line_lanes}
        xcvr_table_helper.get_gearbox_line_lanes_dict = MagicMock(return_value=gearbox_lanes_dict)

        port_mapping = PortMapping()
        port_change_event = PortChangeEvent(logical_port_name, index, 0, PortChangeEvent.PORT_ADD)
        port_mapping.handle_port_change_event(port_change_event)

        media_settings_parser.notify_media_setting(logical_port_name, xcvr_info_dict, xcvr_table_helper, port_mapping)

        found, result = app_port_tbl.get(logical_port_name)
        result_dict = dict(result) if result else None

        # Verify that settings were found
        assert found == True
        assert result_dict is not None

        # Verify that gearbox line settings have the correct number of lanes
        for key in result_dict:
            if 'gb_line' in key:
                lane_values = result_dict[key].split(',')
                assert len(lane_values) == gearbox_line_lanes, \
                    f"Expected {gearbox_line_lanes} lanes for {key}, got {len(lane_values)}"
            elif 'gb_system' in key:
                lane_values = result_dict[key].split(',')
                assert len(lane_values) == system_lanes, \
                    f"Expected {system_lanes} lanes for {key}, got {len(lane_values)}"

    @patch('xcvrd.xcvrd_utilities.optics_si_parser.g_optics_si_dict', optics_si_settings_dict)
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    def test_fetch_optics_si_setting(self):
        self._check_fetch_optics_si_setting(1)

    @patch('xcvrd.xcvrd_utilities.optics_si_parser.g_optics_si_dict', optics_si_settings_with_comma_dict)
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    def test_fetch_optics_si_setting_with_comma(self):
        self._check_fetch_optics_si_setting(1)
        self._check_fetch_optics_si_setting(6)

    @patch('xcvrd.xcvrd_utilities.optics_si_parser.g_optics_si_dict', port_optics_si_settings)
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    def test_fetch_optics_si_setting_with_port(self):
        self._check_fetch_optics_si_setting(1)

    @patch('xcvrd.xcvrd_utilities.optics_si_parser.g_optics_si_dict', port_optics_si_settings)
    @patch('xcvrd.xcvrd_utilities.optics_si_parser.get_module_vendor_key', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    def test_fetch_optics_si_setting_negative(self):
        port = 1
        lane_speed = 100
        mock_sfp = MagicMock()
        assert not optics_si_parser.fetch_optics_si_setting(port, lane_speed, mock_sfp)

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.optics_si_parser.get_module_vendor_key', MagicMock(return_value=('CREDO-CAC82X321M','CREDO')))
    def _check_fetch_optics_si_setting(self, index):
        port = 1
        lane_speed = 100
        mock_sfp = MagicMock()
        optics_si_parser.fetch_optics_si_setting(port, lane_speed, mock_sfp)

    def test_get_module_vendor_key(self):
        mock_sfp = MagicMock()
        mock_xcvr_api = MagicMock()
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)
        mock_xcvr_api.get_manufacturer = MagicMock(return_value='Credo ')
        mock_xcvr_api.get_model = MagicMock(return_value='CAC82X321HW')
        result = get_module_vendor_key(1, mock_sfp)
        assert result == ('CREDO-CAC82X321HW','CREDO')

    def test_detect_port_in_error_status(self):
        class MockTable:
            def get(self, key):
                pass

        status_tbl = MockTable()
        status_tbl.get = MagicMock(return_value=(True, {'error': 'N/A'}))
        assert not detect_port_in_error_status(None, status_tbl)

        status_tbl.get = MagicMock(return_value=(True, {'error': SfpBase.SFP_ERROR_DESCRIPTION_BLOCKING}))
        assert detect_port_in_error_status(None, status_tbl)

    def test_is_error_sfp_status(self):
        error_values = [7, 11, 19, 35]
        for error_value in error_values:
            assert is_error_block_eeprom_reading(error_value)

        assert not is_error_block_eeprom_reading(int(SFP_STATUS_INSERTED))
        assert not is_error_block_eeprom_reading(int(SFP_STATUS_REMOVED))

    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('swsscommon.swsscommon.Table')
    @patch('swsscommon.swsscommon.SubscriberStateTable')
    @patch('swsscommon.swsscommon.Select.select')
    def test_handle_front_panel_filter(self, mock_select, mock_sub_table, mock_swsscommon_table):
        class DummyPortChangeEventHandler:
            def __init__(self):
                self.port_event_cache = []

            def handle_port_change_event(self, port_event):
                self.port_event_cache.append(port_event)

        CONFIG_DB = 'CONFIG_DB'
        PORT_TABLE = swsscommon.CFG_PORT_TABLE_NAME
        port_change_event_handler = DummyPortChangeEventHandler()

        mock_table = MagicMock()
        mock_table.getKeys =  MagicMock(return_value=['Ethernet0', 'Ethernet8', 'Ethernet16'])
        mock_table.get = MagicMock(side_effect=[(True, (('index', 1), )),
                                                (True, (('index', 2), ('role', 'Dpc'))),
                                                (True, (('index', 3), ('role', 'Ext')))
                                                ])
        mock_swsscommon_table.return_value = mock_table

        mock_selectable = MagicMock()
        side_effect_list = [
            ('Ethernet0', swsscommon.SET_COMMAND, (('index', '1'), ('speed', '40000'))),
            ('Ethernet8', swsscommon.SET_COMMAND, (('index', '2'), ('speed', '80000'), ('role', 'Dpc'))),
            ('Ethernet16', swsscommon.SET_COMMAND, (('index', '3'), ('speed', '80000'), ('role', 'Ext'))),
            (None, None, None)
        ]
        mock_selectable.pop = MagicMock(side_effect=side_effect_list)
        mock_select.return_value = (swsscommon.Select.OBJECT, mock_selectable)
        mock_sub_table.return_value = mock_selectable
        logger = MagicMock()
        stop_event = threading.Event()
        stop_event.is_set = MagicMock(return_value=False)

        observer = PortChangeObserver(DEFAULT_NAMESPACE, logger, stop_event,
                                     port_change_event_handler.handle_port_change_event,
                                     [{CONFIG_DB: PORT_TABLE}])

        # Only Ethernet8 is filled in the role map
        assert observer.port_role_map['Ethernet8'] == 'Dpc'
        assert observer.port_role_map['Ethernet16'] == 'Ext'
        assert 'Ethernet0' not in observer.port_role_map

        # Test basic single update event without filtering:
        assert observer.handle_port_update_event()
        assert len(port_change_event_handler.port_event_cache) == 2
        assert list(observer.port_event_cache.keys()) == [('Ethernet0', CONFIG_DB, PORT_TABLE), ('Ethernet16', CONFIG_DB, PORT_TABLE)]

    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('swsscommon.swsscommon.SubscriberStateTable')
    @patch('swsscommon.swsscommon.Select.select')
    def test_handle_port_update_event(self, mock_select, mock_sub_table):
        class DummyPortChangeEventHandler:
            def __init__(self):
                self.port_event_cache = []

            def handle_port_change_event(self, port_event):
                self.port_event_cache.append(port_event)

        CONFIG_DB = 'CONFIG_DB'
        PORT_TABLE = swsscommon.CFG_PORT_TABLE_NAME
        port_change_event_handler = DummyPortChangeEventHandler()
        expected_processed_event_count = 0

        mock_selectable = MagicMock()
        side_effect_list = [
            ('Ethernet0', swsscommon.SET_COMMAND, (('index', '1'), ('speed', '40000'), ('fec', 'rs'))),
            (None, None, None)
        ]
        mock_selectable.pop = MagicMock(side_effect=side_effect_list)
        mock_select.return_value = (swsscommon.Select.OBJECT, mock_selectable)
        mock_sub_table.return_value = mock_selectable
        logger = MagicMock()
        stop_event = threading.Event()
        stop_event.is_set = MagicMock(return_value=False)

        observer = PortChangeObserver(DEFAULT_NAMESPACE, logger, stop_event,
                                     port_change_event_handler.handle_port_change_event,
                                     [{CONFIG_DB: PORT_TABLE}])

        # Test basic single update event without filtering:
        assert observer.handle_port_update_event()
        expected_processed_event_count +=1
        assert len(port_change_event_handler.port_event_cache) == expected_processed_event_count
        # 'fec' should not be filtered out
        expected_cache = {
            ('Ethernet0', CONFIG_DB, PORT_TABLE): {
                'port_name': 'Ethernet0',
                'index': '1',
                'op': swsscommon.SET_COMMAND,
                'asic_id': 0,
                'speed': '40000',
                'fec': 'rs'
            }
        }
        assert observer.port_event_cache == expected_cache

        observer = PortChangeObserver(DEFAULT_NAMESPACE, logger, stop_event,
                                     port_change_event_handler.handle_port_change_event,
                                     [{CONFIG_DB: PORT_TABLE, 'FILTER': ['speed']}])
        mock_selectable.pop.side_effect = iter(side_effect_list)

        # Test basic single update event with filtering:
        assert not observer.port_event_cache
        assert observer.handle_port_update_event()
        expected_processed_event_count +=1
        assert len(port_change_event_handler.port_event_cache) == expected_processed_event_count
        # 'fec' should be filtered out
        expected_cache = {
            ('Ethernet0', CONFIG_DB, PORT_TABLE): {
                'port_name': 'Ethernet0',
                'index': '1',
                'op': swsscommon.SET_COMMAND,
                'asic_id': 0,
                'speed': '40000',
            }
        }
        assert observer.port_event_cache == expected_cache
        assert port_change_event_handler.port_event_cache[-1].port_name == 'Ethernet0'
        assert port_change_event_handler.port_event_cache[-1].event_type == PortChangeEvent.PORT_SET
        assert port_change_event_handler.port_event_cache[-1].port_index == 1
        assert port_change_event_handler.port_event_cache[-1].asic_id == 0
        assert port_change_event_handler.port_event_cache[-1].db_name == CONFIG_DB
        assert port_change_event_handler.port_event_cache[-1].table_name == PORT_TABLE
        assert port_change_event_handler.port_event_cache[-1].port_dict == \
            expected_cache[('Ethernet0', CONFIG_DB, PORT_TABLE)]

        # Test duplicate update event on the same key:
        mock_selectable.pop.side_effect = iter(side_effect_list)
        # return False when no new event is processed
        assert not observer.handle_port_update_event()
        assert len(port_change_event_handler.port_event_cache) == expected_processed_event_count
        assert observer.port_event_cache == expected_cache

        # Test soaking multiple different update events on the same key:
        side_effect_list = [
            ('Ethernet0', swsscommon.SET_COMMAND, (('index', '1'), ('speed', '100000'))),
            ('Ethernet0', swsscommon.SET_COMMAND, (('index', '1'), ('speed', '200000'))),
            ('Ethernet0', swsscommon.SET_COMMAND, (('index', '1'), ('speed', '400000'))),
            (None, None, None)
        ]
        mock_selectable.pop.side_effect = iter(side_effect_list)
        assert observer.handle_port_update_event()
        # only the last event should be processed
        expected_processed_event_count +=1
        assert len(port_change_event_handler.port_event_cache) == expected_processed_event_count
        expected_cache = {
            ('Ethernet0', CONFIG_DB, PORT_TABLE): {
                'port_name': 'Ethernet0',
                'index': '1',
                'op': swsscommon.SET_COMMAND,
                'asic_id': 0,
                'speed': '400000',
            }
        }
        assert observer.port_event_cache == expected_cache

        # Test select timeout case:
        mock_select.return_value = (swsscommon.Select.TIMEOUT, None)
        assert not observer.handle_port_update_event()
        assert len(port_change_event_handler.port_event_cache) == expected_processed_event_count
        mock_select.return_value = (swsscommon.Select.OBJECT, None)

        # Test update event for DEL case:
        side_effect_list = [
            ('Ethernet0', swsscommon.DEL_COMMAND, (('index', '1'), ('speed', '400000'))),
            (None, None, None)
        ]
        mock_selectable.pop.side_effect = iter(side_effect_list)
        assert observer.handle_port_update_event()
        expected_processed_event_count +=1
        assert len(port_change_event_handler.port_event_cache) == expected_processed_event_count
        expected_cache = {
            ('Ethernet0', CONFIG_DB, PORT_TABLE): {
                'port_name': 'Ethernet0',
                'index': '1',
                'op': swsscommon.DEL_COMMAND,
                'asic_id': 0,
                'speed': '400000',
            }
        }
        assert observer.port_event_cache == expected_cache

        # Test update event if it's a subset of cached event:
        side_effect_list = [
            ('Ethernet0', swsscommon.DEL_COMMAND, (('index', '1'), )),
            (None, None, None)
        ]
        mock_selectable.pop.side_effect = iter(side_effect_list)
        assert not observer.handle_port_update_event()
        assert len(port_change_event_handler.port_event_cache) == expected_processed_event_count
        expected_cache = {
            ('Ethernet0', CONFIG_DB, PORT_TABLE): {
                'port_name': 'Ethernet0',
                'index': '1',
                'op': swsscommon.DEL_COMMAND,
                'asic_id': 0,
            }
        }
        assert observer.port_event_cache == expected_cache

    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('swsscommon.swsscommon.SubscriberStateTable')
    @patch('swsscommon.swsscommon.Select.select')
    def test_handle_port_config_change(self, mock_select, mock_sub_table):
        mock_selectable = MagicMock()
        mock_selectable.pop = MagicMock(
            side_effect=[('Ethernet0', swsscommon.SET_COMMAND, (('index', '1'), )), (None, None, None)])
        mock_select.return_value = (swsscommon.Select.OBJECT, mock_selectable)
        mock_sub_table.return_value = mock_selectable

        sel, asic_context = subscribe_port_config_change(DEFAULT_NAMESPACE)
        port_mapping = PortMapping()
        stop_event = threading.Event()
        stop_event.is_set = MagicMock(return_value=False)
        logger = MagicMock()
        handle_port_config_change(sel, asic_context, stop_event, port_mapping,
                                  logger, port_mapping.handle_port_change_event)

        assert port_mapping.logical_port_list.count('Ethernet0')
        assert port_mapping.get_asic_id_for_logical_port('Ethernet0') == 0
        assert port_mapping.get_physical_to_logical(1) == ['Ethernet0']
        assert port_mapping.get_logical_to_physical('Ethernet0') == [1]

        mock_selectable.pop = MagicMock(
            side_effect=[('Ethernet0', swsscommon.DEL_COMMAND, (('index', '1'), )), (None, None, None)])
        handle_port_config_change(sel, asic_context, stop_event, port_mapping,
                                  logger, port_mapping.handle_port_change_event)
        assert not port_mapping.logical_port_list
        assert not port_mapping.logical_to_physical
        assert not port_mapping.physical_to_logical
        assert not port_mapping.logical_to_asic

    @patch('swsscommon.swsscommon.Table')
    def test_get_port_mapping(self, mock_swsscommon_table):
        mock_table = MagicMock()
        mock_table.getKeys = MagicMock(return_value=['Ethernet0', 'Ethernet4', 'Ethernet-IB0', 'Ethernet8'])
        mock_table.get = MagicMock(side_effect=[(True, (('index', 1), )), (True, (('index', 2), )),
                        (True, (('index', 3), )), (True, (('index', 4), ('role', 'Dpc')))])
        mock_swsscommon_table.return_value = mock_table
        port_mapping = get_port_mapping(DEFAULT_NAMESPACE)
        assert port_mapping.logical_port_list.count('Ethernet0')
        assert port_mapping.get_asic_id_for_logical_port('Ethernet0') == 0
        assert port_mapping.get_physical_to_logical(1) == ['Ethernet0']
        assert port_mapping.get_logical_to_physical('Ethernet0') == [1]

        assert port_mapping.logical_port_list.count('Ethernet4')
        assert port_mapping.get_asic_id_for_logical_port('Ethernet4') == 0
        assert port_mapping.get_physical_to_logical(2) == ['Ethernet4']
        assert port_mapping.get_logical_to_physical('Ethernet4') == [2]

        assert port_mapping.logical_port_list.count('Ethernet-IB0') == 0
        assert port_mapping.get_asic_id_for_logical_port('Ethernet-IB0') == None
        assert port_mapping.get_physical_to_logical(3) == None
        assert port_mapping.get_logical_to_physical('Ethernet-IB0') == None

        assert port_mapping.logical_port_list.count('Ethernet8') == 0
        assert port_mapping.get_asic_id_for_logical_port('Ethernet8') == None
        assert port_mapping.get_physical_to_logical(4) == None
        assert port_mapping.get_logical_to_physical('Ethernet8') == None

    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('swsscommon.swsscommon.SubscriberStateTable')
    @patch('swsscommon.swsscommon.Select.select')
    def test_DaemonXcvrd_wait_for_port_config_done(self, mock_select, mock_sub_table):
        mock_selectable = MagicMock()
        mock_selectable.pop = MagicMock(
            side_effect=[('Ethernet0', swsscommon.SET_COMMAND, (('index', '1'), )), ('PortConfigDone', None, None)])
        mock_select.return_value = (swsscommon.Select.OBJECT, mock_selectable)
        mock_sub_table.return_value = mock_selectable
        xcvrd = DaemonXcvrd(SYSLOG_IDENTIFIER)
        xcvrd.wait_for_port_config_done('')
        assert swsscommon.Select.select.call_count == 2

    def test_DaemonXcvrd_initialize_port_init_control_fields_in_port_table(self):
        port_mapping = PortMapping()
        xcvrd = DaemonXcvrd(SYSLOG_IDENTIFIER)

        port_mapping.logical_port_list = ['Ethernet0']
        port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        mock_xcvrd_table_helper = MagicMock()
        mock_xcvrd_table_helper.get_state_port_tbl = MagicMock(return_value=None)
        xcvrd.xcvr_table_helper = mock_xcvrd_table_helper
        xcvrd.initialize_port_init_control_fields_in_port_table(port_mapping)

        mock_state_db = MagicMock()
        mock_xcvrd_table_helper.get_state_port_tbl = MagicMock(return_value=mock_state_db)
        mock_state_db.get = MagicMock(return_value=(False, {}))

        xcvrd.initialize_port_init_control_fields_in_port_table(port_mapping)
        mock_state_db.set.call_count = 2

    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    def test_get_pluggable_obj_dict(self, mock_platform_chassis):
        mock_sfp_obj_1 = MagicMock()
        mock_sfp_obj_2 = MagicMock()
        def mock_get_sfp(port):
            if port == 1:
                return mock_sfp_obj_1
            elif port == 2:
                return mock_sfp_obj_2
            else:
                raise ValueError("Invalid port")

        # Create a mock port mapping data
        mock_port_mapping_data = MagicMock()
        mock_port_mapping_data.physical_to_logical = {1: 'Ethernet0', 2: 'Ethernet1', 3: 'Ethernet2'}

        # port_mapping is None
        sfp_obj_dict = common.get_pluggable_obj_dict(None)
        assert len(sfp_obj_dict) == 0
        assert mock_platform_chassis.get_sfp.call_count == 0

        # Mock the get_sfp method to return a MagicMock object
        # Call the method to test
        mock_platform_chassis.get_cpo.return_value = None
        mock_platform_chassis.get_sfp.side_effect = mock_get_sfp
        sfp_obj_dict = common.get_pluggable_obj_dict(mock_port_mapping_data)

        # The below also ensures that physical port 3 is not included since get_sfp raised for it
        assert len(sfp_obj_dict) == 2
        assert 1 in sfp_obj_dict
        assert 2 in sfp_obj_dict
        assert sfp_obj_dict[1] == mock_sfp_obj_1
        assert sfp_obj_dict[2] == mock_sfp_obj_2

    @pytest.mark.parametrize(
        "logical_ports, transceiver_presence, expected_removed_ports",
        [
            # Test case 1: No transceivers are present
            (["Ethernet0", "Ethernet1"], [False, False], ["Ethernet0", "Ethernet1"]),
            # Test case 2: Some transceivers are present
            (["Ethernet0", "Ethernet1"], [True, False], ["Ethernet1"]),
            # Test case 3: All transceivers are present
            (["Ethernet0", "Ethernet1"], [True, True], []),
            # Test case 4: No logical ports
            ([], [], []),
        ],
    )
    @patch('xcvrd.xcvrd_utilities.common.del_port_sfp_dom_info_from_db')
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence')
    def test_remove_stale_transceiver_info(self, mock_get_presence, mock_del_port_sfp_dom_info_from_db,
                                           logical_ports, transceiver_presence, expected_removed_ports):
        # Mock the DaemonXcvrd class and its dependencies
        mock_xcvrd = DaemonXcvrd(SYSLOG_IDENTIFIER)
        mock_port_mapping_data = MagicMock()
        mock_xcvrd.xcvr_table_helper = MagicMock()
        mock_xcvrd.xcvr_table_helper.get_intf_tbl.return_value = MagicMock()
        mock_xcvrd.xcvr_table_helper.get_info_tables.return_value = [mock_xcvrd.xcvr_table_helper.get_intf_tbl.return_value]

        # Mock logical ports and their mappings
        mock_port_mapping_data.logical_port_list = logical_ports
        mock_port_mapping_data.get_asic_id_for_logical_port.side_effect = lambda port: 0
        mock_port_mapping_data.get_logical_to_physical.side_effect = lambda port: [logical_ports.index(port)]

        mock_get_presence.side_effect = lambda physical_port: transceiver_presence[physical_port]

        # Mock the interface table
        mock_intf_tbl = mock_xcvrd.xcvr_table_helper.get_intf_tbl.return_value
        mock_intf_tbl.get.side_effect = lambda port: (port in logical_ports, None)

        # Call the function
        mock_xcvrd.remove_stale_transceiver_info(mock_port_mapping_data)

        # Verify that the correct ports were removed
        for port in logical_ports:
            if port in expected_removed_ports:
                mock_del_port_sfp_dom_info_from_db.assert_any_call(port, mock_port_mapping_data, [mock_intf_tbl])
            else:
                assert (port, mock_port_mapping_data, [mock_intf_tbl]) not in mock_del_port_sfp_dom_info_from_db.call_args_list

    @patch('xcvrd.cmis.CmisManagerTask.join')
    @patch('xcvrd.cmis.CmisManagerTask.start')
    @patch('xcvrd.xcvrd.DaemonXcvrd.init')
    @patch('xcvrd.xcvrd.DaemonXcvrd.deinit')
    @patch('xcvrd.xcvrd.DomInfoUpdateTask.start')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.start')
    @patch('xcvrd.xcvrd.DomInfoUpdateTask.join')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.join')
    def test_DaemonXcvrd_run(self, mock_task_stop1, mock_task_stop2, mock_task_run1, mock_task_run2, mock_deinit, mock_init, mock_cmis_join, mock_cmis_start):
        mock_init.return_value = PortMapping()
        xcvrd = DaemonXcvrd(SYSLOG_IDENTIFIER)
        xcvrd.load_feature_flags = MagicMock()
        xcvrd.stop_event.wait = MagicMock()
        # init() is mocked out, so populate the pluggable port dict directly.
        # SfpStateUpdateTask is only created when there is at least one pluggable port.
        xcvrd.sfp_obj_dict = {1: MagicMock()}
        xcvrd.run()
        assert mock_task_stop1.call_count == 1
        assert mock_task_stop2.call_count == 1
        assert mock_task_run1.call_count == 1
        assert mock_task_run2.call_count == 1
        assert mock_deinit.call_count == 1
        assert mock_init.call_count == 1

    @patch('xcvrd.xcvrd.SfpStateUpdateTask.is_alive', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.join', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.start', MagicMock())
    @patch('xcvrd.xcvrd.DomThermalInfoUpdateTask.is_alive', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd.DomThermalInfoUpdateTask.join', MagicMock())
    @patch('xcvrd.xcvrd.DomThermalInfoUpdateTask.start', MagicMock())
    @patch('xcvrd.xcvrd.DomInfoUpdateTask.is_alive', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd.DomInfoUpdateTask.join', MagicMock())
    @patch('xcvrd.xcvrd.DomInfoUpdateTask.start', MagicMock())
    @patch('xcvrd.cmis.CmisManagerTask.is_alive', MagicMock(return_value=False))
    @patch('xcvrd.cmis.CmisManagerTask.join', MagicMock())
    @patch('xcvrd.cmis.CmisManagerTask.start', MagicMock())
    @patch('xcvrd.xcvrd.DaemonXcvrd.deinit', MagicMock())
    @patch('xcvrd.xcvrd.DaemonXcvrd.init')
    def test_DaemonXcvrd_run_creates_cpo_and_pluggable_tasks(self, mock_init):
        mock_init.return_value = PortMapping()
        xcvrd = DaemonXcvrd(SYSLOG_IDENTIFIER)
        xcvrd.load_feature_flags = MagicMock()
        xcvrd.stop_event.wait = MagicMock()
        # init() is mocked out, so populate the port dicts it would normally build
        xcvrd.sfp_obj_dict = {1: MagicMock()}
        xcvrd.cpo_obj_dict = {2: MagicMock()}
        xcvrd.dom_temperature_poll_interval = 10
        xcvrd.run()

        # A mix of pluggable and CPO ports must yield both sets of tasks
        names = [thread.name for thread in xcvrd.threads]
        for expected in ('CmisManagerTask', 'DomInfoUpdateTask', 'DomThermalInfoUpdateTask', 'SfpStateUpdateTask',
                         'CpoManagerTask', 'CpoDomInfoUpdateTask', 'CpoDomThermalInfoUpdateTask', 'CpoStateUpdateTask'):
            assert expected in names

        # Each task covers only its own kind of port
        for name, ports in (('DomInfoUpdateTask', {1}), ('SfpStateUpdateTask', {1}),
                            ('CpoDomInfoUpdateTask', {2}), ('CpoStateUpdateTask', {2})):
            task = next(t for t in xcvrd.threads if t.name == name)
            assert set(task.port_obj_dict) == ports, name
        threads = {t.name: t for t in xcvrd.threads}
        assert (threads['SfpStateUpdateTask'].cmis_presence_callback ==
                threads['CmisManagerTask'].on_physical_presence_events)
        assert threads['CpoStateUpdateTask'].cmis_presence_callback is None

    def test_CmisManagerTask_on_port_update_event_without_index(self):
        port_mapping = PortMapping()
        for lport, pport in (('Ethernet0', 1), ('Ethernet8', 2)):
            port_mapping.handle_port_change_event(
                PortChangeEvent(lport, pport, 0, PortChangeEvent.PORT_ADD))

        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.force_cmis_reinit = MagicMock()

        task.on_port_update_event(PortChangeEvent('Ethernet0', -1, 0, PortChangeEvent.PORT_SET,
                                                  {'host_tx_ready': 'true'}))
        assert task.port_dict['Ethernet0']['host_tx_ready'] == 'true'
        assert task.force_cmis_reinit.call_count == 1

        task.on_port_update_event(PortChangeEvent('Ethernet8', -1, 0, PortChangeEvent.PORT_SET,
                                                  {'host_tx_ready': 'true'}))
        assert 'host_tx_ready' not in task.port_dict.get('Ethernet8', {})
        assert task.force_cmis_reinit.call_count == 1

        task.on_port_update_event(PortChangeEvent('Ethernet996', -1, 0, PortChangeEvent.PORT_SET,
                                                  {'host_tx_ready': 'true'}))
        assert 'Ethernet996' not in task.port_dict
        assert task.force_cmis_reinit.call_count == 1

    def test_CmisManagerTask_on_port_update_event_after_breakout(self):
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(
            PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))

        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.force_cmis_reinit = MagicMock()

        task.on_port_update_event(PortChangeEvent('Ethernet2', 1, 0, PortChangeEvent.PORT_SET,
                                                  {'speed': '200000', 'lanes': '3,4',
                                                   'subport': '2'}))
        assert task.port_dict['Ethernet2']['index'] == 1

        task.on_port_update_event(PortChangeEvent('Ethernet2', -1, 0, PortChangeEvent.PORT_SET,
                                                  {'host_tx_ready': 'true'}))
        assert task.port_dict['Ethernet2']['host_tx_ready'] == 'true'

    def test_SffManagerTask_handle_port_change_event(self):
        stop_event = threading.Event()
        task = SffManagerTask(DEFAULT_NAMESPACE, stop_event, MagicMock(), helper_logger)

        port_change_event = PortChangeEvent('PortConfigDone', -1, 0, PortChangeEvent.PORT_SET)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

        port_change_event = PortChangeEvent('PortInitDone', -1, 0, PortChangeEvent.PORT_SET)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_REMOVE)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_DEL)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

        port_dict = {'type': 'QSFP28', 'subport': '0', 'host_tx_ready': 'false'}
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET, port_dict)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1

        port_change_event = PortChangeEvent('Ethernet0', -1, 0, PortChangeEvent.PORT_DEL, {},
                                            'STATE_DB', 'TRANSCEIVER_INFO')
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_DEL, {},
                                            'CONFIG_DB', 'PORT_TABLE')
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

    def test_SffManagerTask_get_active_lanes_for_lport(self):
        sff_manager_task = SffManagerTask(DEFAULT_NAMESPACE,
                                 threading.Event(),
                                 MagicMock(),
                                 helper_logger)

        lport = 'Ethernet0'

        subport_idx = 3
        num_lanes_per_lport = 1
        num_lanes_per_pport = 4
        expected_result = [False, False, True, False]
        result = sff_manager_task.get_active_lanes_for_lport(lport, subport_idx, num_lanes_per_lport, num_lanes_per_pport)
        assert result == expected_result

        subport_idx = 1
        num_lanes_per_lport = 2
        num_lanes_per_pport = 4
        expected_result = [True, True, False, False]
        result = sff_manager_task.get_active_lanes_for_lport(lport, subport_idx, num_lanes_per_lport, num_lanes_per_pport)
        assert result == expected_result

        subport_idx = 1
        num_lanes_per_lport = 2
        num_lanes_per_pport = 4
        expected_result = [True, True, False, False]
        result = sff_manager_task.get_active_lanes_for_lport(lport, subport_idx, num_lanes_per_lport, num_lanes_per_pport)
        assert result == expected_result

        subport_idx = 2
        num_lanes_per_lport = 2
        num_lanes_per_pport = 4
        expected_result = [False, False, True, True]
        result = sff_manager_task.get_active_lanes_for_lport(lport, subport_idx, num_lanes_per_lport, num_lanes_per_pport)
        assert result == expected_result

        subport_idx = 0
        num_lanes_per_lport = 4
        num_lanes_per_pport = 4
        expected_result = [True, True, True, True]
        result = sff_manager_task.get_active_lanes_for_lport(lport, subport_idx, num_lanes_per_lport, num_lanes_per_pport)
        assert result == expected_result

        # Test with larger number of lanes per port (not real use case)
        subport_idx = 1
        num_lanes_per_lport = 4
        num_lanes_per_pport = 32
        expected_result = [True, True, True, True, False, False, False, False,
                           False, False, False, False, False, False, False, False,
                           False, False, False, False, False, False, False, False,
                           False, False, False, False, False, False, False, False]
        result = sff_manager_task.get_active_lanes_for_lport(lport, subport_idx, num_lanes_per_lport, num_lanes_per_pport)
        assert result == expected_result

    def test_SffManagerTask_get_active_lanes_for_lport_with_invalid_input(self):
        sff_manager_task = SffManagerTask(DEFAULT_NAMESPACE,
                                 threading.Event(),
                                 MagicMock(),
                                 helper_logger)

        lport = 'Ethernet0'

        subport_idx = -1
        num_lanes_per_lport = 4
        num_lanes_per_pport = 32
        result = sff_manager_task.get_active_lanes_for_lport(lport, subport_idx, num_lanes_per_lport, num_lanes_per_pport)
        assert result is None

        subport_idx = 5
        num_lanes_per_lport = 1
        num_lanes_per_pport = 4
        result = sff_manager_task.get_active_lanes_for_lport(lport, subport_idx, num_lanes_per_lport, num_lanes_per_pport)
        assert result is None

    @patch.object(XcvrTableHelper, 'get_state_port_tbl', return_value=MagicMock())
    def test_SffManagerTask_get_host_tx_status(self, mock_get_state_port_tbl):
        mock_get_state_port_tbl.return_value.hget.return_value = (True, 'true')

        sff_manager_task = SffManagerTask(DEFAULT_NAMESPACE,
                                 threading.Event(),
                                 MagicMock(),
                                 helper_logger)

        lport = 'Ethernet0'
        assert sff_manager_task.get_host_tx_status(lport, 0) == 'true'
        mock_get_state_port_tbl.assert_called_once_with(0)
        mock_get_state_port_tbl.return_value.hget.assert_called_once_with(lport, 'host_tx_ready')

    @patch.object(XcvrTableHelper, 'get_cfg_port_tbl', return_value=MagicMock())
    def test_SffManagerTask_get_admin_status(self, mock_get_cfg_port_tbl):
        mock_get_cfg_port_tbl.return_value.hget.return_value = (True, 'up')

        sff_manager_task = SffManagerTask(DEFAULT_NAMESPACE,
                                 threading.Event(),
                                 MagicMock(),
                                 helper_logger)

        lport = 'Ethernet0'
        assert sff_manager_task.get_admin_status(lport, 0) == 'up'
        mock_get_cfg_port_tbl.assert_called_once_with(0)
        mock_get_cfg_port_tbl.return_value.hget.assert_called_once_with(lport, 'admin_status')

    @patch('xcvrd.xcvrd.helper_logger')
    @patch('xcvrd.xcvrd.platform_chassis')
    @patch('xcvrd.sff_mgr.PortChangeObserver')
    def test_SffManagerTask_xcvr_api_none_in_task_worker(self, mock_observer, mock_chassis, mock_logger):
        """Test the full task_worker flow when xcvr API is None"""
        mock_observer_instance = MagicMock()
        mock_observer_instance.handle_port_update_event = MagicMock(side_effect=[True, False])
        mock_observer.return_value = mock_observer_instance

        # Setup mock SFP that returns None for get_xcvr_api
        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=None)
        mock_chassis.get_sfp = MagicMock(return_value=mock_sfp)

        sff_manager_task = SffManagerTask(DEFAULT_NAMESPACE,
                                          threading.Event(),
                                          mock_chassis,
                                          mock_logger)

        # Setup port_dict with necessary data
        sff_manager_task.port_dict['Ethernet0'] = {
            'index': 1,
            'type': 'QSFP28',
            'subport': '0',
            'lanes': ['1', '2', '3', '4'],
            'host_tx_ready': 'true',
            'admin_status': 'up',
            'asic_id': 0
        }

        # Mock task_stopping_event to stop after processing once
        sff_manager_task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])

        # Run task_worker - it should handle the None API gracefully
        sff_manager_task.task_worker()

        # Verify error was logged
        assert any("skipping sff_mgr since no xcvr api!" in str(call)
                   for call in mock_logger.log_error.call_args_list)

    def test_SffManagerTask_enable_high_power_class(self):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_power_class = MagicMock(return_value=5)
        mock_xcvr_api.set_high_power_class = MagicMock(return_value=True)
        lport = 'Ethernet0'

        sff_manager_task = SffManagerTask(DEFAULT_NAMESPACE,
                                          threading.Event(),
                                          MagicMock(),
                                          helper_logger)

        # Test with normal case
        sff_manager_task.enable_high_power_class(mock_xcvr_api, lport)
        assert mock_xcvr_api.get_power_class.call_count == 1
        assert mock_xcvr_api.set_high_power_class.call_count == 1

        # Test with get_power_class failed
        mock_xcvr_api.get_power_class.return_value = None
        sff_manager_task.enable_high_power_class(mock_xcvr_api, lport)
        assert mock_xcvr_api.get_power_class.call_count == 2
        assert mock_xcvr_api.set_high_power_class.call_count == 1

        # Test for no need to set high power class
        mock_xcvr_api.get_power_class.return_value = 4
        sff_manager_task.enable_high_power_class(mock_xcvr_api, lport)
        assert mock_xcvr_api.get_power_class.call_count == 3
        assert mock_xcvr_api.set_high_power_class.call_count == 1

        # Test for set_high_power_class failed
        mock_xcvr_api.get_power_class.return_value = 5
        mock_xcvr_api.set_high_power_class.return_value = False
        sff_manager_task.enable_high_power_class(mock_xcvr_api, lport)
        assert mock_xcvr_api.get_power_class.call_count == 4
        assert mock_xcvr_api.set_high_power_class.call_count == 2

        # Test for set_high_power_class not supported
        mock_xcvr_api.get_power_class.return_value = 5
        mock_xcvr_api.set_high_power_class = MagicMock(side_effect=AttributeError("Attribute not found"))
        sff_manager_task.enable_high_power_class(mock_xcvr_api, lport)
        assert mock_xcvr_api.get_power_class.call_count == 5
        assert mock_xcvr_api.set_high_power_class.call_count == 1

    @patch('xcvrd.xcvrd.helper_logger')
    @patch('xcvrd.sff_mgr.PortChangeObserver')
    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    def test_SffManagerTask_skips_cpo_port_in_task_worker(self, mock_chassis, mock_observer, mock_logger):
        mock_observer.return_value.handle_port_update_event = MagicMock(side_effect=[True, False])

        mock_cpo = MagicMock()
        mock_chassis.get_cpo = MagicMock(return_value=mock_cpo)
        mock_chassis.get_sfp = MagicMock(return_value=None)

        sff_manager_task = SffManagerTask(DEFAULT_NAMESPACE,
                                          threading.Event(),
                                          mock_chassis,
                                          mock_logger)
        sff_manager_task.port_dict['Ethernet0'] = {
            'index': 1,
            'type': 'CPO',
            'subport': '0',
            'lanes': ['1', '2', '3', '4'],
            'host_tx_ready': 'true',
            'admin_status': 'up',
            'asic_id': 0
        }
        sff_manager_task.get_host_tx_status = MagicMock()
        sff_manager_task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])

        sff_manager_task.task_worker()

        mock_chassis.get_sfp.assert_not_called()
        assert mock_cpo.mock_calls == []
        mock_logger.log_error.assert_not_called()
        sff_manager_task.get_host_tx_status.assert_not_called()

    @patch('xcvrd.xcvrd.helper_logger')
    @patch('xcvrd.xcvrd.platform_chassis')
    @patch('xcvrd.sff_mgr.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    def test_SffManagerTask_task_worker(self, mock_chassis, mock_logger):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.tx_disable_channel = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.is_copper = MagicMock(return_value=False)
        mock_xcvr_api.get_tx_disable_support = MagicMock(return_value=True)
        mock_xcvr_api.get_power_class = MagicMock(return_value=1)

        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)

        mock_chassis.get_all_sfps = MagicMock(return_value=[mock_sfp])
        mock_chassis.get_sfp = MagicMock(return_value=mock_sfp)

        task = SffManagerTask(DEFAULT_NAMESPACE,
                              threading.Event(),
                              mock_chassis,
                              mock_logger)

        # TX enable case:
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET, {
            'type': 'QSFP28',
            'subport': '0',
            'lanes': '1,2,3,4',
        })
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1
        task.get_host_tx_status = MagicMock(return_value='true')
        task.get_admin_status = MagicMock(return_value='up')
        mock_xcvr_api.get_tx_disable = MagicMock(return_value=[True, True, True, True])
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.tx_disable_channel.call_count == 1
        assert task.get_host_tx_status.call_count == 1
        assert task.get_admin_status.call_count == 1

        # TX disable case:
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'host_tx_ready': 'false'})
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1
        mock_xcvr_api.get_tx_disable = MagicMock(return_value=[False, False, False, False])
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.tx_disable_channel.call_count == 2

        # No insertion and no change on host_tx_ready
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert task.port_dict == task.port_dict_prev
        assert mock_xcvr_api.tx_disable_channel.call_count == 2

        # flat memory case
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'host_tx_ready': 'true'})
        task.on_port_update_event(port_change_event)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory.call_count = 0
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.tx_disable_channel.call_count == 2
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)

        # copper case
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'host_tx_ready': 'false'})
        task.on_port_update_event(port_change_event)
        mock_xcvr_api.is_copper = MagicMock(return_value=True)
        mock_xcvr_api.is_copper.call_count = 0
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.is_copper.call_count == 1
        assert mock_xcvr_api.tx_disable_channel.call_count == 2
        mock_xcvr_api.is_copper = MagicMock(return_value=False)

        # tx_disable not supported case
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'host_tx_ready': 'true'})
        task.on_port_update_event(port_change_event)
        mock_xcvr_api.get_tx_disable_support = MagicMock(return_value=False)
        mock_xcvr_api.get_tx_disable_support.call_count = 0
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.get_tx_disable_support.call_count == 1
        assert mock_xcvr_api.tx_disable_channel.call_count == 2
        mock_xcvr_api.get_tx_disable_support = MagicMock(return_value=True)

        # sfp not present case
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'host_tx_ready': 'false'})
        task.on_port_update_event(port_change_event)
        mock_sfp.get_presence = MagicMock(return_value=False)
        mock_sfp.get_presence.call_count = 0
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_sfp.get_presence.call_count == 1
        assert mock_xcvr_api.tx_disable_channel.call_count == 2
        mock_logger.log_error.assert_called_once_with(
            "SFF-MAIN: Ethernet0: module not present!")
        mock_sfp.get_presence = MagicMock(return_value=True)

        # lpmode setting case
        # 1. error logged when lpmode is suppoted but unsuccessful
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'type': 'QSFP28'})
        task.on_port_update_event(port_change_event)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=False)
        mock_xcvr_api.get_lpmode_support = MagicMock(return_value=True)
        task.port_dict_prev = {}
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert len(mock_logger.log_error.call_args_list) == 2
        mock_logger.log_error.assert_called_with(
            "SFF-MAIN: Ethernet0: Failed to take module out of low power mode.")

        # 2. no error logged when lpmode is suppoted and successful
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'type': 'QSFP28'})
        task.on_port_update_event(port_change_event)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.get_lpmode_support = MagicMock(return_value=True)
        task.port_dict_prev = {}
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert len(mock_logger.log_error.call_args_list) == 2
        mock_logger.log_error.assert_called_with(
            "SFF-MAIN: Ethernet0: Failed to take module out of low power mode.")

        # 3. no error logged when lpmode is not suppoted
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'type': 'QSFP28'})
        task.on_port_update_event(port_change_event)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=False)
        mock_xcvr_api.get_lpmode_support = MagicMock(return_value=False)
        task.port_dict_prev = {}
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert len(mock_logger.log_error.call_args_list) == 2
        mock_logger.log_error.assert_called_with(
            "SFF-MAIN: Ethernet0: Failed to take module out of low power mode.")
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.get_lpmode_support = MagicMock(return_value=True)

    def test_CmisManagerTask_update_port_transceiver_status_table_sw_cmis_state(self):
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        sfp = MagicMock()
        sfp.get_presence.return_value = True
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: sfp}, stop_event)

        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl = MagicMock(return_value=None)
        task.update_port_transceiver_status_table_sw_cmis_state("Ethernet0", CMIS_STATE_INSERTED)

        mock_get_status_tbl = MagicMock()
        mock_get_status_tbl.set = MagicMock()
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_tbl
        field = 'cmis_default_adopted_boot_id'
        task._startup_modules[1] = (b'\x01\x02\x03', 'SERIAL-001')
        task.update_port_transceiver_status_table_sw_cmis_state('Ethernet0', CMIS_STATE_READY, default_adopted=True)
        assert dict(mock_get_status_tbl.set.call_args.args[1]) == {'cmis_state': CMIS_STATE_READY, field: task._boot_id}
        for state in (CMIS_STATE_UNKNOWN, CMIS_STATE_INSERTED, CMIS_STATE_DP_PRE_INIT_CHECK, CMIS_STATE_DP_DEINIT,
                      CMIS_STATE_AP_CONF, CMIS_STATE_DP_INIT, CMIS_STATE_DP_TXON, CMIS_STATE_DP_ACTIVATE,
                      CMIS_STATE_READY, CMIS_STATE_FAILED, CMIS_STATE_REMOVED):
            mock_get_status_tbl.reset_mock()
            task.update_port_transceiver_status_table_sw_cmis_state('Ethernet0', state)
            mock_get_status_tbl.set.assert_called_once()
            port, fields = mock_get_status_tbl.set.call_args.args
            assert port == 'Ethernet0' and dict(fields) == {'cmis_state': state, field: ''}

    @pytest.mark.parametrize("boot", [None, '', 'not-a-uuid', '00000000-0000-0000-0000-000000000000',
                                      'c4dd55e3-1d80-4316-92ea-9360ce7516fd'])
    def test_CmisManagerTask_adoption_requires_kernel_boot_id(self, default_datapath, boot):
        task, _, _ = default_datapath
        reader = mock_open(read_data=(boot or '') + '\n')
        if boot is None:
            reader.side_effect = OSError("no boot ID")
        with patch('builtins.open', reader):
            task._boot_id = task._read_boot_id()
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table
        del task.update_port_transceiver_status_table_sw_cmis_state
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0') == (boot != 'c4dd55e3-1d80-4316-92ea-9360ce7516fd')
        assert table.hget('Ethernet0', 'cmis_default_adopted_boot_id') == (True, boot if task._boot_id else '')
        if not task._boot_id:
            task.log_error.assert_called_once()

    @pytest.mark.parametrize("state, ends", [
        (CMIS_STATE_DP_DEINIT, True), (CMIS_STATE_REMOVED, True), (CMIS_STATE_FAILED, True),
        (CMIS_STATE_INSERTED, False), (CMIS_STATE_DP_PRE_INIT_CHECK, False), (CMIS_STATE_READY, False),
    ])
    def test_CmisManagerTask_state_write_ends_discovery(self, default_datapath, state, ends):
        task, _, _ = default_datapath
        task.xcvr_table_helper.get_status_sw_tbl.return_value = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        del task.update_port_transceiver_status_table_sw_cmis_state
        assert not task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        config = task.port_dict['Ethernet0']['discovery_config']
        assert config is not None
        task.update_port_transceiver_status_table_sw_cmis_state('Ethernet0', state)
        assert task.port_dict['Ethernet0']['discovery_config'] == (None if ends else config)

    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.common.get_namespace_from_asic_id', MagicMock(return_value='asic1'))
    def test_CmisManagerTask_is_fast_reboot_enabled_for_lport(self):
        port_mapping = PortMapping()
        port_mapping.logical_to_asic = {'Ethernet0': 1}
        stop_event = threading.Event()
        task = CmisManagerTask(['asic1'], port_mapping, {1: MagicMock()}, stop_event)
        common.is_fast_reboot_enabled.reset_mock()

        assert task.is_fast_reboot_enabled_for_lport('Ethernet0') is True
        common.get_namespace_from_asic_id.assert_called_with(1)
        common.is_fast_reboot_enabled.assert_not_called()

    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=False))
    def test_CmisManagerTask_is_fast_reboot_enabled_for_lport_default_namespace(self):
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        # Ethernet999 not in port_dict -> asic_id -1 -> namespace ''
        with patch.object(common, 'get_namespace_from_asic_id', MagicMock()) as mock_get_ns:
            assert task.is_fast_reboot_enabled_for_lport('Ethernet999') is False
            mock_get_ns.assert_not_called()
        common.is_fast_reboot_enabled.assert_called_with('')

    @patch('xcvrd.xcvrd._wrapper_get_sfp_type', MagicMock(return_value='QSFP_DD'))
    def test_CmisManagerTask_handle_port_change_event(self):
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)

        assert not task.isPortConfigDone
        port_change_event = PortChangeEvent('PortConfigDone', -1, 0, PortChangeEvent.PORT_SET)
        task.on_port_update_event(port_change_event)
        assert task.isPortConfigDone

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_REMOVE)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_DEL)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

        port_dict = {'speed':'400000', 'lanes':'1,2,3,4,5,6,7,8'}
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET, port_dict)
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1

        # STATE_DB DEL event doesn't remove port from port_dict
        # this happens when transceiver is plugged-out or DPB is used
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_DEL, {}, db_name='STATE_DB')
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1

        # CONFIG_DB DEL event removes port from port_dict
        # this happens when DPB is used
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_DEL, {}, db_name='CONFIG_DB', table_name='PORT')
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 0

    @patch('xcvrd.xcvrd.XcvrTableHelper')
    def test_CmisManagerTask_get_configured_freq(self, mock_table_helper):
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        cfg_port_tbl = MagicMock()
        cfg_port_tbl.hget = MagicMock(return_value=(True, 193100))
        mock_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_cfg_port_tbl = mock_table_helper.get_cfg_port_tbl
        assert task.get_configured_laser_freq_from_db('Ethernet0') == 193100

    @patch('xcvrd.xcvrd.XcvrTableHelper')
    def test_CmisManagerTask_get_configured_tx_power_from_db(self, mock_table_helper):
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        cfg_port_tbl = MagicMock()
        cfg_port_tbl.hget = MagicMock(return_value=(True, -10))
        mock_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_cfg_port_tbl = mock_table_helper.get_cfg_port_tbl
        assert task.get_configured_tx_power_from_db('Ethernet0') == -10

    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', MagicMock(return_value=1))
    def test_CmisManagerTask_process_single_lport_invalid_host_lanes_mask(self, mock_get_status_sw_tbl):
        """Test process_single_lport when get_cmis_host_lanes_mask returns invalid value (<=0)"""
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)

        # Setup mock SFP and API
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_presence = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=False)
        mock_xcvr_api.get_module_state = MagicMock(return_value='ModuleReady')
        mock_xcvr_api.get_datapath_state = MagicMock(return_value={
            'DP1State': 'DataPathDeactivated',
            'DP2State': 'DataPathDeactivated',
            'DP3State': 'DataPathDeactivated',
            'DP4State': 'DataPathDeactivated',
            'DP5State': 'DataPathDeactivated',
            'DP6State': 'DataPathDeactivated',
            'DP7State': 'DataPathDeactivated',
            'DP8State': 'DataPathDeactivated'
        })
        mock_xcvr_api.get_media_lane_count = MagicMock(return_value=8)
        mock_xcvr_api.get_media_lane_assignment_option = MagicMock(return_value=1)

        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)

        # Setup port mapping and task
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl

        # Properly set up the port via port change event
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'speed':'400000', 'lanes':'1,2,3,4,5,6,7,8'})
        task.on_port_update_event(port_change_event)

        # Set port to INSERTED state
        task.update_port_transceiver_status_table_sw_cmis_state('Ethernet0', CMIS_STATE_INSERTED)
        task.port_dict['Ethernet0']['host_tx_ready'] = 'true'
        task.port_dict['Ethernet0']['admin_status'] = 'up'

        # Mock get_cmis_host_lanes_mask to return invalid value (0)
        task.get_cmis_host_lanes_mask = MagicMock(return_value=0)

        # Create port info
        info = task.port_dict['Ethernet0']

        # Process the port - should fail due to invalid host_lanes_mask
        task._gearbox_lanes_dict = {}
        task.process_single_lport('Ethernet0', info)

        # Verify state transitioned to FAILED
        assert common.get_cmis_state_from_state_db('Ethernet0', mock_get_status_sw_tbl) == CMIS_STATE_FAILED

    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=False))
    def test_CmisManagerTask_process_single_lport_tx_power_config_failure(self, mock_get_status_sw_tbl):
        """Test process_single_lport when configure_tx_output_power fails for coherent module"""
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)

        # Setup mock coherent module API
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_presence = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=True)
        mock_xcvr_api.get_module_state = MagicMock(return_value='ModuleReady')
        mock_xcvr_api.get_datapath_state = MagicMock(return_value={
            'DP1State': 'DataPathDeactivated',
            'DP2State': 'DataPathDeactivated',
            'DP3State': 'DataPathDeactivated',
            'DP4State': 'DataPathDeactivated',
            'DP5State': 'DataPathDeactivated',
            'DP6State': 'DataPathDeactivated',
            'DP7State': 'DataPathDeactivated',
            'DP8State': 'DataPathDeactivated'
        })
        mock_xcvr_api.get_tx_config_power = MagicMock(return_value=-5)  # Different from configured
        mock_xcvr_api.get_laser_config_freq = MagicMock(return_value=193100)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.get_datapath_deinit_duration = MagicMock(return_value=600000.0)
        mock_xcvr_api.get_module_pwr_up_duration = MagicMock(return_value=70000.0)

        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)

        # Setup port mapping and task
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl

        # Properly set up the port via port change event
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'speed':'400000', 'lanes':'1,2,3,4,5,6,7,8'})
        task.on_port_update_event(port_change_event)

        # Set port to DP_PRE_INIT_CHECK state with coherent module settings
        task.update_port_transceiver_status_table_sw_cmis_state('Ethernet0', CMIS_STATE_DP_PRE_INIT_CHECK)
        task.port_dict['Ethernet0']['host_tx_ready'] = 'true'
        task.port_dict['Ethernet0']['admin_status'] = 'up'
        task.port_dict['Ethernet0']['appl'] = 1
        task.port_dict['Ethernet0']['host_lanes_mask'] = 0xff
        task.port_dict['Ethernet0']['media_lanes_mask'] = 0xff
        task.port_dict['Ethernet0']['tx_power'] = -10  # Configured tx power
        task.port_dict['Ethernet0']['laser_freq'] = 193100

        # Mock configure_tx_output_power to return failure (not 1)
        task.configure_tx_output_power = MagicMock(return_value=0)

        task.get_active_config_status = MagicMock(return_value=None)

        # Create port info
        info = task.port_dict['Ethernet0']

        # Process the port - should log error when tx power config fails
        task._gearbox_lanes_dict = {}
        task.process_single_lport('Ethernet0', info)

        # Verify configure_tx_output_power was called
        assert task.configure_tx_output_power.called
        # The state should still progress (error is logged but not fatal)
        # Verify we moved to DP_DEINIT state (the state machine continues despite tx power config failure)
        assert common.get_cmis_state_from_state_db('Ethernet0', mock_get_status_sw_tbl) == CMIS_STATE_DP_DEINIT

    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=False))
    def test_CmisManagerTask_dp_deinit_low_pwr_deinits_and_disables_all_lanes(self, mock_get_status_sw_tbl):
        """In ModuleLowPwr (first power-up), set_datapath_deinit must use max_host_lanes_mask, not the
        breakout subport's host_lanes_mask, because DPDeinitLanes is 0x00 after module reset. Similarly, we
        should disable all tx output since OutputDisableTx = 0x0 after module reset."""
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)

        mock_xcvr_api = MagicMock()
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=False)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        mock_xcvr_api.get_module_state = MagicMock(return_value='ModuleLowPwr')
        mock_xcvr_api.tx_disable_channel = MagicMock(return_value=True)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.get_datapath_deinit_duration = MagicMock(return_value=0)
        mock_xcvr_api.get_module_pwr_up_duration = MagicMock(return_value=0)

        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)

        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl

        # Simulate a 2x200G breakout: subport 1 owns lanes 1-4 (host_lanes_mask=0x0f, media_lanes_mask=0x0f)
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'speed': '200000', 'lanes': '1,2,3,4', 'subport': '1'})
        task.on_port_update_event(port_change_event)

        # Jump straight to DP_DEINIT with pre-computed masks
        task.update_port_transceiver_status_table_sw_cmis_state('Ethernet0', CMIS_STATE_DP_DEINIT)
        task.port_dict['Ethernet0']['host_tx_ready'] = 'true'
        task.port_dict['Ethernet0']['admin_status'] = 'up'
        task.port_dict['Ethernet0']['appl'] = 2
        task.port_dict['Ethernet0']['host_lanes_mask'] = 0x0f       # breakout subport: 4 of 8 lanes
        task.port_dict['Ethernet0']['max_host_lanes_mask'] = 0xff   # QSFP-DD: all 8 lanes
        task.port_dict['Ethernet0']['max_media_lanes_mask'] = 0xff
        task.port_dict['Ethernet0']['media_lanes_mask'] = 0x0f

        task.process_single_lport('Ethernet0', task.port_dict['Ethernet0'])

        # Must ensure the DPDeinitLanes and OutputDisableTx registers are set
        mock_xcvr_api.set_datapath_deinit.assert_called_once_with(0xff)
        mock_xcvr_api.tx_disable_channel.assert_called_once_with(0xff, True)

    @patch('xcvrd.xcvrd.platform_chassis')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=(False)))
    @patch('xcvrd.cmis.cmis_manager_task.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    def test_CmisManagerTask_task_run_stop(self, mock_chassis):
        mock_object = MagicMock()
        mock_object.get_presence = MagicMock(return_value=True)
        mock_chassis.get_all_sfps = MagicMock(return_value=[mock_object, mock_object])

        port_mapping = PortMapping()
        stop_event = threading.Event()
        cmis_manager = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        cmis_manager.wait_for_port_config_done = MagicMock()
        cmis_manager.start()
        cmis_manager.join()
        assert not cmis_manager.is_alive()

    @pytest.mark.parametrize("active_map, desired_map, expected", [
        # Lanes 0-3 have app 1 but desired is 2 for all → decommission
        ([1,1,1,1,2,2,2,2], [2,2,2,2,2,2,2,2], True),
        # Lanes 0-3 active with app 1, desired is 0 → decommission
        ([1,1,1,1,0,0,0,0], [0,0,0,0,0,0,0,0], True),
        # All lanes unused, desired has app 1 → no decommission
        ([0,0,0,0,0,0,0,0], [1,1,1,1,0,0,0,0], False),
        # Mixed mode: adding new DPs on unused lanes → no decommission
        ([3,3,3,3,0,0,0,0], [3,3,3,3,1,1,1,1], False),
        # Mixed mode steady state: all lanes match → no decommission
        ([3,3,3,3,1,1,1,1], [3,3,3,3,1,1,1,1], False),
     ])
    def test_CmisManagerTask_is_decommission_required(self, active_map, desired_map, expected):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_active_apsel_hostlane = MagicMock(return_value={
            'ActiveAppSelLane{}'.format(lane + 1): active_map[lane]
            for lane in range(CmisManagerTask.CMIS_MAX_HOST_LANES)
        })
        mock_xcvr_api.get_application = MagicMock(side_effect=lambda lane: active_map[lane])
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}
        task.get_desired_app_map = MagicMock(return_value=desired_map)
        assert task.is_decommission_required(mock_xcvr_api, 'Ethernet0') == expected

    def test_CmisManagerTask_is_decommission_required_uses_active_appsel_not_staged(self):
        mock_xcvr_api = MagicMock()
        # Active app map still old layout, staged app map already matches desired.
        active_map = [1,1,1,1,1,1,1,1]
        staged_map = [3,3,3,3,1,1,1,1]
        desired_map = [3,3,3,3,1,1,1,1]

        mock_xcvr_api.get_active_apsel_hostlane = MagicMock(return_value={
            'ActiveAppSelLane{}'.format(lane + 1): active_map[lane]
            for lane in range(CmisManagerTask.CMIS_MAX_HOST_LANES)
        })
        mock_xcvr_api.get_application = MagicMock(side_effect=lambda lane: staged_map[lane])

        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}
        task.get_desired_app_map = MagicMock(return_value=desired_map)

        assert task.is_decommission_required(mock_xcvr_api, 'Ethernet0') is True

    @pytest.mark.parametrize("staged_map, expected", [
        ([0, 0, 0, 0, 0, 0, 0, 0], False),
        ([3, 0, 0, 0, 0, 0, 0, 0], True),
        ([0, 0, 0, 0, 0, 0, 0, 3], True),
    ])
    def test_CmisManagerTask_is_decommission_required_staged_zero(self, staged_map, expected):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_application = MagicMock(side_effect=lambda lane: staged_map[lane])
        mock_xcvr_api.get_active_apsel_hostlane = MagicMock(return_value={
            'ActiveAppSelLane{}'.format(lane + 1): 1
            for lane in range(CmisManagerTask.CMIS_MAX_HOST_LANES)
        })
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}
        task.get_desired_app_map = MagicMock(return_value=[3] * CmisManagerTask.CMIS_MAX_HOST_LANES)

        assert task.is_decommission_required(mock_xcvr_api, 'Ethernet0') is expected
        if not expected:
            mock_xcvr_api.get_active_apsel_hostlane.assert_not_called()
            task.get_desired_app_map.assert_not_called()
        else:
            mock_xcvr_api.get_active_apsel_hostlane.assert_called_once_with()
            task.get_desired_app_map.assert_called_once_with(mock_xcvr_api, 'Ethernet0')

    def test_CmisManagerTask_is_decommission_required_invalid_active_appsel(self):
        mock_xcvr_api = MagicMock()
        desired_map = [2,2,2,2,2,2,2,2]

        mock_xcvr_api.get_active_apsel_hostlane = MagicMock(return_value={
            'ActiveAppSelLane1': 'N/A',
            'ActiveAppSelLane2': 1,
            'ActiveAppSelLane3': 1,
            'ActiveAppSelLane4': 1,
            'ActiveAppSelLane5': 2,
            'ActiveAppSelLane6': 2,
            'ActiveAppSelLane7': 2,
            'ActiveAppSelLane8': 2,
        })

        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}
        task.get_desired_app_map = MagicMock(return_value=desired_map)

        assert task.is_decommission_required(mock_xcvr_api, 'Ethernet0') is True

    def test_CmisManagerTask_is_decommission_required_missing_active_appsel_lane(self):
        mock_xcvr_api = MagicMock()
        desired_map = [2,2,2,2,2,2,2,2]

        # Missing ActiveAppSelLane8 should trigger fail-safe decommission.
        mock_xcvr_api.get_active_apsel_hostlane = MagicMock(return_value={
            'ActiveAppSelLane1': 1,
            'ActiveAppSelLane2': 1,
            'ActiveAppSelLane3': 1,
            'ActiveAppSelLane4': 1,
            'ActiveAppSelLane5': 2,
            'ActiveAppSelLane6': 2,
            'ActiveAppSelLane7': 2,
        })

        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}
        task.get_desired_app_map = MagicMock(return_value=desired_map)

        assert task.is_decommission_required(mock_xcvr_api, 'Ethernet0') is True

    def test_CmisManagerTask_get_desired_app_map(self):
        """Test get_desired_app_map with mixed mode, skipped siblings, and edge cases"""
        mock_xcvr_api = MagicMock()
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}

        # Mock cfg_port_tbl
        cfg_port_tbl = MagicMock()

        # CONFIG_DB has 5 keys:
        #   Ethernet0  (index=1, 400G, 8 lanes, subport=0) — non-breakout
        #   Ethernet8  (index=2, different pport — should be skipped)
        #   Ethernet16 (index=1, but missing speed — should be skipped)
        #   Ethernet24 (missing index in full hash — should be skipped)
        #   Ethernet32 (get returns not found — should be skipped)
        cfg_port_tbl.getKeys = MagicMock(return_value=[
            'Ethernet0', 'Ethernet8', 'Ethernet16', 'Ethernet24', 'Ethernet32'
        ])

        def get_side_effect(key):
            data = {
                'Ethernet0':  (True, [('speed', '400000'), ('lanes', '1,2,3,4,5,6,7,8'), ('subport', '0'), ('index', '1')]),
                'Ethernet8':  (True, [('speed', '100000'), ('lanes', '9'), ('subport', '1'), ('index', '2')]),
                'Ethernet16': (True, [('lanes', '1,2,3,4'), ('index', '1')]),  # missing speed
                'Ethernet24': (True, [('speed', '100000'), ('lanes', '1')]),    # missing index
                'Ethernet32': (False, []),
            }
            return data.get(key, (False, []))
        cfg_port_tbl.get = MagicMock(side_effect=get_side_effect)

        task.xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)
        task._gearbox_lanes_dict = {}

        # get_cmis_application_desired returns app code 3 for 8-lane 400G
        mock_xcvr_api.get_host_lane_assignment_option = MagicMock(return_value=0xFF)

        with patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=3):
            result = task.get_desired_app_map(mock_xcvr_api, 'Ethernet0')

        assert result == [3, 3, 3, 3, 3, 3, 3, 3]

    def test_CmisManagerTask_get_desired_app_map_mixed_mode(self):
        """Test get_desired_app_map with mixed application codes (1x400G + 4x100G)"""
        mock_xcvr_api = MagicMock()
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}

        cfg_port_tbl = MagicMock()
        cfg_port_tbl.getKeys = MagicMock(return_value=['Ethernet0', 'Ethernet4', 'Ethernet5', 'Ethernet6', 'Ethernet7'])

        def get_side_effect(key):
            data = {
                'Ethernet0': (True, [('speed', '400000'), ('lanes', '1,2,3,4'), ('subport', '1'), ('index', '1')]),
                'Ethernet4': (True, [('speed', '100000'), ('lanes', '5'), ('subport', '5'), ('index', '1')]),
                'Ethernet5': (True, [('speed', '100000'), ('lanes', '6'), ('subport', '6'), ('index', '1')]),
                'Ethernet6': (True, [('speed', '100000'), ('lanes', '7'), ('subport', '7'), ('index', '1')]),
                'Ethernet7': (True, [('speed', '100000'), ('lanes', '8'), ('subport', '8'), ('index', '1')]),
            }
            return data.get(key, (False, []))
        cfg_port_tbl.get = MagicMock(side_effect=get_side_effect)

        task.xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)
        task._gearbox_lanes_dict = {}

        # app=3 for 4-lane 400G, app=1 for 1-lane 100G
        def get_app_desired(api, lane_count, speed):
            if lane_count == 4 and speed == 400000:
                return 3
            if lane_count == 1 and speed == 100000:
                return 1
            return None
        # host_lane_assignment_option: all lanes assignable
        mock_xcvr_api.get_host_lane_assignment_option = MagicMock(return_value=0xFF)

        with patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', side_effect=get_app_desired):
            result = task.get_desired_app_map(mock_xcvr_api, 'Ethernet0')

        assert result == [3, 3, 3, 3, 1, 1, 1, 1]

    def test_CmisManagerTask_get_desired_app_map_no_matching_app(self):
        """Test get_desired_app_map when get_cmis_application_desired returns None"""
        mock_xcvr_api = MagicMock()
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}

        cfg_port_tbl = MagicMock()
        cfg_port_tbl.getKeys = MagicMock(return_value=['Ethernet0'])
        cfg_port_tbl.get = MagicMock(return_value=(True, [('speed', '999999'), ('lanes', '1,2,3,4'), ('subport', '0'), ('index', '1')]))
        task.xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)
        task._gearbox_lanes_dict = {}

        with patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=None):
            result = task.get_desired_app_map(mock_xcvr_api, 'Ethernet0')

        assert result == [0, 0, 0, 0, 0, 0, 0, 0]

    def test_CmisManagerTask_get_desired_app_map_uses_gearbox_lane_count(self):
        """Test get_desired_app_map uses gearbox lane count over PORT table lanes"""
        mock_xcvr_api = MagicMock()
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}

        cfg_port_tbl = MagicMock()
        cfg_port_tbl.getKeys = MagicMock(return_value=['Ethernet0'])
        # PORT table lanes suggest 4 lanes, but gearbox says 2 for this lport.
        cfg_port_tbl.get = MagicMock(return_value=(True, [('speed', '200000'), ('lanes', '1,2,3,4'), ('subport', '1'), ('index', '1')]))
        task.xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)
        task._gearbox_lanes_dict = {'Ethernet0': 2}

        # Return app only when lane_count comes from gearbox (2 lanes) for speed 200G.
        def get_app_desired(api, lane_count, speed):
            if lane_count == 2 and speed == 200000:
                return 2
            return None

        # app=2 with host_lane_count=2 and subport=1 should map lanes 0 and 1.
        mock_xcvr_api.get_host_lane_assignment_option = MagicMock(return_value=0xFF)

        with patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', side_effect=get_app_desired):
            result = task.get_desired_app_map(mock_xcvr_api, 'Ethernet0')

        assert result == [2, 2, 0, 0, 0, 0, 0, 0]

    def test_CmisManagerTask_get_sibling_port_configs(self):
        """get_sibling_port_configs returns one entry per sibling sharing pport,
        skipping rows with mismatched pport, missing index/speed/lanes, invalid
        numeric fields, or get() returning not-found."""
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}

        cfg_port_tbl = MagicMock()
        cfg_port_tbl.getKeys = MagicMock(return_value=[
            'Ethernet0',   # match
            'Ethernet4',   # match
            'Ethernet8',   # different pport — skip
            'Ethernet12',  # missing index — skip
            'Ethernet16',  # missing speed — skip
            'Ethernet20',  # missing lanes — skip
            'Ethernet24',  # invalid speed — skip
            'Ethernet28',  # invalid index — skip
            'Ethernet32',  # not found — skip
        ])

        def get_side_effect(key):
            data = {
                'Ethernet0':  (True, [('speed', '400000'), ('lanes', '1,2,3,4'), ('subport', '1'), ('index', '1')]),
                'Ethernet4':  (True, [('speed', '100000'), ('lanes', '5'),       ('subport', '5'), ('index', '1')]),
                'Ethernet8':  (True, [('speed', '100000'), ('lanes', '9'),       ('subport', '1'), ('index', '2')]),
                'Ethernet12': (True, [('speed', '100000'), ('lanes', '1')]),
                'Ethernet16': (True, [('lanes', '1,2,3,4'), ('index', '1')]),
                'Ethernet20': (True, [('speed', '100000'), ('subport', '1'), ('index', '1')]),
                'Ethernet24': (True, [('speed', 'foo'), ('lanes', '1'), ('subport', '1'), ('index', '1')]),
                'Ethernet28': (True, [('speed', '100000'), ('lanes', '1'), ('subport', '1'), ('index', 'bar')]),
                'Ethernet32': (False, []),
            }
            return data.get(key, (False, []))
        cfg_port_tbl.get = MagicMock(side_effect=get_side_effect)

        task.xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)
        task._gearbox_lanes_dict = {}

        siblings = task.get_sibling_port_configs('Ethernet0')

        assert siblings == [
            {'lport': 'Ethernet0', 'subport': 1, 'speed': 400000, 'host_lane_count': 4},
            {'lport': 'Ethernet4', 'subport': 5, 'speed': 100000, 'host_lane_count': 1},
        ]

    def test_CmisManagerTask_get_sibling_port_configs_no_cfg_port_tbl(self):
        """get_sibling_port_configs returns [] when cfg_port_tbl is None."""
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}
        task.xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=None)
        task._gearbox_lanes_dict = {}

        assert task.get_sibling_port_configs('Ethernet0') == []

    def test_CmisManagerTask_get_sibling_port_configs_uses_gearbox_lane_count(self):
        """get_sibling_port_configs uses gearbox lane count when present."""
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0}

        cfg_port_tbl = MagicMock()
        cfg_port_tbl.getKeys = MagicMock(return_value=['Ethernet0'])
        cfg_port_tbl.get = MagicMock(return_value=(
            True, [('speed', '200000'), ('lanes', '1,2,3,4'), ('subport', '1'), ('index', '1')]))
        task.xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)
        task._gearbox_lanes_dict = {'Ethernet0': 2}

        siblings = task.get_sibling_port_configs('Ethernet0')

        assert siblings == [
            {'lport': 'Ethernet0', 'subport': 1, 'speed': 200000, 'host_lane_count': 2},
        ]

    DEFAULT_DP_STATE = {
        'DP1State': 'DataPathActivated',
        'DP2State': 'DataPathActivated',
        'DP3State': 'DataPathActivated',
        'DP4State': 'DataPathActivated',
        'DP5State': 'DataPathActivated',
        'DP6State': 'DataPathActivated',
        'DP7State': 'DataPathActivated',
        'DP8State': 'DataPathActivated'
    }
    DEFAULT_CONFIG_STATUS = {
        'ConfigStatusLane1': 'ConfigSuccess',
        'ConfigStatusLane2': 'ConfigSuccess',
        'ConfigStatusLane3': 'ConfigSuccess',
        'ConfigStatusLane4': 'ConfigSuccess',
        'ConfigStatusLane5': 'ConfigSuccess',
        'ConfigStatusLane6': 'ConfigSuccess',
        'ConfigStatusLane7': 'ConfigSuccess',
        'ConfigStatusLane8': 'ConfigSuccess'
    }
    CONFIG_LANE_8_UNDEFINED = {
        'ConfigStatusLane1': 'ConfigSuccess',
        'ConfigStatusLane2': 'ConfigSuccess',
        'ConfigStatusLane3': 'ConfigSuccess',
        'ConfigStatusLane4': 'ConfigSuccess',
        'ConfigStatusLane5': 'ConfigSuccess',
        'ConfigStatusLane6': 'ConfigSuccess',
        'ConfigStatusLane7': 'ConfigSuccess',
        'ConfigStatusLane8': 'ConfigUndefined'
    }
    @pytest.mark.parametrize("app_new, host_lanes_mask, lane_appl_code, default_dp_state, default_config_status, expected", [
        (1, 0x0F, {0: 1, 1: 1, 2: 1, 3: 1}, DEFAULT_DP_STATE, DEFAULT_CONFIG_STATUS, 'ConfigSuccess'),
        (1, 0x0F, {0: 1, 1: 1, 2: 1, 3: 0}, DEFAULT_DP_STATE, DEFAULT_CONFIG_STATUS, None),
        (1, 0xF0, {4: 1, 5: 1, 6: 1, 7: 1}, DEFAULT_DP_STATE, DEFAULT_CONFIG_STATUS, 'ConfigSuccess'),
        (1, 0xF0, {4: 1, 5: 1, 6: 1, 7: 1}, DEFAULT_DP_STATE, CONFIG_LANE_8_UNDEFINED, None),
        (1, 0xF0, {4: 1, 5: 7, 6: 1, 7: 1}, DEFAULT_DP_STATE, DEFAULT_CONFIG_STATUS, None),
        (4, 0xF0, {4: 1, 5: 7, 6: 1, 7: 1}, DEFAULT_DP_STATE, DEFAULT_CONFIG_STATUS, None),
        (3, 0xC0, {7: 3, 8: 3}, DEFAULT_DP_STATE, DEFAULT_CONFIG_STATUS, None),
        (1, 0x0F, {}, DEFAULT_DP_STATE, DEFAULT_CONFIG_STATUS, None),
        (-1, 0x0F, {}, DEFAULT_DP_STATE, DEFAULT_CONFIG_STATUS, None)
    ])
    def test_CmisManagerTask_get_active_config_status(self, app_new, host_lanes_mask, lane_appl_code, default_dp_state, default_config_status, expected):

        mock_xcvr_api = MagicMock()
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)

        def get_application(lane):
            return lane_appl_code.get(lane, 0)
        mock_xcvr_api.get_application = MagicMock(side_effect=get_application)

        mock_xcvr_api.get_datapath_state = MagicMock(return_value=default_dp_state)
        mock_xcvr_api.get_config_datapath_hostlane_status = MagicMock(return_value=default_config_status)

        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)

        assert task.get_active_config_status(mock_xcvr_api, app_new, host_lanes_mask) == expected

    @pytest.mark.parametrize("si_present, optics_si_dict, current, expected", [
        (False, {'ModulePrecoding': {'TP1': False}}, {'TP1': True, 'TP4': True}, False),
        (True, None, {'TP1': True, 'TP4': True}, False),
        (True, {'OutputEqPreCursorTargetRx': {}}, {'TP1': True, 'TP4': True}, False),
        (True, {'ModulePrecoding': {'TP1': False, 'TP4': True}}, None, False),
        (True, {'ModulePrecoding': {'TP1': False, 'TP4': True}}, {'TP1': False, 'TP4': True}, False),
        (True, {'ModulePrecoding': {'TP1': 0, 'TP4': 1}}, {'TP1': False, 'TP4': True}, False),
        (True, {'ModulePrecoding': {'TP1': False}}, {'TP1': False, 'TP4': False}, False),
        (True, {'ModulePrecoding': {}}, {'TP1': True, 'TP4': True}, False),
        (True, {'ModulePrecoding': {'TP1': False, 'TP4': True}}, {'TP1': True, 'TP4': True}, True),
        (True, {'ModulePrecoding': {'TP4': True}}, {'TP1': True, 'TP4': False}, True),
        (True, {'ModulePrecoding': {'TP1': 'false'}}, {'TP1': False, 'TP4': True}, False),
        (True, {'ModulePrecoding': {'TP2': False}}, {'TP1': True, 'TP4': True}, False),
        (True, {'ModulePrecoding': True}, {'TP1': True, 'TP4': True}, False),
    ])
    def test_CmisManagerTask_is_module_precoding_update_required(self, si_present, optics_si_dict, current, expected):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.is_module_precoding_supported = MagicMock(return_value=True)
        mock_xcvr_api.get_module_precoding = MagicMock(return_value=current)
        mock_sfp = MagicMock()
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0, 'api': mock_xcvr_api, 'pport': 1,
                                       'sfp': mock_sfp, 'speed': 800000, 'host_lane_count': 4}
        with patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=si_present), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting',
                   return_value=optics_si_dict) as mock_fetch:
            assert task.is_module_precoding_update_required('Ethernet0') == expected
        if si_present:
            mock_fetch.assert_called_once_with(1, 200, mock_sfp)
        mock_xcvr_api.set_module_precoding.assert_not_called()

    def test_CmisManagerTask_is_module_precoding_update_required_exception(self):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.is_module_precoding_supported = MagicMock(return_value=True)
        mock_xcvr_api.get_module_precoding = MagicMock(side_effect=AttributeError)
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0, 'api': mock_xcvr_api, 'pport': 1,
                                       'sfp': MagicMock(), 'speed': 800000, 'host_lane_count': 4}
        with patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=True), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting',
                   return_value={'ModulePrecoding': {'TP1': False}}):
            assert not task.is_module_precoding_update_required('Ethernet0')

    @pytest.mark.parametrize("mock_xcvr_api", [
        MagicMock(spec=['is_coherent_module']),
        MagicMock(is_module_precoding_supported=MagicMock(return_value=False)),
    ])
    def test_CmisManagerTask_is_module_precoding_update_required_unsupported_api(self, mock_xcvr_api):
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.log_error = MagicMock()
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0, 'api': mock_xcvr_api, 'pport': 1,
                                       'sfp': MagicMock(), 'speed': 800000, 'host_lane_count': 4}
        with patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=True), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting',
                   return_value={'ModulePrecoding': {'TP1': False}}) as mock_fetch:
            assert not task.is_module_precoding_update_required('Ethernet0')
        mock_fetch.assert_not_called()
        task.log_error.assert_not_called()

    @pytest.mark.parametrize("warm_restore, fast_reboot, precoding_update_required, expected_state, fresh_identity", [
        (False, False, False, CMIS_STATE_READY, True),
        (False, False, True, CMIS_STATE_DP_DEINIT, True),
        (True, False, True, CMIS_STATE_DP_DEINIT, True),
        (True, False, False, CMIS_STATE_READY, True),
        (False, True, True, CMIS_STATE_READY, True),
        (True, True, True, CMIS_STATE_READY, True),
        # A first-poll replacement or missing evidence gets no fast-restore precoding bypass.
        (False, True, True, CMIS_STATE_DP_DEINIT, False),
    ])
    def test_CmisManagerTask_dp_pre_init_check_module_precoding(self, warm_restore, fast_reboot,
                                                                precoding_update_required, expected_state,
                                                                fresh_identity):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=False)
        port_mapping = PortMapping()
        stop_event = threading.Event()
        with patch('xcvrd.xcvrd_utilities.common.get_namespace_from_asic_id', MagicMock(return_value='')), \
                patch('xcvrd.xcvrd_utilities.common.is_syncd_warm_restore_complete',
                      MagicMock(return_value=warm_restore)), \
                patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=fast_reboot)):
            sfp = MagicMock()
            sfp.get_presence.return_value = True
            task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: sfp}, stop_event)
            task._startup_modules[1] = (b'\x01\x02\x03', 'SERIAL')
            task._read_module_identity = MagicMock(
                return_value=(b'\x01\x02\x03', 'SERIAL' if fresh_identity else 'OTHER'))
            task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0, 'api': mock_xcvr_api,
                                           'appl': 1, 'host_lanes_mask': 0xff}
            task.get_active_config_status = MagicMock(return_value='ConfigSuccess')
            task.is_module_precoding_update_required = MagicMock(return_value=precoding_update_required)
            task.post_port_active_apsel_to_db = MagicMock()
            task.update_port_transceiver_status_table_sw_cmis_state = MagicMock()
            if fast_reboot and not fresh_identity:
                # The replacement's decoder is rebuilt before this step is retried.
                with pytest.raises(ModuleLifetimeEnded):
                    task.handle_cmis_dp_pre_init_check_state('Ethernet0')
                sfp.remove_xcvr_api.assert_called_once()
            assert task.handle_cmis_dp_pre_init_check_state('Ethernet0') == (expected_state == CMIS_STATE_DP_DEINIT)
        if expected_state == CMIS_STATE_READY:
            task.update_port_transceiver_status_table_sw_cmis_state.assert_called_once_with(
                'Ethernet0', expected_state, default_adopted=False)
        else:
            task.update_port_transceiver_status_table_sw_cmis_state.assert_called_once_with('Ethernet0', expected_state)
        if fast_reboot and fresh_identity:
            task.is_module_precoding_update_required.assert_not_called()
        else:
            task.is_module_precoding_update_required.assert_called_once_with('Ethernet0')

    def _ap_conf_task(self, mock_xcvr_api, startup_presence=True, breakout=False):
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        if breakout:
            port_mapping.handle_port_change_event(PortChangeEvent('Ethernet4', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        sfp = MagicMock()
        sfp.get_presence.return_value = startup_presence
        sfp.get_xcvr_api.return_value = mock_xcvr_api
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: sfp}, stop_event)
        task.xcvr_table_helper = MagicMock()
        task.update_port_transceiver_status_table_sw_cmis_state = MagicMock()
        task.log_error = MagicMock()
        task.port_dict['Ethernet0'] = {'index': 1, 'asic_id': 0, 'api': mock_xcvr_api, 'speed': 800000,
                                       'host_lane_count': 4, 'subport': 0, 'pport': 1, 'sfp': MagicMock(),
                                       'appl': 1, 'host_lanes_mask': 0x0f, 'cmis_retries': 0}
        return task

    @pytest.fixture
    def default_datapath(self, request):
        api = MagicMock()
        api.__class__ = CmisApi
        api.is_flat_memory.return_value = api.is_coherent_module.return_value = False
        api.get_cmis_rev.return_value = '5.2'
        api.get_module_state.return_value = 'ModuleReady'
        api.get_module_type_abbreviation.return_value = 'QSFP-DD'
        api.get_application.return_value = 1
        api.get_host_lane_assignment_option.return_value = api.get_media_lane_assignment_option.return_value = 0x11
        api.get_media_lane_count.return_value = 4
        api.get_datapath_state.return_value = {'DP{}State'.format(i): 'DataPathActivated' for i in range(5, 9)}
        api.get_config_datapath_hostlane_status.return_value = {
            'ConfigStatusLane{}'.format(i): 'ConfigUndefined' for i in range(5, 9)}
        api.get_dpinit_pending.return_value = {'DPInitPending{}'.format(i): False for i in range(5, 9)}
        api.get_rx_output_status.return_value = {'RxOutputStatus{}'.format(i): True for i in range(5, 9)}
        api.get_tx_output_status.return_value = {'TxOutputStatus{}'.format(i): True for i in range(5, 9)}
        fields = {}
        for field, offset, size in (('Staged Control Set ApSel_0_5', 2197, 1),
                                    ('ActiveAppSelLane5', 2386, 1),
                                    ('VendorOUI', 145, 3), ('VendorSN', 166, 16)):
            fields[field] = MagicMock()
            fields[field].get_offset.return_value = offset
            fields[field].get_size.return_value = size
        startup = getattr(request, 'param', True)
        identity = b'\x01\x02\x03' + b' ' * 18 + b'SERIAL-001'.ljust(16)
        controls = {2197: bytes([0x18] * 4), 2386: bytes([0x18] * 4),
                    145: identity if startup != 'missing-identity' else None}
        api.xcvr_eeprom.mem_map.get_field.side_effect = fields.__getitem__
        api.xcvr_eeprom.read_raw.side_effect = lambda offset, count, return_raw: controls[offset]
        task = self._ap_conf_task(api, startup is not False, breakout=startup == 'breakout')
        task.is_warm_restart_for_lport = MagicMock(return_value=False)
        task.is_fast_reboot_enabled_for_lport = MagicMock(return_value=False)
        task.log_notice = MagicMock()
        port = task.port_dict['Ethernet0']
        port.update(admin_status='up', host_tx_ready='true', host_lanes_mask=0xf0, media_lanes_mask=0xf0,
                    subport=2, lanes='5,6,7,8')
        task.port_obj_dict[1].get_xcvr_api.return_value = api
        task.post_port_active_apsel_to_db = MagicMock()
        task.post_port_info_after_power_up_to_db = MagicMock()
        with patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=False):
            yield task, api, controls

    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=1)
    def test_CmisManagerTask_default_datapath_duplicate_sets(self, mock_desired, default_datapath):
        task, api, _ = default_datapath
        lport = 'Ethernet0'
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table
        del task.update_port_transceiver_status_table_sw_cmis_state  # Use real state transitions
        task.is_decommission_required = MagicMock(return_value=False)
        prior_boot = 'aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'
        table.set(lport, [('cmis_state', CMIS_STATE_READY), ('cmis_default_adopted_boot_id', prior_boot)])
        events = [('CONFIG_DB', 'PORT', {'speed': '800000'}, CMIS_STATE_READY),
                  ('STATE_DB', 'TRANSCEIVER_INFO', {'type': 'QSFP-DD'}, CMIS_STATE_READY),
                  ('CONFIG_DB', 'PORT', {'lanes': '1,2,3,4'}, CMIS_STATE_DP_DEINIT)]
        for db, name, update, expected in events:
            task.on_port_update_event(PortChangeEvent(lport, 1, 0, PortChangeEvent.PORT_SET, update, db, name))
            for state in (CMIS_STATE_INSERTED, CMIS_STATE_DP_PRE_INIT_CHECK):
                assert common.get_cmis_state_from_state_db(lport, table) == state
                assert table.hget(lport, 'cmis_default_adopted_boot_id') == (True, '')
                task.process_single_lport(lport, task.port_dict[lport])
            assert common.get_cmis_state_from_state_db(lport, table) == expected
            assert table.hget(lport, 'cmis_default_adopted_boot_id') == (
                True, task._boot_id if expected == CMIS_STATE_READY else '')
        assert task.post_port_active_apsel_to_db.call_count == 2
        api.set_datapath_deinit.assert_not_called()
        api.scs_apply_datapath_init.assert_not_called()

    @pytest.mark.parametrize("event_port,events,expected_state", [
        (1, (SFP_STATUS_REMOVED,), CMIS_STATE_REMOVED),
        (1, (SFP_STATUS_REMOVED, SFP_STATUS_INSERTED), CMIS_STATE_INSERTED),
        (2, (SFP_STATUS_REMOVED,), CMIS_STATE_READY),
    ], ids=['remove', 'remove-reinsert', 'other-cage'])
    def test_CmisManagerTask_removal_during_adoption(self, default_datapath, event_port, events, expected_state):
        task, _, _ = default_datapath
        lport = 'Ethernet0'
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table
        del task.update_port_transceiver_status_table_sw_cmis_state
        task.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_DP_PRE_INIT_CHECK)
        table.set = MagicMock(wraps=table.set)

        def notify():
            for event in events:
                task.on_physical_presence_events([(event_port, event)], PortMapping(), task.xcvr_table_helper)

        def notify_during_refresh(api, port):
            producer = threading.Thread(target=notify)
            producer.start()
            producer.join(timeout=5)
            assert not producer.is_alive(), "inventory refresh blocked the SFP event producer"

        task.post_port_info_after_power_up_to_db.side_effect = notify_during_refresh
        assert not task.handle_cmis_dp_pre_init_check_state(lport)
        if expected_state == CMIS_STATE_READY:
            assert table.hget(lport, 'cmis_default_adopted_boot_id') == (True, task._boot_id)
        else:
            # Inspect every write before draining the events, not just the eventual state.
            writes = [dict(call.args[1]) for call in table.set.call_args_list]
            assert not any(row.get('cmis_state') == CMIS_STATE_READY or
                           row.get('cmis_default_adopted_boot_id') for row in writes)
            assert task.port_dict[lport].get('discovery_config') is None

        task._handle_physical_presence_events()
        assert common.get_cmis_state_from_state_db(lport, table) == expected_state

    @pytest.mark.parametrize("default_datapath,replacement_timing", [
        (True, 'before-check'), (True, 'before-publish'), ('missing-identity', 'before-check'),
    ], indirect=['default_datapath'])
    def test_CmisManagerTask_adoption_requires_live_startup_identity(self, default_datapath, replacement_timing):
        task, api, reads = default_datapath
        lport = 'Ethernet0'
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table
        del task.update_port_transceiver_status_table_sw_cmis_state
        api.get_serial.return_value = 'SERIAL-001'  # Cached API object survives until SFP processes the event.
        startup_identity = task._startup_modules.get(1) is not None

        def replace_module(*_):
            reads[145] = b'\x01\x02\x03' + b' ' * 18 + b'SERIAL-002'.ljust(16)

        if replacement_timing == 'before-publish':
            task.post_port_info_after_power_up_to_db.side_effect = replace_module
        else:
            replace_module()
        if startup_identity:
            with pytest.raises(ModuleLifetimeEnded):
                task.handle_cmis_dp_pre_init_check_state(lport)
            task.port_obj_dict[1].remove_xcvr_api.assert_called_once()
        task.handle_cmis_dp_pre_init_check_state(lport)
        assert common.get_cmis_state_from_state_db(lport, table) == CMIS_STATE_DP_DEINIT
        assert table.hget(lport, 'cmis_default_adopted_boot_id') == (True, '')
        api.get_serial.assert_not_called()
        api.set_datapath_deinit.assert_not_called()

    @pytest.mark.parametrize("default_datapath", ['breakout'], indirect=True)
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=1)
    def test_CmisManagerTask_cage_decommission_restarts_adopted_sibling(self, desired, default_datapath):
        task, api, _ = default_datapath
        lead, sibling = 'Ethernet0', 'Ethernet4'
        task.port_dict[sibling] = dict(task.port_dict[lead])
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table
        del task.update_port_transceiver_status_table_sw_cmis_state
        assert not task.handle_cmis_dp_pre_init_check_state(sibling)
        assert table.hget(sibling, 'cmis_default_adopted_boot_id') == (True, task._boot_id)
        task.is_decommission_required = MagicMock(return_value=True)
        assert not task.handle_cmis_inserted_state(lead)
        assert common.get_cmis_state_from_state_db(lead, table) == CMIS_STATE_DP_DEINIT
        assert common.get_cmis_state_from_state_db(sibling, table) == CMIS_STATE_INSERTED
        assert table.hget(sibling, 'cmis_default_adopted_boot_id') == (True, '')
        assert not task.handle_cmis_inserted_state(sibling)
        assert common.get_cmis_state_from_state_db(sibling, table) == CMIS_STATE_INSERTED
        api.set_datapath_deinit.assert_not_called()

        task.clear_decomm_pending(lead)
        task.is_decommission_required.return_value = False
        assert task.handle_cmis_inserted_state(sibling)
        assert task.handle_cmis_dp_pre_init_check_state(sibling)
        assert common.get_cmis_state_from_state_db(sibling, table) == CMIS_STATE_DP_DEINIT

    def test_CmisManagerTask_startup_identity_only_reads_cmis(self):
        from sonic_platform_base.sonic_xcvr.api.public.sff8636 import Sff8636Api

        legacy = MagicMock(spec=Sff8636Api)
        legacy.xcvr_eeprom = MagicMock()
        task = self._ap_conf_task(legacy)
        assert task._startup_modules == {1: None}
        assert not legacy.xcvr_eeprom.mock_calls

    @pytest.mark.parametrize("error", [ValueError("OE API"), IndexError("short read"),
                                       UnicodeDecodeError('ascii', b'\xff', 0, 1, 'vendor field')])
    def test_CmisManagerTask_startup_probe_isolates_cage_errors(self, error):
        mapping = PortMapping()
        devices = {}
        for lport, pport in (('Ethernet0', 1), ('Ethernet8', 2)):
            mapping.handle_port_change_event(PortChangeEvent(lport, pport, 0, PortChangeEvent.PORT_ADD))
            devices[pport] = MagicMock()
            devices[pport].get_presence.return_value = True
            devices[pport].get_xcvr_api.return_value = None
        devices[1].get_xcvr_api.side_effect = error
        task = CmisManagerTask(DEFAULT_NAMESPACE, mapping, devices, threading.Event())
        assert task._startup_modules == {1: None, 2: None}
        devices[2].get_xcvr_api.assert_called_once()

    @pytest.mark.parametrize("default_datapath", ['breakout'], indirect=True)
    @pytest.mark.parametrize("trigger", ['identity', 'low-power', 'absence'])
    def test_CmisManagerTask_cage_change_restarts_adopted_sibling(self, default_datapath, trigger):
        task, api, reads = default_datapath
        lead, sibling = 'Ethernet0', 'Ethernet4'
        task.port_dict[sibling] = dict(task.port_dict[lead])
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table
        del task.update_port_transceiver_status_table_sw_cmis_state
        assert not task.handle_cmis_dp_pre_init_check_state(sibling)
        assert table.hget(sibling, 'cmis_default_adopted_boot_id') == (True, task._boot_id)

        if trigger == 'identity':
            reads[145] = b'\x01\x02\x03' + b' ' * 18 + b'SERIAL-002'.ljust(16)
            with pytest.raises(ModuleLifetimeEnded):
                task.handle_cmis_dp_pre_init_check_state(lead)
            assert task.handle_cmis_dp_pre_init_check_state(lead)
            assert common.get_cmis_state_from_state_db(lead, table) == CMIS_STATE_DP_DEINIT
        elif trigger == 'low-power':
            api.get_module_state.return_value = 'ModuleLowPwr'
            api.get_datapath_deinit_duration.return_value = api.get_module_pwr_up_duration.return_value = 0
            task.port_dict[lead].update(max_host_lanes_mask=0xff, max_media_lanes_mask=0xff)
            assert task.handle_cmis_dp_deinit_state(lead)
        else:
            task.port_obj_dict[1].get_presence.return_value = False
            task.update_port_transceiver_status_table_sw_cmis_state(lead, CMIS_STATE_INSERTED)
            task.process_single_lport(lead, {'index': 1, 'speed': '800000', 'lanes': '5,6,7,8', 'subport': 2})
        assert 1 not in task._startup_modules
        assert table.hget(sibling, 'cmis_default_adopted_boot_id') == (True, '')
        assert common.get_cmis_state_from_state_db(sibling, table) == CMIS_STATE_INSERTED
        assert task.port_dict[sibling]['discovery_config'] is None

    def test_CmisManagerTask_absence_at_inventory_restarts_adopted_ports(self):
        mapping = PortMapping()
        for lport, pport in (('Ethernet0', 1), ('Ethernet4', 1), ('Ethernet8', 2)):
            mapping.handle_port_change_event(PortChangeEvent(lport, pport, 0, PortChangeEvent.PORT_ADD))
        task = CmisManagerTask(DEFAULT_NAMESPACE, mapping, {}, threading.Event())
        task._startup_modules.update({1: ('OUI', 'ONE'), 2: ('OUI', 'TWO')})
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        task.xcvr_table_helper.get_status_sw_tbl = MagicMock(return_value=table)
        for lport in ('Ethernet0', 'Ethernet4', 'Ethernet8'):
            task.port_dict[lport]['discovery_config'] = ('adopted',)
            table.set(lport, [('cmis_state', CMIS_STATE_READY), ('cmis_default_adopted_boot_id', task._boot_id)])
        # The SFP thread only revokes proof; the CMIS worker restarts the rows without hardware I/O there.
        task.revoke_absent_startup_modules({1, 3}, mapping, task.xcvr_table_helper)
        assert task._startup_modules == {2: ('OUI', 'TWO')}
        for lport in ('Ethernet0', 'Ethernet4'):
            assert table.hget(lport, 'cmis_default_adopted_boot_id') == (False, None)
            assert common.get_cmis_state_from_state_db(lport, table) == CMIS_STATE_READY
        task._handle_physical_presence_events()
        for lport in ('Ethernet0', 'Ethernet4'):
            assert common.get_cmis_state_from_state_db(lport, table) == CMIS_STATE_INSERTED
            assert task.port_dict[lport]['discovery_config'] is None
        # No removal latch: a module that is already back proceeds on the next sweep.
        assert 1 not in task._lifetime_ends
        assert table.hget('Ethernet8', 'cmis_default_adopted_boot_id') == (True, task._boot_id)
        assert task.port_dict['Ethernet8']['discovery_config'] == ('adopted',)

    def test_CmisManagerTask_failed_identity_read_is_logged(self, default_datapath):
        task, api, _ = default_datapath
        api.xcvr_eeprom.read_raw.side_effect = OSError("EEPROM unavailable")
        with pytest.raises(ModuleLifetimeEnded):
            task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        task.log_notice.assert_any_call("Cannot read CMIS identity for physical port 1: "
                                        "OSError('EEPROM unavailable')")

    def test_CmisManagerTask_fast_reboot_checks_precoding_after_insertion(self, default_datapath):
        task, _, _ = default_datapath
        task.is_fast_reboot_enabled_for_lport.return_value = True
        task.on_physical_presence_events(
            [(1, SFP_STATUS_REMOVED), (1, SFP_STATUS_INSERTED)], PortMapping(), task.xcvr_table_helper)
        task._handle_physical_presence_events()
        task.get_active_config_status = MagicMock(return_value='ConfigSuccess')
        task.is_module_precoding_update_required = MagicMock(return_value=True)
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        task.is_module_precoding_update_required.assert_called_once_with('Ethernet0')
        task.update_port_transceiver_status_table_sw_cmis_state.assert_called_with('Ethernet0', CMIS_STATE_DP_DEINIT)

    @pytest.mark.parametrize("replaced", [False, True], ids=['startup-module', 'first-poll-replacement'])
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=1)
    def test_CmisManagerTask_fast_reboot_admin_down_requires_startup_identity(self, desired, default_datapath, replaced):
        task, api, reads = default_datapath
        task.is_fast_reboot_enabled_for_lport.return_value = True
        task.is_decommission_required = MagicMock(return_value=False)
        api.get_datapath_tx_turnoff_duration.return_value = 0
        task.port_dict['Ethernet0']['admin_status'] = 'down'
        if replaced:
            reads[145] = b'\x01\x02\x03' + b' ' * 18 + b'SERIAL-002'.ljust(16)
            with pytest.raises(ModuleLifetimeEnded):
                task.handle_cmis_inserted_state('Ethernet0')
            api.set_datapath_deinit.assert_not_called()
        assert not task.handle_cmis_inserted_state('Ethernet0')
        if replaced:
            api.set_datapath_deinit.assert_called_once()
            api.tx_disable_channel.assert_called_once_with(0xf0, True)
        else:
            api.set_datapath_deinit.assert_not_called()
            api.tx_disable_channel.assert_not_called()

    def test_CmisManagerTask_lifetime_end_blocks_stale_hardware_writes(self, default_datapath):
        task, api, _ = default_datapath
        lport = 'Ethernet0'
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table
        del task.update_port_transceiver_status_table_sw_cmis_state
        task.update_port_transceiver_status_table_sw_cmis_state(lport, CMIS_STATE_DP_DEINIT)
        task.port_dict[lport].update(max_host_lanes_mask=0xff, max_media_lanes_mask=0xff)
        sfp_args = (PortMapping(), task.xcvr_table_helper)

        def raw_event(status):
            task.on_physical_presence_events([(1, status)], *sfp_args)

        # The raw removal arrives after the queue drain, while a hardware read is pending.
        api.get_module_state.side_effect = lambda: (raw_event(SFP_STATUS_REMOVED), 'ModuleReady')[1]
        with pytest.raises(ModuleLifetimeEnded):
            task.handle_cmis_dp_deinit_state(lport)
        api.get_module_state.side_effect = None
        api.set_datapath_deinit.assert_not_called()
        api.tx_disable_channel.assert_not_called()
        api.set_lpmode.assert_not_called()
        task.process_single_lport(lport, {'index': 1, 'speed': '800000', 'lanes': '5,6,7,8', 'subport': 2})
        assert common.get_cmis_state_from_state_db(lport, table) == CMIS_STATE_REMOVED

        # An older matured insertion must not release a newer removal.
        raw_event(SFP_STATUS_INSERTED)
        raw_event(SFP_STATUS_REMOVED)
        task._handle_physical_presence_events()
        assert common.get_cmis_state_from_state_db(lport, table) == CMIS_STATE_REMOVED
        assert task._lifetime_ends == {1: 2}
        raw_event(SFP_STATUS_INSERTED)
        task._handle_physical_presence_events()
        assert common.get_cmis_state_from_state_db(lport, table) == CMIS_STATE_INSERTED
        assert not task._lifetime_ends

    @pytest.mark.parametrize("trigger, blocked, coherent, si", [
        ('get_tuning_in_progress', ('set_laser_freq', 'set_application', 'scs_apply_datapath_init'), True, {}),
        ('stage_custom_si_settings', ('set_module_precoding', 'set_application', 'scs_apply_datapath_init'), False,
         {'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2}, 'ModulePrecoding': {'TP1': False}}),
        ('set_module_precoding', ('set_application', 'scs_apply_datapath_init'), False,
         {'ModulePrecoding': {'TP1': False}}),
        ('set_application', ('scs_apply_datapath_init',), False, {}),
    ])
    def test_CmisManagerTask_lifetime_end_mid_ap_conf_blocks_next_write(self, trigger, blocked, coherent, si):
        api = self._ap_conf_api()
        api.is_coherent_module.return_value = coherent
        api.is_module_precoding_supported.return_value = True
        task = self._ap_conf_task(api)
        task.port_dict['Ethernet0']['laser_freq'] = 193100
        getattr(api, trigger).side_effect = lambda *args: (task.on_physical_presence_events(
            [(1, SFP_STATUS_REMOVED)], PortMapping(), task.xcvr_table_helper), trigger != 'get_tuning_in_progress')[1]
        with patch('xcvrd.xcvrd_utilities.common.get_cmis_state_from_state_db', return_value=CMIS_STATE_AP_CONF), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=bool(si)), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting', return_value=si):
            task.process_cmis_state_machine('Ethernet0')
        getattr(api, trigger).assert_called_once()
        for write in blocked:
            getattr(api, write).assert_not_called()
        task.update_port_transceiver_status_table_sw_cmis_state.assert_not_called()
        task.log_error.assert_not_called()

    def test_CmisManagerTask_lifetime_end_mid_write_sequence(self, default_datapath):
        task, api, _ = default_datapath
        remove = lambda *args, **kwargs: task.on_physical_presence_events(
            [(1, SFP_STATUS_REMOVED)], PortMapping(), task.xcvr_table_helper)
        api.get_supported_power_config.side_effect = lambda: (remove(), (-10, 10))[1]
        with pytest.raises(ModuleLifetimeEnded):
            task.configure_tx_output_power(api, 'Ethernet0', 1)
        api.set_tx_power.assert_not_called()
        task._lifetime_ends.clear()

        task.is_decommission_required = MagicMock(return_value=False)
        task.port_dict['Ethernet0']['admin_status'] = 'down'
        api.set_datapath_deinit.side_effect = remove
        with patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=1), \
             patch.object(common, 'get_cmis_state_from_state_db', return_value=CMIS_STATE_INSERTED):
            task.process_cmis_state_machine('Ethernet0')
        api.set_datapath_deinit.assert_called_once()
        api.tx_disable_channel.assert_not_called()
        assert CMIS_STATE_FAILED not in [
            c.args[1] for c in task.update_port_transceiver_status_table_sw_cmis_state.call_args_list]

    def test_CmisManagerTask_batch_blocks_writes_before_proof_cleanup(self, default_datapath):
        task, api, _ = default_datapath
        seen = []
        revoke = task._revoke_startup_modules

        def cleanup(pports, *args):
            # A CMIS write attempted while proof cleanup waits on Redis must be refused for every cage.
            seen.append(dict(task._lifetime_ends))
            # The CMIS worker's _write checks this under its cage gate.
            assert task._lifetime_ended('Ethernet0')
            return revoke(pports, *args)

        task._revoke_startup_modules = cleanup
        task.on_physical_presence_events([(1, SFP_STATUS_REMOVED), (2, SFP_STATUS_REMOVED)],
                                         PortMapping(), task.xcvr_table_helper)
        assert seen == [{1: 1, 2: 1}]
        api.set_application.assert_not_called()

    def test_CmisManagerTask_removal_defers_eviction_for_admitted_write(self, default_datapath):
        task, api, _ = default_datapath
        order = []
        checked, resume = threading.Event(), threading.Event()
        lifetime_ended = task._lifetime_ended

        def paused_check(lport):
            ended = lifetime_ended(lport)
            order.append('checked')
            checked.set()
            resume.wait(5)
            return ended

        task._lifetime_ended = paused_check
        api.set_application.side_effect = lambda *args: order.append('method entered')
        task.port_obj_dict[1].remove_xcvr_api.side_effect = lambda: order.append('evicted')
        writer = threading.Thread(target=task._write, args=('Ethernet0', api.set_application, 0xf0, 1, 0))
        # The SFP poller: removal, then the decoder eviction of its REMOVED handling.
        remover = threading.Thread(target=lambda: (
            task.on_physical_presence_events([(1, SFP_STATUS_REMOVED)], PortMapping(), task.xcvr_table_helper),
            task.evict_xcvr_api(1), order.append('removal acknowledged')))
        try:
            writer.start()
            assert checked.wait(5)
            remover.start()
            # The poller does not wait for the admitted write; proof is revoked and writes are blocked.
            remover.join(5)
            assert not remover.is_alive()
            assert 1 not in task._startup_modules and 1 in task._lifetime_ends
            assert order == ['checked', 'removal acknowledged']
        finally:
            resume.set()
            for thread in (writer, remover):
                thread.join(5)
        # The old decoder is dropped only after the admitted write ends, before the CMIS worker can release.
        assert order == ['checked', 'removal acknowledged', 'method entered', 'evicted']
        assert not task._pending_evictions
        with pytest.raises(ModuleLifetimeEnded):
            task._write('Ethernet0', api.set_application, 0xf0, 1, 0)
        api.set_application.assert_called_once()

    @pytest.mark.parametrize("case, restoring, expected", [
        ('baseline', False, None),
        ('load-failed', False, "module optics SI settings failed to load"),
        # Retained fast restore paths do not depend on the profile.
        ('load-failed', True, None),
        ('blank-model', False, "module identity unavailable for optics SI lookup"),
        ('struct-error', False, "unable to verify default CMIS datapath"),
        ('index-error', False, "unable to verify default CMIS datapath"),
    ])
    def test_CmisManagerTask_default_datapath_unverifiable_inputs(self, default_datapath, case, restoring, expected):
        task, api, _ = default_datapath
        task.port_dict['Ethernet0']['discovery_config'] = None
        if case == 'struct-error':
            api.get_dpinit_pending.side_effect = struct.error('unpack requires a buffer of 1 bytes')
        if case == 'index-error':
            api.get_dpinit_pending.side_effect = IndexError('bytearray index out of range')
        with patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_load_failed', return_value=case == 'load-failed'), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=case == 'blank-model'), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.get_module_vendor_key', return_value=('ACME-', 'ACME')):
            reason = task._default_datapath_rejection('Ethernet0', restoring)
        assert (reason or '').startswith(expected or '') and (reason is None) == (expected is None)

    def test_CmisManagerTask_api_unreadable_until_deadline(self, default_datapath):
        task, api, _ = default_datapath
        task.port_obj_dict[1].get_xcvr_api.return_value = None
        info = {'index': 1, 'speed': '800000', 'lanes': '5,6,7,8', 'subport': 2}
        task.port_dict['Ethernet0']['api_deadline'] = time.monotonic() + 100
        with patch.object(common, 'get_cmis_state_from_state_db', return_value=CMIS_STATE_INSERTED):
            # A confirmed insertion whose EEPROM is not readable yet stays INSERTED and retries.
            task.process_single_lport('Ethernet0', info)
            task.update_port_transceiver_status_table_sw_cmis_state.assert_not_called()
            assert 'api_deadline' in task.port_dict['Ethernet0']
            task.port_dict['Ethernet0']['api_deadline'] = time.monotonic() - 1
            task.process_single_lport('Ethernet0', info)
            # Without a deadline, an unsupported module is READY at once, as before.
            task.process_single_lport('Ethernet0', info)
        assert task.update_port_transceiver_status_table_sw_cmis_state.call_args_list == [
            call('Ethernet0', CMIS_STATE_READY)] * 2
        assert 'api_deadline' not in task.port_dict['Ethernet0']

    def test_CmisManagerTask_startup_probe_records_absence(self, default_datapath):
        task, _, _ = default_datapath
        task.port_obj_dict[1].get_presence.return_value = False
        task._absences.clear()
        assert task._get_startup_modules() == {}
        assert task._absences == {1}
        # The first raw sample announces the module: its lifetime ended at the probe gap.
        ended = task.on_physical_presence_events([], PortMapping(), task.xcvr_table_helper, inventory={1})
        assert ended == {1} and 1 in task._lifetime_ends and not task._absences

    def test_CmisManagerTask_eviction_error_releases_gate(self, default_datapath):
        task, api, _ = default_datapath
        task.port_obj_dict[1].remove_xcvr_api.side_effect = OSError('eeprom')
        task._pending_evictions.add(1)
        with pytest.raises(OSError):
            task._write('Ethernet0', api.set_application, 0xf0, 1, 0)
        assert not task._pending_evictions
        assert task._write_gate(1).acquire(blocking=False)
        task._write_gate(1).release()
        with pytest.raises(OSError):
            task.evict_xcvr_api(1)
        assert task._write_gate(1).acquire(blocking=False)

    @pytest.mark.parametrize("reader, key, value", [
        ('get_config_datapath_hostlane_status', 'ConfigStatusLane6', 'ConfigInProgress'),
        ('get_config_datapath_hostlane_status', 'ConfigStatusLane6', 'ConfigRejected'),
        ('get_config_datapath_hostlane_status', 'ConfigStatusLane6', 'ConfigSuccess'),
        ('get_config_datapath_hostlane_status', None, {}),
        ('get_datapath_state', 'DP7State', 'DataPathInitialized'),
        ('get_application', None, 2),
        ('get_module_state', None, 'ModuleLowPwr'),
        ('get_cmis_rev', None, '4.0'),
        ('get_dpinit_pending', 'DPInitPending8', True),
        ('get_dpinit_pending', None, {'DPInitPending5': False}),
        ('get_dpinit_pending', None, None),
    ])
    def test_CmisManagerTask_default_datapath_readbacks(self, default_datapath, reader, key, value):
        task, api, _ = default_datapath
        if key is None:
            getattr(api, reader).return_value = value
        else:
            getattr(api, reader).return_value[key] = value
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        task.update_port_transceiver_status_table_sw_cmis_state.assert_called_with('Ethernet0', CMIS_STATE_DP_DEINIT)

    @pytest.mark.parametrize("offset, value", [
        (2197, b'\x18\x18\x10\x18'),  # Different staged DataPathID on one lane
        (2386, b'\x18\x28\x18\x18'),  # Different active AppSel on one lane
        (2386, b'\x19' * 4),          # Explicit SI control
        (2386, b'\x18'), (2197, None),
    ])
    def test_CmisManagerTask_default_datapath_controls(self, default_datapath, offset, value):
        task, _, controls = default_datapath
        controls[offset] = value
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        log, = task.log_notice.call_args_list
        assert 'controls do not match' in log.args[0]

    @pytest.mark.parametrize("settings", [{'OutputEqPreCursorTargetRx': {'lane1': 1}},
                                          {'ModulePrecoding': {'TP1': True}}, None])
    def test_CmisManagerTask_default_datapath_si(self, default_datapath, settings):
        task, _, _ = default_datapath
        parser = 'xcvrd.xcvrd_utilities.optics_si_parser.'
        with patch(parser + 'optics_si_present', return_value=True), \
             patch(parser + 'get_module_vendor_key', return_value=('model', 'vendor')), \
             patch(parser + 'get_optics_si_settings_value', return_value=settings):
            assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        log, = task.log_notice.call_args_list
        assert ('settings unavailable' if settings is None else 'SI or precoding is configured') in log.args[0]

    def test_CmisManagerTask_default_datapath_no_matching_si(self, default_datapath):
        task, api, _ = default_datapath
        port = task.port_dict['Ethernet0']
        port['sfp'].get_xcvr_api.return_value = api
        api.get_manufacturer.return_value, api.get_model.return_value = 'VENDOR', 'PART'
        profiles = {'GLOBAL_MEDIA_SETTINGS': {'0-31': {'200G_SPEED': {
            'OTHER-PART': {'ModulePrecoding': {'TP1': True}}}}}}
        parser = 'xcvrd.xcvrd_utilities.optics_si_parser.'
        with patch(parser + 'optics_si_present', return_value=True), patch(parser + 'g_optics_si_dict', profiles):
            assert not task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        api.get_model.assert_called()

    @pytest.mark.parametrize("warm", [True, False], ids=['warm', 'fast'])
    def test_CmisManagerTask_default_datapath_restore_defers_only_si(self, default_datapath, warm):
        task, api, controls = default_datapath
        task.is_warm_restart_for_lport.return_value = warm
        task.is_fast_reboot_enabled_for_lport.return_value = not warm
        api.get_rx_output_status.return_value['RxOutputStatus5'] = False  # Peer signal not yet valid
        settings = {'OutputEqPreCursorTargetRx': {'lane1': 1}, 'ModulePrecoding': {'TP1': True}}
        parser = 'xcvrd.xcvrd_utilities.optics_si_parser.'
        with patch(parser + 'optics_si_present', return_value=True), \
             patch(parser + 'get_module_vendor_key', return_value=('model', 'vendor')), \
             patch(parser + 'get_optics_si_settings_value', return_value=settings):
            assert not task.handle_cmis_dp_pre_init_check_state('Ethernet0')
            controls[2386] = b'\x10' * 4
            assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        api.set_module_precoding.assert_not_called()
        api.stage_custom_si_settings.assert_not_called()

    @pytest.mark.parametrize("fast_reboot", [False, True], ids=['warm', 'fast'])
    def test_CmisManagerTask_default_datapath_restore_precoding_mismatch(self, default_datapath, fast_reboot):
        task, _, _ = default_datapath
        task.is_warm_restart_for_lport.return_value = not fast_reboot
        task.is_fast_reboot_enabled_for_lport.return_value = fast_reboot
        task.is_module_precoding_update_required = MagicMock(return_value=True)
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0') is not fast_reboot
        if fast_reboot:
            task.update_port_transceiver_status_table_sw_cmis_state.assert_called_once_with(
                'Ethernet0', CMIS_STATE_READY, default_adopted=True)
        else:
            task.update_port_transceiver_status_table_sw_cmis_state.assert_called_once_with(
                'Ethernet0', CMIS_STATE_DP_DEINIT)

    def test_CmisManagerTask_default_datapath_restore_requires_output_readback(self, default_datapath):
        task, api, _ = default_datapath
        task.is_warm_restart_for_lport.return_value = True
        api.get_tx_output_status.return_value = {}
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        task.log_notice.assert_called_with('Ethernet0: force Datapath reinit: TxOutputStatus5 readback unavailable or malformed')

    @pytest.mark.parametrize("event", ['removal', 'new-port'])
    def test_CmisManagerTask_default_datapath_not_restored_after_port_change(self, default_datapath, event):
        task, api, _ = default_datapath
        task.is_fast_reboot_enabled_for_lport.return_value = True
        task.xcvr_table_helper.get_status_sw_tbl.return_value = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        del task.update_port_transceiver_status_table_sw_cmis_state  # REMOVED write ends discovery
        if event == 'removal':
            assert not task.handle_cmis_dp_pre_init_check_state('Ethernet0')
            task.on_port_update_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_DEL, {},
                                                      'STATE_DB', 'TRANSCEIVER_INFO'))
        else:
            original = task.port_dict.pop('Ethernet0')
            task.on_port_update_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET, {'speed': '800000'}))
            task.port_dict['Ethernet0'].update(original)
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        task.log_notice.assert_called_with('Ethernet0: force Datapath reinit: not initial discovery of the same datapath')

    @pytest.mark.parametrize("default_datapath,swap,status,host_tx,expected", [
        (True, True, 'ConfigUndefined', 'true', CMIS_STATE_DP_DEINIT),
        (True, True, 'ConfigSuccess', 'true', CMIS_STATE_READY),
        (False, False, 'ConfigUndefined', 'true', CMIS_STATE_DP_DEINIT),
        (False, False, 'ConfigSuccess', 'true', CMIS_STATE_READY),
        (True, True, 'ConfigUndefined', 'false', CMIS_STATE_READY),
    ], indirect=['default_datapath'])
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=1)
    def test_CmisManagerTask_runtime_insertion(self, desired, default_datapath, swap, status, host_tx, expected):
        task, api, _ = default_datapath
        lport = 'Ethernet0'
        info = task.port_dict[lport]
        sfp = task.port_obj_dict[1]
        task.is_fast_reboot_enabled_for_lport.return_value = True
        task.is_decommission_required = MagicMock(return_value=False)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        del task.update_port_transceiver_status_table_sw_cmis_state
        task.port_dict['Ethernet8'] = {'index': 2, 'discovery_config': None}
        if swap:
            assert not task.handle_cmis_dp_pre_init_check_state(lport)
            assert table.hget(lport, 'cmis_default_adopted_boot_id') == (True, task._boot_id)
            task.on_physical_presence_events([(1, SFP_STATUS_REMOVED)], PortMapping(), task.xcvr_table_helper)
            task._handle_physical_presence_events()  # No inventory DEL required
            assert table.hget(lport, 'cmis_default_adopted_boot_id') == (True, '')
            api = copy.deepcopy(api)
            sfp.get_xcvr_api.return_value = api
        sfp.get_presence.return_value = True
        info['host_tx_ready'] = host_tx
        api.get_config_datapath_hostlane_status.return_value = {'ConfigStatusLane{}'.format(i): status for i in range(5, 9)}
        if host_tx == 'false':
            api.get_datapath_tx_turnoff_duration.return_value = 500
        task.on_physical_presence_events([(1, SFP_STATUS_INSERTED)], PortMapping(), task.xcvr_table_helper)
        task.on_port_update_event(PortChangeEvent(lport, -1, 0, PortChangeEvent.PORT_SET, {}, 'STATE_DB', 'TRANSCEIVER_INFO'))
        task._handle_physical_presence_events()
        task.process_single_lport(lport, info)
        if host_tx == 'true':
            assert common.get_cmis_state_from_state_db(lport, table) == CMIS_STATE_DP_PRE_INIT_CHECK
            task.process_single_lport(lport, info)
        else:
            api.set_datapath_deinit.assert_called_once_with(0xf0)
            api.tx_disable_channel.assert_called_once_with(0xf0, True)
        assert common.get_cmis_state_from_state_db(lport, table) == expected
        assert table.hget(lport, 'cmis_default_adopted_boot_id') == (True, '')
        assert task.port_dict['Ethernet8'] == {'index': 2, 'discovery_config': None}

    @pytest.mark.parametrize("db, name, new_lport", [
        ('STATE_DB', 'TRANSCEIVER_INFO', 'Ethernet0'), ('STATE_DB', 'PORT_TABLE', 'Ethernet0'),
        ('CONFIG_DB', 'PORT', 'Ethernet0'), ('CONFIG_DB', 'PORT', 'Ethernet4'),
    ])
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=1)
    def test_CmisManagerTask_db_replay_does_not_reopen_discovery(self, desired, default_datapath, db, name, new_lport):
        task, api, _ = default_datapath
        task.xcvr_table_helper.get_status_sw_tbl.return_value = table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        del task.update_port_transceiver_status_table_sw_cmis_state
        task.is_decommission_required = MagicMock(return_value=False)
        task.get_host_tx_status = MagicMock(return_value='true')
        lport = 'Ethernet0'
        task.force_cmis_reinit(lport, 1)
        index = 1 if db == 'CONFIG_DB' else -1
        task.on_port_update_event(PortChangeEvent(lport, index, 0, PortChangeEvent.PORT_DEL, {}, db, name))
        values = {'admin_status': 'up', 'lanes': '5,6,7,8', 'speed': '800000', 'subport': '2'} if db == 'CONFIG_DB' else {}
        task.on_port_update_event(PortChangeEvent(new_lport, index, 0, PortChangeEvent.PORT_SET, values, db, name))
        for state in (CMIS_STATE_INSERTED, CMIS_STATE_DP_PRE_INIT_CHECK):
            assert common.get_cmis_state_from_state_db(new_lport, table) == state
            task.process_single_lport(new_lport, task.port_dict[new_lport])
        assert common.get_cmis_state_from_state_db(new_lport, table) == CMIS_STATE_DP_DEINIT
        api.get_dpinit_pending.assert_not_called()

    @pytest.mark.parametrize("prior", ['initial', 'adopted', 'host-owned'])
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', return_value=1)
    def test_CmisManagerTask_default_datapath_fast_skip_then_ready(self, desired, default_datapath, prior):
        task, api, _ = default_datapath
        port = task.port_dict['Ethernet0']
        task.is_decommission_required = MagicMock(return_value=False)
        if prior == 'adopted':
            assert not task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        elif prior == 'host-owned':
            task.force_cmis_reinit('Ethernet0', 1)
        task.is_fast_reboot_enabled_for_lport.return_value = True
        for ready in ('false', 'true'):
            task.on_port_update_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET, {'host_tx_ready': ready}))
            assert task.handle_cmis_inserted_state('Ethernet0') == (ready == 'true')
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0') == (prior == 'host-owned')
        assert port['cmis_retries'] == 0
        api.set_datapath_deinit.assert_not_called()
        api.tx_disable_channel.assert_not_called()

    @pytest.mark.parametrize("side, values, field", [
        ('Rx', {'RxOutputStatus5': False}, 'RxOutputStatus6'),
        ('Tx', {'TxOutputStatus3': True, 'TxOutputStatus4': False}, 'TxOutputStatus4'),
        ('Tx', {'TxOutputStatus3': 'true', 'TxOutputStatus4': True}, 'TxOutputStatus3'),
        ('Tx', {'TxOutputStatus3': True}, 'TxOutputStatus4'),
        ('Rx', None, 'RxOutputStatus5'),
        ('Tx', NotImplementedError('output status unsupported'), 'output status unsupported'),
    ])
    def test_CmisManagerTask_default_datapath_output_not_verified(self, default_datapath, side, values, field):
        task, api, _ = default_datapath
        task.port_dict['Ethernet0']['media_lanes_mask'] = 0x0c
        api.get_tx_output_status.return_value = {'TxOutputStatus3': True, 'TxOutputStatus4': True}
        reader = api.get_rx_output_status if side == 'Rx' else api.get_tx_output_status
        if isinstance(values, Exception):
            reader.side_effect = values
        else:
            reader.return_value = values
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        log, = task.log_notice.call_args_list
        assert field in log.args[0]

    def test_CmisManagerTask_default_datapath_output_only_at_cold_discovery(self, default_datapath):
        task, api, _ = default_datapath
        task.port_dict['Ethernet0']['media_lanes_mask'] = 0x0c
        api.get_tx_output_status.return_value = {'TxOutputStatus3': True, 'TxOutputStatus4': True}
        # A silent peer can squelch every host Rx lane while local Tx is valid.
        api.get_rx_output_status.return_value = {'RxOutputStatus{}'.format(i): False for i in range(5, 9)}
        assert not task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        task.update_port_transceiver_status_table_sw_cmis_state.assert_called_once_with(
            'Ethernet0', CMIS_STATE_READY, default_adopted=True)
        api.get_tx_output_status.return_value['TxOutputStatus3'] = False
        assert not task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        api.get_rx_output_status.assert_called_once()
        api.get_tx_output_status.assert_called_once()
        api.get_dpinit_pending.return_value['DPInitPending5'] = True
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        task.log_notice.assert_called_with('Ethernet0: force Datapath reinit: DPInitPending is set or unavailable')

    @pytest.mark.parametrize("frequency, pending, state, retained", [
        (193100, False, CMIS_STATE_DP_DEINIT, 193100),  # Supported 75 GHz channel
        (193125, False, CMIS_STATE_READY, 0),          # Off-grid request is discarded
        (196125, True, CMIS_STATE_DP_DEINIT, 0),       # Ignoring a bad request does not clear another veto
    ])
    def test_CmisManagerTask_default_datapath_frequency(self, default_datapath, frequency, pending, state, retained):
        task, api, _ = default_datapath
        api.is_coherent_module.return_value = True
        task.port_dict['Ethernet0'].update(tx_power=0, laser_freq=frequency)
        api.get_laser_config_freq.return_value = 193175
        api.get_supported_freq_config.return_value = (0x80, 0, 0, 191300, 196100)
        api.get_dpinit_pending.return_value['DPInitPending5'] = pending
        task.handle_cmis_dp_pre_init_check_state('Ethernet0')
        assert task.port_dict['Ethernet0']['laser_freq'] == retained
        if state == CMIS_STATE_READY:
            task.update_port_transceiver_status_table_sw_cmis_state.assert_called_once_with(
                'Ethernet0', state, default_adopted=True)
        else:
            task.update_port_transceiver_status_table_sw_cmis_state.assert_called_once_with('Ethernet0', state)
        api.get_laser_config_freq.assert_called_once_with()
        if pending:
            task.log_notice.assert_called_with('Ethernet0: force Datapath reinit: DPInitPending is set or unavailable')

    @pytest.mark.parametrize("timeout", [False, True])
    def test_CmisManagerTask_default_datapath_post_apply(self, default_datapath, timeout):
        task, api, _ = default_datapath
        port = task.port_dict['Ethernet0']
        with patch.object(common, 'get_cmis_state_from_state_db', return_value=CMIS_STATE_AP_CONF):
            api.get_datapath_state.return_value = {'DP{}State'.format(i): 'DataPathDeactivated' for i in range(5, 9)}
            task.process_cmis_state_machine('Ethernet0')
        api.scs_apply_datapath_init.assert_called_once_with(0xf0)
        with patch.object(common, 'get_cmis_state_from_state_db', return_value=CMIS_STATE_DP_INIT):
            task.update_port_transceiver_status_table_sw_cmis_state.reset_mock()
            task.process_cmis_state_machine('Ethernet0')
            task.update_port_transceiver_status_table_sw_cmis_state.assert_not_called()
            if timeout:
                task.is_timer_expired = MagicMock(return_value=True)
                task.process_cmis_state_machine('Ethernet0')
                assert port['cmis_retries'] == 1
            api.set_datapath_init.assert_not_called()

        task.on_port_update_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET, {'host_tx_ready': 'true'}))
        assert port['cmis_retries'] == 0
        api.get_datapath_state.return_value = {'DP{}State'.format(i): 'DataPathActivated' for i in range(5, 9)}
        assert task.handle_cmis_dp_pre_init_check_state('Ethernet0')

    @staticmethod
    def _ap_conf_api(api=None):
        api = api or MagicMock()
        api.is_coherent_module.return_value = False
        api.get_module_state.return_value = 'ModuleReady'
        api.get_datapath_state.return_value = {'DP{}State'.format(lane): 'DataPathDeactivated'
                                               for lane in range(1, 9)}
        api.stage_custom_si_settings.return_value = True
        api.scs_apply_datapath_init.return_value = True
        return api

    def test_CmisManagerTask_ap_conf_module_precoding_unsupported_api(self):
        mock_xcvr_api = self._ap_conf_api(MagicMock(spec=['is_coherent_module', 'get_module_state',
                                                          'get_datapath_state', 'stage_custom_si_settings',
                                                          'scs_apply_datapath_init', 'set_application',
                                                          'get_manufacturer', 'get_model']))
        task = self._ap_conf_task(mock_xcvr_api)
        task.log_notice = MagicMock()
        with patch('xcvrd.xcvrd_utilities.common.get_cmis_state_from_state_db', return_value=CMIS_STATE_AP_CONF), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=True), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting',
                   return_value={'ModulePrecoding': {'TP1': False}}):
            task.process_cmis_state_machine('Ethernet0')

        assert any('not supported' in str(c) for c in task.log_notice.call_args_list)
        task.log_error.assert_not_called()
        mock_xcvr_api.stage_custom_si_settings.assert_not_called()
        mock_xcvr_api.set_application.assert_called_once_with(0x0f, 1, 0)

    @pytest.mark.parametrize("optics_si_dict, expected_staged, expected_set, expected_ec, expect_error", [
        ({'ModulePrecoding': {'TP1': False, 'TP4': True}}, None, {'TP1': False, 'TP4': True}, 0, False),
        ({'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2},
          'ModulePrecoding': {'TP1': False, 'TP4': True}},
         {'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2}}, {'TP1': False, 'TP4': True}, 1, False),
        ({'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2}},
         {'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2}}, None, 1, False),
        ({}, None, None, 0, False),
        ({'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2}, 'ModulePrecoding': None},
         {'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2}}, None, 1, True),
        ({'ModulePrecoding': {'TP1': 'false'}}, None, None, 0, True),
    ])
    def test_CmisManagerTask_ap_conf_module_precoding(self, optics_si_dict, expected_staged, expected_set,
                                                      expected_ec, expect_error):
        mock_xcvr_api = self._ap_conf_api()
        mock_xcvr_api.is_module_precoding_supported.return_value = True
        mock_xcvr_api.set_module_precoding.return_value = True
        task = self._ap_conf_task(mock_xcvr_api)
        with patch('xcvrd.xcvrd_utilities.common.get_cmis_state_from_state_db', return_value=CMIS_STATE_AP_CONF), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=True), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting', return_value=optics_si_dict):
            task.process_cmis_state_machine('Ethernet0')

        if expected_staged is None:
            mock_xcvr_api.stage_custom_si_settings.assert_not_called()
        else:
            mock_xcvr_api.stage_custom_si_settings.assert_called_once_with(0x0f, expected_staged)
        if expected_set is None:
            mock_xcvr_api.set_module_precoding.assert_not_called()
        else:
            mock_xcvr_api.set_module_precoding.assert_called_once_with(expected_set)
        assert task.log_error.called == expect_error
        mock_xcvr_api.set_application.assert_called_once_with(0x0f, 1, expected_ec)
        task.update_port_transceiver_status_table_sw_cmis_state.assert_called_with('Ethernet0', CMIS_STATE_DP_INIT)

    def test_CmisManagerTask_ap_conf_stage_si_failure(self):
        mock_xcvr_api = self._ap_conf_api()
        mock_xcvr_api.stage_custom_si_settings.return_value = False
        mock_xcvr_api.is_module_precoding_supported.return_value = True
        mock_xcvr_api.set_module_precoding.return_value = True
        task = self._ap_conf_task(mock_xcvr_api)
        with patch('xcvrd.xcvrd_utilities.common.get_cmis_state_from_state_db', return_value=CMIS_STATE_AP_CONF), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=True), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting',
                   return_value={'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2},
                                 'ModulePrecoding': {'TP1': False, 'TP4': True}}):
            task.process_cmis_state_machine('Ethernet0')

        mock_xcvr_api.set_module_precoding.assert_not_called()
        mock_xcvr_api.set_application.assert_not_called()
        task.update_port_transceiver_status_table_sw_cmis_state.assert_called_with('Ethernet0', CMIS_STATE_INSERTED)
        assert task.port_dict['Ethernet0']['cmis_retries'] == 1

    def test_CmisManagerTask_ap_conf_module_precoding_failure(self):
        mock_xcvr_api = self._ap_conf_api()
        mock_xcvr_api.is_module_precoding_supported.return_value = True
        mock_xcvr_api.set_module_precoding.return_value = False
        task = self._ap_conf_task(mock_xcvr_api)
        with patch('xcvrd.xcvrd_utilities.common.get_cmis_state_from_state_db', return_value=CMIS_STATE_AP_CONF), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', return_value=True), \
             patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting',
                   return_value={'OutputEqPreCursorTargetRx': {'OutputEqPreCursorTargetRx1': 2},
                                 'ModulePrecoding': {'TP1': False, 'TP4': True}}):
            task.process_cmis_state_machine('Ethernet0')

        assert any('failed to apply module precoding' in str(c) for c in task.log_error.call_args_list)
        mock_xcvr_api.set_application.assert_not_called()
        task.update_port_transceiver_status_table_sw_cmis_state.assert_called_with('Ethernet0', CMIS_STATE_INSERTED)
        assert task.port_dict['Ethernet0']['cmis_retries'] == 1

    @pytest.mark.parametrize("ifname, expected", [
        ('1.6TBASE-CR8 (Clause179)', 1600000),
        ('1.6TAUI-8 (Annex176E)', 1600000),
        ('800G L C2M', 800000),
        ('400G CR8', 400000),
        ('200GBASE-CR4 (Clause 136)', 200000),
        ('100GBASE-CR2 (Clause 136)', 100000),
        ('CAUI-4 C2M (Annex 83E)', 100000),
        ('50GBASE-CR', 50000),
        ('LAUI-2 C2M (Annex 135C)', 50000),
        ('40GBASE-CR4 (Clause 85)', 40000),
        ('XLAUI C2M (Annex 83B)', 40000),
        ('XLPPI (Annex 86A)', 40000),
        ('25GBASE-CR CA-N (Clause 110)', 25000),
        ('10GBASE-CX4 (Clause 54)', 10000),
        ('SFI (SFF-8431)', 10000),
        ('XFI (SFF INF-8071i)', 10000),
        ('1000BASE -CX(Clause 39)', 1000),
        ('Unknown Interface', 0)
    ])
    def test_get_interface_speed(self, ifname, expected):
        assert common.get_interface_speed(ifname) == expected

    @patch('xcvrd.xcvrd_utilities.common.is_cmis_api', MagicMock(return_value=True))
    @pytest.mark.parametrize("host_lane_count, speed, subport, expected", [
        (8, 400000, 0, 0xFF),
        (4, 100000, 1, 0xF),
        (4, 100000, 2, 0xF0),
        (4, 100000, 0, 0xF),
        (4, 100000, 9, 0x0),
        (1, 50000, 2, 0x2),
        (1, 200000, 2, 0x0)
    ])
    def test_CmisManagerTask_get_cmis_host_lanes_mask(self, host_lane_count, speed, subport, expected):
        appl_advert_dict = {
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)',
                'media_lane_count': 4,
                'host_lane_count': 8,
                'host_lane_assignment_options': 1
            },
            2: {
                'host_electrical_interface_id': 'CAUI-4 C2M (Annex 83E)',
                'module_media_interface_id': 'Active Cable assembly with BER < 5x10^-5',
                'media_lane_count': 4,
                'host_lane_count': 4,
                'host_lane_assignment_options': 17
            },
            3: {
                'host_electrical_interface_id': '50GAUI-1 C2M',
                'module_media_interface_id': '50GBASE-SR',
                'media_lane_count': 1,
                'host_lane_count': 1,
                'host_lane_assignment_options': 255
            }
        }
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_application_advertisement = MagicMock(return_value=appl_advert_dict)

        def get_host_lane_assignment_option_side_effect(app):
            return appl_advert_dict[app]['host_lane_assignment_options']
        mock_xcvr_api.get_host_lane_assignment_option = MagicMock(side_effect=get_host_lane_assignment_option_side_effect)
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)

        appl = common.get_cmis_application_desired(mock_xcvr_api, host_lane_count, speed)
        assert task.get_cmis_host_lanes_mask(mock_xcvr_api, appl, host_lane_count, subport) == expected

    @pytest.mark.parametrize("gearbox_data, expected_dict", [
        # Test case 1: Gearbox port with 2 line lanes
        ({
            "interface:0": {
                "name": "Ethernet0",
                "index": "0",
                "phy_id": "1",
                "system_lanes": "300,301,302,303",
                "line_lanes": "304,305"
            }
        }, {"Ethernet0": 2}),
        # Test case 2: Multiple gearbox ports
        ({
            "interface:0": {
                "name": "Ethernet0",
                "index": "0",
                "phy_id": "1",
                "system_lanes": "300,301,302,303",
                "line_lanes": "304,305,306,307"
            },
            "interface:200": {
                "name": "Ethernet200",
                "index": "200",
                "phy_id": "2",
                "system_lanes": "400,401",
                "line_lanes": "404,405"
            }
        }, {"Ethernet0": 4, "Ethernet200": 2}),
        # Test case 3: Empty gearbox data
        ({}, {}),
        # Test case 4: Gearbox interface with empty line_lanes
        ({
            "interface:0": {
                "name": "Ethernet0",
                "index": "0",
                "phy_id": "1",
                "system_lanes": "300,301,302,303",
                "line_lanes": ""
            }
        }, {}),
        # Test case 5: Non-interface keys (should be ignored)
        ({
            "interface:0": {
                "name": "Ethernet0",
                "index": "0",
                "phy_id": "1",
                "system_lanes": "300,301,302,303",
                "line_lanes": "304,305"
            },
            "phy:1": {
                "name": "phy1",
                "some_field": "some_value"
            }
        }, {"Ethernet0": 2})
    ])
    def test_XcvrTableHelper_get_gearbox_line_lanes_dict(self, gearbox_data, expected_dict):
        # Mock the XcvrTableHelper and APPL_DB access
        mock_appl_db = MagicMock()
        mock_gearbox_table = MagicMock()

        # Mock table.getKeys() to return gearbox interface keys
        mock_gearbox_table.getKeys.return_value = list(gearbox_data.keys())

        # Mock table.get() to return gearbox interface data
        def mock_get_side_effect(key):
            if key in gearbox_data:
                # Convert dict to list of tuples for fvs format
                interface_data = gearbox_data[key]
                fvs_list = [(k, v) for k, v in interface_data.items()]
                return (True, fvs_list)
            return (False, [])

        mock_gearbox_table.get.side_effect = mock_get_side_effect

        # Mock swsscommon.Table constructor to return our mock table
        with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.swsscommon.Table', return_value=mock_gearbox_table):
            # Mock the helper_logger to avoid logging during tests
            with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.helper_logger'):
                helper = XcvrTableHelper(DEFAULT_NAMESPACE)
                helper.appl_db = {0: mock_appl_db}  # Mock the appl_db dict

                result = helper.get_gearbox_line_lanes_dict()
                assert result == expected_dict

    def test_XcvrTableHelper_get_gearbox_line_lanes_dict_failure(self):
        # A read failure must return None (not an empty dict) so callers can retry
        with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.swsscommon.Table', MagicMock()):
            with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.helper_logger'):
                helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        helper.appl_db = {0: MagicMock()}

        with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.swsscommon.Table', side_effect=Exception("boom")):
            with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.helper_logger'):
                assert helper._read_gearbox_line_lanes_dict() is None
                assert helper.get_gearbox_line_lanes_dict() is None

    @pytest.mark.parametrize("config_done, read_results, expected_reads, expected_cache", [
        # GearboxConfigDone present: first successful read is cached, no further reads
        (True, [{"Ethernet0": 2}], 1, {"Ethernet0": 2}),
        # Empty result (no gearbox) is cached as well
        (True, [{}], 1, {}),
        # GearboxConfigDone not yet published: read every call, never cached
        (False, [{"Ethernet0": 2}, {"Ethernet0": 2}, {"Ethernet0": 2}], 3, None),
        # Read failure is not cached, next call retries
        (True, [None, {"Ethernet0": 2}], 2, {"Ethernet0": 2}),
    ])
    def test_XcvrTableHelper_get_gearbox_line_lanes_dict_caching(self, config_done, read_results,
                                                                 expected_reads, expected_cache):
        with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.swsscommon.Table', MagicMock()):
            with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.helper_logger'):
                helper = XcvrTableHelper(DEFAULT_NAMESPACE)

        helper.is_gearbox_config_done = MagicMock(return_value=config_done)
        helper._read_gearbox_line_lanes_dict = MagicMock(side_effect=read_results)

        results = [helper.get_gearbox_line_lanes_dict() for _ in range(3)]

        assert helper._read_gearbox_line_lanes_dict.call_count == expected_reads
        assert helper._gearbox_line_lanes_dict == expected_cache
        assert results[-1] == read_results[-1]

    @pytest.mark.parametrize("found, expected", [
        # GearboxConfigDone present for all ASICs
        (True, True),
        # GearboxConfigDone not yet published
        (False, False),
    ])
    def test_XcvrTableHelper_is_gearbox_config_done(self, found, expected):
        mock_gearbox_table = MagicMock()
        mock_gearbox_table.get.return_value = (found, [])

        with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.swsscommon.Table', return_value=mock_gearbox_table):
            with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.helper_logger'):
                helper = XcvrTableHelper(DEFAULT_NAMESPACE)
                helper.appl_db = {0: MagicMock()}

                assert helper.is_gearbox_config_done() == expected

    def test_XcvrTableHelper_is_gearbox_config_done_failure(self):
        with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.swsscommon.Table', MagicMock()):
            with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.helper_logger'):
                helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        helper.appl_db = {0: MagicMock()}

        with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.swsscommon.Table', side_effect=Exception("boom")):
            with patch('xcvrd.xcvrd_utilities.xcvr_table_helper.helper_logger'):
                assert helper.is_gearbox_config_done() is False

    @pytest.mark.parametrize("gearbox_lanes_dict, lport, port_config_lanes, expected_count", [
        # Test case 1: Gearbox data available, should use gearbox count
        ({"Ethernet0": 2}, "Ethernet0", "25,26,27,28", 2),
        # Test case 2: Gearbox data available with 4 lanes
        ({"Ethernet0": 4}, "Ethernet0", "29,30", 4),
        # Test case 3: No gearbox data for this port, should use port config
        ({"Ethernet4": 2}, "Ethernet0", "33,34,35,36", 4),
        # Test case 4: Empty gearbox dict, should use port config
        ({}, "Ethernet0", "37,38", 2),
        # Test case 5: Multiple ports in gearbox dict
        ({"Ethernet0": 2, "Ethernet4": 4}, "Ethernet0", "25,26,27,28", 2),
        # Test case 6: Port not in gearbox dict
        ({"Ethernet4": 4}, "Ethernet8", "41,42,43", 3)
    ])
    def test_CmisManagerTask_get_host_lane_count(self, gearbox_lanes_dict, lport, port_config_lanes, expected_count):
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task._gearbox_lanes_dict = gearbox_lanes_dict

        result = task.get_host_lane_count(lport, port_config_lanes)
        assert result == expected_count

    def test_CmisManagerTask_gearbox_integration_end_to_end(self):
        """Test end-to-end integration of gearbox line lanes with CMIS application selection"""
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)

        # Mock gearbox lanes dictionary - port has 4 system lanes but only 2 line lanes
        gearbox_lanes_dict = {"Ethernet0": 2}  # 2 line lanes from gearbox

        # Mock port config - would normally give 4 lanes
        port_config_lanes = "25,26,27,28"  # 4 lanes from port config

        # Mock CMIS API with application advertisement
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_application_advertisement.return_value = {
            1: {
                'host_electrical_interface_id': '100GAUI-2 C2M (Annex 135G)',
                'module_media_interface_id': '100G-FR/100GBASE-FR1 (Cl 140)',
                'media_lane_count': 1,
                'host_lane_count': 2,  # Matches our gearbox line lanes
                'host_lane_assignment_options': 85
            },
            2: {
                'host_electrical_interface_id': 'CAUI-4 C2M (Annex 83E)',
                'module_media_interface_id': 'Active Cable assembly',
                'media_lane_count': 4,
                'host_lane_count': 4,  # Would match port config lanes
                'host_lane_assignment_options': 17
            }
        }

        # Test the integration: should use gearbox line lanes (2) not port config lanes (4)
        task._gearbox_lanes_dict = gearbox_lanes_dict
        host_lane_count = task.get_host_lane_count("Ethernet0", port_config_lanes)
        assert host_lane_count == 2  # Should use gearbox line lanes, not port config

        # Test that this leads to correct CMIS application selection
        with patch('xcvrd.xcvrd_utilities.common.is_cmis_api', return_value=True):
            appl = common.get_cmis_application_desired(mock_xcvr_api, host_lane_count, 100000)
            assert appl == 1  # Should select application 1 (2 lanes) not application 2 (4 lanes)

    def test_CmisManagerTask_gearbox_caching_integration(self):
        """Test that gearbox lanes dictionary is properly cached and used in task worker"""
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)

        # Mock the XcvrTableHelper to return a gearbox lanes dictionary
        mock_gearbox_lanes_dict = {"Ethernet0": 2, "Ethernet4": 4}
        task.xcvr_table_helper = MagicMock()
        task.xcvr_table_helper.get_gearbox_line_lanes_dict.return_value = mock_gearbox_lanes_dict

        # Test that get_host_lane_count uses the cached dictionary correctly
        task._gearbox_lanes_dict = mock_gearbox_lanes_dict
        result1 = task.get_host_lane_count("Ethernet0", "25,26,27,28")
        assert result1 == 2  # Should use gearbox count

        result2 = task.get_host_lane_count("Ethernet4", "29,30")
        assert result2 == 4  # Should use gearbox count

        result3 = task.get_host_lane_count("Ethernet8", "33,34,35")
        assert result3 == 3  # Should fall back to port config count

    @patch('swsscommon.swsscommon.FieldValuePairs')
    def test_CmisManagerTask_post_port_active_apsel_to_db_error_cases(self, mock_field_value_pairs):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_active_apsel_hostlane = MagicMock()
        mock_xcvr_api.get_application_advertisement = MagicMock()

        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        lport = "Ethernet0"
        host_lanes_mask = 0xff

        # Case: table does not exist
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_intf_tbl = MagicMock(return_value=None)
        task.post_port_active_apsel_to_db(mock_xcvr_api, lport, host_lanes_mask)
        assert mock_field_value_pairs.call_count == 0

        # Case: lport is not in the table
        int_tbl = MagicMock()
        int_tbl.get = MagicMock(return_value=(False, dict))
        task.xcvr_table_helper.get_intf_tbl = MagicMock(return_value=int_tbl)
        task.post_port_active_apsel_to_db(mock_xcvr_api, lport, host_lanes_mask)
        assert mock_field_value_pairs.call_count == 0

    def test_CmisManagerTask_post_port_info_after_power_up_to_db(self):
        task = CmisManagerTask(DEFAULT_NAMESPACE, PortMapping(), {1: MagicMock()}, threading.Event())
        lport = "Ethernet0"
        mock_xcvr_api = MagicMock()
        int_tbl = MagicMock()
        int_tbl.get = MagicMock(return_value=(True, [('serial', 'SN1')]))
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_intf_tbl = MagicMock(return_value=int_tbl)

        # Case: the field is not in TRANSCEIVER_INFO yet, it is added
        mock_xcvr_api.get_transceiver_info_after_power_up = MagicMock(return_value={'oe_sn': 'N/A'})
        task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)
        assert int_tbl.set.call_count == 1
        assert dict(int_tbl.set.call_args[0][1]) == {'oe_sn': 'N/A'}

        # Case: the field changed since it was posted, only it is written
        int_tbl.set.reset_mock()
        int_tbl.get = MagicMock(return_value=(True, [('serial', 'SN1'), ('oe_sn', 'N/A')]))
        mock_xcvr_api.get_transceiver_info_after_power_up = MagicMock(return_value={'oe_sn': 'TSMC-T80K86-09_x4_y27'})
        task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)
        assert int_tbl.set.call_count == 1
        assert int_tbl.set.call_args[0][0] == lport
        assert dict(int_tbl.set.call_args[0][1]) == {'oe_sn': 'TSMC-T80K86-09_x4_y27'}

        # Case: the field is unchanged, nothing is written
        int_tbl.set.reset_mock()
        mock_xcvr_api.get_transceiver_info_after_power_up = MagicMock(return_value={'oe_sn': 'N/A'})
        task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)
        assert int_tbl.set.call_count == 0

        # Case: the xcvr does not implement post power up fields, it is skipped silently
        int_tbl.get.reset_mock()
        task.log_error = MagicMock()
        mock_xcvr_api.get_transceiver_info_after_power_up = MagicMock(side_effect=NotImplementedError)
        task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)
        assert int_tbl.get.call_count == 0
        assert int_tbl.set.call_count == 0
        task.log_error.assert_not_called()

        # Case: the xcvr has no post power up fields, the table is not touched
        mock_xcvr_api.get_transceiver_info_after_power_up = MagicMock(return_value={})
        task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)
        assert int_tbl.get.call_count == 0
        assert int_tbl.set.call_count == 0

        # Case: the xcvr api does not have the method at all, it is skipped silently
        task.post_port_info_after_power_up_to_db(MagicMock(spec=['get_transceiver_info']), lport)
        assert int_tbl.get.call_count == 0
        assert int_tbl.set.call_count == 0
        task.log_error.assert_not_called()

        # Case: the xcvr fails to report the fields, a warning is logged and the table is not touched
        mock_xcvr_api.get_transceiver_info_after_power_up = MagicMock(return_value=None)
        with patch('xcvrd.cmis.cmis_manager_task.helper_logger') as mock_logger:
            task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)
        assert mock_logger.log_warning.call_count == 1
        assert int_tbl.get.call_count == 0
        assert int_tbl.set.call_count == 0
        task.log_error.assert_not_called()

    def test_CmisManagerTask_post_port_info_after_power_up_to_db_error_cases(self):
        task = CmisManagerTask(DEFAULT_NAMESPACE, PortMapping(), {1: MagicMock()}, threading.Event())
        lport = "Ethernet0"
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_transceiver_info_after_power_up = MagicMock(return_value={'oe_sn': 'TSMC-T80K86-09_x4_y27'})
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)

        # Case: table does not exist
        task.xcvr_table_helper.get_intf_tbl = MagicMock(return_value=None)
        task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)

        # Case: lport is not in the table
        int_tbl = MagicMock()
        int_tbl.get = MagicMock(return_value=(False, []))
        task.xcvr_table_helper.get_intf_tbl = MagicMock(return_value=int_tbl)
        task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)
        assert int_tbl.set.call_count == 0

        # Case: reading the xcvr raises, the error is logged and not propagated
        int_tbl.get = MagicMock(return_value=(True, []))
        task.log_error = MagicMock()
        mock_xcvr_api.get_transceiver_info_after_power_up = MagicMock(side_effect=RuntimeError("cdb"))
        task.post_port_info_after_power_up_to_db(mock_xcvr_api, lport)
        assert int_tbl.set.call_count == 0
        assert task.log_error.call_count == 1

    def test_CmisManagerTask_post_port_active_apsel_to_db(self):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_active_apsel_hostlane = MagicMock(side_effect=[
            {
             'ActiveAppSelLane1': 1,
             'ActiveAppSelLane2': 1,
             'ActiveAppSelLane3': 1,
             'ActiveAppSelLane4': 1,
             'ActiveAppSelLane5': 1,
             'ActiveAppSelLane6': 1,
             'ActiveAppSelLane7': 1,
             'ActiveAppSelLane8': 1
            },
            {
             'ActiveAppSelLane1': 2,
             'ActiveAppSelLane2': 2,
             'ActiveAppSelLane3': 2,
             'ActiveAppSelLane4': 2,
             'ActiveAppSelLane5': 2,
             'ActiveAppSelLane6': 2,
             'ActiveAppSelLane7': 2,
             'ActiveAppSelLane8': 2
            },
            NotImplementedError
        ])
        mock_xcvr_api.get_application_advertisement = MagicMock(side_effect=[
            {
                1: {
                    'media_lane_count': 4,
                    'host_lane_count': 8
                }
            },
            {
                2: {
                    'media_lane_count': 1,
                    'host_lane_count': 2
                }
            }
        ])

        int_tbl = Table("STATE_DB", TRANSCEIVER_INFO_TABLE)
        int_tbl.get = MagicMock(return_value=(True, dict))

        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_intf_tbl = MagicMock(return_value=int_tbl)

        # case: partial lanes update
        lport = "Ethernet0"
        host_lanes_mask = 0xc
        ret = task.post_port_active_apsel_to_db(mock_xcvr_api, lport, host_lanes_mask)
        assert int_tbl.getKeys() == ["Ethernet0"]
        assert dict(int_tbl.mock_dict["Ethernet0"]) == {'active_apsel_hostlane1': 'N/A',
                                                        'active_apsel_hostlane2': 'N/A',
                                                        'active_apsel_hostlane3': '1',
                                                        'active_apsel_hostlane4': '1',
                                                        'active_apsel_hostlane5': 'N/A',
                                                        'active_apsel_hostlane6': 'N/A',
                                                        'active_apsel_hostlane7': 'N/A',
                                                        'active_apsel_hostlane8': 'N/A',
                                                        'host_lane_count': '8',
                                                        'media_lane_count': '4'}
        # case: full lanes update
        lport = "Ethernet8"
        host_lanes_mask = 0xff
        task.post_port_active_apsel_to_db(mock_xcvr_api, lport, host_lanes_mask)
        assert int_tbl.getKeys() == ["Ethernet0", "Ethernet8"]
        assert dict(int_tbl.mock_dict["Ethernet0"]) == {'active_apsel_hostlane1': 'N/A',
                                                        'active_apsel_hostlane2': 'N/A',
                                                        'active_apsel_hostlane3': '1',
                                                        'active_apsel_hostlane4': '1',
                                                        'active_apsel_hostlane5': 'N/A',
                                                        'active_apsel_hostlane6': 'N/A',
                                                        'active_apsel_hostlane7': 'N/A',
                                                        'active_apsel_hostlane8': 'N/A',
                                                        'host_lane_count': '8',
                                                        'media_lane_count': '4'}
        assert dict(int_tbl.mock_dict["Ethernet8"]) == {'active_apsel_hostlane1': '2',
                                                        'active_apsel_hostlane2': '2',
                                                        'active_apsel_hostlane3': '2',
                                                        'active_apsel_hostlane4': '2',
                                                        'active_apsel_hostlane5': '2',
                                                        'active_apsel_hostlane6': '2',
                                                        'active_apsel_hostlane7': '2',
                                                        'active_apsel_hostlane8': '2',
                                                        'host_lane_count': '2',
                                                        'media_lane_count': '1'}

        # case: partial lanes update (reset to 'N/A')
        lport = "Ethernet16"
        host_lanes_mask = 0xc
        ret = task.post_port_active_apsel_to_db(mock_xcvr_api, lport, host_lanes_mask, reset_apsel=True)
        assert int_tbl.getKeys() == ["Ethernet0", "Ethernet8", "Ethernet16"]
        assert dict(int_tbl.mock_dict["Ethernet16"]) == {'active_apsel_hostlane1': 'N/A',
                                                        'active_apsel_hostlane2': 'N/A',
                                                        'active_apsel_hostlane3': 'N/A',
                                                        'active_apsel_hostlane4': 'N/A',
                                                        'active_apsel_hostlane5': 'N/A',
                                                        'active_apsel_hostlane6': 'N/A',
                                                        'active_apsel_hostlane7': 'N/A',
                                                        'active_apsel_hostlane8': 'N/A',
                                                        'host_lane_count': 'N/A',
                                                        'media_lane_count': 'N/A'}

        # case: full lanes update (reset to 'N/A')
        lport = "Ethernet32"
        host_lanes_mask = 0xff
        task.post_port_active_apsel_to_db(mock_xcvr_api, lport, host_lanes_mask, reset_apsel=True)
        assert int_tbl.getKeys() == ["Ethernet0", "Ethernet8", "Ethernet16", "Ethernet32"]
        assert dict(int_tbl.mock_dict["Ethernet32"]) == {'active_apsel_hostlane1': 'N/A',
                                                        'active_apsel_hostlane2': 'N/A',
                                                        'active_apsel_hostlane3': 'N/A',
                                                        'active_apsel_hostlane4': 'N/A',
                                                        'active_apsel_hostlane5': 'N/A',
                                                        'active_apsel_hostlane6': 'N/A',
                                                        'active_apsel_hostlane7': 'N/A',
                                                        'active_apsel_hostlane8': 'N/A',
                                                        'host_lane_count': 'N/A',
                                                        'media_lane_count': 'N/A'}

        # case: NotImplementedError
        int_tbl = Table("STATE_DB", TRANSCEIVER_INFO_TABLE)     # a new empty table
        lport = "Ethernet0"
        host_lanes_mask = 0xf
        ret = task.post_port_active_apsel_to_db(mock_xcvr_api, lport, host_lanes_mask)
        assert int_tbl.getKeys() == []

    @pytest.mark.parametrize(
        "expired_time, current_time, expected_result",
        [
            (None, datetime.datetime(2025, 3, 26, 12, 0, 0), False),  # Case 1: expired_time is None
            (datetime.datetime(2025, 3, 26, 12, 10, 0), datetime.datetime(2025, 3, 26, 12, 0, 0), False),  # Case 2: expired_time is in the future
            (datetime.datetime(2025, 3, 26, 11, 50, 0), datetime.datetime(2025, 3, 26, 12, 0, 0), True),  # Case 3: expired_time is in the past
            (datetime.datetime(2025, 3, 26, 12, 0, 0), datetime.datetime(2025, 3, 26, 12, 0, 0), True),  # Case 4: expired_time is exactly now
            (datetime.datetime(2025, 2, 26, 12, 0, 0), None, True),  # Case 5: current_time is None
        ],
    )
    def test_CmisManagerTask_test_is_timer_expired(self, expired_time, current_time, expected_result):
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)

        # Call the is_timer_expired function
        result = task.is_timer_expired(expired_time, current_time)

        # Assert the result matches the expected output
        assert result == expected_result

    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=(False)))
    @patch('xcvrd.cmis.cmis_manager_task.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.xcvrd._wrapper_get_sfp_type', MagicMock(return_value='QSFP_DD'))
    @patch('xcvrd.cmis.CmisManagerTask.wait_for_port_config_done', MagicMock())
    @patch('xcvrd.cmis.CmisManagerTask.is_decommission_required', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd_utilities.common.is_cmis_api', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.optics_si_parser.optics_si_present', MagicMock(return_value=(True)))
    @patch('xcvrd.xcvrd_utilities.optics_si_parser.fetch_optics_si_setting', MagicMock())
    def test_CmisManagerTask_task_worker(self, mock_get_status_sw_tbl):
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.set_datapath_deinit = MagicMock(return_value=True)
        mock_xcvr_api.set_datapath_init = MagicMock(return_value=True)
        mock_xcvr_api.tx_disable_channel = MagicMock(return_value=True)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.set_application = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=True)
        mock_xcvr_api.get_tx_config_power = MagicMock(return_value=0)
        mock_xcvr_api.get_laser_config_freq = MagicMock(return_value=0)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        mock_xcvr_api.get_datapath_init_duration = MagicMock(return_value=60000.0)
        mock_xcvr_api.get_datapath_tx_turnon_duration = MagicMock(return_value=5000.0)
        mock_xcvr_api.get_module_pwr_up_duration = MagicMock(return_value=70000.0)
        mock_xcvr_api.get_datapath_deinit_duration = MagicMock(return_value=600000.0)
        mock_xcvr_api.get_cmis_rev = MagicMock(return_value='5.0')
        mock_xcvr_api.get_supported_freq_config = MagicMock(return_value=(0xA0,0,0,191300,196100))
        mock_xcvr_api.get_dpinit_pending = MagicMock(return_value={
            'DPInitPending1': True,
            'DPInitPending2': True,
            'DPInitPending3': True,
            'DPInitPending4': True,
            'DPInitPending5': True,
            'DPInitPending6': True,
            'DPInitPending7': True,
            'DPInitPending8': True
        })
        mock_xcvr_api.get_application_advertisement = MagicMock(return_value={
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)',
                'media_lane_count': 4,
                'host_lane_count': 8,
                'host_lane_assignment_options': 1,
                'media_lane_assignment_options': 1
            },
            2: {
                'host_electrical_interface_id': '100GAUI-2 C2M (Annex 135G)',
                'module_media_interface_id': '100G-FR/100GBASE-FR1 (Cl 140)',
                'media_lane_count': 1,
                'host_lane_count': 2,
                'host_lane_assignment_options': 85,
                'media_lane_assignment_options': 15
            }
        })
        mock_xcvr_api.get_module_state = MagicMock(return_value='ModuleReady')
        mock_xcvr_api.get_config_datapath_hostlane_status = MagicMock(return_value={
            'ConfigStatusLane1': 'ConfigSuccess',
            'ConfigStatusLane2': 'ConfigSuccess',
            'ConfigStatusLane3': 'ConfigSuccess',
            'ConfigStatusLane4': 'ConfigSuccess',
            'ConfigStatusLane5': 'ConfigSuccess',
            'ConfigStatusLane6': 'ConfigSuccess',
            'ConfigStatusLane7': 'ConfigSuccess',
            'ConfigStatusLane8': 'ConfigSuccess'
        })
        mock_xcvr_api.get_datapath_state = MagicMock(side_effect=[
            {
                'DP1State': 'DataPathDeactivated',
                'DP2State': 'DataPathDeactivated',
                'DP3State': 'DataPathDeactivated',
                'DP4State': 'DataPathDeactivated',
                'DP5State': 'DataPathDeactivated',
                'DP6State': 'DataPathDeactivated',
                'DP7State': 'DataPathDeactivated',
                'DP8State': 'DataPathDeactivated'
            },
            {
                'DP1State': 'DataPathDeactivated',
                'DP2State': 'DataPathDeactivated',
                'DP3State': 'DataPathDeactivated',
                'DP4State': 'DataPathDeactivated',
                'DP5State': 'DataPathDeactivated',
                'DP6State': 'DataPathDeactivated',
                'DP7State': 'DataPathDeactivated',
                'DP8State': 'DataPathDeactivated'
            },
            {
                'DP1State': 'DataPathDeactivated',
                'DP2State': 'DataPathDeactivated',
                'DP3State': 'DataPathDeactivated',
                'DP4State': 'DataPathDeactivated',
                'DP5State': 'DataPathDeactivated',
                'DP6State': 'DataPathDeactivated',
                'DP7State': 'DataPathDeactivated',
                'DP8State': 'DataPathDeactivated'
            },
            {
                'DP1State': 'DataPathDeactivated',
                'DP2State': 'DataPathDeactivated',
                'DP3State': 'DataPathDeactivated',
                'DP4State': 'DataPathDeactivated',
                'DP5State': 'DataPathDeactivated',
                'DP6State': 'DataPathDeactivated',
                'DP7State': 'DataPathDeactivated',
                'DP8State': 'DataPathDeactivated'
            },
            {
                'DP1State': 'DataPathDeactivated',
                'DP2State': 'DataPathDeactivated',
                'DP3State': 'DataPathDeactivated',
                'DP4State': 'DataPathDeactivated',
                'DP5State': 'DataPathDeactivated',
                'DP6State': 'DataPathDeactivated',
                'DP7State': 'DataPathDeactivated',
                'DP8State': 'DataPathDeactivated'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
            {
                'DP1State': 'DataPathActivated',
                'DP2State': 'DataPathActivated',
                'DP3State': 'DataPathActivated',
                'DP4State': 'DataPathActivated',
                'DP5State': 'DataPathActivated',
                'DP6State': 'DataPathActivated',
                'DP7State': 'DataPathActivated',
                'DP8State': 'DataPathActivated'
            },
            {
                'DP1State': 'DataPathActivated',
                'DP2State': 'DataPathActivated',
                'DP3State': 'DataPathActivated',
                'DP4State': 'DataPathActivated',
                'DP5State': 'DataPathActivated',
                'DP6State': 'DataPathActivated',
                'DP7State': 'DataPathActivated',
                'DP8State': 'DataPathActivated'
            }
        ])
        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)


        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_UNKNOWN

        port_change_event = PortChangeEvent('PortConfigDone', -1, 0, PortChangeEvent.PORT_SET)
        task.on_port_update_event(port_change_event)
        assert task.isPortConfigDone

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'speed':'400000', 'lanes':'1,2,3,4,5,6,7,8'})
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_INSERTED

        task.get_host_tx_status = MagicMock(return_value='true')
        task.get_port_admin_status = MagicMock(return_value='up')
        task.get_configured_tx_power_from_db = MagicMock(return_value=-13)
        task.get_configured_laser_freq_from_db = MagicMock(return_value=193100)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()

        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_PRE_INIT_CHECK
        task.configure_tx_output_power = MagicMock(return_value=1)
        task.configure_laser_frequency = MagicMock(return_value=1)

        # Case 1: CMIS_STATE_DP_PRE_INIT_CHECK --> DP_DEINIT
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_DEINIT
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.set_datapath_deinit.call_count == 1
        assert mock_xcvr_api.tx_disable_channel.call_count == 1
        assert mock_xcvr_api.set_lpmode.call_count == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_AP_CONF

        # Case 2: DP_DEINIT --> AP Configured
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.set_application.call_count == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_INIT

        # Case 3: AP Configured --> DP_INIT
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.set_datapath_init.call_count == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_TXON

        # Case 4: DP_INIT --> DP_TXON
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert mock_xcvr_api.tx_disable_channel.call_count == 2
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_ACTIVATE

        # Case 5: DP_TXON --> DP_ACTIVATION
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.post_port_active_apsel_to_db = MagicMock()
        states_at_refresh = []
        task.post_port_info_after_power_up_to_db = MagicMock(side_effect=lambda api, lport: states_at_refresh.append(
            common.get_cmis_state_from_state_db(lport, task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id(lport)))))
        task.task_worker()
        assert task.post_port_active_apsel_to_db.call_count == 1
        # The post power up info is refreshed before the port is moved to READY
        assert states_at_refresh == [CMIS_STATE_DP_ACTIVATE]
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_READY

        # Fail test coverage - Module Inserted state failing to reach DP_DEINIT
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet1', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet1', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet1'))) == CMIS_STATE_UNKNOWN

        port_change_event = PortChangeEvent('PortConfigDone', -1, 0, PortChangeEvent.PORT_SET)
        task.on_port_update_event(port_change_event)
        assert task.isPortConfigDone

        port_change_event = PortChangeEvent('Ethernet1', 1, 0, PortChangeEvent.PORT_SET,
                                            {'speed':'400000', 'lanes':'1,2,3,4,5,6,7,8'})
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1
        assert common.get_cmis_state_from_state_db('Ethernet1', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet1'))) == CMIS_STATE_INSERTED

        task.get_host_tx_status = MagicMock(return_value='true')
        task.get_port_admin_status = MagicMock(return_value='up')
        task.get_configured_tx_power_from_db = MagicMock(return_value=-13)
        task.get_configured_laser_freq_from_db = MagicMock(return_value=193100)
        task.configure_tx_output_power = MagicMock(return_value=1)
        task.configure_laser_frequency = MagicMock(return_value=1)

    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=(True)))
    @patch('xcvrd.cmis.cmis_manager_task.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.xcvrd._wrapper_get_sfp_type', MagicMock(return_value='QSFP_DD'))
    @patch('xcvrd.cmis.CmisManagerTask.wait_for_port_config_done', MagicMock())
    @patch('xcvrd.cmis.CmisManagerTask.is_decommission_required', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd_utilities.common.is_cmis_api', MagicMock(return_value=True))
    def test_CmisManagerTask_task_worker_fastboot(self, mock_get_status_sw_tbl):
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.set_datapath_deinit = MagicMock(return_value=True)
        mock_xcvr_api.set_datapath_init = MagicMock(return_value=True)
        mock_xcvr_api.tx_disable_channel = MagicMock(return_value=True)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.set_application = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=True)
        mock_xcvr_api.get_tx_config_power = MagicMock(return_value=0)
        mock_xcvr_api.get_laser_config_freq = MagicMock(return_value=0)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        mock_xcvr_api.get_datapath_tx_turnoff_duration = MagicMock(return_value=500.0)
        mock_xcvr_api.get_datapath_init_duration = MagicMock(return_value=60000.0)
        mock_xcvr_api.get_datapath_tx_turnon_duration = MagicMock(return_value=5000.0)
        mock_xcvr_api.get_module_pwr_up_duration = MagicMock(return_value=70000.0)
        mock_xcvr_api.get_datapath_deinit_duration = MagicMock(return_value=600000.0)
        mock_xcvr_api.get_cmis_rev = MagicMock(return_value='5.0')
        mock_xcvr_api.get_dpinit_pending = MagicMock(return_value={
            'DPInitPending1': True,
            'DPInitPending2': True,
            'DPInitPending3': True,
            'DPInitPending4': True,
            'DPInitPending5': True,
            'DPInitPending6': True,
            'DPInitPending7': True,
            'DPInitPending8': True
        })
        mock_xcvr_api.get_application_advertisement = MagicMock(return_value={
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)',
                'media_lane_count': 4,
                'host_lane_count': 8,
                'host_lane_assignment_options': 1,
                'media_lane_assignment_options': 1
            },
            2: {
                'host_electrical_interface_id': '100GAUI-2 C2M (Annex 135G)',
                'module_media_interface_id': '100G-FR/100GBASE-FR1 (Cl 140)',
                'media_lane_count': 1,
                'host_lane_count': 2,
                'host_lane_assignment_options': 85,
                'media_lane_assignment_options': 15
            }
        })
        mock_xcvr_api.get_module_state = MagicMock(return_value='ModuleReady')
        mock_xcvr_api.get_config_datapath_hostlane_status = MagicMock(return_value={
            'ConfigStatusLane1': 'ConfigSuccess',
            'ConfigStatusLane2': 'ConfigSuccess',
            'ConfigStatusLane3': 'ConfigSuccess',
            'ConfigStatusLane4': 'ConfigSuccess',
            'ConfigStatusLane5': 'ConfigSuccess',
            'ConfigStatusLane6': 'ConfigSuccess',
            'ConfigStatusLane7': 'ConfigSuccess',
            'ConfigStatusLane8': 'ConfigSuccess'
        })
        mock_xcvr_api.get_datapath_state = MagicMock(side_effect=[
            {
                'DP1State': 'DataPathDeactivated',
                'DP2State': 'DataPathDeactivated',
                'DP3State': 'DataPathDeactivated',
                'DP4State': 'DataPathDeactivated',
                'DP5State': 'DataPathDeactivated',
                'DP6State': 'DataPathDeactivated',
                'DP7State': 'DataPathDeactivated',
                'DP8State': 'DataPathDeactivated'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
            {
                'DP1State': 'DataPathActivated',
                'DP2State': 'DataPathActivated',
                'DP3State': 'DataPathActivated',
                'DP4State': 'DataPathActivated',
                'DP5State': 'DataPathActivated',
                'DP6State': 'DataPathActivated',
                'DP7State': 'DataPathActivated',
                'DP8State': 'DataPathActivated'
            }
        ])
        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)


        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_UNKNOWN

        port_change_event = PortChangeEvent('PortConfigDone', -1, 0, PortChangeEvent.PORT_SET)
        task.on_port_update_event(port_change_event)
        assert task.isPortConfigDone

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'speed':'400000', 'lanes':'1,2,3,4,5,6,7,8'})
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_INSERTED

        task.get_host_tx_status = MagicMock(return_value='false')
        task.get_port_admin_status = MagicMock(return_value='up')
        task.get_configured_tx_power_from_db = MagicMock(return_value=-13)
        task.get_configured_laser_freq_from_db = MagicMock(return_value=193100)
        task.configure_tx_output_power = MagicMock(return_value=1)
        task.configure_laser_frequency = MagicMock(return_value=1)
        task.post_port_active_apsel_to_db = MagicMock()

        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()

        assert mock_xcvr_api.tx_disable_channel.call_count == 1
        assert task.post_port_active_apsel_to_db.call_count == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_READY

    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=(False)))
    @patch('xcvrd.cmis.cmis_manager_task.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.xcvrd._wrapper_get_sfp_type', MagicMock(return_value='QSFP_DD'))
    @patch('xcvrd.cmis.CmisManagerTask.wait_for_port_config_done', MagicMock())
    @patch('xcvrd.cmis.CmisManagerTask.is_decommission_required', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd_utilities.common.is_cmis_api', MagicMock(return_value=True))
    def test_CmisManagerTask_task_worker_host_tx_ready_false_to_true(self, mock_get_status_sw_tbl):
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_TABLE)
        mock_xcvr_api = MagicMock()
        dp_deinit_tx_disable_calls = []
        mock_xcvr_api.set_datapath_deinit = MagicMock(
            side_effect=lambda *args, **kwargs: dp_deinit_tx_disable_calls.append('set_datapath_deinit') or True
        )
        mock_xcvr_api.set_datapath_init = MagicMock(return_value=True)
        mock_xcvr_api.tx_disable_channel = MagicMock(
            side_effect=lambda *args, **kwargs: dp_deinit_tx_disable_calls.append('tx_disable_channel') or True
        )
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.set_application = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=True)
        mock_xcvr_api.get_tx_config_power = MagicMock(return_value=0)
        mock_xcvr_api.get_laser_config_freq = MagicMock(return_value=0)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        mock_xcvr_api.get_datapath_tx_turnoff_duration = MagicMock(return_value=500.0)
        mock_xcvr_api.get_datapath_init_duration = MagicMock(return_value=60000.0)
        mock_xcvr_api.get_datapath_tx_turnon_duration = MagicMock(return_value=5000.0)
        mock_xcvr_api.get_module_pwr_up_duration = MagicMock(return_value=70000.0)
        mock_xcvr_api.get_datapath_deinit_duration = MagicMock(return_value=600000.0)
        mock_xcvr_api.get_cmis_rev = MagicMock(return_value='5.0')
        mock_xcvr_api.get_dpinit_pending = MagicMock(return_value={
            'DPInitPending1': True,
            'DPInitPending2': True,
            'DPInitPending3': True,
            'DPInitPending4': True,
            'DPInitPending5': True,
            'DPInitPending6': True,
            'DPInitPending7': True,
            'DPInitPending8': True
        })
        mock_xcvr_api.get_application_advertisement = MagicMock(return_value={
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)',
                'media_lane_count': 4,
                'host_lane_count': 8,
                'host_lane_assignment_options': 1,
                'media_lane_assignment_options': 1
            },
            2: {
                'host_electrical_interface_id': '100GAUI-2 C2M (Annex 135G)',
                'module_media_interface_id': '100G-FR/100GBASE-FR1 (Cl 140)',
                'media_lane_count': 1,
                'host_lane_count': 2,
                'host_lane_assignment_options': 85,
                'media_lane_assignment_options': 15
            }
        })
        mock_xcvr_api.get_module_state = MagicMock(return_value='ModuleReady')
        mock_xcvr_api.get_config_datapath_hostlane_status = MagicMock(return_value={
            'ConfigStatusLane1': 'ConfigSuccess',
            'ConfigStatusLane2': 'ConfigSuccess',
            'ConfigStatusLane3': 'ConfigSuccess',
            'ConfigStatusLane4': 'ConfigSuccess',
            'ConfigStatusLane5': 'ConfigSuccess',
            'ConfigStatusLane6': 'ConfigSuccess',
            'ConfigStatusLane7': 'ConfigSuccess',
            'ConfigStatusLane8': 'ConfigSuccess'
        })
        mock_xcvr_api.get_datapath_state = MagicMock(side_effect=[
            {
                'DP1State': 'DataPathDeactivated',
                'DP2State': 'DataPathDeactivated',
                'DP3State': 'DataPathDeactivated',
                'DP4State': 'DataPathDeactivated',
                'DP5State': 'DataPathDeactivated',
                'DP6State': 'DataPathDeactivated',
                'DP7State': 'DataPathDeactivated',
                'DP8State': 'DataPathDeactivated'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
            {
                'DP1State': 'DataPathActivated',
                'DP2State': 'DataPathActivated',
                'DP3State': 'DataPathActivated',
                'DP4State': 'DataPathActivated',
                'DP5State': 'DataPathActivated',
                'DP6State': 'DataPathActivated',
                'DP7State': 'DataPathActivated',
                'DP8State': 'DataPathActivated'
            },
            {
                'DP1State': 'DataPathActivated',
                'DP2State': 'DataPathActivated',
                'DP3State': 'DataPathActivated',
                'DP4State': 'DataPathActivated',
                'DP5State': 'DataPathActivated',
                'DP6State': 'DataPathActivated',
                'DP7State': 'DataPathActivated',
                'DP8State': 'DataPathActivated'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
            {
                'DP1State': 'DataPathInitialized',
                'DP2State': 'DataPathInitialized',
                'DP3State': 'DataPathInitialized',
                'DP4State': 'DataPathInitialized',
                'DP5State': 'DataPathInitialized',
                'DP6State': 'DataPathInitialized',
                'DP7State': 'DataPathInitialized',
                'DP8State': 'DataPathInitialized'
            },
        ])
        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)


        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: mock_sfp}, stop_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_UNKNOWN

        port_change_event = PortChangeEvent('PortConfigDone', -1, 0, PortChangeEvent.PORT_SET)
        task.on_port_update_event(port_change_event)
        assert task.isPortConfigDone

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                            {'speed':'400000', 'lanes':'1,2,3,4,5,6,7,8'})
        task.on_port_update_event(port_change_event)
        assert len(task.port_dict) == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_INSERTED

        task.get_host_tx_status = MagicMock(return_value='false')
        task.get_port_admin_status = MagicMock(return_value='up')
        task.get_configured_tx_power_from_db = MagicMock(return_value=-13)
        task.get_configured_laser_freq_from_db = MagicMock(return_value=193100)
        task.configure_tx_output_power = MagicMock(return_value=1)
        task.configure_laser_frequency = MagicMock(return_value=1)
        task.post_port_active_apsel_to_db = MagicMock()
        states_at_refresh = []
        task.post_port_info_after_power_up_to_db = MagicMock(side_effect=lambda api, lport: states_at_refresh.append(
            common.get_cmis_state_from_state_db(lport, task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id(lport)))))

        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()

        assert task.post_port_active_apsel_to_db.call_count == 1
        # The post power up info is posted before the port is moved to READY
        assert len(states_at_refresh) == 1 and states_at_refresh[0] != CMIS_STATE_READY
        assert mock_xcvr_api.set_datapath_deinit.call_count == 1
        assert mock_xcvr_api.tx_disable_channel.call_count == 1
        assert dp_deinit_tx_disable_calls == ['set_datapath_deinit', 'tx_disable_channel']
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_READY
        assert task.port_dict['Ethernet0']['forced_tx_disabled'] == True

        task.port_dict['Ethernet0']['host_tx_ready'] = 'true'
        task.force_cmis_reinit('Ethernet0', 0)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_PRE_INIT_CHECK

        # Failure scenario wherein DP state is still DataPathActivated in the first attempt post enabling host_tx_ready
        # This doesn't allow the CMIS state to proceed to DP_DEINIT
        task.is_timer_expired = MagicMock(return_value=(True))
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, False, True])
        task.task_worker()
        assert task.port_dict['Ethernet0']['cmis_retries'] == 1
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_PRE_INIT_CHECK

        # Ensures that CMIS state is set to DP_DEINIT in the second attempt
        mock_sfp = MagicMock()
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=False)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True])
        task.task_worker()

        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_DEINIT
        assert task.port_dict['Ethernet0']['forced_tx_disabled'] == False
        assert task.port_dict['Ethernet0']['cmis_retries'] == 1

    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=(False)))
    @patch('xcvrd.cmis.cmis_manager_task.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.xcvrd._wrapper_get_sfp_type', MagicMock(return_value='QSFP_DD'))
    @patch('xcvrd.cmis.CmisManagerTask.wait_for_port_config_done', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.is_cmis_api', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', MagicMock(return_value=1))
    def test_CmisManagerTask_task_worker_decommission(self, mock_get_status_sw_tbl):
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_TABLE)
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.set_datapath_deinit = MagicMock(return_value=True)
        mock_xcvr_api.set_datapath_init = MagicMock(return_value=True)
        mock_xcvr_api.tx_disable_channel = MagicMock(return_value=True)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.set_application = MagicMock(return_value=True)
        mock_xcvr_api.scs_apply_datapath_init = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=True)
        mock_xcvr_api.get_tx_config_power = MagicMock(return_value=0)
        mock_xcvr_api.get_laser_config_freq = MagicMock(return_value=0)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        mock_xcvr_api.get_datapath_init_duration = MagicMock(return_value=60000.0)
        mock_xcvr_api.get_datapath_deinit_duration = MagicMock(return_value=600000.0)
        mock_xcvr_api.get_module_pwr_up_duration = MagicMock(return_value=70000.0)
        mock_xcvr_api.get_supported_freq_config = MagicMock(return_value=(0xA0, 0, 0, 191300, 196100))
        mock_xcvr_api.get_dpinit_pending = MagicMock(return_value=gen_cmis_dpinit_pending_dict(True))
        mock_xcvr_api.get_cmis_rev = MagicMock(return_value='5.0')
        mock_xcvr_api.get_module_state = MagicMock(return_value='ModuleReady')
        mock_xcvr_api.get_datapath_state = MagicMock(return_value=gen_cmis_dp_state_dict('DataPathDeactivated'))
        mock_xcvr_api.get_config_datapath_hostlane_status = MagicMock(return_value=gen_cmis_config_status_dict('ConfigRejected'))
        mock_xcvr_api.get_active_apsel_hostlane.return_value = gen_cmis_active_app_sel_dict(1)
        mock_xcvr_api.get_application.return_value = 1

        stop_event = threading.Event()
        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)

        port_mapping = PortMapping()

        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {0: mock_sfp}, stop_event)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl
        task.is_decommission_required = MagicMock(side_effect=[True] + [False] * 20)
        task.get_host_tx_status = MagicMock(return_value='true')
        task.get_port_admin_status = MagicMock(return_value='up')
        task.get_configured_tx_power_from_db = MagicMock(return_value=-13)
        task.get_configured_laser_freq_from_db = MagicMock(return_value=193100)
        task.configure_tx_output_power = MagicMock(return_value=1)
        task.configure_laser_frequency = MagicMock(return_value=1)
        task.get_cmis_host_lanes_mask = MagicMock(return_value=1)
        task.get_cmis_media_lanes_mask = MagicMock(return_value=1)
        task.post_port_active_apsel_to_db = MagicMock()
        task.is_timer_expired = MagicMock(return_value=True)

        task.on_port_update_event(PortChangeEvent(
            'Ethernet0', 0, 0, PortChangeEvent.PORT_SET,
            {'speed': '100000', 'lanes': '1,2', 'subport': '1'}
        ))

        for _ in range(3):
            task.task_stopping_event.is_set = MagicMock(side_effect=[False] * 40 + [True])
            task.task_worker()

        assert not task.is_decomm_pending('Ethernet0')
        assert not task.is_decomm_lead_lport('Ethernet0')
        assert not task.is_decomm_failed('Ethernet0')
        cmis_state = common.get_cmis_state_from_state_db(
            'Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))
        )
        # Depending on task loop iteration timing, the state may still be AP_CONF
        # or already transition to FAILED after retries are exhausted.
        assert cmis_state in (CMIS_STATE_AP_CONF, CMIS_STATE_FAILED)

    @patch('xcvrd.xcvrd.XcvrTableHelper.get_status_sw_tbl')
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=(False)))
    @patch('xcvrd.cmis.cmis_manager_task.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.xcvrd._wrapper_get_sfp_type', MagicMock(return_value='QSFP_DD'))
    @patch('xcvrd.cmis.CmisManagerTask.wait_for_port_config_done', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.is_cmis_api', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_application_desired', MagicMock(return_value=1))
    def test_CmisManagerTask_task_worker_decommission_success(self, mock_get_status_sw_tbl):
        mock_get_status_sw_tbl = Table("STATE_DB", TRANSCEIVER_STATUS_TABLE)
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.set_datapath_deinit = MagicMock(return_value=True)
        mock_xcvr_api.set_datapath_init = MagicMock(return_value=True)
        mock_xcvr_api.tx_disable_channel = MagicMock(return_value=True)
        mock_xcvr_api.set_lpmode = MagicMock(return_value=True)
        mock_xcvr_api.set_application = MagicMock(return_value=True)
        mock_xcvr_api.scs_apply_datapath_init = MagicMock(return_value=True)
        mock_xcvr_api.is_flat_memory = MagicMock(return_value=False)
        mock_xcvr_api.is_coherent_module = MagicMock(return_value=True)
        mock_xcvr_api.get_tx_config_power = MagicMock(return_value=0)
        mock_xcvr_api.get_laser_config_freq = MagicMock(return_value=0)
        mock_xcvr_api.get_module_type_abbreviation = MagicMock(return_value='QSFP-DD')
        mock_xcvr_api.get_datapath_init_duration = MagicMock(return_value=60000.0)
        mock_xcvr_api.get_datapath_tx_turnon_duration = MagicMock(return_value=5000.0)
        mock_xcvr_api.get_module_pwr_up_duration = MagicMock(return_value=70000.0)
        mock_xcvr_api.get_datapath_deinit_duration = MagicMock(return_value=600000.0)
        mock_xcvr_api.get_cmis_rev = MagicMock(return_value='5.0')
        mock_xcvr_api.get_supported_freq_config = MagicMock(return_value=(0xA0, 0, 0, 191300, 196100))
        mock_xcvr_api.get_dpinit_pending = MagicMock(return_value=gen_cmis_dpinit_pending_dict(True))
        mock_xcvr_api.get_module_state = MagicMock(return_value='ModuleReady')
        # Module accepts AppSel=0, so the decommission completes successfully
        mock_xcvr_api.get_config_datapath_hostlane_status = MagicMock(return_value=gen_cmis_config_status_dict('ConfigSuccess'))
        mock_xcvr_api.get_datapath_state = MagicMock(return_value=gen_cmis_dp_state_dict('DataPathDeactivated'))
        mock_xcvr_api.get_active_apsel_hostlane.return_value = gen_cmis_active_app_sel_dict(1)
        mock_xcvr_api.get_application.return_value = 1

        stop_event = threading.Event()
        mock_sfp = MagicMock()
        mock_sfp.get_presence = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_xcvr_api)

        task = CmisManagerTask(DEFAULT_NAMESPACE, PortMapping(), {0: mock_sfp}, stop_event)
        task.xcvr_table_helper.get_status_sw_tbl.return_value = mock_get_status_sw_tbl
        task.is_decommission_required = MagicMock(side_effect=[True] * 2 + [False] * 10)
        task.get_host_tx_status = MagicMock(return_value='true')
        task.get_port_admin_status = MagicMock(return_value='up')
        task.get_configured_tx_power_from_db = MagicMock(return_value=-13)
        task.get_configured_laser_freq_from_db = MagicMock(return_value=193100)
        task.configure_tx_output_power = MagicMock(return_value=1)
        task.configure_laser_frequency = MagicMock(return_value=1)
        task.get_cmis_host_lanes_mask = MagicMock(return_value=1)
        task.get_cmis_media_lanes_mask = MagicMock(return_value=1)
        task.post_port_active_apsel_to_db = MagicMock()

        physical_port_idx = 0

        # Insert 1st subport event
        port_change_event = PortChangeEvent('Ethernet0', physical_port_idx, 0, PortChangeEvent.PORT_SET, {'speed': '100000', 'lanes': '1,2', 'subport': '1'})
        task.on_port_update_event(port_change_event)
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_INSERTED

        # 1st subport (as the lead) starting decommission state machine
        task.task_stopping_event.is_set = MagicMock(side_effect=[False] * 2 + [True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_DEINIT
        assert task.is_decomm_lead_lport('Ethernet0')

        # Insert 2nd subport event
        port_change_event = PortChangeEvent('Ethernet2', physical_port_idx, 0, PortChangeEvent.PORT_SET, {'speed': '100000', 'lanes': '3,4', 'subport': '2'})
        task.on_port_update_event(port_change_event)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False] * 3 + [True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_AP_CONF
        # 2nd subport should not start decommission state machine as 1st subport already started decommission for the entire physical port
        assert common.get_cmis_state_from_state_db('Ethernet2', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet2'))) == CMIS_STATE_INSERTED
        assert task.is_decomm_pending('Ethernet0')
        assert not task.is_decomm_failed('Ethernet0')

        task.task_stopping_event.is_set = MagicMock(side_effect=[False] * 3 + [True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_DP_INIT
        # 2nd subport is waiting for decommission to complete
        assert common.get_cmis_state_from_state_db('Ethernet2', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet2'))) == CMIS_STATE_INSERTED
        assert task.is_decomm_lead_lport('Ethernet0')

        # 'ConfigSuccess' in DP_INIT: decommission is done, lead subport restarts the normal CMIS state machine
        task.task_stopping_event.is_set = MagicMock(side_effect=[False] * 3 + [True])
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_INSERTED
        # 2nd subport is unblocked from decommission and continue on normal state machine
        assert common.get_cmis_state_from_state_db('Ethernet2', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet2'))) == CMIS_STATE_DP_PRE_INIT_CHECK
        assert not task.is_decomm_lead_lport('Ethernet0')
        assert not task.is_decomm_failed('Ethernet0')
        assert not task.is_decomm_pending('Ethernet0')

        # Eventually both subports should reach ready state
        task.task_stopping_event.is_set = MagicMock(side_effect=[False] * 30 + [True] * 2)
        task.task_worker()
        mock_xcvr_api.get_datapath_state = MagicMock(return_value=gen_cmis_dp_state_dict('DataPathInitialized'))
        task.task_stopping_event.is_set = MagicMock(side_effect=[False] * 10 + [True] * 2)
        task.task_worker()
        mock_xcvr_api.get_datapath_state = MagicMock(return_value=gen_cmis_dp_state_dict('DataPathActivated'))
        task.task_stopping_event.is_set = MagicMock(side_effect=[False] * 10 + [True] * 2)
        task.task_worker()
        assert common.get_cmis_state_from_state_db('Ethernet0', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet0'))) == CMIS_STATE_READY
        assert common.get_cmis_state_from_state_db('Ethernet2', task.xcvr_table_helper.get_status_sw_tbl(task.get_asic_id('Ethernet2'))) == CMIS_STATE_READY

    @pytest.mark.parametrize("lport, expected_dom_polling", [
        ('Ethernet0', 'disabled'),
        ('Ethernet4', 'disabled'),
        ('Ethernet8', 'disabled'),
        ('Ethernet12', 'disabled'),
        ('Ethernet16', 'enabled'),
        ('Ethernet20', 'enabled')
    ])
    def test_DomInfoUpdateTask_get_dom_polling_from_config_db(self, lport, expected_dom_polling):
        # Define the mock_get function inside the test function
        def mock_get(key):
            if key in ['Ethernet4', 'Ethernet8', 'Ethernet12', 'Ethernet16']:
                return (True, [('dom_polling', 'enabled')])
            elif key == 'Ethernet0':
                return (True, [('dom_polling', 'disabled')])
            else:
                return None

        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet4', 1, 0, PortChangeEvent.PORT_ADD))
        task.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet12', 1, 0, PortChangeEvent.PORT_ADD))
        task.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet8', 1, 0, PortChangeEvent.PORT_ADD))
        task.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        task.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet16', 2, 0, PortChangeEvent.PORT_ADD))
        cfg_port_tbl = MagicMock()
        cfg_port_tbl.get = MagicMock(side_effect=mock_get)
        task.xcvr_table_helper.get_cfg_port_tbl = MagicMock(return_value=cfg_port_tbl)

        assert task.get_dom_polling_from_config_db(lport) == expected_dom_polling

    @pytest.mark.parametrize("skip_cmis_manager, is_asic_index_none, mock_cmis_state, expected_result", [
        (True, False, None, False),
        (False, False, CMIS_STATE_INSERTED, True),
        (False, False, CMIS_STATE_READY, False),
        (False, False, CMIS_STATE_UNKNOWN, True),
        (False, True, None, False),
    ])
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_state_from_state_db')
    def test_DomInfoUpdateTask_is_port_in_cmis_initialization_process(self, mock_get_cmis_state_from_state_db, skip_cmis_manager, is_asic_index_none, mock_cmis_state, expected_result):
        port_mapping = PortMapping()
        lport = 'Ethernet0'
        port_change_event = PortChangeEvent(lport, 1, 0, PortChangeEvent.PORT_ADD)
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, skip_cmis_manager)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.on_port_config_change(port_change_event)
        mock_get_cmis_state_from_state_db.return_value = mock_cmis_state
        if is_asic_index_none:
            lport='INVALID_PORT'
        assert task.is_port_in_cmis_initialization_process(lport) == expected_result

    @pytest.mark.parametrize("skip_cmis_manager, query_lport, cmis_states, expected_result", [
        (False, 'Ethernet0', {'Ethernet0': CMIS_STATE_READY, 'Ethernet1': CMIS_STATE_READY, 'Ethernet2': CMIS_STATE_DP_INIT, 'Ethernet3': CMIS_STATE_READY}, True),
        (False, 'Ethernet0', {'Ethernet0': CMIS_STATE_READY, 'Ethernet1': CMIS_STATE_READY, 'Ethernet2': CMIS_STATE_READY, 'Ethernet3': CMIS_STATE_UNKNOWN}, True),
        (False, 'Ethernet2', {'Ethernet0': CMIS_STATE_DP_TXON, 'Ethernet1': CMIS_STATE_READY, 'Ethernet2': CMIS_STATE_READY, 'Ethernet3': CMIS_STATE_READY}, True),
        (False, 'Ethernet0', {'Ethernet0': CMIS_STATE_READY, 'Ethernet1': CMIS_STATE_READY, 'Ethernet2': CMIS_STATE_FAILED, 'Ethernet3': CMIS_STATE_REMOVED}, False),
        (True, 'Ethernet0', {'Ethernet0': CMIS_STATE_READY, 'Ethernet1': CMIS_STATE_DP_INIT, 'Ethernet2': CMIS_STATE_READY, 'Ethernet3': CMIS_STATE_READY}, False),
    ])
    @patch('xcvrd.xcvrd_utilities.common.get_cmis_state_from_state_db')
    def test_DomInfoUpdateTask_is_port_in_cmis_initialization_process_breakout(
        self, mock_get_cmis_state_from_state_db, skip_cmis_manager, query_lport, cmis_states, expected_result
    ):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, skip_cmis_manager)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        for lport in ['Ethernet0', 'Ethernet1', 'Ethernet2', 'Ethernet3']:
            task.on_port_config_change(PortChangeEvent(lport, 1, 0, PortChangeEvent.PORT_ADD))
        mock_get_cmis_state_from_state_db.side_effect = lambda lport, tbl: cmis_states[lport]
        assert task.is_port_in_cmis_initialization_process(query_lport) == expected_result

    def test_beautify_dom_info_dict(self):
        dom_info_dict = {
            'temperature': '0C',
            'eSNR' : 1.1,
        }
        expected_dom_info_dict = {
            'temperature': '0',
            'eSNR' : '1.1',
        }
        mock_sfp_obj_dict = MagicMock()
        port_mapping = PortMapping()
        xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        stop_event = threading.Event()
        mock_logger = MagicMock()
        dom_db_utils = DOMDBUtils(mock_sfp_obj_dict, port_mapping, xcvr_table_helper, stop_event, mock_logger)

        dom_db_utils._beautify_dom_info_dict(dom_info_dict)
        assert dom_info_dict == expected_dom_info_dict

        # Ensure that the method handles None input gracefully and logs a warning
        dom_db_utils._beautify_dom_info_dict(None)
        mock_logger.log_warning.assert_called_once_with("DOM info dict is None while beautifying")

    def test_beautify_info_dict(self):
        dom_info_dict = {
            'eSNR' : 1.1,
        }
        expected_dom_info_dict = {
            'eSNR' : '1.1',
        }
        mock_sfp_obj_dict = MagicMock()
        port_mapping = PortMapping()
        stop_event = threading.Event()
        db_utils = DBUtils(mock_sfp_obj_dict, port_mapping, stop_event, helper_logger)

        db_utils.beautify_info_dict(dom_info_dict)
        assert dom_info_dict == expected_dom_info_dict

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.sfp_status_helper.detect_port_in_error_status')
    @patch('time.sleep', MagicMock())
    def test_DomThermalInfoUpdateTask_task_worker(self, mock_detect_error):
        poll_interval = 10
        port_mapping = PortMapping()
        port_mapping.physical_to_logical = {
            1: ['Ethernet0'],
            2: ['Ethernet4'],
            3: ['Ethernet8'],
        }
        port_mapping.logical_to_asic = {
            'Ethernet0': 0,
            'Ethernet4': 0,
            'Ethernet8': None,
        }
        dom_monitoring_disabled = {
            'Ethernet0': False,
            'Ethernet4': True,
            'Ethernet8': False,
        }
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        task = DomThermalInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, poll_interval)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, False, False, False, True])
        mock_detect_error.return_value = False
        task.is_port_dom_monitoring_disabled = lambda p: dom_monitoring_disabled[p]
        task.task_worker()

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.sfp_status_helper.detect_port_in_error_status')
    def test_DomThermalInfoUpdateTask_skips_port_in_error_status(self, mock_detect_error):
        port_mapping = PortMapping()
        port_mapping.physical_to_logical = {1: ['Ethernet0'], 2: ['Ethernet4']}
        port_mapping.logical_to_asic = {'Ethernet0': 0, 'Ethernet4': 0}
        task = DomThermalInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock(), 2: MagicMock()}, threading.Event(), 10)
        task.is_port_dom_monitoring_disabled = MagicMock(return_value=False)
        task.dom_db_utils = MagicMock()
        mock_detect_error.side_effect = lambda port, tbl: port == 'Ethernet0'
        task.collect_and_publish_temperature_data()
        task.dom_db_utils.post_port_dom_temperature_info_to_db.assert_called_once_with('Ethernet4')

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.del_port_sfp_dom_info_from_db')
    def test_DomInfoUpdateTask_handle_port_change_event(self, mock_del_port_sfp_dom_info_from_db):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        task.on_port_config_change(port_change_event)
        assert task.port_mapping.logical_port_list.count('Ethernet0')
        assert task.port_mapping.get_asic_id_for_logical_port('Ethernet0') == 0
        assert task.port_mapping.get_physical_to_logical(1) == ['Ethernet0']
        assert task.port_mapping.get_logical_to_physical('Ethernet0') == [1]
        assert mock_del_port_sfp_dom_info_from_db.call_count == 0

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_REMOVE)
        task.on_port_config_change(port_change_event)
        assert not task.port_mapping.logical_port_list
        assert not task.port_mapping.logical_to_physical
        assert not task.port_mapping.physical_to_logical
        assert not task.port_mapping.logical_to_asic
        assert mock_del_port_sfp_dom_info_from_db.call_count == 1

    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    def test_DomInfoUpdateTask_task_run_stop(self):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        task.task_stopping_event.is_set = MagicMock(return_value=True)
        task.start()
        task.join()
        assert not task.is_alive()

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.xcvrd_utilities.sfp_status_helper.detect_port_in_error_status')
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_sfp_firmware_info_to_db')
    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('swsscommon.swsscommon.SubscriberStateTable')
    @patch('swsscommon.swsscommon.Select.select')
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_pm_info_to_db')
    def test_DomInfoUpdateTask_task_worker(self, mock_post_pm_info,
                                           mock_select, mock_sub_table,
                                           mock_post_firmware_info, mock_detect_error):
        mock_selectable = MagicMock()
        mock_selectable.pop = MagicMock(
            side_effect=[('Ethernet0', swsscommon.SET_COMMAND, (('index', '1'), )), (None, None, None), (None, None, None), (None, None, None)])
        mock_select.return_value = (swsscommon.Select.OBJECT, mock_selectable)
        mock_sub_table.return_value = mock_selectable

        port_mapping = PortMapping()
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 0)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, False, False, False, False, False, True])
        task.get_dom_polling_from_config_db = MagicMock(return_value='enabled')
        task.is_port_in_cmis_terminal_state = MagicMock(return_value=False)
        mock_detect_error.return_value = True
        task.dom_db_utils = MagicMock()
        task.dom_db_utils.post_port_dom_sensor_info_to_db = MagicMock()
        task.dom_db_utils.post_port_dom_flags_to_db.return_value = MagicMock()
        task.status_db_utils = MagicMock()
        task.status_db_utils.post_port_transceiver_hw_status_to_db = MagicMock()
        task.status_db_utils.post_port_transceiver_hw_status_flags_to_db = MagicMock()
        task.vdm_utils.is_transceiver_vdm_supported = MagicMock(return_value=True)
        task.xcvrd_utils.is_transceiver_lpmode_on = MagicMock(return_value=False)
        task.vdm_db_utils = MagicMock()
        task.task_worker()
        assert task.port_mapping.logical_port_list.count('Ethernet0')
        assert task.port_mapping.get_asic_id_for_logical_port('Ethernet0') == 0
        assert task.port_mapping.get_physical_to_logical(1) == ['Ethernet0']
        assert task.port_mapping.get_logical_to_physical('Ethernet0') == [1]
        assert mock_post_firmware_info.call_count == 0
        assert task.dom_db_utils.post_port_dom_sensor_info_to_db.call_count == 0
        assert task.dom_db_utils.post_port_dom_flags_to_db.call_count == 0
        assert task.status_db_utils.post_port_transceiver_hw_status_to_db.call_count == 0
        assert task.status_db_utils.post_port_transceiver_hw_status_flags_to_db.call_count == 0
        assert task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 0
        assert task.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 0
        assert mock_post_pm_info.call_count == 0
        mock_detect_error.return_value = False
        mock_select.return_value = (swsscommon.Select.TIMEOUT, None)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, False, False, False, False, False, True])
        task.port_mapping.physical_to_logical = {1: ['Ethernet0']}
        task.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        task.get_dom_polling_from_config_db = MagicMock(side_effect=('disabled', 'enabled'))
        task.task_worker()
        assert mock_post_firmware_info.call_count == 1
        assert task.dom_db_utils.post_port_dom_sensor_info_to_db.call_count == 1
        assert task.dom_db_utils.post_port_dom_flags_to_db.call_count == 1
        assert task.status_db_utils.post_port_transceiver_hw_status_to_db.call_count == 1
        assert task.status_db_utils.post_port_transceiver_hw_status_flags_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1
        assert mock_post_pm_info.call_count == 1

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.sfp_status_helper.detect_port_in_error_status', MagicMock(return_value=False))
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_sfp_firmware_info_to_db', MagicMock(return_value=True))
    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_pm_info_to_db')
    def test_DomInfoUpdateTask_task_worker_vdm_failure(self, mock_post_pm_info):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 0)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, True])
        task.port_mapping.logical_port_list = ['Ethernet0']
        task.port_mapping.physical_to_logical = {1: ['Ethernet0']}
        task.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        task.get_dom_polling_from_config_db = MagicMock(return_value='enabled')
        task.is_port_in_cmis_terminal_state = MagicMock(return_value=False)
        task.dom_db_utils = MagicMock()
        task.dom_db_utils.post_port_dom_sensor_info_to_db = MagicMock()
        task.dom_db_utils.post_port_dom_flags_to_db.return_value = MagicMock()
        task.status_db_utils = MagicMock()
        task.status_db_utils.post_port_transceiver_hw_status_to_db = MagicMock()
        task.status_db_utils.post_port_transceiver_hw_status_flags_to_db = MagicMock()
        task.vdm_utils.is_transceiver_vdm_supported = MagicMock(return_value=True)
        task.vdm_utils.is_vdm_statistic_supported = MagicMock(return_value=True)
        task.vdm_utils.get_vdm_real_values_basic = MagicMock(return_value={'basic_key': 'basic_value'})
        task.vdm_utils.get_vdm_real_values_statistic = MagicMock(return_value={'stat_key': 'stat_value'})
        task.vdm_utils._freeze_vdm_stats_and_confirm = MagicMock(return_value=False)
        task.vdm_utils._unfreeze_vdm_stats_and_confirm = MagicMock(return_value=True)
        task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db = MagicMock()
        task.vdm_db_utils.post_port_vdm_flags_to_db = MagicMock()
        task.xcvrd_utils.is_transceiver_lpmode_on = MagicMock(return_value=False)
        task.task_worker()
        # Freeze failed, so unfreeze is still called (context manager), no statistic values or PM captured.
        # But step (b) basic values and step (c) flags still run (no continue on freeze failure).
        assert task.vdm_utils._unfreeze_vdm_stats_and_confirm.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1
        assert mock_post_pm_info.call_count == 0

        # clear the call count
        task.vdm_utils._freeze_vdm_stats_and_confirm.reset_mock()
        task.vdm_utils._unfreeze_vdm_stats_and_confirm.reset_mock()
        task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.reset_mock()
        task.vdm_db_utils.post_port_vdm_flags_to_db.reset_mock()
        mock_post_pm_info.reset_mock()

        # Test the case where the VDM stats are successfully frozen but the VDM stats are not successfully unfrozen
        task.vdm_utils._freeze_vdm_stats_and_confirm.return_value = True
        task.vdm_utils._unfreeze_vdm_stats_and_confirm.return_value = False
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, True])
        task.task_worker()
        assert task.vdm_utils._freeze_vdm_stats_and_confirm.call_count == 1
        assert task.vdm_utils._unfreeze_vdm_stats_and_confirm.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1
        assert mock_post_pm_info.call_count == 1

        # clear the call count
        task.vdm_utils._freeze_vdm_stats_and_confirm.reset_mock()
        task.vdm_utils._unfreeze_vdm_stats_and_confirm.reset_mock()
        task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.reset_mock()
        task.vdm_db_utils.post_port_vdm_flags_to_db.reset_mock()
        mock_post_pm_info.reset_mock()

        # post_port_vdm_real_values_from_dict_to_db raises an exception in step (b).
        # Step (c) COR flags still run (no continue), and PM already ran in step (a).
        task.vdm_utils._unfreeze_vdm_stats_and_confirm.return_value = True
        task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.side_effect = TypeError
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, True])
        task.task_worker()
        assert task.vdm_utils._freeze_vdm_stats_and_confirm.call_count == 1
        assert task.vdm_utils._unfreeze_vdm_stats_and_confirm.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1
        assert mock_post_pm_info.call_count == 1

    @patch('xcvrd.dom.dom_mgr.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.sfp_status_helper.detect_port_in_error_status', MagicMock(return_value=False))
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_sfp_firmware_info_to_db', MagicMock(return_value=True))
    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_pm_info_to_db')
    def test_DomInfoUpdateTask_task_worker_stop_event_during_port_update_wait(self, mock_post_pm_info):
        """
        This test simulates the scenario where task_stopping_event is set
        while waiting for periodic DB update (during check_port_update loop)
        """
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        task.xcvr_table_helper = MagicMock()

        # Set dom_update_interval to a large value so periodic update is not triggered
        # This ensures we stay in the inner while loop
        task.dom_update_interval = 1000

        # Mock check_port_update to track if it's called
        check_port_update_call_count = [0]
        original_check_port_update = task.check_port_update

        def mock_check_port_update(port_change_observer, timeout):
            check_port_update_call_count[0] += 1
            # Don't actually call the original to avoid complexity
            pass

        task.check_port_update = mock_check_port_update

        # Mock log_notice to verify the specific log message is generated
        log_messages = []
        original_log_notice = task.log_notice

        def mock_log_notice(message):
            log_messages.append(message)
            original_log_notice(message)

        task.log_notice = mock_log_notice

        # Set up task_stopping_event to be set after check_port_update is called once
        # First False: outer loop check
        # Second False: inner loop check for stopping_event_set
        # Third True: inner loop check after check_port_update (breaks inner loop)
        # Fourth True: post-inner-loop outer check (breaks outer loop)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, True, True])

        task.port_mapping.logical_port_list = ['Ethernet0']
        task.port_mapping.physical_to_logical = {1: ['Ethernet0']}
        task.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        task.get_dom_polling_from_config_db = MagicMock(return_value='enabled')
        task.is_port_in_cmis_terminal_state = MagicMock(return_value=False)

        # Run task_worker
        task.task_worker()

        # Verify that check_port_update was called
        assert check_port_update_call_count[0] >= 1, "check_port_update should have been called at least once"

        # Verify that the specific log message was generated
        assert any("Stop event generated during DOM monitoring loop while checking port update" in msg for msg in log_messages), \
            "Expected log message about stop event during port update check was not found"

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.sfp_status_helper.detect_port_in_error_status', MagicMock(return_value=False))
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_sfp_firmware_info_to_db', MagicMock(return_value=True))
    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortChangeObserver', MagicMock(handle_port_update_event=MagicMock()))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_pm_info_to_db')
    def test_DomInfoUpdateTask_task_worker_vdm_freeze_conditions(self, mock_post_pm_info):
        """Test various need_freeze condition combinations"""
        port_mapping = PortMapping()
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()

        # Test Case 1: Basic-only VDM module (no statistics, not coherent)
        # Expected: Skip freeze, only basic + flags, no PM
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 0)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, True])
        task.port_mapping.logical_port_list = ['Ethernet0']
        task.port_mapping.physical_to_logical = {1: ['Ethernet0']}
        task.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        task.get_dom_polling_from_config_db = MagicMock(return_value='enabled')
        task.is_port_in_cmis_terminal_state = MagicMock(return_value=False)
        task.dom_db_utils = MagicMock()
        task.status_db_utils = MagicMock()
        task.vdm_utils.is_transceiver_vdm_supported = MagicMock(return_value=True)
        task.vdm_utils.is_vdm_statistic_supported = MagicMock(return_value=False)
        task.vdm_utils.get_vdm_real_values_basic = MagicMock(return_value={'basic_key': 'basic_value'})
        task.vdm_db_utils = MagicMock()
        task.xcvrd_utils.is_transceiver_lpmode_on = MagicMock(return_value=False)

        task.task_worker()

        # Verify: No freeze, no PM, but basic values + flags posted
        assert task.vdm_utils.get_vdm_real_values_basic.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1
        assert mock_post_pm_info.call_count == 0

        # Test Case 2: Module in LPMODE (statistics supported but lpmode=True)
        # Expected: Skip freeze, only basic + flags, no PM
        mock_post_pm_info.reset_mock()
        task2 = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 0)
        task2.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task2.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, True])
        task2.port_mapping.logical_port_list = ['Ethernet0']
        task2.port_mapping.physical_to_logical = {1: ['Ethernet0']}
        task2.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        task2.get_dom_polling_from_config_db = MagicMock(return_value='enabled')
        task2.is_port_in_cmis_terminal_state = MagicMock(return_value=False)
        task2.dom_db_utils = MagicMock()
        task2.status_db_utils = MagicMock()
        task2.vdm_utils.is_transceiver_vdm_supported = MagicMock(return_value=True)
        task2.vdm_utils.is_vdm_statistic_supported = MagicMock(return_value=True)
        task2.vdm_utils.get_vdm_real_values_basic = MagicMock(return_value={'basic_key': 'basic_value'})
        task2.vdm_db_utils = MagicMock()
        task2.xcvrd_utils.is_transceiver_lpmode_on = MagicMock(return_value=True)

        task2.task_worker()

        # Verify: No freeze due to lpmode, only basic values + flags posted
        assert task2.vdm_utils.get_vdm_real_values_basic.call_count == 1
        assert task2.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 1
        assert task2.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1
        assert mock_post_pm_info.call_count == 0

        # Test Case 3: VDM supported but no statistic support
        # Expected: No freeze, only basic + flags, no PM
        mock_post_pm_info.reset_mock()
        task3 = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 0)
        task3.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task3.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, True])
        task3.port_mapping.logical_port_list = ['Ethernet0']
        task3.port_mapping.physical_to_logical = {1: ['Ethernet0']}
        task3.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        task3.get_dom_polling_from_config_db = MagicMock(return_value='enabled')
        task3.is_port_in_cmis_terminal_state = MagicMock(return_value=False)
        task3.dom_db_utils = MagicMock()
        task3.status_db_utils = MagicMock()
        task3.vdm_utils.is_transceiver_vdm_supported = MagicMock(return_value=True)
        task3.vdm_utils.is_vdm_statistic_supported = MagicMock(return_value=False)
        task3.vdm_utils.get_vdm_real_values_basic = MagicMock(return_value={'basic_key': 'basic_value'})
        task3.vdm_db_utils = MagicMock()
        task3.xcvrd_utils.is_transceiver_lpmode_on = MagicMock(return_value=False)

        task3.task_worker()

        # Verify: No freeze (no statistics support), only basic + flags
        assert task3.vdm_utils.get_vdm_real_values_basic.call_count == 1
        assert task3.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 1
        assert task3.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1
        assert mock_post_pm_info.call_count == 0

        # Case 4: Module supports both VDM statistics AND is a coherent module
        # Expected: Freeze happens, both basic and statistic values are captured, and PM info is captured
        task4 = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 0)
        task4.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task4.task_stopping_event.is_set = MagicMock(side_effect=[False, False, False, True])
        task4.port_mapping.logical_port_list = ['Ethernet0']
        task4.port_mapping.physical_to_logical = {1: ['Ethernet0']}
        task4.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        task4.get_dom_polling_from_config_db = MagicMock(return_value='enabled')
        task4.is_port_in_cmis_terminal_state = MagicMock(return_value=False)
        task4.dom_db_utils = MagicMock()
        task4.status_db_utils = MagicMock()
        task4.vdm_utils.is_transceiver_vdm_supported = MagicMock(return_value=True)
        task4.vdm_utils.is_vdm_statistic_supported = MagicMock(return_value=True)
        task4.vdm_utils.get_vdm_real_values_basic = MagicMock(return_value={'basic_key': 'basic_value'})
        task4.vdm_utils.get_vdm_real_values_statistic = MagicMock(return_value={'stat_key': 'stat_value'})
        task4.vdm_utils._freeze_vdm_stats_and_confirm = MagicMock(return_value=True)
        task4.vdm_utils._unfreeze_vdm_stats_and_confirm = MagicMock(return_value=True)
        task4.vdm_db_utils = MagicMock()
        task4.xcvrd_utils.is_transceiver_lpmode_on = MagicMock(return_value=False)
        task4.task_worker()
        # Verify: Freeze happened, both basic and statistic values captured, and PM called
        assert task4.vdm_utils._freeze_vdm_stats_and_confirm.call_count == 1
        assert task4.vdm_utils._unfreeze_vdm_stats_and_confirm.call_count == 1
        assert task4.vdm_utils.get_vdm_real_values_basic.call_count == 1
        assert task4.vdm_utils.get_vdm_real_values_statistic.call_count == 1
        assert task4.vdm_db_utils.post_port_vdm_real_values_from_dict_to_db.call_count == 1
        assert task4.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1
        # PM should have been captured only for Case 4 (statistics supported)
        assert mock_post_pm_info.call_count == 1

    @pytest.mark.parametrize(
        "physical_port, logical_port_list, asic_index, transceiver_presence, port_in_error_status, vdm_supported, expected_logs",
        [
            # Case 1: Valid port, all updates succeed
            (1, ["Ethernet0"], 0, True, False, True, []),

            # Case 2: Invalid physical port (logical_port_list is None)
            (2, None, None, False, False, False, ["No logical ports found for physical port index 2"]),

            # Case 3: Invalid ASIC index
            (3, ["Ethernet1"], None, False, False, False, ["Got invalid asic index for Ethernet1, ignored"]),

            # Case 4: Port in error status
            (4, ["Ethernet2"], 1, True, True, False, []),

            # Case 5: Transceiver not present
            (5, ["Ethernet3"], 1, False, False, False, []),

            # Case 6: VDM not supported
            (6, ["Ethernet4"], 1, True, False, False, []),
        ],
    )
    def test_update_port_db_diagnostics_on_link_change(
        self,
        physical_port,
        logical_port_list,
        asic_index,
        transceiver_presence,
        port_in_error_status,
        vdm_supported,
        expected_logs,
    ):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = {physical_port: MagicMock()}
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)

        # Mock dependencies
        task.task_stopping_event.is_set = MagicMock(return_value=False)
        task.port_mapping.get_physical_to_logical = MagicMock(return_value=logical_port_list)
        task.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=asic_index)
        task.is_port_dom_monitoring_disabled = MagicMock(return_value=False)
        task.vdm_utils.is_transceiver_vdm_supported = MagicMock(return_value=vdm_supported)
        task.xcvr_table_helper.get_status_sw_tbl = MagicMock()
        task.dom_db_utils.post_port_dom_flags_to_db = MagicMock()
        task.status_db_utils.post_port_transceiver_hw_status_flags_to_db = MagicMock()
        task.vdm_db_utils.post_port_vdm_flags_to_db = MagicMock()
        task.log_warning = MagicMock()

        # Mock sfp_status_helper and presence
        with patch("xcvrd.xcvrd_utilities.sfp_status_helper.detect_port_in_error_status", return_value=port_in_error_status), \
             patch("xcvrd.xcvrd_utilities.common._wrapper_get_presence", return_value=transceiver_presence):
            # Call the function
            task.update_port_db_diagnostics_on_link_change(physical_port)

        # Verify logs
        for log in expected_logs:
            task.log_warning.assert_any_call(log)

        # Verify function calls
        if asic_index and transceiver_presence and logical_port_list and not port_in_error_status:
            assert task.dom_db_utils.post_port_dom_flags_to_db.call_count == 1
            assert task.status_db_utils.post_port_transceiver_hw_status_flags_to_db.call_count == 1
            if vdm_supported:
                assert task.vdm_db_utils.post_port_vdm_flags_to_db.call_count == 1

    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd.XcvrTableHelper')
    @patch('xcvrd.xcvrd_utilities.common.del_port_sfp_dom_info_from_db')
    def test_SfpStateUpdateTask_handle_port_change_event(self, mock_del_port_sfp_dom_info_from_db, mock_table_helper):
        mock_table = MagicMock()
        mock_table.get = MagicMock(return_value=(False, None))
        mock_table_helper.get_status_tbl = MagicMock(return_value=mock_table)
        mock_table_helper.get_int_tbl = MagicMock(return_value=mock_table)
        mock_table_helper.get_dom_tbl = MagicMock(return_value=mock_table)
        mock_table_helper.get_dom_threshold_tbl = MagicMock(return_value=mock_table)
        mock_table_helper.get_state_port_tbl = MagicMock(return_value=mock_table)
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        port_mapping = PortMapping()
        mock_sfp_obj_dict = {1: MagicMock()}
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_tbl = mock_table_helper.get_status_tbl
        task.xcvr_table_helper.get_intf_tbl = mock_table_helper.get_intf_tbl
        task.xcvr_table_helper.get_dom_tbl = mock_table_helper.get_dom_tbl
        task.xcvr_table_helper.get_state_port_tbl = mock_table_helper.get_state_port_tbl
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        wait_time = 5
        while wait_time > 0:
            task.on_port_config_change(port_change_event)
            if task.port_mapping.logical_port_list:
                break
            wait_time -= 1
            time.sleep(1)
        assert task.port_mapping.logical_port_list.count('Ethernet0')
        assert task.port_mapping.get_asic_id_for_logical_port('Ethernet0') == 0
        assert task.port_mapping.get_physical_to_logical(1) == ['Ethernet0']
        assert task.port_mapping.get_logical_to_physical('Ethernet0') == [1]
        assert mock_del_port_sfp_dom_info_from_db.call_count == 0

        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_REMOVE)
        wait_time = 5
        while wait_time > 0:
            task.on_port_config_change(port_change_event)
            if not task.port_mapping.logical_port_list:
                break
            wait_time -= 1
            time.sleep(1)
        assert not task.port_mapping.logical_port_list
        assert not task.port_mapping.logical_to_physical
        assert not task.port_mapping.physical_to_logical
        assert not task.port_mapping.logical_to_asic
        assert mock_del_port_sfp_dom_info_from_db.call_count == 1

    def test_SfpStateUpdateTask_task_run_stop(self):
        def poll_forever(*args, **kwargs):
            while True:
                time.sleep(1)
        # Redefine the SfpStateUpdateTask.init function to poll forever so that the task can be stopped by
        # raising an exception in between. Also, XcvrTableHelper is the first function to be called after
        # starting the task, so having the patch here will avoid the task crashing unexpectedly
        # at a different location.
        with patch('xcvrd.xcvrd.SfpStateUpdateTask.init', new=poll_forever):
            port_mapping = PortMapping()
            mock_sfp_obj_dict = MagicMock()
            stop_event = threading.Event()
            sfp_error_event = threading.Event()
            task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
            task.start()
            assert wait_until(5, 1, task.is_alive)
            task.raise_exception()
            task.join()
            assert wait_until(5, 1, lambda: task.is_alive() is False)

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.post_port_info_to_db')
    @patch('xcvrd.xcvrd.XcvrTableHelper.get_cfg_port_tbl', MagicMock())
    def test_SfpStateUpdateTask_retry_eeprom_reading(self, mock_post_sfp_info):
        mock_table = MagicMock()
        mock_table.get = MagicMock(return_value=(False, None))

        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_intf_tbl = MagicMock(return_value=mock_table)
        task.xcvr_table_helper.get_dom_threshold_tbl = MagicMock(return_value=mock_table)
        task.xcvr_table_helper.get_app_port_tbl = MagicMock(return_value=mock_table)
        task.xcvr_table_helper.get_status_tbl = MagicMock(return_value=mock_table)
        task.xcvr_table_helper.get_firmware_info_tbl = MagicMock(return_value=mock_table)
        task.retry_eeprom_reading()
        assert mock_post_sfp_info.call_count == 0

        task.retry_eeprom_set.add('Ethernet0')
        task.last_retry_eeprom_time = time.time()
        task.retry_eeprom_reading()
        assert mock_post_sfp_info.call_count == 0

        task.last_retry_eeprom_time = 0
        mock_post_sfp_info.return_value = SFP_EEPROM_NOT_READY
        task.retry_eeprom_reading()
        assert 'Ethernet0' in task.retry_eeprom_set

        task.last_retry_eeprom_time = 0
        mock_post_sfp_info.return_value = None
        task.retry_eeprom_reading()
        assert 'Ethernet0' not in task.retry_eeprom_set

    def test_SfpStateUpdateTask_mapping_event_from_change_event(self):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        port_dict = {}
        assert task._mapping_event_from_change_event(False, port_dict) == SYSTEM_FAIL
        assert port_dict[EVENT_ON_ALL_SFP] == SYSTEM_FAIL

        port_dict = {EVENT_ON_ALL_SFP: SYSTEM_FAIL}
        assert task._mapping_event_from_change_event(False, port_dict) == SYSTEM_FAIL

        port_dict = {}
        assert task._mapping_event_from_change_event(True, port_dict) == SYSTEM_BECOME_READY
        assert port_dict[EVENT_ON_ALL_SFP] == SYSTEM_BECOME_READY

        port_dict = {1, SFP_STATUS_INSERTED}
        assert task._mapping_event_from_change_event(True, port_dict) == NORMAL_EVENT

    @patch('xcvrd.xcvrd_utilities.common.get_namespace_from_asic_id', MagicMock(return_value='asic2'))
    @patch('xcvrd.xcvrd_utilities.common.is_syncd_warm_restore_complete', MagicMock(return_value=False))
    @patch('xcvrd.xcvrd_utilities.common.is_fast_reboot_enabled', MagicMock(return_value=True))
    def test_SfpStateUpdateTask_is_warm_fast_reboot_for_lport(self):
        port_mapping = PortMapping()
        port_mapping.logical_to_asic = {'Ethernet0': 2}
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(['asic2'], port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        common.is_syncd_warm_restore_complete.assert_called_once_with('asic2')
        common.is_fast_reboot_enabled.assert_called_once_with('asic2')
        common.is_syncd_warm_restore_complete.reset_mock()
        common.is_fast_reboot_enabled.reset_mock()

        assert task.is_warm_fast_reboot_for_lport('Ethernet0') is True
        common.get_namespace_from_asic_id.assert_called_with(2)
        common.is_syncd_warm_restore_complete.assert_not_called()
        common.is_fast_reboot_enabled.assert_not_called()

    def test_SfpStateUpdateTask_is_warm_fast_reboot_for_lport_invalid_asic(self):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=None)

        assert task.is_warm_fast_reboot_for_lport('Ethernet0') is False

    @patch('time.sleep', MagicMock())
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd._wrapper_soak_sfp_insert_event', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.init', MagicMock())
    @patch('os.kill')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._mapping_event_from_change_event')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._get_port_change_event')
    @patch('xcvrd.xcvrd_utilities.common.del_port_sfp_dom_info_from_db')
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.notify_media_setting')
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_sfp_firmware_info_to_db')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.post_port_info_to_db')
    @patch('xcvrd.xcvrd_utilities.common.update_port_transceiver_status_table_sw')
    def test_SfpStateUpdateTask_task_worker(self, mock_update_status, mock_post_sfp_info,
                                            mock_post_firmware_info, mock_update_media_setting,
                                            mock_del_dom, mock_change_event, mock_mapping_event, mock_os_kill):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.dom_db_utils.post_port_dom_thresholds_to_db = MagicMock()
        task.vdm_db_utils.post_port_vdm_thresholds_to_db = MagicMock()
        mock_change_event.return_value = (True, {0: 0}, {})
        mock_mapping_event.return_value = SYSTEM_NOT_READY

        # Test state machine: STATE_INIT + SYSTEM_NOT_READY event => STATE_INIT + SYSTEM_NOT_READY event ... => STATE_EXIT
        task.task_worker(stop_event, sfp_error_event)
        assert mock_os_kill.call_count == 1
        assert sfp_error_event.is_set()

        mock_mapping_event.return_value = SYSTEM_FAIL
        mock_os_kill.reset_mock()
        sfp_error_event.clear()
        # Test state machine: STATE_INIT + SYSTEM_FAIL event => STATE_INIT + SYSTEM_FAIL event ... => STATE_EXIT
        task.task_worker(stop_event, sfp_error_event)
        assert mock_os_kill.call_count == 1
        assert sfp_error_event.is_set()

        mock_mapping_event.side_effect = [SYSTEM_BECOME_READY, SYSTEM_NOT_READY]
        mock_os_kill.reset_mock()
        sfp_error_event.clear()
        # Test state machine: STATE_INIT + SYSTEM_BECOME_READY event => STATE_NORMAL + SYSTEM_NOT_READY event ... => STATE_EXIT
        task.task_worker(stop_event, sfp_error_event)
        assert mock_os_kill.call_count == 1
        assert not sfp_error_event.is_set()

        mock_mapping_event.side_effect = [SYSTEM_BECOME_READY, SYSTEM_FAIL] + \
            [SYSTEM_FAIL] * (RETRY_TIMES_FOR_SYSTEM_READY + 1)
        mock_os_kill.reset_mock()
        sfp_error_event.clear()
        # Test state machine: STATE_INIT + SYSTEM_BECOME_READY event => STATE_NORMAL + SYSTEM_FAIL event ... => STATE_INIT
        # + SYSTEM_FAIL event ... => STATE_EXIT
        task.task_worker(stop_event, sfp_error_event)
        assert mock_os_kill.call_count == 1
        assert sfp_error_event.is_set()

        task.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        mock_change_event.return_value = (True, {1: SFP_STATUS_INSERTED}, {})
        mock_mapping_event.side_effect = None
        mock_mapping_event.return_value = NORMAL_EVENT
        mock_post_sfp_info.return_value = SFP_EEPROM_NOT_READY
        stop_event.is_set = MagicMock(side_effect=[False, True])
        # Test state machine: handle SFP insert event, but EEPROM read failure
        task.task_worker(stop_event, sfp_error_event)
        assert mock_update_status.call_count == 1
        assert mock_post_sfp_info.call_count == 2  # first call and retry call
        assert task.dom_db_utils.post_port_dom_thresholds_to_db.call_count == 0
        assert task.vdm_db_utils.post_port_vdm_thresholds_to_db.call_count == 0
        assert mock_post_firmware_info.call_count == 0
        assert mock_update_media_setting.call_count == 0
        assert 'Ethernet0' in task.retry_eeprom_set
        task.retry_eeprom_set.clear()

        stop_event.is_set = MagicMock(side_effect=[False, True])
        mock_post_sfp_info.return_value = None
        mock_update_status.reset_mock()
        mock_post_sfp_info.reset_mock()
        # Test state machine: handle SFP insert event, and EEPROM read success
        task.task_worker(stop_event, sfp_error_event)
        assert mock_update_status.call_count == 1
        assert mock_post_sfp_info.call_count == 1
        assert task.dom_db_utils.post_port_dom_thresholds_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_thresholds_to_db.call_count == 1
        assert mock_post_firmware_info.call_count == 0
        assert mock_update_media_setting.call_count == 1

        stop_event.is_set = MagicMock(side_effect=[False, True])
        mock_change_event.return_value = (True, {1: SFP_STATUS_REMOVED}, {})
        mock_update_status.reset_mock()
        # Test state machine: handle SFP remove event
        task.cmis_presence_callback = MagicMock()
        task.task_worker(stop_event, sfp_error_event)
        # Without a CMIS callback the earlier events were not sampled; this is the first sample.
        task.cmis_presence_callback.assert_called_once_with(
            [(1, SFP_STATUS_REMOVED)], task.port_mapping, task.xcvr_table_helper, inventory=set())
        assert mock_update_status.call_count == 1
        assert mock_del_dom.call_count == 1

        stop_event.is_set = MagicMock(side_effect=[False, True])
        error = int(SFP_STATUS_INSERTED) | SfpBase.SFP_ERROR_BIT_BLOCKING | SfpBase.SFP_ERROR_BIT_POWER_BUDGET_EXCEEDED
        mock_change_event.return_value = (True, {1: error}, {})
        mock_update_status.reset_mock()
        mock_del_dom.reset_mock()
        # Test state machine: handle SFP error event
        task.task_worker(stop_event, sfp_error_event)
        task.cmis_presence_callback.assert_called_once_with(
            [(1, SFP_STATUS_REMOVED)], task.port_mapping, task.xcvr_table_helper, inventory=set())
        assert mock_update_status.call_count == 1
        assert mock_del_dom.call_count == 1

    @patch('xcvrd.xcvrd.XcvrTableHelper')
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence')
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.notify_media_setting')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.post_port_info_to_db')
    @patch('xcvrd.xcvrd_utilities.common.update_port_transceiver_status_table_sw')
    def test_SfpStateUpdateTask_on_add_logical_port(self, mock_update_status, mock_post_sfp_info,
            mock_update_media_setting, mock_get_presence, mock_table_helper):
        class MockTable:
            pass

        status_sw_tbl = MockTable()
        status_sw_tbl.get = MagicMock(return_value=(True, (('status', SFP_STATUS_INSERTED),)))
        status_sw_tbl.set = MagicMock()
        int_tbl = MockTable()
        int_tbl.get = MagicMock(return_value=(True, (('key2', 'value2'),)))
        int_tbl.set = MagicMock()
        dom_threshold_tbl = MockTable()
        dom_threshold_tbl.get = MagicMock(return_value=(True, (('key4', 'value4'),)))
        dom_threshold_tbl.set = MagicMock()
        state_port_tbl = MockTable()
        state_port_tbl.get = MagicMock(return_value=(True, (('key5', 'value5'),)))
        state_port_tbl.set = MagicMock()
        mock_table_helper.get_status_sw_tbl = MagicMock(return_value=status_sw_tbl)
        mock_table_helper.get_intf_tbl = MagicMock(return_value=int_tbl)
        mock_table_helper.get_dom_threshold_tbl = MagicMock(return_value=dom_threshold_tbl)
        mock_table_helper.get_state_port_tbl = MagicMock(return_value=state_port_tbl)

        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.xcvr_table_helper.get_status_sw_tbl = mock_table_helper.get_status_sw_tbl
        task.xcvr_table_helper.get_intf_tbl = mock_table_helper.get_intf_tbl
        task.xcvr_table_helper.get_dom_threshold_tbl = mock_table_helper.get_dom_threshold_tbl
        task.xcvr_table_helper.get_state_port_tbl = mock_table_helper.get_state_port_tbl
        task.dom_db_utils.post_port_dom_thresholds_to_db = MagicMock()
        task.vdm_db_utils.post_port_vdm_thresholds_to_db = MagicMock()
        port_change_event = PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD)
        task.port_mapping.handle_port_change_event(port_change_event)

        status_sw_tbl.get.return_value = (False, ())
        mock_get_presence.return_value = True
        mock_post_sfp_info.return_value = SFP_EEPROM_NOT_READY
        # SFP information is not in the DB, and SFP is present, and SFP has no error, but SFP EEPROM reading failed
        task.on_add_logical_port(port_change_event)
        assert mock_update_status.call_count == 1
        mock_update_status.assert_called_with('Ethernet0', status_sw_tbl, SFP_STATUS_INSERTED, 'N/A')
        assert mock_post_sfp_info.call_count == 1
        mock_post_sfp_info.assert_called_with('Ethernet0', task.port_mapping, int_tbl, {})
        assert task.dom_db_utils.post_port_dom_thresholds_to_db.call_count == 0
        assert task.vdm_db_utils.post_port_vdm_thresholds_to_db.call_count == 0
        assert mock_update_media_setting.call_count == 0
        assert 'Ethernet0' in task.retry_eeprom_set
        task.retry_eeprom_set.clear()

        mock_post_sfp_info.return_value = None
        mock_update_status.reset_mock()
        mock_post_sfp_info.reset_mock()
        # SFP information is not in the DB, and SFP is present, and SFP has no error, and SFP EEPROM reading succeed
        task.on_add_logical_port(port_change_event)
        assert mock_update_status.call_count == 1
        mock_update_status.assert_called_with('Ethernet0', status_sw_tbl, SFP_STATUS_INSERTED, 'N/A')
        assert mock_post_sfp_info.call_count == 1
        mock_post_sfp_info.assert_called_with('Ethernet0', task.port_mapping, int_tbl, {})
        assert task.dom_db_utils.post_port_dom_thresholds_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_thresholds_to_db.call_count == 1
        task.dom_db_utils.post_port_dom_thresholds_to_db.assert_called_with('Ethernet0', db_cache=None)
        task.vdm_db_utils.post_port_vdm_thresholds_to_db.assert_called_with('Ethernet0', db_cache=None)
        assert mock_update_media_setting.call_count == 1
        assert 'Ethernet0' not in task.retry_eeprom_set

        mock_get_presence.return_value = False
        mock_update_status.reset_mock()
        # SFP information is not in DB and SFP is not present
        task.on_add_logical_port(port_change_event)
        assert mock_update_status.call_count == 1
        mock_update_status.assert_called_with('Ethernet0', status_sw_tbl, SFP_STATUS_REMOVED, 'N/A')

        task.sfp_error_dict[1] = (str(SfpBase.SFP_ERROR_BIT_BLOCKING | SfpBase.SFP_ERROR_BIT_POWER_BUDGET_EXCEEDED), {})
        mock_update_status.reset_mock()
        # SFP information is not in DB, and SFP is not present, and SFP is in error status
        task.on_add_logical_port(port_change_event)
        assert mock_update_status.call_count == 1
        mock_update_status.assert_called_with(
            'Ethernet0', status_sw_tbl, task.sfp_error_dict[1][0], 'Blocking EEPROM from being read|Power budget exceeded')

    def test_sfp_insert_events(self):
        from xcvrd.xcvrd import _wrapper_soak_sfp_insert_event
        sfp_insert_events = {}
        insert = port_dict = {1: '1', 2: '1', 3: '1', 4: '1', 5: '1'}
        start = time.time()
        while True:
            _wrapper_soak_sfp_insert_event(sfp_insert_events, insert)
            if time.time() - start > MGMT_INIT_TIME_DELAY_SECS:
                break
            assert not bool(insert)
        assert insert == port_dict

    def test_sfp_remove_events(self):
        from xcvrd.xcvrd import _wrapper_soak_sfp_insert_event
        sfp_insert_events = {}
        insert = {1: '1', 2: '1', 3: '1', 4: '1', 5: '1'}
        removal = {1: '0', 2: '0', 3: '0', 4: '0', 5: '0'}
        port_dict = {1: '0', 2: '0', 3: '0', 4: '0', 5: '0'}
        for x in range(5):
            _wrapper_soak_sfp_insert_event(sfp_insert_events, insert)
            time.sleep(1)
            _wrapper_soak_sfp_insert_event(sfp_insert_events, removal)

        assert port_dict == removal

    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    @patch('xcvrd.xcvrd_utilities.common.platform_sfputil')
    def test_wrapper_get_presence(self, mock_sfputil, mock_chassis):
        mock_object = MagicMock()
        mock_object.get_presence = MagicMock(return_value=True)
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)
        mock_chassis.get_cpo = MagicMock(return_value=None)
        from xcvrd.xcvrd_utilities.common import _wrapper_get_presence
        assert _wrapper_get_presence(1)

        mock_object.get_presence = MagicMock(return_value=False)
        assert not _wrapper_get_presence(1)

        mock_chassis.get_sfp = MagicMock(side_effect=NotImplementedError)
        mock_sfputil.get_presence = MagicMock(return_value=True)

        assert _wrapper_get_presence(1)

        mock_sfputil.get_presence = MagicMock(return_value=False)
        assert not _wrapper_get_presence(1)

    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    def test_wrapper_is_replaceable(self, mock_chassis):
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, PortMapping(), MagicMock(),
                                  threading.Event(), threading.Event())
        mock_object = MagicMock()
        mock_object.is_replaceable = MagicMock(return_value=True)
        mock_chassis.get_cpo = MagicMock(return_value=None)
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)
        assert task._wrapper_is_replaceable(1)

        mock_object.is_replaceable = MagicMock(return_value=False)
        assert not task._wrapper_is_replaceable(1)

        mock_object.is_replaceable = MagicMock(side_effect=NotImplementedError)
        assert not task._wrapper_is_replaceable(1)

        mock_chassis.get_sfp = MagicMock(side_effect=NotImplementedError)
        assert not task._wrapper_is_replaceable(1)

    @patch('xcvrd.xcvrd.platform_chassis')
    @patch('xcvrd.xcvrd.platform_sfputil')
    def test_wrapper_get_transceiver_info(self, mock_sfputil, mock_chassis, monkeypatch):
        monkeypatch.setattr(common, "platform_chassis", mock_chassis)
        # A pluggable port: the CPO lookup tried first finds nothing there.
        mock_chassis.get_cpo = MagicMock(return_value=None)
        mock_object = MagicMock()
        mock_object.get_transceiver_info = MagicMock(return_value=True)
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)
        from xcvrd.xcvrd import _wrapper_get_transceiver_info
        assert _wrapper_get_transceiver_info(1)

        mock_object.get_transceiver_info = MagicMock(return_value=False)
        assert not _wrapper_get_transceiver_info(1)

        mock_chassis.get_sfp = MagicMock(side_effect=NotImplementedError)
        assert _wrapper_get_transceiver_info(1) is None
        mock_sfputil.get_transceiver_info_dict.assert_not_called()

        mock_chassis.get_sfp = MagicMock(side_effect=Exception)
        assert not _wrapper_get_transceiver_info(1)

        mock_sfputil.get_transceiver_info_dict = MagicMock(return_value=True)
        with patch('xcvrd.xcvrd.platform_chassis', None):
            assert _wrapper_get_transceiver_info(1)

        mock_sfputil.get_transceiver_info_dict = MagicMock(return_value=False)
        with patch('xcvrd.xcvrd.platform_chassis', None):
            assert not _wrapper_get_transceiver_info(1)

    @pytest.mark.parametrize("mock_sfp, expected", [
        (MagicMock(is_transceiver_vdm_supported=MagicMock(side_effect=NotImplementedError)), False),
        (MagicMock(is_transceiver_vdm_supported=MagicMock(return_value=False)), False),
        (MagicMock(is_transceiver_vdm_supported=MagicMock(return_value=True)), True),
        (MagicMock(spec=['get_xcvr_api']), False)
    ])
    def test_wrapper_is_transceiver_vdm_supported(self, mock_sfp, expected):
        mock_sfp_obj_dict = {1: mock_sfp}
        vdm_utils = VDMUtils(mock_sfp_obj_dict, helper_logger)

        result = vdm_utils.is_transceiver_vdm_supported(1)
        assert result == expected

    @pytest.mark.parametrize("action_return, status_return, time_side_effect, expected", [
        (True, True, [0, 0.1, 0.2, 0.3], True), # action completed successfully within timeout
        (True, False, [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0], False), # action completed successfully but status check failed until timeout
        (False, False, [], False), # action failed
    ])
    @patch('xcvrd.xcvrd.helper_logger')
    @patch('xcvrd.xcvrd.time.sleep', MagicMock())
    @patch('xcvrd.xcvrd.time.time')
    def test_vdm_action_and_confirm(self, mock_time, mock_logger,
                                    action_return, status_return, time_side_effect, expected):
        mock_sfp = MagicMock()
        mock_sfp.freeze_vdm_stats.return_value = action_return
        mock_sfp.get_vdm_freeze_status.return_value = status_return
        mock_sfp_obj_dict = {1: mock_sfp}
        vdm_utils = VDMUtils(mock_sfp_obj_dict, mock_logger)

        mock_time.side_effect = time_side_effect

        result = vdm_utils._vdm_action_and_confirm(1, mock_sfp.freeze_vdm_stats, mock_sfp.get_vdm_freeze_status, "freeze")
        assert result == expected

    def test_vdm_action_and_confirm_exception(self):
        mock_action = MagicMock()
        mock_action.side_effect = NotImplementedError
        vdm_utils = VDMUtils({}, helper_logger)

        result = vdm_utils._vdm_action_and_confirm(1, mock_action, None, "freeze")
        assert not result

    def test_get_vdm_thresholds(self):
        mock_sfp = MagicMock()
        vdm_utils = VDMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_vdm_thresholds.return_value = True
        assert vdm_utils.get_vdm_thresholds(1)

        mock_sfp.get_transceiver_vdm_thresholds.return_value = {}
        assert vdm_utils.get_vdm_thresholds(1) == {}

        mock_sfp.get_transceiver_vdm_thresholds.side_effect = NotImplementedError
        assert vdm_utils.get_vdm_thresholds(1) == {}

    def test_is_vdm_statistic_supported(self):
        mock_sfp = MagicMock()
        vdm_utils = VDMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.is_vdm_statistic_supported.return_value = True
        assert vdm_utils.is_vdm_statistic_supported(1) == True

        mock_sfp.is_vdm_statistic_supported.return_value = False
        assert vdm_utils.is_vdm_statistic_supported(1) == False

        mock_sfp.is_vdm_statistic_supported.side_effect = NotImplementedError
        assert vdm_utils.is_vdm_statistic_supported(1) == False

        mock_sfp.is_vdm_statistic_supported.side_effect = AttributeError
        assert vdm_utils.is_vdm_statistic_supported(1) == False

    def test_get_vdm_real_values_basic(self):
        mock_sfp = MagicMock()
        vdm_utils = VDMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_vdm_real_value_basic.return_value = {'basic_key': 'basic_value'}
        assert vdm_utils.get_vdm_real_values_basic(1) == {'basic_key': 'basic_value'}

        mock_sfp.get_transceiver_vdm_real_value_basic.return_value = {}
        assert vdm_utils.get_vdm_real_values_basic(1) == {}

        mock_sfp.get_transceiver_vdm_real_value_basic.side_effect = NotImplementedError
        assert vdm_utils.get_vdm_real_values_basic(1) == {}

        mock_sfp.get_transceiver_vdm_real_value_basic.side_effect = AttributeError
        assert vdm_utils.get_vdm_real_values_basic(1) == {}

    def test_get_vdm_real_values_statistic(self):
        mock_sfp = MagicMock()
        vdm_utils = VDMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_vdm_real_value_statistic.return_value = {'stat_key': 'stat_value'}
        assert vdm_utils.get_vdm_real_values_statistic(1) == {'stat_key': 'stat_value'}

        mock_sfp.get_transceiver_vdm_real_value_statistic.return_value = {}
        assert vdm_utils.get_vdm_real_values_statistic(1) == {}

        mock_sfp.get_transceiver_vdm_real_value_statistic.side_effect = NotImplementedError
        assert vdm_utils.get_vdm_real_values_statistic(1) == {}

        mock_sfp.get_transceiver_vdm_real_value_statistic.side_effect = AttributeError
        assert vdm_utils.get_vdm_real_values_statistic(1) == {}

    def test_get_vdm_flags(self):
        mock_sfp = MagicMock()
        vdm_utils = VDMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_vdm_flags.return_value = True
        assert vdm_utils.get_vdm_flags(1)

        mock_sfp.get_transceiver_vdm_flags.return_value = {}
        assert vdm_utils.get_vdm_flags(1) == {}

        mock_sfp.get_sfp.side_effect = NotImplementedError
        assert vdm_utils.get_vdm_flags(1) == {}

    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    @patch('xcvrd.xcvrd_utilities.common.platform_sfputil')
    def test_wrapper_get_transceiver_firmware_info(self, mock_sfputil, mock_chassis):
        # A pluggable port: the CPO lookup tried first finds nothing there.
        mock_chassis.get_cpo = MagicMock(return_value=None)
        mock_object = MagicMock()
        mock_object.get_transceiver_dom_real_value = MagicMock(return_value=True)
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)
        from xcvrd.xcvrd_utilities.common import _wrapper_get_transceiver_firmware_info
        assert common._wrapper_get_transceiver_firmware_info(1)

        mock_object.get_transceiver_info_firmware_versions = MagicMock(return_value={})
        assert common._wrapper_get_transceiver_firmware_info(1) == {}

        mock_chassis.get_sfp = MagicMock(side_effect=NotImplementedError)
        assert common._wrapper_get_transceiver_firmware_info(1) == {}

    def test_get_transceiver_dom_temperature(self):
        mock_sfp = MagicMock()
        dom_utils = DOMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_temperature.return_value = 42.
        assert 'temperature' in dom_utils.get_transceiver_dom_temperature(1)

        mock_sfp.get_temperature.side_effect = NotImplementedError
        assert dom_utils.get_transceiver_dom_temperature(1) == {}

    def test_get_transceiver_dom_sensor_real_value(self):
        mock_sfp = MagicMock()
        dom_utils = DOMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_dom_real_value.return_value = True
        assert dom_utils.get_transceiver_dom_sensor_real_value(1)

        mock_sfp.get_transceiver_dom_real_value.return_value = {}
        assert dom_utils.get_transceiver_dom_sensor_real_value(1) == {}

        mock_sfp.get_transceiver_dom_real_value.side_effect = NotImplementedError
        assert dom_utils.get_transceiver_dom_sensor_real_value(1) == {}

    def test_get_transceiver_dom_flags(self):
        mock_sfp = MagicMock()
        dom_utils = DOMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_dom_flags.return_value = True
        assert dom_utils.get_transceiver_dom_flags(1)

        mock_sfp.get_transceiver_dom_flags.return_value = {}
        assert dom_utils.get_transceiver_dom_flags(1) == {}

        mock_sfp.get_transceiver_dom_flags.side_effect = NotImplementedError
        assert dom_utils.get_transceiver_dom_flags(1) == {}

    def test_get_transceiver_dom_thresholds(self):
        mock_sfp = MagicMock()
        dom_utils = DOMUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_threshold_info.return_value = True
        assert dom_utils.get_transceiver_dom_thresholds(1)

        mock_sfp.get_transceiver_threshold_info.return_value = {}
        assert dom_utils.get_transceiver_dom_thresholds(1) == {}

        mock_sfp.get_transceiver_threshold_info.side_effect = NotImplementedError
        assert dom_utils.get_transceiver_dom_thresholds(1) == {}

    def test_get_transceiver_status(self):
        mock_sfp = MagicMock()
        status_utils = StatusUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_status.return_value = True
        assert status_utils.get_transceiver_status(1)

        mock_sfp.get_transceiver_status.return_value = {}
        assert status_utils.get_transceiver_status(1) == {}

        mock_sfp.get_transceiver_status.side_effect = NotImplementedError
        assert status_utils.get_transceiver_status(1) == {}

    def test_get_transceiver_status_flags(self):
        mock_sfp = MagicMock()
        status_utils = StatusUtils({1 : mock_sfp}, helper_logger)

        mock_sfp.get_transceiver_status_flags.return_value = True
        assert status_utils.get_transceiver_status_flags(1)

        mock_sfp.get_transceiver_status_flags.return_value = {}
        assert status_utils.get_transceiver_status_flags(1) == {}

        mock_sfp.get_transceiver_status_flags.side_effect = NotImplementedError
        assert status_utils.get_transceiver_status_flags(1) == {}

    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    def test_wrapper_get_transceiver_pm(self, mock_chassis):
        # A pluggable port: the CPO lookup tried first finds nothing there.
        mock_chassis.get_cpo = MagicMock(return_value=None)
        mock_object = MagicMock()
        mock_object.get_transceiver_pm = MagicMock(return_value=True)
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)
        from xcvrd.xcvrd_utilities.common import _wrapper_get_transceiver_pm
        assert _wrapper_get_transceiver_pm(1)

        mock_object.get_transceiver_pm = MagicMock(return_value=False)
        assert not _wrapper_get_transceiver_pm(1)

        mock_chassis.get_sfp = MagicMock(side_effect=NotImplementedError)
        assert _wrapper_get_transceiver_pm(1) == {}

    @patch('xcvrd.xcvrd.platform_chassis')
    @patch('xcvrd.xcvrd.platform_sfputil')
    def test_get_port_change_event(self, mock_sfputil, mock_chassis):
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, PortMapping(), MagicMock(),
                                  threading.Event(), threading.Event())

        mock_chassis.get_change_event = MagicMock(return_value=(True, {'sfp': 1, 'sfp_error': 'N/A'}))
        assert task._get_port_change_event(0) == (True, 1, 'N/A')

        mock_chassis.get_change_event = MagicMock(side_effect=NotImplementedError)
        mock_sfputil.get_transceiver_change_event = MagicMock(return_value=(True, 1))

        assert task._get_port_change_event(0) == (True, 1, None)

    @patch('xcvrd.xcvrd.platform_chassis')
    def test_wrapper_get_sfp_type(self, mock_chassis, monkeypatch):
        monkeypatch.setattr(common, "platform_chassis", mock_chassis)
        # A pluggable port: the CPO lookup tried first finds nothing there.
        mock_chassis.get_cpo = MagicMock(return_value=None)
        mock_object = MagicMock()
        mock_object.sfp_type = 'QSFP'
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)
        from xcvrd.xcvrd import _wrapper_get_sfp_type
        assert _wrapper_get_sfp_type(1) == 'QSFP'

        mock_chassis.get_sfp = MagicMock(side_effect=NotImplementedError)
        assert not _wrapper_get_sfp_type(1)

    @patch('xcvrd.xcvrd.platform_chassis')
    def test_get_port_error_description(self, mock_chassis):
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)

        mock_object = MagicMock()
        mock_object.get_error_description = MagicMock(return_value='N/A')
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)
        assert task._get_port_error_description(1) == 'N/A'

        mock_chassis.get_sfp = MagicMock(side_effect=NotImplementedError)
        assert not task._get_port_error_description(1)

    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    def test_wrapper_is_flat_memory(self, mock_chassis):
        # A pluggable port: the CPO lookup tried first finds nothing there.
        mock_chassis.get_cpo = MagicMock(return_value=None)
        mock_api = MagicMock()
        mock_api.is_flat_memory = MagicMock(return_value=True)
        mock_object = MagicMock()
        mock_object.get_xcvr_api = MagicMock(return_value=mock_api)
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)

        from xcvrd.xcvrd_utilities.common import _wrapper_is_flat_memory
        assert _wrapper_is_flat_memory(1) == True

        mock_chassis.get_sfp = MagicMock(side_effect=NotImplementedError)
        assert not _wrapper_is_flat_memory(1)

    @patch('xcvrd.xcvrd_utilities.common.platform_chassis')
    def test_wrapper_is_flat_memory_no_xcvr_api(self, mock_chassis):
        # A pluggable port: the CPO lookup tried first finds nothing there.
        mock_chassis.get_cpo = MagicMock(return_value=None)
        mock_object = MagicMock()
        mock_object.get_xcvr_api = MagicMock(return_value=None)
        mock_chassis.get_sfp = MagicMock(return_value=mock_object)

        from xcvrd.xcvrd_utilities.common import _wrapper_is_flat_memory
        assert _wrapper_is_flat_memory(1) == True

    def test_check_port_in_range(self):
        range_str = '1 - 32'
        physical_port = 1
        assert common.check_port_in_range(range_str, physical_port)

        physical_port = 32
        assert common.check_port_in_range(range_str, physical_port)

        physical_port = 0
        assert not common.check_port_in_range(range_str, physical_port)

        physical_port = 33
        assert not common.check_port_in_range(range_str, physical_port)

    def test_media_settings_parser_base_get_lane_values_str(self):
        lane_dict = {'lane0': '1', 'lane1': '2', 'lane2': '3', 'lane3': '4'}
        # non-breakout case
        lane_count = 4
        subport_num = 0
        media_str = media_settings_parser.MediaSettingsParserBase._get_lane_values_str(
            lane_dict, lane_count, subport_num
        )
        assert media_str == '1,2,3,4'
        # breakout case
        lane_count = 2
        subport_num = 2
        media_str = media_settings_parser.MediaSettingsParserBase._get_lane_values_str(
            lane_dict, lane_count, subport_num
        )
        assert media_str == '3,4'
        # breakout case without subport number specified in config
        lane_count = 2
        subport_num = 0
        media_str = media_settings_parser.MediaSettingsParserBase._get_lane_values_str(
            lane_dict, lane_count, subport_num
        )
        assert media_str == '1,2'
        # breakout case with out-of-range subport number
        lane_count = 2
        subport_num = 3
        media_str = media_settings_parser.MediaSettingsParserBase._get_lane_values_str(
            lane_dict, lane_count, subport_num
        )
        assert media_str == '1,2'
        # breakout case with smaler lane_dict
        lane_dict = {'lane0': '1', 'lane1': '2'}
        lane_count = 2
        subport_num = 2
        media_str = media_settings_parser.MediaSettingsParserBase._get_lane_values_str(
            lane_dict, lane_count, subport_num
        )
        assert media_str == '1,2'
        # lane key-value pair inserted in non-asceding order
        lane_dict = {'lane0': 'a', 'lane2': 'c', 'lane1': 'b', 'lane3': 'd'}
        lane_count = 2
        subport_num = 2
        media_str = media_settings_parser.MediaSettingsParserBase._get_lane_values_str(
            lane_dict, lane_count, subport_num
        )
        assert media_str == 'c,d'
        # non-string lane values are coerced defensively for string output
        lane_dict = {'lane0': 1, 'lane1': 2, 'lane2': 3, 'lane3': 4}
        lane_count = 2
        subport_num = 2
        media_str = media_settings_parser.MediaSettingsParserBase._get_lane_values_str(
            lane_dict, lane_count, subport_num
        )
        assert media_str == '3,4'

    class MockPortMapping:
        logical_port_list = [0, 1, 2]
        logical_to_asic = {0: 0, 1: 0, 2: 0}
        logical_port_name_to_physical_port_list = MagicMock()
        get_asic_id_for_logical_port = MagicMock()

    @pytest.mark.parametrize('fast_reboot', [False, True])
    @pytest.mark.parametrize('cpo_obj_dict, expected_helper_type', [
        ({}, XcvrTableHelper),
        ({1: MagicMock()}, CpoXcvrTableHelper),
    ])
    @patch('xcvrd.xcvrd.DaemonXcvrd.load_platform_util', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.get_port_mapping', MagicMock(return_value=MockPortMapping))
    @patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs', MagicMock(return_value=('/tmp', '/tmp')))
    @patch('xcvrd.xcvrd.DaemonXcvrd.wait_for_port_config_done', MagicMock())
    @patch('xcvrd.xcvrd.common.get_pluggable_obj_dict', MagicMock(return_value={}))
    @patch('subprocess.check_output', MagicMock(return_value='false'))
    def test_DaemonXcvrd_init_selects_table_helper_by_platform(self, cpo_obj_dict, expected_helper_type, fast_reboot):
        xcvrd.platform_chassis = MagicMock()
        xcvrdaemon = DaemonXcvrd(SYSLOG_IDENTIFIER)
        xcvrdaemon.initialize_port_init_control_fields_in_port_table = MagicMock()
        xcvrdaemon.remove_stale_transceiver_info = MagicMock()

        with patch('xcvrd.xcvrd.common.get_cpo_obj_dict', MagicMock(return_value=cpo_obj_dict)), \
                patch('xcvrd.xcvrd.common.is_fast_reboot_enabled', return_value=fast_reboot), \
                patch('xcvrd.xcvrd.media_settings_parser.load_media_settings') as load_media, \
                patch('xcvrd.xcvrd.optics_si_parser.load_optics_si_settings') as load_optics, \
                patch.object(swsscommon.Table.return_value, 'getKeys',
                             return_value=self.MockPortMapping.logical_port_list + ['Ethernet999']):
            xcvrdaemon.init()

        # Fast reboot keeps media settings, but later insertions and host Apply need module profiles.
        assert load_media.called is not fast_reboot
        load_optics.assert_called_once_with(tolerate_errors=fast_reboot)
        assert type(xcvrdaemon.xcvr_table_helper) is expected_helper_type
        # Rows of ports deleted while xcvrd was down lose the marker as well.
        for lport in self.MockPortMapping.logical_port_list + ['Ethernet999']:
            xcvrdaemon.xcvr_table_helper.get_status_sw_tbl(0).hdel.assert_any_call(lport, 'cmis_default_adopted_boot_id')

    DEINIT_NEVER_DELETED_TABLES = {'TRANSCEIVER_INFO', 'TRANSCEIVER_ELS_INFO'}
    DEINIT_WARM_REBOOT_KEPT_TABLES = {'TRANSCEIVER_STATUS', 'TRANSCEIVER_STATUS_SW', 'TRANSCEIVER_ELS_STATUS'}

    @pytest.mark.parametrize('helper_type', [XcvrTableHelper, CpoXcvrTableHelper])
    @pytest.mark.parametrize('is_warm_reboot, is_fast_reboot, kept_tables', [
        (False, False, DEINIT_NEVER_DELETED_TABLES),
        (True, False, DEINIT_NEVER_DELETED_TABLES | DEINIT_WARM_REBOOT_KEPT_TABLES),
        (False, True, DEINIT_NEVER_DELETED_TABLES | DEINIT_WARM_REBOOT_KEPT_TABLES),
    ])
    @patch('xcvrd.xcvrd_utilities.common.del_port_sfp_dom_info_from_db')
    def test_DaemonXcvrd_deinit_deletes_tables(self, mock_del_port_sfp_dom_info_from_db,
                                               is_warm_reboot, is_fast_reboot, kept_tables, helper_type):
        logical_ports = ['Ethernet0', 'Ethernet8']
        port_mapping = MagicMock()
        port_mapping.logical_port_list = logical_ports
        port_mapping.get_asic_id_for_logical_port.return_value = 0

        created_tables = []

        def create_table(db, table_name):
            created_tables.append(table_name)
            return table_name

        sys.modules['xcvrd.xcvrd'].platform_chassis = MagicMock()
        xcvrdaemon = DaemonXcvrd(SYSLOG_IDENTIFIER)
        with patch('swsscommon.swsscommon.Table', side_effect=create_table):
            xcvrdaemon.xcvr_table_helper = helper_type([''])

        transceiver_tables = [name for name in created_tables if name.startswith('TRANSCEIVER_')]
        expected_tables = sorted(name for name in transceiver_tables if name not in kept_tables)
        assert expected_tables
        status_sw = MagicMock()
        xcvrdaemon.xcvr_table_helper.get_status_sw_tbl = MagicMock(return_value=status_sw)

        with patch('xcvrd.xcvrd_utilities.port_event_helper.get_port_mapping', MagicMock(return_value=port_mapping)), \
             patch('xcvrd.xcvrd.common.is_syncd_warm_restore_complete', MagicMock(return_value=is_warm_reboot)), \
             patch('xcvrd.xcvrd.common.is_fast_reboot_enabled', MagicMock(return_value=is_fast_reboot)):
            xcvrdaemon.deinit()

        assert [c.args for c in status_sw.hdel.call_args_list] == (
            [(p, 'cmis_default_adopted_boot_id') for p in logical_ports] if is_warm_reboot or is_fast_reboot else [])
        calls = mock_del_port_sfp_dom_info_from_db.call_args_list
        assert [call.args[0] for call in calls] == logical_ports
        for call in calls:
            assert call.args[1] is port_mapping
            assert sorted('TRANSCEIVER_STATUS_SW' if tbl is status_sw else tbl for tbl in call.args[2]) == expected_tables

    def test_DaemonXcvrd_signal_handler(self):
        xcvrd.platform_chassis = MagicMock()
        xcvrdaemon = DaemonXcvrd(SYSLOG_IDENTIFIER)
        xcvrdaemon.update_loggers_log_level = MagicMock()
        xcvrdaemon.signal_handler(signal.SIGHUP, None)
        xcvrdaemon.update_loggers_log_level.assert_called()

    @patch('xcvrd.xcvrd.helper_logger')
    def test_DaemonXcvrd_update_loggers_log_level(self, mock_helper_logger):
        """Test update_loggers_log_level method updates all logger instances"""
        # Setup
        xcvrd.platform_chassis = MagicMock()
        xcvrdaemon = DaemonXcvrd(SYSLOG_IDENTIFIER)

        # Mock the logger_instance
        mock_logger_instance = MagicMock()
        xcvrdaemon.logger_instance = mock_logger_instance

        # Create mock threads with and without update_log_level method
        mock_thread_with_update = MagicMock()
        mock_thread_with_update.update_log_level = MagicMock()

        mock_thread_without_update = MagicMock()
        # This thread doesn't have update_log_level method
        del mock_thread_without_update.update_log_level

        mock_thread_with_non_callable = MagicMock()
        mock_thread_with_non_callable.update_log_level = "not_callable"

        # Add threads to the daemon
        xcvrdaemon.threads = [
            mock_thread_with_update,
            mock_thread_without_update,
            mock_thread_with_non_callable
        ]

        # Execute
        xcvrdaemon.update_loggers_log_level()

        # Verify helper_logger.update_log_level() was called
        mock_helper_logger.update_log_level.assert_called_once()

        # Verify logger_instance.update_log_level() was called
        mock_logger_instance.update_log_level.assert_called_once()

        # Verify only the thread with callable update_log_level was called
        mock_thread_with_update.update_log_level.assert_called_once()

        # Verify threads without callable update_log_level were not called
        # (no assertion needed for mock_thread_without_update since it doesn't have the method)
        # mock_thread_with_non_callable.update_log_level should not be called since it's not callable

    @patch('xcvrd.xcvrd.helper_logger')
    def test_DaemonXcvrd_update_loggers_log_level_empty_threads(self, mock_helper_logger):
        """Test update_loggers_log_level method with no threads"""
        # Setup
        xcvrd.platform_chassis = MagicMock()
        xcvrdaemon = DaemonXcvrd(SYSLOG_IDENTIFIER)

        # Mock the logger_instance
        mock_logger_instance = MagicMock()
        xcvrdaemon.logger_instance = mock_logger_instance

        # No threads
        xcvrdaemon.threads = []

        # Execute
        xcvrdaemon.update_loggers_log_level()

        # Verify helper_logger.update_log_level() was called
        mock_helper_logger.update_log_level.assert_called_once()

        # Verify logger_instance.update_log_level() was called
        mock_logger_instance.update_log_level.assert_called_once()

    @patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs', MagicMock(return_value=(test_path, '/invalid/path')))
    def test_load_optical_si_file_from_platform_folder(self):
        assert optics_si_parser.load_optics_si_settings() != {}

    @patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs', MagicMock(return_value=('/invalid/path', test_path)))
    def test_load_optical_si_file_from_hwsku_folder(self):
        assert optics_si_parser.load_optics_si_settings() != {}

    @patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs', MagicMock(return_value=(test_path, '/invalid/path')))
    def test_load_media_settings_file_from_platform_folder(self):
        assert media_settings_parser.load_media_settings() != {}

    @patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs', MagicMock(return_value=('/invalid/path', test_path)))
    def test_load_media_settings_file_from_hwsku_folder(self):
        assert media_settings_parser.load_media_settings() != {}

    @pytest.mark.parametrize("lport, freq, grid, expected", [
         (1, 193100, 75, True),
         (1, 193100, 100, False),
         (1, 193125, 75, False),
         (1, 193100, 25, False),
         (1, 191295, 75, False),
         (1, 196105, 75, False)
    ])
    def test_CmisManagerTask_validate_frequency_and_grid(self, lport, freq, grid, expected):
        mock_xcvr_api = MagicMock()
        mock_xcvr_api.get_supported_freq_config = MagicMock()
        mock_xcvr_api.get_supported_freq_config.return_value = (0x80, 0, 0, 191300, 196100)
        port_mapping = PortMapping()
        stop_event = threading.Event()
        task = CmisManagerTask(DEFAULT_NAMESPACE, port_mapping, {1: MagicMock()}, stop_event)
        result = task.validate_frequency_and_grid(mock_xcvr_api, lport, freq, grid)
        assert result == expected

    def test_xcvrd_utils_get_transceiver_presence(self):
        from xcvrd.xcvrd_utilities.utils import XCVRDUtils
        mock_sfp = MagicMock()
        xcvrd_util = XCVRDUtils({1 : mock_sfp}, helper_logger)
        mock_sfp.get_presence = MagicMock(return_value=True)
        assert xcvrd_util.get_transceiver_presence(1)

        mock_sfp.get_presence = MagicMock(return_value=False)
        assert not xcvrd_util.get_transceiver_presence(1)

        mock_sfp.get_presence = MagicMock(side_effect=NotImplementedError)
        assert not xcvrd_util.get_transceiver_presence(1)

    def test_is_transceiver_flat_memory(self):
        from xcvrd.xcvrd_utilities.utils import XCVRDUtils
        mock_sfp = MagicMock()
        xcvrd_util = XCVRDUtils({1: mock_sfp}, MagicMock())

        # Test case where get_xcvr_api returns None
        mock_sfp.get_xcvr_api = MagicMock(return_value=None)
        assert xcvrd_util.is_transceiver_flat_memory(1)

        # Test case where is_flat_memory returns True
        mock_api = MagicMock()
        mock_api.is_flat_memory = MagicMock(return_value=True)
        mock_sfp.get_xcvr_api = MagicMock(return_value=mock_api)
        assert xcvrd_util.is_transceiver_flat_memory(1)

        # Test case where is_flat_memory returns False
        mock_api.is_flat_memory = MagicMock(return_value=False)
        assert not xcvrd_util.is_transceiver_flat_memory(1)

        # Test case where get_xcvr_api raises KeyError
        xcvrd_util.sfp_obj_dict = {}
        assert xcvrd_util.is_transceiver_flat_memory(1)

        # Test case where is_flat_memory raises NotImplementedError
        xcvrd_util.sfp_obj_dict = {1: mock_sfp}
        mock_api.is_flat_memory = MagicMock(side_effect=NotImplementedError)
        assert xcvrd_util.is_transceiver_flat_memory(1)

    def test_is_transceiver_lpmode_on(self):
        from xcvrd.xcvrd_utilities.utils import XCVRDUtils
        mock_sfp = MagicMock()
        xcvrd_util = XCVRDUtils({1: mock_sfp}, MagicMock())

        # Test case where get_xcvr_api returns None
        mock_sfp.get_lpmode = MagicMock(return_value=None)
        assert not xcvrd_util.is_transceiver_lpmode_on(1)

        # Test case where get_lpmode returns True
        mock_sfp.get_lpmode = MagicMock(return_value=True)
        assert xcvrd_util.is_transceiver_lpmode_on(1)

        # Test case where get_lpmode returns False

        mock_sfp.get_lpmode = MagicMock(return_value=False)
        assert not xcvrd_util.is_transceiver_lpmode_on(1)

        # Test case where get_xcvr_api raises KeyError
        xcvrd_util.sfp_obj_dict = {}
        assert not xcvrd_util.is_transceiver_lpmode_on(1)

        # Test case where is_flat_memory raises NotImplementedError
        xcvrd_util.sfp_obj_dict = {1: mock_sfp}
        mock_sfp.get_lpmode = MagicMock(side_effect=NotImplementedError)
        assert not xcvrd_util.is_transceiver_lpmode_on(1)

    @patch('time.sleep', MagicMock())
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd._wrapper_soak_sfp_insert_event', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.init', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.get_port_device')
    @patch('os.kill')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._mapping_event_from_change_event')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._get_port_change_event')
    @patch('xcvrd.xcvrd_utilities.common.del_port_sfp_dom_info_from_db')
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.notify_media_setting')
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_sfp_firmware_info_to_db')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.post_port_info_to_db')
    @patch('xcvrd.xcvrd_utilities.common.update_port_transceiver_status_table_sw')
    def test_sfp_removal_from_dict(self, mock_update_status, mock_post_sfp_info,
                                            mock_post_firmware_info, mock_update_media_setting,
                                            mock_del_dom, mock_change_event, mock_mapping_event, mock_os_kill,
                                            mock_get_port_device):
        port_mapping = PortMapping()
        mock_sfp = MagicMock()
        mock_sfp.remove_xcvr_api = MagicMock(return_value=None)
        mock_get_port_device.return_value = mock_sfp
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, sfp_error_event)
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.dom_db_utils.post_port_dom_thresholds_to_db = MagicMock()
        task.vdm_db_utils.post_port_vdm_thresholds_to_db = MagicMock()
        mock_change_event.return_value = (True, {0: 0}, {})
        mock_mapping_event.return_value = SYSTEM_NOT_READY

        # Test state machine: STATE_INIT + SYSTEM_NOT_READY event => STATE_INIT + SYSTEM_NOT_READY event ... => STATE_EXIT
        task.task_worker(stop_event, sfp_error_event)
        assert mock_os_kill.call_count == 1
        assert sfp_error_event.is_set()

        mock_mapping_event.return_value = SYSTEM_FAIL
        mock_os_kill.reset_mock()
        sfp_error_event.clear()
        # Test state machine: STATE_INIT + SYSTEM_FAIL event => STATE_INIT + SYSTEM_FAIL event ... => STATE_EXIT
        task.task_worker(stop_event, sfp_error_event)
        assert mock_os_kill.call_count == 1
        assert sfp_error_event.is_set()

        mock_mapping_event.side_effect = [SYSTEM_BECOME_READY, SYSTEM_NOT_READY]
        mock_os_kill.reset_mock()
        sfp_error_event.clear()
        # Test state machine: STATE_INIT + SYSTEM_BECOME_READY event => STATE_NORMAL + SYSTEM_NOT_READY event ... => STATE_EXIT
        task.task_worker(stop_event, sfp_error_event)
        assert mock_os_kill.call_count == 1
        assert not sfp_error_event.is_set()

        mock_mapping_event.side_effect = [SYSTEM_BECOME_READY, SYSTEM_FAIL] + \
            [SYSTEM_FAIL] * (RETRY_TIMES_FOR_SYSTEM_READY + 1)
        mock_os_kill.reset_mock()
        sfp_error_event.clear()
        # Test state machine: STATE_INIT + SYSTEM_BECOME_READY event => STATE_NORMAL + SYSTEM_FAIL event ... => STATE_INIT
        # + SYSTEM_FAIL event ... => STATE_EXIT
        task.task_worker(stop_event, sfp_error_event)
        assert mock_os_kill.call_count == 1
        assert sfp_error_event.is_set()

        task.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        mock_change_event.return_value = (True, {1: SFP_STATUS_INSERTED}, {})
        mock_mapping_event.side_effect = None
        mock_mapping_event.return_value = NORMAL_EVENT
        mock_post_sfp_info.return_value = SFP_EEPROM_NOT_READY
        stop_event.is_set = MagicMock(side_effect=[False, True])
        # Test state machine: handle SFP insert event, but EEPROM read failure
        task.task_worker(stop_event, sfp_error_event)
        assert mock_update_status.call_count == 1
        assert mock_post_sfp_info.call_count == 2  # first call and retry call
        assert task.dom_db_utils.post_port_dom_thresholds_to_db.call_count == 0
        assert task.vdm_db_utils.post_port_vdm_thresholds_to_db.call_count == 0
        assert mock_post_firmware_info.call_count == 0
        assert mock_update_media_setting.call_count == 0
        assert 'Ethernet0' in task.retry_eeprom_set
        task.retry_eeprom_set.clear()

        stop_event.is_set = MagicMock(side_effect=[False, True])
        mock_post_sfp_info.return_value = None
        mock_update_status.reset_mock()
        mock_post_sfp_info.reset_mock()
        # Test state machine: handle SFP insert event, and EEPROM read success
        task.task_worker(stop_event, sfp_error_event)
        assert mock_update_status.call_count == 1
        assert mock_post_sfp_info.call_count == 1
        assert task.dom_db_utils.post_port_dom_thresholds_to_db.call_count == 1
        assert task.vdm_db_utils.post_port_vdm_thresholds_to_db.call_count == 1
        assert mock_post_firmware_info.call_count == 0
        assert mock_update_media_setting.call_count == 1

        stop_event.is_set = MagicMock(side_effect=[False, True])
        mock_change_event.return_value = (True, {1: SFP_STATUS_REMOVED}, {})
        mock_update_status.reset_mock()
        # The unsoaked insertions above end module lifetimes and drop the cached API themselves.
        mock_sfp.remove_xcvr_api.reset_mock()
        # Test state machine: handle SFP remove event
        task.task_worker(stop_event, sfp_error_event)
        assert mock_update_status.call_count == 1
        assert mock_del_dom.call_count == 1
        mock_sfp.remove_xcvr_api.assert_called_once()

    @patch('time.sleep', MagicMock())
    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd._wrapper_soak_sfp_insert_event', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.init', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._mapping_event_from_change_event', MagicMock(return_value=NORMAL_EVENT))
    @patch('xcvrd.xcvrd.helper_logger.log_error')
    @patch('xcvrd.xcvrd_utilities.common.get_port_device')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask._get_port_change_event')
    @patch('xcvrd.xcvrd_utilities.common.del_port_sfp_dom_info_from_db', MagicMock())
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.notify_media_setting', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.post_port_info_to_db')
    @patch('xcvrd.xcvrd_utilities.common.update_port_transceiver_status_table_sw')
    def test_SfpStateUpdateTask_task_worker_ignores_ports_not_in_obj_dict(self, mock_update_status, mock_post_sfp_info,
                                                                          mock_change_event, mock_get_port_device,
                                                                          mock_log_error):
        """Events for physical ports the task was not given (e.g. CPO ports on the SFP stream) are skipped."""
        OWNED_PORT, FOREIGN_PORT = 1, 2
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', OWNED_PORT, 0, PortChangeEvent.PORT_ADD))
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet8', FOREIGN_PORT, 0, PortChangeEvent.PORT_ADD))
        stop_event = threading.Event()
        sfp_error_event = threading.Event()
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, {OWNED_PORT: MagicMock()}, stop_event, sfp_error_event)
        task.cmis_presence_callback = MagicMock()
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        task.dom_db_utils.post_port_dom_thresholds_to_db = MagicMock()
        task.vdm_db_utils.post_port_vdm_thresholds_to_db = MagicMock()
        mock_post_sfp_info.return_value = None
        mock_device = MagicMock()
        mock_get_port_device.return_value = mock_device

        # Insert on both ports (string keys, as platforms report them); only the owned port is processed
        mock_change_event.return_value = (True, {str(OWNED_PORT): SFP_STATUS_INSERTED, str(FOREIGN_PORT): SFP_STATUS_INSERTED}, {})
        stop_event.is_set = MagicMock(side_effect=[False, True])
        task.task_worker(stop_event, sfp_error_event)
        presence_calls = [call([], task.port_mapping, task.xcvr_table_helper, inventory={OWNED_PORT}),
                          call([], task.port_mapping, task.xcvr_table_helper, soaked={OWNED_PORT}),
                          call([(OWNED_PORT, SFP_STATUS_INSERTED)], task.port_mapping, task.xcvr_table_helper)]
        assert task.cmis_presence_callback.call_args_list == presence_calls
        mock_update_status.assert_called_once()
        assert mock_update_status.call_args[0][0] == 'Ethernet0'
        mock_post_sfp_info.assert_called_once()
        assert mock_post_sfp_info.call_args[0][0] == 'Ethernet0'
        assert 'Ethernet8' not in task.retry_eeprom_set
        assert any(f'port {FOREIGN_PORT} ' in str(call) for call in mock_log_error.call_args_list)

        # Removal on the foreign port alone: nothing is processed and no device API is touched
        mock_update_status.reset_mock()
        mock_post_sfp_info.reset_mock()
        mock_get_port_device.reset_mock()
        mock_change_event.return_value = (True, {str(FOREIGN_PORT): SFP_STATUS_REMOVED}, {})
        stop_event.is_set = MagicMock(side_effect=[False, True])
        task.task_worker(stop_event, sfp_error_event)
        mock_update_status.assert_not_called()
        mock_post_sfp_info.assert_not_called()
        mock_get_port_device.assert_not_called()
        mock_device.remove_xcvr_api.assert_not_called()
        assert task.cmis_presence_callback.call_args_list == presence_calls

    @pytest.mark.parametrize("busy, gap, swap, absent_at, polls, calls, revoked_at", [
        # A platform that announces present modules on its first poll, then reports a real swap.
        (None, False, False, None,
         [(0, {'1': SFP_STATUS_INSERTED}), (0.5, {}), (2.5, {}), (50, {'1': SFP_STATUS_INSERTED}),
          (51, {'1': SFP_STATUS_INSERTED}), (52, {}), (53.5, {})],
         # First-poll inventory keeps its decoder; the replacement drops it before CMIS or inventory use it.
         [(2.5, SFP_STATUS_INSERTED), (2.5, 'read'), (50, SFP_STATUS_REMOVED),
          (53.5, 'evict'), (53.5, SFP_STATUS_INSERTED), (53.5, 'read')], 50),
        # A platform that filters its first sample: a later insert-only change is a new module lifetime.
        (None, False, False, None, [(0, {}), (100, {'1': SFP_STATUS_INSERTED}), (101, {}), (103, {})],
         [(100, SFP_STATUS_REMOVED), (103, 'evict'), (103, SFP_STATUS_INSERTED), (103, 'read')], 100),
        # The SFP task saw the cage empty before its first poll (proof revoked at once), so a
        # first-poll insertion is a new lifetime: CMIS blocks it until the soaked insertion.
        (None, True, False, None, [(0, {'1': SFP_STATUS_INSERTED}), (0.5, {}), (2.5, {})],
         [(2.5, 'evict'), (2.5, SFP_STATUS_INSERTED), (2.5, 'read')], None),
        # A module swapped between the startup probe and the first poll: a fresh identity read
        # after the soak revokes proof and rebuilds the decoder before the inventory read.
        (None, False, True, None, [(0, {'1': SFP_STATUS_INSERTED}), (0.5, {}), (2.5, {})],
         [(2.5, 'evict'), (2.5, SFP_STATUS_INSERTED), (2.5, 'read')], 2.5),
        # CMIS saw the cage empty during the first-sample soak; the matured insertion is a new lifetime.
        (None, False, False, 1, [(0, {'1': SFP_STATUS_INSERTED}), (1, {}), (2.5, {})],
         [(2.5, 'evict'), (2.5, SFP_STATUS_INSERTED), (2.5, 'read')], 1),
        # A write holds the cage when the insertion matures; a second raw insertion during the hold
        # restarts the soak, so the insertion is reported once, a full delay after the latest edge.
        ((0, 4), False, False, None,
         [(0, {}), (0.5, {'1': SFP_STATUS_INSERTED}), (1, {}), (2.6, {}), (3.5, {'1': SFP_STATUS_INSERTED}),
          (4, {}), (5, {}), (5.6, {}), (6, {})],
         [(0.5, SFP_STATUS_REMOVED), (5.6, 'evict'), (5.6, SFP_STATUS_INSERTED), (5.6, 'read')], 0.5),
    ], ids=['announce-first-poll', 'insert-only', 'inventory-gap', 'first-poll-swap', 'absent-during-soak',
            'repeated-insert-while-busy'])
    @patch('xcvrd.xcvrd.MGMT_INIT_TIME_DELAY_SECS', 2)
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.init', MagicMock())
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.notify_media_setting', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.post_port_info_to_db', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.update_port_transceiver_status_table_sw', MagicMock())
    def test_SfpStateUpdateTask_insertion_soak_revokes_before_reinit(self, busy, gap, swap, absent_at, polls, calls,
                                                                     revoked_at):
        mapping = PortMapping()
        mapping.handle_port_change_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        device = MagicMock()
        device.get_presence.return_value = True
        stop = threading.Event()
        cmis = CmisManagerTask(DEFAULT_NAMESPACE, mapping, {1: device}, stop)
        cmis._startup_modules[1] = (b'\x01\x02\x03', 'SERIAL')
        cmis._probe_identity = MagicMock(return_value=(b'\x01\x02\x03', 'OTHER' if swap else 'SERIAL'))
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        cmis.xcvr_table_helper.get_status_sw_tbl = MagicMock(return_value=table)
        table.set('Ethernet0', [('cmis_state', CMIS_STATE_READY), ('cmis_default_adopted_boot_id', 'BOOT')])
        sfp = SfpStateUpdateTask(DEFAULT_NAMESPACE, mapping, {1: device}, stop, threading.Event())
        sfp.xcvr_table_helper = MagicMock()
        sfp.xcvr_table_helper.get_status_sw_tbl.return_value = table
        sfp.dom_db_utils.post_port_dom_thresholds_to_db = MagicMock()
        sfp.vdm_db_utils.post_port_vdm_thresholds_to_db = MagicMock()
        now = [0]
        seen = []
        device.remove_xcvr_api.side_effect = lambda: seen.append((now[0], 'evict'))
        sfp.post_port_info_to_db = MagicMock(side_effect=lambda *args, **kwargs: seen.append((now[0], 'read')))
        sfp.cmis_presence_callback = MagicMock(side_effect=lambda events, *args, **kwargs: (
            seen.extend((now[0], status) for _, status in events),
            cmis.on_physical_presence_events(events, *args, **kwargs))[1])
        sfp.cmis_absence_callback = cmis.revoke_absent_startup_modules
        sfp.cmis_evict_callback = cmis.evict_xcvr_api
        markers = []

        def poll(timeout):
            markers.append(table.hget('Ethernet0', 'cmis_default_adopted_boot_id'))
            now[0], events = polls[len(markers) - 1]
            if busy and now[0] == busy[0]:
                # A CMIS write in progress on the cage.
                cmis._write_gate(1).acquire()
            if busy and now[0] == busy[1]:
                cmis._write_gate(1).release()
            if now[0] == absent_at:
                # The CMIS worker sees the cage empty while the first-sample insertion soaks.
                cmis.port_obj_dict[1].get_presence.return_value = False
                table.set('Ethernet0', [('cmis_state', CMIS_STATE_INSERTED)])
                cmis.port_dict['Ethernet0'].update(host_tx_ready='true', admin_status='up')
                cmis.process_single_lport('Ethernet0', {'index': 1, 'speed': '800000', 'lanes': '1,2,3,4'})
                cmis.port_obj_dict[1].get_presence.return_value = True
            if len(markers) == len(polls):
                stop.set()
            return True, dict(events), {}

        sfp._get_port_change_event = poll
        if gap:
            sfp._report_absent(1, mapping)
        clock = MagicMock()
        clock.time.side_effect = lambda: now[0]
        with patch('xcvrd.xcvrd.time', clock), patch('xcvrd.xcvrd_utilities.common.get_port_device', return_value=device):
            sfp.task_worker(stop, sfp.sfp_error_event)
        # Proof ends at the raw insertion poll; CMIS reinit waits for the soaked insertion.
        assert seen == calls
        removed = [t for t, _ in polls].index(revoked_at) if revoked_at is not None else -1
        assert markers[:removed + 1] == [(True, 'BOOT')] * (removed + 1)
        assert all(marker[1] in (None, '') for marker in markers[removed + 1:])
        cmis._handle_physical_presence_events()
        assert common.get_cmis_state_from_state_db('Ethernet0', table) == CMIS_STATE_INSERTED
        assert 1 not in cmis._startup_modules

    @pytest.mark.parametrize("polls", [
        [{'1': SFP_STATUS_REMOVED}, {'2': SFP_STATUS_REMOVED}, 'resume', {}],
        [{}, {'1': SFP_STATUS_INSERTED}, {}, {}, {'2': SFP_STATUS_REMOVED}, 'resume', {}, {}],
        # First-sample inventory whose identity changed since the startup probe.
        [{'1': SFP_STATUS_INSERTED}, {}, {}, {'2': SFP_STATUS_REMOVED}, 'resume', {}, {}],
    ], ids=['removal', 'insert-only', 'first-poll-swap'])
    @patch('xcvrd.xcvrd.MGMT_INIT_TIME_DELAY_SECS', 0)
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.notify_media_setting', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.update_port_transceiver_status_table_sw', MagicMock())
    def test_SfpStateUpdateTask_cage_write_does_not_block_poller(self, polls):
        mapping = PortMapping()
        devices = {1: MagicMock(), 2: MagicMock()}
        for lport, pport in (('Ethernet0', 1), ('Ethernet8', 2)):
            mapping.handle_port_change_event(PortChangeEvent(lport, pport, 0, PortChangeEvent.PORT_ADD))
            devices[pport].get_presence.return_value = True
        stop = threading.Event()
        cmis = CmisManagerTask(DEFAULT_NAMESPACE, mapping, devices, stop)
        cmis._startup_modules.update({1: (b'\x01\x02\x03', 'ONE'), 2: (b'\x01\x02\x03', 'TWO')})
        cmis._probe_identity = MagicMock(return_value=(b'\x01\x02\x03', 'NEW'))
        table = Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE)
        cmis.xcvr_table_helper.get_status_sw_tbl = MagicMock(return_value=table)
        for lport in ('Ethernet0', 'Ethernet8'):
            table.set(lport, [('cmis_state', CMIS_STATE_READY), ('cmis_default_adopted_boot_id', 'BOOT')])
        sfp = SfpStateUpdateTask(DEFAULT_NAMESPACE, mapping, devices, stop, threading.Event())
        sfp.xcvr_table_helper = MagicMock()
        sfp.xcvr_table_helper.get_status_sw_tbl.return_value = table
        sfp.init = MagicMock()
        order = []
        sfp.post_port_info_to_db = MagicMock(side_effect=lambda lport, *args, **kwargs: order.append(('read', lport)))
        sfp.post_port_thresholds_to_db = MagicMock()
        sfp.delete_port_data_from_db = MagicMock()
        sfp.cmis_presence_callback = cmis.on_physical_presence_events
        sfp.cmis_evict_callback = cmis.evict_xcvr_api
        for pport, device in devices.items():
            device.remove_xcvr_api.side_effect = lambda pport=pport: order.append(('evict', pport))
        entered, resume = threading.Event(), threading.Event()
        api = MagicMock()
        api.set_application.side_effect = lambda *args: (entered.set(), resume.wait(5))
        writer = threading.Thread(target=cmis._write, args=('Ethernet0', api.set_application, 0xf0, 1, 0))
        remaining = list(polls)
        held = []

        def poll(timeout):
            events = remaining.pop(0)
            if events == 'resume':
                # Cage 2 was handled while the write on cage 1 was still in progress.
                held.append((list(order), table.hget('Ethernet8', 'cmis_default_adopted_boot_id')[1],
                             table.hget('Ethernet0', 'cmis_default_adopted_boot_id')[1]))
                resume.set()
                writer.join(5)
                events = {}
            if not remaining:
                stop.set()
            return True, dict(events), {}

        sfp._get_port_change_event = poll
        try:
            writer.start()
            assert entered.wait(5)
            sfp.task_worker(stop, sfp.sfp_error_event)
        finally:
            resume.set()
            writer.join(5)
        (before, marker8, marker0), = held
        assert marker8 in (None, '') and marker0 in (None, '')
        assert ('evict', 2) in before
        assert ('evict', 1) not in before and ('read', 'Ethernet0') not in before
        assert order.count(('evict', 1)) == 1
        if ('read', 'Ethernet0') in order:
            # The held insertion is read only through the fresh decoder.
            assert order.index(('evict', 1)) < order.index(('read', 'Ethernet0'))
        if polls[0] != {'1': SFP_STATUS_REMOVED}:
            assert ('read', 'Ethernet0') in order

    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.get_port_device')
    def test_SfpStateUpdateTask_batch_removals_before_io(self, get_device):
        mapping = PortMapping()
        devices = {1: MagicMock(), 2: MagicMock()}
        for pport, lport, asic in ((1, 'Ethernet0', 0), (2, 'Ethernet8', 0), (2, 'Ethernet12', 1)):
            mapping.handle_port_change_event(PortChangeEvent(lport, pport, asic, PortChangeEvent.PORT_ADD))
            devices[pport].get_presence.return_value = True
        stop = threading.Event()
        cmis = CmisManagerTask(DEFAULT_NAMESPACE, mapping, devices, stop)
        cmis._startup_modules.update({1: (b'\x01\x02\x03', 'FIRST'), 2: (b'\x01\x02\x03', 'SECOND')})
        tables = {asic: Table("STATE_DB", TRANSCEIVER_STATUS_SW_TABLE) for asic in (0, 1)}
        table = tables[0]
        cmis.xcvr_table_helper.get_status_sw_tbl = MagicMock(side_effect=tables.__getitem__)
        cmis.update_port_transceiver_status_table_sw_cmis_state('Ethernet0', CMIS_STATE_READY, default_adopted=True)
        cmis.update_port_transceiver_status_table_sw_cmis_state('Ethernet8', CMIS_STATE_DP_PRE_INIT_CHECK)
        tables[1].set('Ethernet12', [('cmis_state', CMIS_STATE_READY),
                                     ('cmis_default_adopted_boot_id', cmis._boot_id)])
        sfp = SfpStateUpdateTask(DEFAULT_NAMESPACE, mapping, devices, stop, threading.Event())
        sfp.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet12', 2, 1, PortChangeEvent.PORT_REMOVE))
        sfp.port_mapping.handle_port_change_event(PortChangeEvent('Ethernet16', 2, 1, PortChangeEvent.PORT_ADD))
        tables[1].set('Ethernet16', [('cmis_state', CMIS_STATE_READY),
                                     ('cmis_default_adopted_boot_id', cmis._boot_id)])
        sfp.xcvr_table_helper.get_status_sw_tbl = MagicMock(side_effect=tables.__getitem__)
        sfp.xcvr_table_helper.get_state_port_tbl = MagicMock()
        sfp.cmis_presence_callback = cmis.on_physical_presence_events
        sfp.init = MagicMock()
        sfp.delete_port_data_from_db = MagicMock()
        get_device.side_effect = devices.get

        def get_batch(timeout):
            stop.set()
            return True, {'1': SFP_STATUS_REMOVED, '2': SFP_STATUS_REMOVED}, {}

        def finish_second_adoption():
            assert table.hget('Ethernet0', 'cmis_default_adopted_boot_id') == (False, None)
            assert tables[1].hget('Ethernet12', 'cmis_default_adopted_boot_id') == (False, None)
            assert tables[1].hget('Ethernet16', 'cmis_default_adopted_boot_id') == (False, None)
            # CMIS finished validating the second cage before the SFP batch arrived.
            assert not cmis.update_port_transceiver_status_table_sw_cmis_state(
                'Ethernet8', CMIS_STATE_READY, default_adopted=True)

        sfp._get_port_change_event = get_batch
        devices[1].remove_xcvr_api.side_effect = finish_second_adoption
        sfp.task_worker(stop, sfp.sfp_error_event)
        devices[1].remove_xcvr_api.assert_called_once()
        cmis._handle_physical_presence_events()
        for lport, asic in mapping.logical_to_asic.items():
            assert common.get_cmis_state_from_state_db(lport, tables[asic]) == CMIS_STATE_REMOVED
            assert tables[asic].hget(lport, 'cmis_default_adopted_boot_id') == (True, '')

    def make_mixed_ownership_task(self):
        """A task owning physical port 1 (Ethernet0), with a foreign port 2 (Ethernet8) also in the mapping."""
        OWNED_PORT, FOREIGN_PORT = 1, 2
        port_mapping = PortMapping()
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet0', OWNED_PORT, 0, PortChangeEvent.PORT_ADD))
        port_mapping.handle_port_change_event(PortChangeEvent('Ethernet8', FOREIGN_PORT, 0, PortChangeEvent.PORT_ADD))
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, port_mapping, {OWNED_PORT: MagicMock()},
                                  threading.Event(), threading.Event())
        task.xcvr_table_helper = XcvrTableHelper(DEFAULT_NAMESPACE)
        return task

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.helper_logger.log_error')
    def test_SfpStateUpdateTask_get_owned_physical_ports(self, mock_log_error):
        """The physical ports of a logical port are returned only if every one of them is in port_obj_dict."""
        task = self.make_mixed_ownership_task()
        assert task._get_owned_physical_ports('Ethernet0', task.port_mapping) == [1]
        assert task._get_owned_physical_ports('Ethernet8', task.port_mapping) is None
        mock_log_error.assert_not_called()

        # A port with no physical mapping is not owned, with an error
        with patch.object(task.port_mapping, 'logical_port_name_to_physical_port_list', return_value=None):
            assert task._get_owned_physical_ports('Ethernet0', task.port_mapping) is None
        mock_log_error.assert_called_once()
        assert "'Ethernet0'" in mock_log_error.call_args.args[0]
        mock_log_error.reset_mock()

        # A ganged port is owned only if all of its members are; a partially owned one is an error
        task.port_obj_dict[3] = MagicMock()
        with patch.object(task.port_mapping, 'logical_port_name_to_physical_port_list', return_value=[1, 3]):
            assert task._get_owned_physical_ports('Ethernet0', task.port_mapping) == [1, 3]
        mock_log_error.assert_not_called()
        with patch.object(task.port_mapping, 'logical_port_name_to_physical_port_list', return_value=[1, 2]):
            assert task._get_owned_physical_ports('Ethernet0', task.port_mapping) is None
        mock_log_error.assert_called_once()
        assert "'Ethernet0'" in mock_log_error.call_args.args[0]
        assert "[2]" in mock_log_error.call_args.args[0]
        assert task._is_owned_physical_port(1)
        assert not task._is_owned_physical_port(2)

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.media_settings_parser.notify_media_setting', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common.update_port_transceiver_status_table_sw')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.post_port_info_to_db')
    def test_SfpStateUpdateTask_init_skips_ports_not_in_obj_dict(self, mock_post_sfp_info, mock_update_status):
        """During init, transceiver info, thresholds and status are only posted for the ports this task owns."""
        task = self.make_mixed_ownership_task()
        task.dom_db_utils.post_port_dom_thresholds_to_db = MagicMock()
        task.vdm_db_utils.post_port_vdm_thresholds_to_db = MagicMock()
        mock_post_sfp_info.return_value = None
        stop_event = threading.Event()

        task._post_port_sfp_info_and_dom_thr_to_db_once(task.port_mapping, task.xcvr_table_helper, stop_event)
        assert [call.args[0] for call in mock_post_sfp_info.call_args_list] == ['Ethernet0']
        assert [call.args[0] for call in task.dom_db_utils.post_port_dom_thresholds_to_db.call_args_list] == ['Ethernet0']
        assert [call.args[0] for call in task.vdm_db_utils.post_port_vdm_thresholds_to_db.call_args_list] == ['Ethernet0']

        task._init_port_sfp_status_sw_tbl(task.port_mapping, task.xcvr_table_helper, stop_event)
        assert [(call.args[0], call.args[2]) for call in mock_update_status.call_args_list] == [('Ethernet0', SFP_STATUS_INSERTED)]

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.on_remove_logical_port')
    @patch('xcvrd.xcvrd.SfpStateUpdateTask.on_add_logical_port')
    def test_SfpStateUpdateTask_on_port_config_change_ignores_ports_not_in_obj_dict(self, mock_on_add, mock_on_remove):
        """Config changes for ports this task does not own update the port mapping but nothing else."""
        OWNED_PORT, FOREIGN_PORT = 1, 2
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, PortMapping(), {OWNED_PORT: MagicMock()},
                                  threading.Event(), threading.Event())

        task.on_port_config_change(PortChangeEvent('Ethernet8', FOREIGN_PORT, 0, PortChangeEvent.PORT_ADD))
        assert task.port_mapping.get_logical_to_physical('Ethernet8') == [FOREIGN_PORT]
        mock_on_add.assert_not_called()

        task.on_port_config_change(PortChangeEvent('Ethernet0', OWNED_PORT, 0, PortChangeEvent.PORT_ADD))
        assert task.port_mapping.get_logical_to_physical('Ethernet0') == [OWNED_PORT]
        mock_on_add.assert_called_once()
        assert mock_on_add.call_args.args[0].port_name == 'Ethernet0'

        task.on_port_config_change(PortChangeEvent('Ethernet8', FOREIGN_PORT, 0, PortChangeEvent.PORT_REMOVE))
        assert task.port_mapping.get_logical_to_physical('Ethernet8') is None
        mock_on_remove.assert_not_called()

        task.on_port_config_change(PortChangeEvent('Ethernet0', OWNED_PORT, 0, PortChangeEvent.PORT_REMOVE))
        assert task.port_mapping.get_logical_to_physical('Ethernet0') is None
        mock_on_remove.assert_called_once()
        assert mock_on_remove.call_args.args[0].port_name == 'Ethernet0'

    @patch('xcvrd.xcvrd.XcvrTableHelper', MagicMock())
    def test_SfpStateUpdateTask_on_port_config_change_updates_mapping_before_add(self):
        task = SfpStateUpdateTask(DEFAULT_NAMESPACE, PortMapping(), {1: MagicMock()},
                                  threading.Event(), threading.Event())
        seen = []
        with patch.object(task, 'on_add_logical_port',
                          side_effect=lambda event: seen.append(task.port_mapping.get_logical_to_physical(event.port_name))):
            task.on_port_config_change(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_ADD))
        assert seen == [[1]]

    @patch('xcvrd.dom.dom_mgr.XcvrTableHelper', MagicMock())
    def test_DomInfoUpdateTask_on_port_update_event_filters_unowned_ports(self):
        """Only link changes on ports in port_obj_dict are queued"""
        port_mapping = PortMapping()
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)

        # Owned port is queued
        task.on_port_update_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                                  {}, 'APPL_DB', 'PORT_TABLE'))
        assert set(task.link_change_affected_ports) == {1}

        # Port owned by another task (e.g. a CPO port) is dropped on enqueue
        task.on_port_update_event(PortChangeEvent('Ethernet8', 2, 0, PortChangeEvent.PORT_SET,
                                                  {}, 'APPL_DB', 'PORT_TABLE'))
        assert set(task.link_change_affected_ports) == {1}

        # Event without an index is dropped on enqueue
        task.on_port_update_event(PortChangeEvent('Ethernet16', -1, 0, PortChangeEvent.PORT_SET,
                                                  {}, 'APPL_DB', 'PORT_TABLE'))
        assert set(task.link_change_affected_ports) == {1}

        # Non-APPL_DB events are ignored regardless of ownership
        task.on_port_update_event(PortChangeEvent('Ethernet0', 1, 0, PortChangeEvent.PORT_SET,
                                                  {}, 'CONFIG_DB', 'PORT'))
        assert set(task.link_change_affected_ports) == {1}

    @patch('xcvrd.dom.dom_mgr.XcvrTableHelper', MagicMock())
    def test_DomInfoUpdateTask_check_port_update(self):
        """Test the check_port_update method with various scenarios"""
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        task.xcvr_table_helper = MagicMock()

        # Create a mock port_change_observer
        mock_port_change_observer = MagicMock()
        mock_port_change_observer.handle_port_update_event = MagicMock()

        # Mock update_port_db_diagnostics_on_link_change
        task.update_port_db_diagnostics_on_link_change = MagicMock()

        # Test 1: No link change affected ports
        task.link_change_affected_ports = {}
        task.check_port_update(mock_port_change_observer, 1000)
        mock_port_change_observer.handle_port_update_event.assert_called_once_with(1000)
        assert task.update_port_db_diagnostics_on_link_change.call_count == 0

        # Test 2: Link change affected port with time in the past (should trigger update)
        mock_port_change_observer.handle_port_update_event.reset_mock()
        task.update_port_db_diagnostics_on_link_change.reset_mock()
        past_time = datetime.datetime.now() - datetime.timedelta(seconds=5)
        task.link_change_affected_ports = {0: past_time}
        task.check_port_update(mock_port_change_observer, 100)
        mock_port_change_observer.handle_port_update_event.assert_called_once_with(100)
        task.update_port_db_diagnostics_on_link_change.assert_called_once_with(0)
        assert 0 not in task.link_change_affected_ports

        # Test 3: Link change affected port with time in the future (should not trigger update)
        mock_port_change_observer.handle_port_update_event.reset_mock()
        task.update_port_db_diagnostics_on_link_change.reset_mock()
        future_time = datetime.datetime.now() + datetime.timedelta(seconds=5)
        task.link_change_affected_ports = {4: future_time}
        task.check_port_update(mock_port_change_observer, 1000)
        mock_port_change_observer.handle_port_update_event.assert_called_once_with(1000)
        assert task.update_port_db_diagnostics_on_link_change.call_count == 0
        assert 4 in task.link_change_affected_ports

        # Test 4: Multiple link change affected ports, some ready, some not
        mock_port_change_observer.handle_port_update_event.reset_mock()
        task.update_port_db_diagnostics_on_link_change.reset_mock()
        past_time1 = datetime.datetime.now() - datetime.timedelta(seconds=2)
        past_time2 = datetime.datetime.now() - datetime.timedelta(seconds=1)
        future_time = datetime.datetime.now() + datetime.timedelta(seconds=5)
        task.link_change_affected_ports = {
            0: past_time1,
            8: past_time2,
            12: future_time
        }
        task.check_port_update(mock_port_change_observer, 1000)
        mock_port_change_observer.handle_port_update_event.assert_called_once_with(1000)
        assert task.update_port_db_diagnostics_on_link_change.call_count == 2
        # Check that the two past ports were processed
        calls = [call[0][0] for call in task.update_port_db_diagnostics_on_link_change.call_args_list]
        assert 0 in calls
        assert 8 in calls
        # Future port should still be in the dict
        assert 12 in task.link_change_affected_ports
        assert 0 not in task.link_change_affected_ports
        assert 8 not in task.link_change_affected_ports

        # Test 5: Stop event is set during processing
        mock_port_change_observer.handle_port_update_event.reset_mock()
        task.update_port_db_diagnostics_on_link_change.reset_mock()
        task.task_stopping_event.set()
        past_time = datetime.datetime.now() - datetime.timedelta(seconds=1)
        task.link_change_affected_ports = {16: past_time}
        task.check_port_update(mock_port_change_observer, 1000)
        mock_port_change_observer.handle_port_update_event.assert_called_once_with(1000)
        # Should break early and not process the port
        assert task.update_port_db_diagnostics_on_link_change.call_count == 0
        assert 16 in task.link_change_affected_ports

    @patch('xcvrd.dom.dom_mgr.XcvrTableHelper', MagicMock())
    @patch('xcvrd.xcvrd_utilities.common._wrapper_get_presence', MagicMock(return_value=True))
    @patch('xcvrd.xcvrd_utilities.sfp_status_helper.detect_port_in_error_status', MagicMock(return_value=False))
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_sfp_firmware_info_to_db', MagicMock(return_value=True))
    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('xcvrd.xcvrd_utilities.port_event_helper.PortChangeObserver')
    @patch('xcvrd.xcvrd_utilities.port_event_helper.subscribe_port_config_change', MagicMock(return_value=(None, None)))
    @patch('xcvrd.xcvrd_utilities.port_event_helper.handle_port_config_change', MagicMock())
    @patch('xcvrd.dom.dom_mgr.DomInfoUpdateTask.post_port_pm_info_to_db')
    def test_DomInfoUpdateTask_scheduling_uses_loop_start_time(self, mock_post_pm_info, mock_observer_class):
        """
        Test that the scheduling logic uses the loop-start timestamp instead of loop-end timestamp.
        This verifies that even if per-iteration processing takes a long time, the next update time
        is based on when the loop started, not when it ended, preventing timing drift.

        The test simulates:
        - Iteration 1: starts at T=0, processing takes 5 seconds (ends at T=5)
        - If correct: next update scheduled at T=0+60=60
        - If wrong (using loop end): next update scheduled at T=5+60=65
        - Iteration 2: starts at T=61
        - If correct: update triggers (61 >= 60), processes, schedules next at T=61+60=121
        - If wrong: update doesn't trigger yet (61 < 65), which we can detect
        """
        port_mapping = PortMapping()
        mock_sfp_obj_dict = {1: MagicMock()}
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager)
        task.xcvr_table_helper = MagicMock()

        # Set a non-zero dom_update_interval to test the scheduling logic
        task.dom_update_interval = 60

        # Mock the port change observer
        mock_observer_instance = MagicMock()
        mock_observer_instance.handle_port_update_event = MagicMock()
        mock_observer_class.return_value = mock_observer_instance

        # Setup port mapping with one port
        task.port_mapping.physical_to_logical = {1: ['Ethernet0']}
        task.port_mapping.get_asic_id_for_logical_port = MagicMock(return_value=0)
        task.get_dom_polling_from_config_db = MagicMock(return_value='enabled')
        task.is_port_in_cmis_initialization_process = MagicMock(return_value=False)

        # Mock all the DB update methods
        task.dom_db_utils = MagicMock()
        task.status_db_utils = MagicMock()
        task.vdm_utils = MagicMock()
        task.vdm_utils.is_transceiver_vdm_supported = MagicMock(return_value=False)

        # Strategy: Every call to now() advances time by 1 second.
        # When the DOM polling function is called, we advance time by 30 seconds to simulate long processing.
        # This lets us verify that scheduling uses loop start time, not loop end time: if loop end were used,
        # the next iteration's DOM polling would be ~90s after the first, instead of ~60s.
        base_time = datetime.datetime(2024, 1, 1, 12, 0, 0)
    
        current_time = [base_time]
        first_dom_loop_start_time = [None]
        second_dom_loop_start_time = [None]
        dom_call_count = [0]
    
        def mock_now():
            # Advance time by 1 second on each call
            current_time[0] = current_time[0] + datetime.timedelta(seconds=1)
            return current_time[0]
    
        # Wrap the DOM polling function to track when it's called and simulate long processing
        dom_sensor_mock = task.dom_db_utils.post_port_dom_sensor_info_to_db
    
        def dom_sensor_side_effect(logical_port_name):
            dom_call_count[0] += 1
        
            if dom_call_count[0] == 1:
                # Approximate loop-start time for first iteration
                first_dom_loop_start_time[0] = current_time[0]
                # Simulate long processing: advance time by 30 seconds
                current_time[0] = current_time[0] + datetime.timedelta(seconds=30)
            elif dom_call_count[0] == 2:
                # Approximate loop-start time for second iteration
                second_dom_loop_start_time[0] = current_time[0]
                # Simulate long processing again
                current_time[0] = current_time[0] + datetime.timedelta(seconds=30)
        
            # We don't need to call the original MagicMock explicitly; returning None is fine.
            return None
    
        dom_sensor_mock.side_effect = dom_sensor_side_effect
    
        # Patch datetime.datetime.now in the dom_mgr module
        with patch('xcvrd.dom.dom_mgr.datetime.datetime') as mock_datetime:
            mock_datetime.now = MagicMock(side_effect=mock_now)
            mock_datetime.timedelta = datetime.timedelta
        
            # Stop the task after we've seen two DOM DB updates
            def mock_is_set():
                return dom_call_count[0] >= 2
        
            task.task_stopping_event.is_set = MagicMock(side_effect=mock_is_set)
        
            # Run the task worker
            task.task_worker()
        
        # We expect two periodic DOM updates to have happened
        assert dom_call_count[0] >= 2, \
            f"Expected at least 2 DOM sensor DB updates, got {dom_call_count[0]}"
    
        assert first_dom_loop_start_time[0] is not None and second_dom_loop_start_time[0] is not None, \
            "DOM sensor DB updates did not run twice as expected"
    
        delta = (second_dom_loop_start_time[0] - first_dom_loop_start_time[0]).total_seconds()
    
        # If scheduling uses loop-start time, the gap between iterations should be close to
        # dom_update_interval (60s) and significantly less than 90s (which would
        # include the simulated 30s processing time).
        assert delta < 70, \
            f"Expected time between iterations to be based on loop-start time (~60s), got {delta} seconds"
    
        # Also verify that the other DOM-related DB methods ran at least twice
        assert task.dom_db_utils.post_port_dom_sensor_info_to_db.call_count >= 2, \
            f"Expected at least 2 calls (one per iteration), got {task.dom_db_utils.post_port_dom_sensor_info_to_db.call_count}"
        assert task.dom_db_utils.post_port_dom_flags_to_db.call_count >= 2, \
            f"Expected at least 2 calls, got {task.dom_db_utils.post_port_dom_flags_to_db.call_count}"
        assert task.status_db_utils.post_port_transceiver_hw_status_to_db.call_count >= 2, \
            f"Expected at least 2 calls, got {task.status_db_utils.post_port_transceiver_hw_status_to_db.call_count}"
        assert task.status_db_utils.post_port_transceiver_hw_status_flags_to_db.call_count >= 2, \
            f"Expected at least 2 calls, got {task.status_db_utils.post_port_transceiver_hw_status_flags_to_db.call_count}"

    def test_DomInfoUpdateTask_dom_update_interval_parameter(self):
        """Test that DomInfoUpdateTask correctly handles dom_update_interval parameter"""
        port_mapping = PortMapping()
        mock_sfp_obj_dict = MagicMock()
        stop_event = threading.Event()
        mock_cmis_manager = MagicMock()

        # Test 1: When dom_update_interval is None, should use DEFAULT_DOM_INFO_UPDATE_PERIOD_SECS
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, None)
        assert task.dom_update_interval == task.DEFAULT_DOM_INFO_UPDATE_PERIOD_SECS
        assert task.dom_update_interval == 60

        # Test 2: When dom_update_interval is 0, should use 0
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 0)
        assert task.dom_update_interval == 0

        # Test 3: When dom_update_interval is a custom value, should use that value
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 120)
        assert task.dom_update_interval == 120

        # Test 4: When dom_update_interval is 1000, should use 1000
        task = DomInfoUpdateTask(DEFAULT_NAMESPACE, port_mapping, mock_sfp_obj_dict, stop_event, mock_cmis_manager, 1000)
        assert task.dom_update_interval == 1000

        # Test 5: Verify that DEFAULT_DOM_INFO_UPDATE_PERIOD_SECS is not modified
        assert DomInfoUpdateTask.DEFAULT_DOM_INFO_UPDATE_PERIOD_SECS == 60

    def test_DaemonXcvrd_dom_update_interval_parameter(self):
        """Test that DaemonXcvrd correctly handles and passes dom_update_interval parameter"""
        # Test 1: When dom_update_interval is None
        daemon = DaemonXcvrd(SYSLOG_IDENTIFIER, skip_cmis_mgr=False, enable_sff_mgr=False,
                            dom_temperature_poll_interval=None, dom_update_interval=None)
        assert daemon.dom_update_interval is None

        # Test 2: When dom_update_interval is 0
        daemon = DaemonXcvrd(SYSLOG_IDENTIFIER, skip_cmis_mgr=False, enable_sff_mgr=False,
                            dom_temperature_poll_interval=None, dom_update_interval=0)
        assert daemon.dom_update_interval == 0

        # Test 3: When dom_update_interval is a custom value
        daemon = DaemonXcvrd(SYSLOG_IDENTIFIER, skip_cmis_mgr=False, enable_sff_mgr=False,
                            dom_temperature_poll_interval=None, dom_update_interval=120)
        assert daemon.dom_update_interval == 120

        # Test 4: When dom_update_interval is 1000
        daemon = DaemonXcvrd(SYSLOG_IDENTIFIER, skip_cmis_mgr=False, enable_sff_mgr=False,
                            dom_temperature_poll_interval=None, dom_update_interval=1000)
        assert daemon.dom_update_interval == 1000

def wait_until(total_wait_time, interval, call_back, *args, **kwargs):
    wait_time = 0
    while wait_time <= total_wait_time:
        try:
            if call_back(*args, **kwargs):
                return True
        except:
            pass
        time.sleep(interval)
        wait_time += interval
    return False

class TestOpticSiParser(object):
    def test_match_optics_si_key_regex_error(self):
        """Test _match_optics_si_key with invalid regex pattern (lines 31-32, 34)"""
        from xcvrd.xcvrd_utilities.optics_si_parser import _match_optics_si_key

        # Test with invalid regex pattern that causes re.error
        dict_key = "[invalid regex"  # Unclosed bracket causes regex error
        key = "VENDOR-1234"
        vendor_name_str = "VENDOR"

        # Should fall back to string comparison and return True for exact match
        result = _match_optics_si_key(dict_key, key, vendor_name_str)
        assert result == False  # No exact string match

        # Test with exact string match after regex error
        result = _match_optics_si_key(dict_key, dict_key, vendor_name_str)
        assert result == True  # Exact string match

    def test_match_optics_si_key_fallback_string_match(self):
        """Test _match_optics_si_key fallback string comparison (line 37)"""
        from xcvrd.xcvrd_utilities.optics_si_parser import _match_optics_si_key

        # Test with invalid regex that falls back to string comparison
        dict_key = "[invalid"
        key = "VENDOR-1234"
        vendor_name_str = "VENDOR"

        # Test exact key match
        result = _match_optics_si_key(key, key, vendor_name_str)
        assert result == True

        # Test vendor name match
        result = _match_optics_si_key(vendor_name_str, key, vendor_name_str)
        assert result == True

        # Test split key match
        result = _match_optics_si_key("VENDOR", key, vendor_name_str)
        assert result == True

    def test_get_port_media_settings_speed_key_missing(self):
        """Test _get_port_media_settings when SPEED_KEY not in optics_si_dict (line 126)"""
        from xcvrd.xcvrd_utilities.optics_si_parser import _get_port_media_settings
        import xcvrd.xcvrd_utilities.optics_si_parser as parser

        original_dict = parser.g_optics_si_dict
        parser.g_optics_si_dict = {
            'PORT_MEDIA_SETTINGS': {
                '5': {
                    # Missing SPEED_KEY (25G_SPEED)
                }
            }
        }

        try:
            result = _get_port_media_settings(5, 25, "VENDOR-1234", "VENDOR", {'default': 'value'})
            assert result == {'default': 'value'}
        finally:
            parser.g_optics_si_dict = original_dict

    def test_get_module_vendor_key_api_none(self):
        """Test get_module_vendor_key when API is None (line 152)"""
        from xcvrd.xcvrd_utilities.optics_si_parser import get_module_vendor_key

        # Mock SFP with None API
        mock_sfp = MagicMock()
        mock_sfp.get_xcvr_api.return_value = None

        result = get_module_vendor_key(1, mock_sfp)
        assert result is None

    def test_get_module_vendor_key_vendor_name_none(self):
        """Test get_module_vendor_key when vendor name is None"""
        from xcvrd.xcvrd_utilities.optics_si_parser import get_module_vendor_key

        # Mock API with None vendor name
        mock_api = MagicMock()
        mock_api.get_manufacturer.return_value = None
        mock_sfp = MagicMock()
        mock_sfp.get_xcvr_api.return_value = mock_api

        result = get_module_vendor_key(1, mock_sfp)
        assert result is None

    def test_get_module_vendor_key_vendor_pn_none(self):
        """Test get_module_vendor_key when vendor part number is None"""
        from xcvrd.xcvrd_utilities.optics_si_parser import get_module_vendor_key

        # Mock API with None vendor part number
        mock_api = MagicMock()
        mock_api.get_manufacturer.return_value = "VENDOR"
        mock_api.get_model.return_value = None
        mock_sfp = MagicMock()
        mock_sfp.get_xcvr_api.return_value = mock_api

        result = get_module_vendor_key(1, mock_sfp)
        assert result is None

    def test_get_port_media_settings_no_values_with_empty_default(self):
        """Test _get_port_media_settings logging when port exists but has empty config and no default values"""
        from xcvrd.xcvrd_utilities.optics_si_parser import _get_port_media_settings
        import xcvrd.xcvrd_utilities.optics_si_parser as parser

        original_dict = parser.g_optics_si_dict

        # Set up scenario where:
        # 1. Port exists in PORT_MEDIA_SETTINGS but has empty configuration
        # 2. This makes len(optics_si_dict) == 0
        # 3. Default dict is empty (len(default_dict) == 0)
        parser.g_optics_si_dict = {
            'PORT_MEDIA_SETTINGS': {
                '5': {}  # Port exists but is empty - this triggers len(optics_si_dict) == 0
            }
        }

        try:
            # This should trigger the log_info line at lines 119-121
            # since len(optics_si_dict) == 0 and len(default_dict) == 0
            result = _get_port_media_settings(5, 25, "VENDOR-1234", "VENDOR", {})

            # Should return empty dict when no values found and no defaults
            assert result == {}
        finally:
            parser.g_optics_si_dict = original_dict

    def test_load_optics_si_settings_invalid_profile(self, tmp_path):
        import xcvrd.xcvrd_utilities.optics_si_parser as parser
        profile = tmp_path / "optics_si_settings.json"
        profile.write_text("[]")
        with patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs',
                   return_value=(str(tmp_path), str(tmp_path))):
            # A top-level list is not an empty profile.
            with pytest.raises(ValueError):
                parser.load_optics_si_settings()
            parser.load_optics_si_settings(tolerate_errors=True)
            assert parser.optics_si_load_failed() and parser.g_optics_si_dict == {}
            profile.write_text('{"GLOBAL_MEDIA_SETTINGS": {}}')
            # A reload clears the earlier error and settings.
            parser.load_optics_si_settings()
            assert not parser.optics_si_load_failed()
            assert parser.g_optics_si_dict == {"GLOBAL_MEDIA_SETTINGS": {}}
        parser.g_optics_si_dict = {}

    def test_load_optics_si_settings_no_file(self):
        """Test load_optics_si_settings when no file exists"""
        from xcvrd.xcvrd_utilities.optics_si_parser import load_optics_si_settings

        with patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs',
                return_value=('/nonexistent/platform', '/nonexistent/hwsku')):
            with patch('os.path.isfile', return_value=False):
                result = load_optics_si_settings()
                assert result == {}

    def test_optics_si_present_empty_dict(self):
        """Test optics_si_present when global dict is empty"""
        from xcvrd.xcvrd_utilities.optics_si_parser import optics_si_present
        import xcvrd.xcvrd_utilities.optics_si_parser as parser

        original_dict = parser.g_optics_si_dict
        parser.g_optics_si_dict = {}

        try:
            result = optics_si_present()
            assert result == False
        finally:
            parser.g_optics_si_dict = original_dict

    def test_optics_si_present_with_data(self):
        """Test optics_si_present when global dict has data"""
        from xcvrd.xcvrd_utilities.optics_si_parser import optics_si_present
        import xcvrd.xcvrd_utilities.optics_si_parser as parser

        original_dict = parser.g_optics_si_dict
        parser.g_optics_si_dict = {'some': 'data'}

        try:
            result = optics_si_present()
            assert result == True
        finally:
            parser.g_optics_si_dict = original_dict

    @pytest.mark.parametrize("optics_si_dict, expected_si, expected_precoding, expect_error", [
        (None, {}, None, False),
        ({}, {}, None, False),
        ({'ModulePrecoding': {'TP1': False, 'TP4': True}}, {}, {'TP1': False, 'TP4': True}, False),
        ({'ModulePrecoding': {'TP1': 1}}, {}, {'TP1': 1}, False),
        ({'ModulePrecoding': {}}, {}, {}, False),
        ({'OutputEqPreCursorTargetRx': {}}, {'OutputEqPreCursorTargetRx': {}}, None, False),
        ({'OutputEqPreCursorTargetRx': {}, 'ModulePrecoding': {'TP4': True}},
         {'OutputEqPreCursorTargetRx': {}}, {'TP4': True}, False),
        ({'ModulePrecoding': None}, {}, None, True),
        ({'ModulePrecoding': True}, {}, None, True),
        ({'ModulePrecoding': ['TP1']}, {}, None, True),
        ({'ModulePrecoding': {'TP1': 'false'}}, {}, None, True),
        ({'ModulePrecoding': {'TP1': 1.0}}, {}, None, True),
        ({'ModulePrecoding': {'TP1': 2}}, {}, None, True),
        ({'OutputEqPreCursorTargetRx': {}, 'ModulePrecoding': {'TP2': False}},
         {'OutputEqPreCursorTargetRx': {}}, None, True),
    ])
    def test_optics_si_split_module_precoding(self, optics_si_dict, expected_si, expected_precoding, expect_error):
        from xcvrd.xcvrd_utilities.optics_si_parser import split_module_precoding
        si_dict, precoding, error = split_module_precoding(optics_si_dict)
        assert si_dict == expected_si
        assert precoding == expected_precoding
        assert (error is not None) == expect_error
