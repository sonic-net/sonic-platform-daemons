import logging
import os
import sys
import threading
import time
import importlib.util
import importlib.machinery
def load_source(module_name, module_path):
    loader = importlib.machinery.SourceFileLoader(module_name, module_path)
    spec = importlib.util.spec_from_file_location(module_name, module_path, loader=loader)
    if module_name in sys.modules:
        module = sys.modules[module_name]
    else:
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module

# TODO: Clean this up once we no longer need to support Python 2
if sys.version_info.major == 3:
    from unittest import mock
else:
    import mock

import pytest
tests_path = os.path.dirname(os.path.abspath(__file__))

# Add mocked_libs path so that the file under test can load mocked modules from there
mocked_libs_path = os.path.join(tests_path, 'mocked_libs')
sys.path.insert(0, mocked_libs_path)


import swsscommon
# Check we are using the mocked package
assert len(swsscommon.__path__) == 1
assert(os.path.samefile(swsscommon.__path__[0], os.path.join(mocked_libs_path, 'swsscommon')))

from sonic_py_common import daemon_base, device_info
from sonic_platform_base.liquid_cooling_base import LeakSeverity
from datetime import datetime, timedelta

from .mock_platform import MockChassis, MockFan, MockFanDrawer, MockModule, MockPsu, MockThermal, MockLiquidCooling
from .mock_swsscommon import Table

daemon_base.db_connect = mock.MagicMock()

# Add path to the file under test so that we can load it
modules_path = os.path.dirname(tests_path)
scripts_path = os.path.join(modules_path, 'scripts')
sys.path.insert(0, modules_path)

load_source('thermalctld', os.path.join(scripts_path, 'thermalctld'))
import thermalctld


TEMPER_INFO_TABLE_NAME = 'TEMPERATURE_INFO'


@pytest.fixture(scope='function', autouse=True)
def configure_mocks():
    thermalctld.FanStatus.log_notice = mock.MagicMock()
    thermalctld.FanStatus.log_warning = mock.MagicMock()
    thermalctld.FanUpdater.log_notice = mock.MagicMock()
    thermalctld.FanUpdater.log_warning = mock.MagicMock()
    thermalctld.TemperatureStatus.log_notice = mock.MagicMock()
    thermalctld.TemperatureStatus.log_warning = mock.MagicMock()
    thermalctld.TemperatureUpdater.log_notice = mock.MagicMock()
    thermalctld.TemperatureUpdater.log_warning = mock.MagicMock()

    yield

    thermalctld.FanStatus.log_notice.reset()
    thermalctld.FanStatus.log_warning.reset()
    thermalctld.FanUpdater.log_notice.reset()
    thermalctld.FanUpdater.log_notice.reset()
    thermalctld.TemperatureStatus.log_notice.reset()
    thermalctld.TemperatureStatus.log_warning.reset()
    thermalctld.TemperatureUpdater.log_warning.reset()
    thermalctld.TemperatureUpdater.log_warning.reset()


class TestFanStatus(object):
    """
    Test cases to cover functionality in FanStatus class
    """
    def test_set_presence(self):
        fan_status = thermalctld.FanStatus()
        ret = fan_status.set_presence(True)
        assert fan_status.presence
        assert not ret

        ret = fan_status.set_presence(False)
        assert not fan_status.presence
        assert ret

    def test_set_under_speed(self):
        fan_status = thermalctld.FanStatus()

        ret = fan_status.set_under_speed(False)
        assert not ret

        ret = fan_status.set_under_speed(True)
        assert ret
        assert fan_status.under_speed
        assert not fan_status.is_ok()

        ret = fan_status.set_under_speed(True)
        assert not ret

        ret = fan_status.set_under_speed(False)
        assert ret
        assert not fan_status.under_speed
        assert fan_status.is_ok()

        ret = fan_status.set_under_speed(False)
        assert not ret

    def test_set_over_speed(self):
        fan_status = thermalctld.FanStatus()

        ret = fan_status.set_over_speed(False)
        assert not ret

        ret = fan_status.set_over_speed(True)
        assert ret
        assert fan_status.over_speed
        assert not fan_status.is_ok()

        ret = fan_status.set_over_speed(True)
        assert not ret

        ret = fan_status.set_over_speed(False)
        assert ret
        assert not fan_status.over_speed
        assert fan_status.is_ok()

        ret = fan_status.set_over_speed(False)
        assert not ret


class TestFanUpdater(object):
    """
    Test cases to cover functionality in FanUpdater class
    """
    @mock.patch.object(daemon_base, "db_connect")
    def test_redis_connections(self, connect):
        thermalctld.FanUpdater(MockChassis(), threading.Event())
        connect.assert_called_once_with("STATE_DB", use_tcp=False, authenticate=True)

    @mock.patch('thermalctld.try_get', mock.MagicMock(return_value=thermalctld.NOT_AVAILABLE))
    @mock.patch('thermalctld.update_entity_info', mock.MagicMock())
    def test_refresh_fan_drawer_status_fan_drawer_get_name_not_impl(self):
        # Test case where fan_drawer.get_name is not implemented
        fan_updater = thermalctld.FanUpdater(MockChassis(), threading.Event())
        mock_fan_drawer = mock.MagicMock()
        fan_updater._refresh_fan_drawer_status(mock_fan_drawer, 1)
        assert thermalctld.update_entity_info.call_count == 0

    # TODO: Add a test case for _refresh_fan_drawer_status with a good fan drawer

    def test_deinit(self):
        chassis = MockChassis()
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater.table = Table("STATE_DB", "fan_table")
        fan_updater.table._del = mock.MagicMock()
        fan_updater.table.getKeys = mock.MagicMock(return_value=['fan1', 'fan2'])
        fan_updater.drawer_table = Table("STATE_DB", "drawer_table")
        fan_updater.drawer_table._del = mock.MagicMock()
        fan_updater.drawer_table.getKeys = mock.MagicMock(return_value=['drawer1', 'drawer2'])
        fan_updater.phy_entity_table = Table("STATE_DB", "phy_entity_table")
        # Pre-populate physical entity table so .get() returns non-None
        fan_updater.phy_entity_table.mock_dict['fan1'] = {}
        fan_updater.phy_entity_table.mock_dict['fan2'] = {}
        fan_updater.phy_entity_table.mock_dict['fanExtra'] = {}
        fan_updater.phy_entity_table.mock_dict['drawer1'] = {}
        fan_updater.phy_entity_table.mock_dict['drawer2'] = {}
        fan_updater.phy_entity_table.mock_dict['drawerExtra'] = {}

        fan_updater.phy_entity_table._del = mock.MagicMock()

        fan_updater.__del__()

        # Verify fan table entries are deleted
        assert fan_updater.table.getKeys.call_count == 1
        assert fan_updater.table._del.call_count == 2
        fan_table_calls = [mock.call('fan1'), mock.call('fan2')]
        fan_updater.table._del.assert_has_calls(fan_table_calls, any_order=True)

        # Verify drawer table entries are deleted
        assert fan_updater.drawer_table.getKeys.call_count == 1
        assert fan_updater.drawer_table._del.call_count == 2
        drawer_table_calls = [mock.call('drawer1'), mock.call('drawer2')]
        fan_updater.drawer_table._del.assert_has_calls(drawer_table_calls, any_order=True)

        # Verify only physical entity entries matching fan and drawer keys are deleted
        # Should be 4 calls total: 2 for fans + 2 for drawers, rather than 6 (all 4 + redundant)
        assert fan_updater.phy_entity_table._del.call_count == 4
        phy_entity_calls = [mock.call('fan1'), mock.call('fan2'), mock.call('drawer1'), mock.call('drawer2')]
        fan_updater.phy_entity_table._del.assert_has_calls(phy_entity_calls, any_order=True)

    def test_update_fan_with_exception(self):
        chassis = MockChassis()
        chassis.make_error_fan()
        fan = MockFan()
        fan.make_over_speed()
        chassis.get_all_fans().append(fan)

        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater.update()
        assert fan.get_status_led() == MockFan.STATUS_LED_COLOR_RED
        assert fan_updater.log_warning.call_count == 1

        # TODO: Clean this up once we no longer need to support Python 2
        if sys.version_info.major == 3:
            fan_updater.log_warning.assert_called_with("Failed to update fan status - Exception('Failed to get speed')")
        else:
            fan_updater.log_warning.assert_called_with("Failed to update fan status - Exception('Failed to get speed',)")

    def test_set_fan_led_exception(self):
        fan_status = thermalctld.FanStatus()
        mock_fan_drawer = mock.MagicMock()
        mock_fan = MockFan()
        mock_fan.set_status_led = mock.MagicMock(side_effect=NotImplementedError)

        fan_updater = thermalctld.FanUpdater(MockChassis(), threading.Event())
        fan_updater._set_fan_led(mock_fan_drawer, mock_fan, 'Test Fan', fan_status)
        assert fan_updater.log_warning.call_count == 1
        fan_updater.log_warning.assert_called_with('Failed to set status LED for fan Test Fan, set_status_led not implemented')

    def test_fan_absent(self):
        chassis = MockChassis()
        chassis.make_absent_fan()
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater.update()
        fan_list = chassis.get_all_fans()
        assert fan_list[0].get_status_led() == MockFan.STATUS_LED_COLOR_RED
        assert fan_updater.log_warning.call_count == 2
        expected_calls = [
            mock.call('Fan removed warning: FanDrawer 0 fan 1 was removed from the system, potential overheat hazard'),
            mock.call('Insufficient number of working fans warning: 1 fan is not working')
        ]
        assert fan_updater.log_warning.mock_calls == expected_calls

        fan_list[0].set_presence(True)
        fan_updater.update()
        assert fan_list[0].get_status_led() == MockFan.STATUS_LED_COLOR_GREEN
        assert fan_updater.log_notice.call_count == 2
        expected_calls = [
            mock.call('Fan removed warning cleared: FanDrawer 0 fan 1 was inserted'),
            mock.call('Insufficient number of working fans warning cleared: all fans are back to normal')
        ]
        assert fan_updater.log_notice.mock_calls == expected_calls

    def test_fan_faulty(self):
        chassis = MockChassis()
        chassis.make_faulty_fan()
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater.update()
        fan_list = chassis.get_all_fans()
        assert fan_list[0].get_status_led() == MockFan.STATUS_LED_COLOR_RED
        assert fan_updater.log_warning.call_count == 2
        expected_calls = [
            mock.call('Fan fault warning: FanDrawer 0 fan 1 is broken'),
            mock.call('Insufficient number of working fans warning: 1 fan is not working')
        ]
        assert fan_updater.log_warning.mock_calls == expected_calls

        fan_list[0].set_status(True)
        fan_updater.update()
        assert fan_list[0].get_status_led() == MockFan.STATUS_LED_COLOR_GREEN
        assert fan_updater.log_notice.call_count == 2
        expected_calls = [
            mock.call('Fan fault warning cleared: FanDrawer 0 fan 1 is back to normal'),
            mock.call('Insufficient number of working fans warning cleared: all fans are back to normal')
        ]
        assert fan_updater.log_notice.mock_calls == expected_calls

    def test_fan_under_speed(self):
        chassis = MockChassis()
        chassis.make_under_speed_fan()
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater.update()
        fan_list = chassis.get_all_fans()
        assert fan_list[0].get_status_led() == MockFan.STATUS_LED_COLOR_RED
        assert fan_updater.log_warning.call_count == 1
        fan_updater.log_warning.assert_called_with('Fan low speed warning: FanDrawer 0 fan 1 current speed=1, target speed=2')

        fan_list[0].make_normal_speed()
        fan_updater.update()
        assert fan_list[0].get_status_led() == MockFan.STATUS_LED_COLOR_GREEN
        assert fan_updater.log_notice.call_count == 1
        fan_updater.log_notice.assert_called_with('Fan low speed warning cleared: FanDrawer 0 fan 1 speed is back to normal')

    def test_fan_over_speed(self):
        chassis = MockChassis()
        chassis.make_over_speed_fan()
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater.update()
        fan_list = chassis.get_all_fans()
        assert fan_list[0].get_status_led() == MockFan.STATUS_LED_COLOR_RED
        assert fan_updater.log_warning.call_count == 1
        fan_updater.log_warning.assert_called_with('Fan high speed warning: FanDrawer 0 fan 1 current speed=2, target speed=1')

        fan_list[0].make_normal_speed()
        fan_updater.update()
        assert fan_list[0].get_status_led() == MockFan.STATUS_LED_COLOR_GREEN
        assert fan_updater.log_notice.call_count == 1
        fan_updater.log_notice.assert_called_with('Fan high speed warning cleared: FanDrawer 0 fan 1 speed is back to normal')

    def test_update_psu_fans(self):
        chassis = MockChassis()
        psu = MockPsu()
        mock_fan = MockFan()
        psu._fan_list.append(mock_fan)
        chassis._psu_list.append(psu)
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater.update()
        assert fan_updater.log_warning.call_count == 0

        fan_updater._refresh_fan_status = mock.MagicMock(side_effect=Exception("Test message"))
        fan_updater.update()
        assert fan_updater.log_warning.call_count == 1

        # TODO: Clean this up once we no longer need to support Python 2
        if sys.version_info.major == 3:
            fan_updater.log_warning.assert_called_with("Failed to update PSU fan status - Exception('Test message')")
        else:
            fan_updater.log_warning.assert_called_with("Failed to update PSU fan status - Exception('Test message',)")

    def test_update_module_fans(self):
        chassis = MockChassis()
        module = MockModule()
        mock_fan = MockFan()
        chassis.set_modular_chassis(True)
        module._fan_list.append(mock_fan)
        chassis._module_list.append(module)
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater.update()
        assert fan_updater.log_warning.call_count == 0

        fan_updater._refresh_fan_status = mock.MagicMock(side_effect=Exception("Test message"))
        fan_updater.update()
        assert fan_updater.log_warning.call_count == 1

        # TODO: Clean this up once we no longer need to support Python 2
        if sys.version_info.major == 3:
            fan_updater.log_warning.assert_called_with("Failed to update module fan status - Exception('Test message')")
        else:
            fan_updater.log_warning.assert_called_with("Failed to update module fan status - Exception('Test message',)")

    def test_collect_fans_returns_true(self):
        """Test _collect_fans returns True when processing completes normally"""
        chassis = MockChassis()
        fan_drawer = MockFanDrawer(0)
        fan_drawer._fan_list.append(MockFan())
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater._refresh_fan_status = mock.MagicMock()
        result = fan_updater._collect_fans(fan_drawer, 0, thermalctld.FanType.DRAWER)
        assert result is True
        assert fan_updater._refresh_fan_status.call_count == 1

    def test_collect_fans_stops_on_event(self):
        """Test _collect_fans returns False when task_stopping_event is set"""
        chassis = MockChassis()
        stopping_event = threading.Event()
        stopping_event.set()
        fan_drawer = MockFanDrawer(0)
        fan_drawer._fan_list.append(MockFan())
        fan_updater = thermalctld.FanUpdater(chassis, stopping_event)
        fan_updater._refresh_fan_status = mock.MagicMock()
        result = fan_updater._collect_fans(fan_drawer, 0, thermalctld.FanType.DRAWER)
        assert result is False
        assert fan_updater._refresh_fan_status.call_count == 0

    def test_collect_fans_with_exception(self):
        """Test _collect_fans logs warning with error_prefix on exception"""
        chassis = MockChassis()
        psu = MockPsu()
        psu._fan_list.append(MockFan())
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater._refresh_fan_status = mock.MagicMock(side_effect=Exception("test error"))
        result = fan_updater._collect_fans(psu, 0, thermalctld.FanType.PSU, 'PSU ')
        assert result is True
        assert fan_updater.log_warning.call_count == 1
        fan_updater.log_warning.assert_called_with("Failed to update PSU fan status - Exception('test error')")

    def test_update_stops_during_drawer_loop(self):
        """Test update() returns early when task_stopping_event is set during drawer loop"""
        chassis = MockChassis()
        chassis.make_absent_fan()  # adds a fan drawer
        stopping_event = threading.Event()
        fan_updater = thermalctld.FanUpdater(chassis, stopping_event)
        stopping_event.set()
        fan_updater._refresh_fan_drawer_status = mock.MagicMock()
        fan_updater.update()
        assert fan_updater._refresh_fan_drawer_status.call_count == 0

    def test_update_stops_during_collect_fans(self):
        """Test update() returns early when _collect_fans returns False"""
        chassis = MockChassis()
        chassis.make_absent_fan()
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater._collect_fans = mock.MagicMock(return_value=False)
        fan_updater.update()
        assert fan_updater._collect_fans.call_count == 1

# swsscommon.FieldValuePairs only accepts vector<pair<string,string>>; passing None
# (e.g. from an unimplemented platform API) raises TypeError at runtime. The mock in
# tests/mocked_libs/swsscommon/swsscommon.py enforces the same contract in unit tests.
FIELD_VALUE_PAIRS_STRING_CONTRACT_ERROR = (
    "FieldValuePairs only accepts string values"
)

# LiquidCoolingUpdater STATE_DB table attributes. Add new table names here when
# _refresh_leak_status() writes to additional tables.
LIQUID_COOLING_DB_TABLE_ATTRS = [
    'table',
    'sensor_table',
    'system_table',
    'profile_table',
]

# Platform sensor methods that may return None when not implemented. When adding a
# new such method to LiquidCoolingUpdater._refresh_leak_status(), register it here
# as (method_name, db_field_name). The test mocks each method to return None and
# verifies the value written to FieldValuePairs is str(None), not bare None.
LIQUID_COOLING_NONE_CAPABLE_SENSOR_FIELDS = [
    ('get_leak_sensor_type', 'type'),
    ('get_leak_sensor_location', 'location'),
]


def _mock_liquid_cooling_db_tables(updater):
    """Replace LiquidCoolingUpdater DB tables with mocks for contract testing."""
    tables = []
    for attr in LIQUID_COOLING_DB_TABLE_ATTRS:
        table = mock.MagicMock()
        setattr(updater, attr, table)
        tables.append((attr, table))
    return tables


def _assert_field_value_pairs_string_contract(table_mock, table_name=''):
    """Assert every value written via table.set satisfies the swsscommon str contract."""
    label = " in table '{}'".format(table_name) if table_name else ''
    for call in table_mock.set.call_args_list:
        entry_name, fvp = call[0]
        for field, value in fvp.fv_dict.items():
            assert isinstance(value, str), (
                "{}; field '{}' for entry '{}'{} has type {}. "
                "Wrap platform API return values with str() before writing to STATE_DB."
                .format(
                    FIELD_VALUE_PAIRS_STRING_CONTRACT_ERROR,
                    field, entry_name, label, type(value).__name__
                )
            )


def _assert_none_platform_values_are_str_none(table_mock, none_capable_fields):
    """For registered fields present in DB writes, verify None was converted via str()."""
    for call in table_mock.set.call_args_list:
        _, fvp = call[0]
        for method_name, field_name in none_capable_fields:
            if field_name not in fvp.fv_dict:
                continue
            assert fvp.fv_dict[field_name] == 'None', (
                "Platform method {}() returned None; field '{}' must be written as "
                "str(None), got {!r}. Use str({}()) when building FieldValuePairs."
                .format(
                    method_name, field_name, fvp.fv_dict[field_name], method_name
                )
            )


class TestLiquidCoolingUpdater(object):
    @mock.patch.object(daemon_base, "db_connect")
    def test_redis_connections(self, connect):
        thermalctld.LiquidCoolingUpdater(MockChassis(), 0.5)
        assert connect.call_args_list == [
            mock.call("STATE_DB", use_tcp=False, authenticate=True),
            mock.call("CONFIG_DB", use_tcp=False),
        ]

    def test_swsscommon_field_value_pairs_rejects_non_string_values(self):
        """
        Document the swsscommon constraint guarded by
        test_refresh_leak_status_unimplemented_sensor_metadata.
        """
        with pytest.raises(TypeError, match=FIELD_VALUE_PAIRS_STRING_CONTRACT_ERROR):
            thermalctld.swsscommon.FieldValuePairs([('type', None)])

    def test_update(self):
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater._refresh_leak_status = mock.MagicMock()

        liquid_cooling_updater.update()

        assert liquid_cooling_updater._refresh_leak_status.call_count == 1

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_no_leak(self, mock_try_get):
        """Test _refresh_leak_status when no sensors are leaking"""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}

        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.sensor_table.set.call_count == 2
        assert liquid_cooling_updater.log_error.call_count == 0
        assert liquid_cooling_updater.log_notice.call_count == 0
        assert len(liquid_cooling_updater.leaking_sensors) == 0
        assert len(liquid_cooling_updater.faulty_sensors) == 0

        calls = liquid_cooling_updater.sensor_table.set.call_args_list
        for call in calls:
            sensor_name, fvp = call[0]
            assert sensor_name in ["leakage1", "leakage2"]
            assert fvp.fv_dict['leaking'] == 'No'
            # timestamp must be present on the initial create write
            assert 'timestamp' in fvp.fv_dict
            assert fvp.fv_dict['timestamp']  # non-empty

        calls_sys = liquid_cooling_updater.system_table.set.call_args_list
        for call in calls_sys:
            scope_name, fvp = call[0]
            assert scope_name == "system"
            assert fvp.fv_dict['device_leak_status'] == 'None'

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_with_leak(self, mock_try_get):
        """Test _refresh_leak_status when one sensor is leaking"""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)

        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}

        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.sensor_table.set.call_count == 2
        assert liquid_cooling_updater.log_error.call_count == 1
        assert liquid_cooling_updater.event_logger.log_error.call_count == 2
        assert len(liquid_cooling_updater.leaking_sensors) == 1
        assert "leakage1" in liquid_cooling_updater.leaking_sensors
        assert len(liquid_cooling_updater.faulty_sensors) == 0
        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.CRITICAL

        liquid_cooling_updater.log_error.assert_any_call(
            'Liquid cooling leakage sensor leakage1 reported leaking'
        )
        liquid_cooling_updater.event_logger.log_error.assert_any_call(
            'CRITICAL leak reported by sensor leakage1'
        )
        liquid_cooling_updater.event_logger.log_error.assert_any_call(
            'CRITICAL system leak detected (sensors: leakage1)'
        )

        calls = liquid_cooling_updater.sensor_table.set.call_args_list
        leak_statuses = {}
        for call in calls:
            sensor_name, fvp = call[0]
            leak_statuses[sensor_name] = fvp.fv_dict['leaking']
            # leak_status is a back-compat alias of leaking for system-health/legacy CLI
            assert fvp.fv_dict['leak_status'] == fvp.fv_dict['leaking']
            # severity field was renamed to leak_severity (matches HLD and sonic-utilities)
            assert 'leak_severity' in fvp.fv_dict
            assert 'severity' not in fvp.fv_dict

        assert leak_statuses["leakage1"] == "Yes"
        assert leak_statuses["leakage2"] == "No"

        calls_sys = liquid_cooling_updater.system_table.set.call_args_list
        for call in calls_sys:
            scope_name, fvp = call[0]
            assert scope_name == "system"
            assert fvp.fv_dict['device_leak_status'] == 'CRITICAL'

    def test_restore_state_from_db(self):
        """_restore_state_from_db rebuilds the escalation clock, latch and status."""
        updater = thermalctld.LiquidCoolingUpdater(MockChassis(), 0.5)
        updater.system_table.set('system', thermalctld.swsscommon.FieldValuePairs([
            ('device_leak_status', 'CRITICAL'),
            ('timestamp', '20250101 00:05:00'),
        ]))
        updater.sensor_table.set('leakage1', thermalctld.swsscommon.FieldValuePairs([
            ('name', 'leakage1'), ('leaking', 'Yes'), ('leak_status', 'Yes'),
            ('leak_sensor_status', 'Good'), ('type', 'mock_sensor'), ('location', 'unknown'),
            ('leak_severity', 'CRITICAL'), ('timestamp', '20250101 00:05:00'),
        ]))
        # Simulate a fresh restart: in-memory state is empty.
        updater.leaking_sensors = {}
        updater.critical_sensors = set()
        updater.latched_critical_sensors = set()
        updater.last_leak_status = None

        updater._restore_state_from_db()

        assert updater.last_leak_status == thermalctld.SystemLeakStatus.CRITICAL
        # Escalation clock resumed from the recorded row timestamp.
        assert updater.leaking_sensors['leakage1'] == datetime(2025, 1, 1, 0, 5, 0)
        # A recorded CRITICAL is latched so it is not transiently downgraded.
        assert 'leakage1' in updater.critical_sensors
        assert 'leakage1' in updater.latched_critical_sensors
        # Dedup cache seeded so the unchanged row is not rewritten on first refresh.
        assert 'leakage1' in updater.last_sensor_fvs

    def test_restore_state_ignores_persisted_test_leak(self):
        """A persisted test leak must not seed the CRITICAL latch or the escalation clock."""
        updater = thermalctld.LiquidCoolingUpdater(MockChassis(), 0.5)
        updater.sensor_table.set('leakage1', thermalctld.swsscommon.FieldValuePairs([
            ('name', 'leakage1'), ('leaking', 'Yes'), ('leak_severity', 'CRITICAL'),
            ('test_leak', 'Enabled'), ('timestamp', '20250101 00:05:00'),
        ]))
        updater.leaking_sensors = {}
        updater.critical_sensors = set()
        updater.latched_critical_sensors = set()

        updater._restore_state_from_db()

        assert 'leakage1' not in updater.leaking_sensors
        assert 'leakage1' not in updater.critical_sensors
        assert 'leakage1' not in updater.latched_critical_sensors

    @mock.patch('thermalctld.try_get')
    def test_restart_latches_critical_even_if_platform_reads_minor(self, mock_try_get):
        """A restored CRITICAL stays CRITICAL after restart even if the platform reads MINOR."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        lc.make_sensor_leak(0)
        # Platform now reports MINOR natively, but it was recorded CRITICAL.
        lc.leakage_sensors[0].leak_severity = LeakSeverity.MINOR
        updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)
        updater.event_logger = mock.MagicMock()
        mock_try_get.side_effect = lambda func, default: func()

        now_str = datetime.now().strftime('%Y%m%d %H:%M:%S')
        updater.system_table.set('system', thermalctld.swsscommon.FieldValuePairs([
            ('device_leak_status', 'CRITICAL'), ('timestamp', now_str)]))
        updater.sensor_table.set('leakage1', thermalctld.swsscommon.FieldValuePairs([
            ('name', 'leakage1'), ('leaking', 'Yes'), ('leak_status', 'Yes'),
            ('leak_sensor_status', 'Good'), ('type', 'mock_sensor'), ('location', 'unknown'),
            ('leak_severity', 'CRITICAL'), ('timestamp', now_str)]))
        updater.leaking_sensors = {}
        updater.critical_sensors = set()
        updater.latched_critical_sensors = set()
        updater.last_leak_status = None

        updater._restore_state_from_db()
        updater._refresh_leak_status()

        # The latch keeps it CRITICAL despite the live MINOR reading.
        assert dict(updater.system_table.get('system')[1])['device_leak_status'] == 'CRITICAL'
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.CRITICAL

    @mock.patch('thermalctld.try_get')
    def test_restart_resumes_minor_timer_and_escalates(self, mock_try_get):
        """A recorded MINOR whose window has elapsed escalates immediately after restart."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        lc.make_sensor_leak(0)
        lc.leakage_sensors[0].leak_severity = LeakSeverity.MINOR
        updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)
        updater.event_logger = mock.MagicMock()
        mock_try_get.side_effect = lambda func, default: func()

        # Recorded leak-start well beyond the mock max_minor_duration (1s).
        old_start = (datetime.now() - timedelta(seconds=3600)).strftime('%Y%m%d %H:%M:%S')
        updater.system_table.set('system', thermalctld.swsscommon.FieldValuePairs([
            ('device_leak_status', 'MINOR'), ('timestamp', old_start)]))
        updater.sensor_table.set('leakage1', thermalctld.swsscommon.FieldValuePairs([
            ('name', 'leakage1'), ('leaking', 'Yes'), ('leak_status', 'Yes'),
            ('leak_sensor_status', 'Good'), ('type', 'mock_sensor'), ('location', 'unknown'),
            ('leak_severity', 'MINOR'), ('timestamp', old_start)]))
        updater.leaking_sensors = {}
        updater.critical_sensors = set()
        updater.latched_critical_sensors = set()
        updater.last_leak_status = None

        updater._restore_state_from_db()
        # No latch for a recorded MINOR; escalation is purely time-based.
        assert 'leakage1' not in updater.latched_critical_sensors
        updater._refresh_leak_status()

        assert dict(updater.system_table.get('system')[1])['device_leak_status'] == 'MAJOR'

    @mock.patch('thermalctld.try_get')
    def test_restart_clears_when_sensor_reads_no_leak(self, mock_try_get):
        """A recorded CRITICAL clears if the sensor physically reads no-leak after restart."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        # Sensor physically NOT leaking now (default make_sensor_leak not called).
        updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)
        updater.event_logger = mock.MagicMock()
        mock_try_get.side_effect = lambda func, default: func()

        now_str = datetime.now().strftime('%Y%m%d %H:%M:%S')
        updater.system_table.set('system', thermalctld.swsscommon.FieldValuePairs([
            ('device_leak_status', 'CRITICAL'), ('timestamp', now_str)]))
        updater.sensor_table.set('leakage1', thermalctld.swsscommon.FieldValuePairs([
            ('name', 'leakage1'), ('leaking', 'Yes'), ('leak_status', 'Yes'),
            ('leak_sensor_status', 'Good'), ('type', 'mock_sensor'), ('location', 'unknown'),
            ('leak_severity', 'CRITICAL'), ('timestamp', now_str)]))
        updater.leaking_sensors = {}
        updater.critical_sensors = set()
        updater.latched_critical_sensors = set()
        updater.last_leak_status = None

        updater._restore_state_from_db()
        updater._refresh_leak_status()

        # Physical no-leak wins: state clears despite the recorded CRITICAL.
        assert dict(updater.system_table.get('system')[1])['device_leak_status'] == 'None'
        assert 'leakage1' not in updater.leaking_sensors
        assert 'leakage1' not in updater.latched_critical_sensors

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_with_multiple_leaks(self, mock_try_get):
        """Test _refresh_leak_status when multiple sensors are leaking"""
        mock_chassis = MockChassis()

        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}

        mock_try_get.side_effect = lambda func, default: func()

        # Sensors need to be minor leaks to test the multi-leak logic.
        mock_chassis.get_liquid_cooling().leakage_sensors[0].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        mock_chassis.get_liquid_cooling().leakage_sensors[1].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)

        # Start with a single sensor leaking.
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)

        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.log_error.call_count == 1
        assert liquid_cooling_updater.event_logger.log_error.call_count == 0
        assert len(liquid_cooling_updater.leaking_sensors) == 1
        assert "leakage1" in liquid_cooling_updater.leaking_sensors
        assert len(liquid_cooling_updater.faulty_sensors) == 0
        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR

        # Make the second sensor leak and poll again.
        mock_chassis.get_liquid_cooling().make_sensor_leak(1)

        liquid_cooling_updater._refresh_leak_status()

        # Two self.log_error calls (one per sensor leak detection). With MIN-N=2,
        # two concurrent minor leaks aggregate to MAJOR (not CRITICAL), so the
        # system transition is logged via event_logger.log_warning.
        assert liquid_cooling_updater.log_error.call_count == 2
        assert liquid_cooling_updater.event_logger.log_error.call_count == 0
        assert liquid_cooling_updater.event_logger.log_warning.call_count == 1
        assert len(liquid_cooling_updater.leaking_sensors) == 2
        assert "leakage1" in liquid_cooling_updater.leaking_sensors
        assert "leakage2" in liquid_cooling_updater.leaking_sensors
        assert len(liquid_cooling_updater.faulty_sensors) == 0
        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

        calls_sys = liquid_cooling_updater.system_table.set.call_args_list
        for index, call in enumerate(calls_sys):
            scope_name, fvp = call[0]
            assert scope_name == "system"
            if index == 0:
                assert fvp.fv_dict['device_leak_status'] == 'MINOR'
            elif index == 1:
                assert fvp.fv_dict['device_leak_status'] == 'MAJOR'

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_minor_no_escalation_when_duration_zero(self, mock_try_get):
        """A get_leak_max_minor_duration_sec() value of 0 means the platform does
        not support time-based escalation from MINOR to MAJOR. The severity
        must stay MINOR even after the leak has persisted across polls."""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)

        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        sensor = mock_chassis.get_liquid_cooling().leakage_sensors[0]
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        mock_profile = mock.MagicMock()
        mock_profile.get_leak_max_minor_duration_sec = mock.MagicMock(return_value=0)
        mock_profile.get_type = mock.MagicMock(return_value='mock_sensor')
        sensor.get_leak_profile = mock.MagicMock(return_value=mock_profile)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}

        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()
        # Poll again after a short delay; even after wall-clock advances, a value
        # of 0 must NOT be treated as "immediately escalate".
        time.sleep(1.1)
        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR
        assert "leakage1" not in liquid_cooling_updater.critical_sensors
        # No "escalated from MINOR to MAJOR" warning should have been logged.
        for call in liquid_cooling_updater.event_logger.log_warning.call_args_list:
            assert 'escalated from MINOR to MAJOR' not in call[0][0]

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_with_long_leak(self, mock_try_get):
        """A single minor leak that persists beyond MAX-T escalates the system to
        MAJOR (not CRITICAL)."""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)

        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        # Sensors need to be minor leaks to test the long leak logic.
        mock_chassis.get_liquid_cooling().leakage_sensors[0].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        mock_chassis.get_liquid_cooling().leakage_sensors[0].get_leak_profile().get_leak_max_minor_duration_sec = mock.MagicMock(return_value=1)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}

        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.log_error.call_count == 1
        assert len(liquid_cooling_updater.leaking_sensors) == 1
        assert "leakage1" in liquid_cooling_updater.leaking_sensors
        assert len(liquid_cooling_updater.faulty_sensors) == 0
        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR

        time.sleep(2)

        liquid_cooling_updater._refresh_leak_status()

        assert len(liquid_cooling_updater.leaking_sensors) == 1
        assert "leakage1" in liquid_cooling_updater.leaking_sensors
        assert "leakage1" in liquid_cooling_updater.escalated_sensors
        assert len(liquid_cooling_updater.faulty_sensors) == 0
        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

        calls_sys = liquid_cooling_updater.system_table.set.call_args_list
        for index, call in enumerate(calls_sys):
            scope_name, fvp = call[0]
            assert scope_name == "system"
            if index == 0:
                assert fvp.fv_dict['device_leak_status'] == 'MINOR'
            elif index == 1:
                assert fvp.fv_dict['device_leak_status'] == 'MAJOR'

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_no_count_major_when_min_n_zero(self, mock_try_get):
        """When get_major_leak_num_min_sensors() returns 0 the count-based MAJOR rule
        is off: concurrent minor leaks stay MINOR. The MAX-T timer rule is independent
        of MIN-N, so a long-standing minor leak still escalates to MAJOR."""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        lc = mock_chassis.get_liquid_cooling()
        lc.get_major_leak_num_min_sensors = mock.MagicMock(return_value=0)
        lc.leakage_sensors[0].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        lc.leakage_sensors[1].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}

        mock_try_get.side_effect = lambda func, default: func()

        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)
        liquid_cooling_updater._refresh_leak_status()
        # Two concurrent minors, count rule off (MIN-N=0) -> MINOR.
        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR

        time.sleep(2)
        liquid_cooling_updater._refresh_leak_status()
        # After MAX-T the timer rule escalates to MAJOR regardless of MIN-N.
        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR
        assert len(liquid_cooling_updater.escalated_sensors) > 0

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_major_config_override(self, mock_try_get):
        """system_major_leak_num_min_sensors in LEAK_CONTROL_POLICY overrides the
        platform MIN-N. With an override of 3, two concurrent minor leaks remain
        MINOR (they would be MAJOR under the platform default of 2)."""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        lc = mock_chassis.get_liquid_cooling()
        lc.leakage_sensors[0].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        lc.leakage_sensors[1].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}
        # Real swsscommon Table.get returns (found, field-value-pairs).
        liquid_cooling_updater.policy_table.get = mock.MagicMock(
            return_value=(True, (('system_major_leak_num_min_sensors', '3'),)))

        mock_try_get.side_effect = lambda func, default: func()

        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)
        liquid_cooling_updater._refresh_leak_status()
        assert liquid_cooling_updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_platform_severity_bump(self, mock_try_get):
        """Platform reports MINOR then directly bumps to CRITICAL (no time escalation).
        Verifies CRITICAL is logged once and sensor is added to critical_sensors,
        even though the sensor was already leaking on the bump cycle."""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        # Start the sensor as MINOR with a long max-minor duration so the time-based
        # escalation cannot fire — only a platform-driven bump can reach CRITICAL.
        sensor = mock_chassis.get_liquid_cooling().leakage_sensors[0]
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        sensor.get_leak_profile().get_leak_max_minor_duration_sec = mock.MagicMock(return_value=86400)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}
        liquid_cooling_updater.critical_sensors = set()

        mock_try_get.side_effect = lambda func, default: func()

        # Cycle 1: MINOR leak detected — no CRITICAL log expected
        liquid_cooling_updater._refresh_leak_status()
        assert "leakage1" in liquid_cooling_updater.leaking_sensors
        assert "leakage1" not in liquid_cooling_updater.critical_sensors
        for call in liquid_cooling_updater.event_logger.log_error.call_args_list:
            assert 'CRITICAL leak reported' not in call[0][0]

        # Cycle 2: platform bumps severity directly to CRITICAL (no time escalation)
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.CRITICAL)
        liquid_cooling_updater.event_logger.reset_mock()
        liquid_cooling_updater._refresh_leak_status()

        assert "leakage1" in liquid_cooling_updater.critical_sensors
        liquid_cooling_updater.event_logger.log_error.assert_any_call(
            'CRITICAL leak reported by sensor leakage1'
        )

        # Cycle 3: still CRITICAL — must NOT re-log (critical_sensors guard)
        liquid_cooling_updater.event_logger.reset_mock()
        liquid_cooling_updater._refresh_leak_status()
        for call in liquid_cooling_updater.event_logger.log_error.call_args_list:
            assert 'CRITICAL leak reported' not in call[0][0]

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_timestamp_on_transitions_only(self, mock_try_get):
        """Timestamp is written on initial create and on real state changes,
        but not rewritten on unchanged polls (row is skipped entirely)."""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        sensor = mock_chassis.get_liquid_cooling().leakage_sensors[0]
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        # Long max-minor so time-based escalation cannot fire
        sensor.get_leak_profile().get_leak_max_minor_duration_sec = mock.MagicMock(return_value=86400)

        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}
        liquid_cooling_updater.critical_sensors = set()
        liquid_cooling_updater.last_sensor_fvs = {}

        mock_try_get.side_effect = lambda func, default: func()

        # Cycle 1: initial create — both sensors written, timestamp present
        liquid_cooling_updater._refresh_leak_status()
        assert liquid_cooling_updater.sensor_table.set.call_count == 2
        first_calls = {c[0][0]: dict(c[0][1].fv_dict) for c in
                       liquid_cooling_updater.sensor_table.set.call_args_list}
        assert 'timestamp' in first_calls['leakage1']
        ts1_leak1 = first_calls['leakage1']['timestamp']
        assert first_calls['leakage1']['leak_severity'] == LeakSeverity.MINOR.value

        # Cycle 2: nothing changed — no write at all (diff-gate skips)
        liquid_cooling_updater.sensor_table.reset_mock()
        liquid_cooling_updater._refresh_leak_status()
        assert liquid_cooling_updater.sensor_table.set.call_count == 0, \
            "unchanged poll must not rewrite the sensor row"

        # Cycle 3: platform escalates severity — write triggers but the timestamp
        # stays anchored to the leak-start (it tracks when the leak occurred, so a
        # mid-leak field change must not reset it).
        liquid_cooling_updater.sensor_table.reset_mock()
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.CRITICAL)
        # Advance wall clock to prove the timestamp is NOT re-stamped to 'now'.
        import time as _time
        _time.sleep(1.1)
        liquid_cooling_updater._refresh_leak_status()
        # Only the changed sensor (leakage1) is rewritten; leakage2 unchanged
        assert liquid_cooling_updater.sensor_table.set.call_count == 1
        name, fvp = liquid_cooling_updater.sensor_table.set.call_args_list[0][0]
        assert name == 'leakage1'
        assert fvp.fv_dict['leak_severity'] == LeakSeverity.CRITICAL.value
        assert 'timestamp' in fvp.fv_dict
        assert fvp.fv_dict['timestamp'] == ts1_leak1, \
            "escalation must preserve the original leak-start timestamp"

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_timestamp_not_in_diff_cache(self, mock_try_get):
        """last_sensor_fvs cache must exclude 'timestamp' so unchanged polls
        aren't triggered by the ever-advancing clock."""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}
        liquid_cooling_updater.critical_sensors = set()
        liquid_cooling_updater.last_sensor_fvs = {}

        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()
        for sensor_name, cached_tuple in liquid_cooling_updater.last_sensor_fvs.items():
            fields = dict(cached_tuple)
            assert 'timestamp' not in fields, \
                "timestamp must not be in the diff cache for {}".format(sensor_name)

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_timestamp_survives_field_change(self, mock_try_get):
        """The leak-start timestamp must not be reset by a mid-leak field change,
        so the MINOR escalation clock stays anchored to the real leak start."""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)
        sensor = mock_chassis.get_liquid_cooling().leakage_sensors[0]
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)

        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}
        liquid_cooling_updater.critical_sensors = set()
        liquid_cooling_updater.last_sensor_fvs = {}
        mock_try_get.side_effect = lambda func, default: func()

        # Cycle 1: leak starts — timestamp records the leak-start.
        liquid_cooling_updater._refresh_leak_status()
        name, fvp = liquid_cooling_updater.sensor_table.set.call_args_list[0][0]
        leak_start_ts = fvp.fv_dict['timestamp']

        # Cycle 2: an intervening non-severity field change (location) rewrites the
        # row later in wall-clock time, but the timestamp must stay the leak-start.
        import time as _time
        _time.sleep(1.1)
        sensor.get_leak_sensor_location = mock.MagicMock(return_value='rack-7')
        liquid_cooling_updater.sensor_table.reset_mock()
        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.sensor_table.set.call_count == 1
        _, fvp2 = liquid_cooling_updater.sensor_table.set.call_args_list[0][0]
        assert fvp2.fv_dict['location'] == 'rack-7'
        assert fvp2.fv_dict['timestamp'] == leak_start_ts, \
            "a mid-leak field change must not reset the leak-start timestamp"

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_platform_severity_downgrade(self, mock_try_get):
        """Platform downgrades CRITICAL -> MINOR while still leaking.
        Verifies the sensor is pruned from critical_sensors and a one-shot
        'downgraded from CRITICAL to MINOR' notice is emitted."""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        sensor = mock_chassis.get_liquid_cooling().leakage_sensors[0]
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.CRITICAL)
        # Long max-minor duration so time-based escalation can't fire on the
        # downgrade cycle (which would re-bump MINOR back to CRITICAL).
        sensor.get_leak_profile().get_leak_max_minor_duration_sec = mock.MagicMock(return_value=86400)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}
        liquid_cooling_updater.critical_sensors = set()

        mock_try_get.side_effect = lambda func, default: func()

        # Cycle 1: CRITICAL detected
        liquid_cooling_updater._refresh_leak_status()
        assert "leakage1" in liquid_cooling_updater.critical_sensors

        # Cycle 2: platform downgrades to MINOR (sensor still leaking)
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        liquid_cooling_updater.event_logger.reset_mock()
        liquid_cooling_updater._refresh_leak_status()

        assert "leakage1" not in liquid_cooling_updater.critical_sensors
        assert "leakage1" in liquid_cooling_updater.leaking_sensors
        liquid_cooling_updater.event_logger.log_notice.assert_any_call(
            'Liquid cooling leakage sensor leakage1 downgraded from CRITICAL to MINOR'
        )

        # Cycle 3: still MINOR — must NOT re-log the downgrade
        liquid_cooling_updater.event_logger.reset_mock()
        liquid_cooling_updater._refresh_leak_status()
        for call in liquid_cooling_updater.event_logger.log_notice.call_args_list:
            assert 'downgraded from CRITICAL' not in call[0][0]

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_critical_minor_critical_flap(self, mock_try_get):
        """CRITICAL -> MINOR -> CRITICAL flap. Verifies the post-downgrade
        re-CRITICAL emits the CRITICAL log again exactly once."""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().make_sensor_leak(0)
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        sensor = mock_chassis.get_liquid_cooling().leakage_sensors[0]
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.CRITICAL)
        sensor.get_leak_profile().get_leak_max_minor_duration_sec = mock.MagicMock(return_value=86400)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}
        liquid_cooling_updater.critical_sensors = set()

        mock_try_get.side_effect = lambda func, default: func()

        # Cycle 1: CRITICAL
        liquid_cooling_updater._refresh_leak_status()
        assert "leakage1" in liquid_cooling_updater.critical_sensors

        # Cycle 2: downgrade to MINOR
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        liquid_cooling_updater._refresh_leak_status()
        assert "leakage1" not in liquid_cooling_updater.critical_sensors

        # Cycle 3: re-bump to CRITICAL — must log CRITICAL again
        sensor.get_leak_severity = mock.MagicMock(return_value=LeakSeverity.CRITICAL)
        liquid_cooling_updater.event_logger.reset_mock()
        liquid_cooling_updater._refresh_leak_status()

        assert "leakage1" in liquid_cooling_updater.critical_sensors
        liquid_cooling_updater.event_logger.log_error.assert_any_call(
            'CRITICAL leak reported by sensor leakage1'
        )

        # Cycle 4: still CRITICAL — must NOT re-log
        liquid_cooling_updater.event_logger.reset_mock()
        liquid_cooling_updater._refresh_leak_status()
        for call in liquid_cooling_updater.event_logger.log_error.call_args_list:
            assert 'CRITICAL leak reported' not in call[0][0]

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_leak_recovery(self, mock_try_get):
        """Test _refresh_leak_status when a sensor recovers from leak"""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {"leakage1": 0}

        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.sensor_table.set.call_count == 2
        assert len(liquid_cooling_updater.leaking_sensors) == 0
        assert len(liquid_cooling_updater.faulty_sensors) == 0

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_unimplemented_sensor_metadata(self, mock_try_get):
        """
        Guard: platform methods registered in LIQUID_COOLING_NONE_CAPABLE_SENSOR_FIELDS
        may return None when not implemented. _refresh_leak_status() must convert every
        such value to str before passing it to swsscommon.FieldValuePairs.

        When adding a new platform API call that may return None, register it in
        LIQUID_COOLING_NONE_CAPABLE_SENSOR_FIELDS. If the value is passed without str(),
        the mocked FieldValuePairs raises the same TypeError as production swsscommon.
        """
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}
        db_tables = _mock_liquid_cooling_db_tables(liquid_cooling_updater)

        mock_try_get.side_effect = lambda func, default: func()

        for sensor in mock_chassis.get_liquid_cooling().leakage_sensors:
            for method_name, _ in LIQUID_COOLING_NONE_CAPABLE_SENSOR_FIELDS:
                setattr(sensor, method_name, mock.MagicMock(return_value=None))

        liquid_cooling_updater._refresh_leak_status()

        total_writes = sum(table.set.call_count for _, table in db_tables)
        assert total_writes > 0, (
            "_refresh_leak_status() must write to at least one STATE_DB table"
        )

        for table_name, table_mock in db_tables:
            if table_mock.set.call_count == 0:
                continue
            _assert_field_value_pairs_string_contract(table_mock, table_name)
            _assert_none_platform_values_are_str_none(
                table_mock, LIQUID_COOLING_NONE_CAPABLE_SENSOR_FIELDS
            )

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_sensor_unavailable(self, mock_try_get):
        """Test _refresh_leak_status when sensor returns None/N/A"""
        mock_chassis = MockChassis()

        mock_chassis.get_liquid_cooling().leakage_sensors[0].is_leak_sensor_ok = mock.MagicMock(return_value=False)

        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}

        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.sensor_table.set.call_count == 2

        calls = liquid_cooling_updater.sensor_table.set.call_args_list
        leak_statuses = {}
        for call in calls:
            sensor_name, fvp = call[0]
            leak_statuses[sensor_name] = fvp.fv_dict['leaking']

        assert len(liquid_cooling_updater.faulty_sensors) == 1
        assert "leakage1" in liquid_cooling_updater.faulty_sensors

        assert leak_statuses["leakage1"] == "N/A"
        assert leak_statuses["leakage2"] == "No"

        calls_sys = liquid_cooling_updater.system_table.call_args_list
        for call in calls_sys:
            scope_name, fvp = call[0]
            assert scope_name == "system"
            assert fvp.fv_dict['device_leak_status'] == 'None'

    @mock.patch('thermalctld.try_get')
    def test_refresh_leak_status_fault_recovery(self, mock_try_get):
        """Test _refresh_leak_status recovery when a sensor is no longer faulty."""
        mock_chassis = MockChassis()

        mock_chassis.get_liquid_cooling().leakage_sensors[0].is_leak_sensor_ok = mock.MagicMock(return_value=False)

        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.log_notice = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        liquid_cooling_updater.leaking_sensors = {}

        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()

        assert liquid_cooling_updater.sensor_table.set.call_count == 2

        calls = liquid_cooling_updater.sensor_table.set.call_args_list
        leak_statuses = {}
        for call in calls:
            sensor_name, fvp = call[0]
            leak_statuses[sensor_name] = fvp.fv_dict['leaking']

        assert len(liquid_cooling_updater.faulty_sensors) == 1
        assert "leakage1" in liquid_cooling_updater.faulty_sensors

        assert leak_statuses["leakage1"] == "N/A"
        assert leak_statuses["leakage2"] == "No"

        mock_chassis.get_liquid_cooling().leakage_sensors[0].is_leak_sensor_ok = mock.MagicMock(return_value=True)

        liquid_cooling_updater._refresh_leak_status()

        calls = liquid_cooling_updater.sensor_table.set.call_args_list
        leak_statuses = {}
        for call in calls:
            sensor_name, fvp = call[0]
            leak_statuses[sensor_name] = fvp.fv_dict['leaking']

        assert len(liquid_cooling_updater.faulty_sensors) == 0

        assert leak_statuses["leakage1"] == "No"
        assert leak_statuses["leakage2"] == "No"

    # ------------------------------------------------------------------
    # Helpers shared by the MAJOR aggregate / precedence tests below.
    # ------------------------------------------------------------------
    def _make_updater(self, mock_chassis, mock_try_get):
        """Build a LiquidCoolingUpdater with all DB/log sinks mocked."""
        updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)
        updater.log_error = mock.MagicMock()
        updater.log_notice = mock.MagicMock()
        updater.log_warning = mock.MagicMock()
        updater.event_logger = mock.MagicMock()
        updater.sensor_table = mock.MagicMock()
        updater.system_table = mock.MagicMock()
        updater.leaking_sensors = {}
        updater.critical_sensors = set()
        updater.escalated_sensors = set()
        updater.last_sensor_fvs = {}
        mock_try_get.side_effect = lambda func, default: func()
        return updater

    @staticmethod
    def _set_sensor(sensor, severity, max_minor=86400):
        """Pin a sensor's severity and MAX-T; long MAX-T disables escalation."""
        sensor.get_leak_severity = mock.MagicMock(return_value=severity)
        profile = mock.MagicMock()
        profile.get_leak_max_minor_duration_sec = mock.MagicMock(return_value=max_minor)
        sensor.get_leak_profile = mock.MagicMock(return_value=profile)

    @staticmethod
    def _event_logged(event_logger_method, needle):
        """True if any call to a mocked event_logger method contains needle."""
        return any(needle in call[0][0] for call in event_logger_method.call_args_list)

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_test_leak_flagged_then_cleared(self, mock_try_get):
        """A test-injected leak is published with test_leak=Enabled and cleared when withdrawn."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)
        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.CRITICAL)
        lc.leakage_sensors[0].is_test_leak = lambda: True
        lc.make_sensor_leak(0)

        updater._refresh_leak_status()
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['device_leak_status'] == thermalctld.SystemLeakStatus.CRITICAL
        assert sys_fvs['test_leak'] == 'Enabled'
        sensor_fvs = [c[0][1].fv_dict for c in updater.sensor_table.set.call_args_list
                      if c[0][0] == 'leakage1'][-1]
        assert sensor_fvs['test_leak'] == 'Enabled'
        assert sensor_fvs['test_leak_severity'] == 'CRITICAL'
        assert sensor_fvs['leak_source'] == 'test'

        lc.make_sensor_no_leak(0)
        updater._refresh_leak_status()
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['device_leak_status'] == thermalctld.SystemLeakStatus.NONE
        assert sys_fvs['test_leak'] == 'Disabled'
        sensor_fvs = [c[0][1].fv_dict for c in updater.sensor_table.set.call_args_list
                      if c[0][0] == 'leakage1'][-1]
        assert sensor_fvs['test_leak_severity'] == 'None'
        assert sensor_fvs['leak_source'] == 'none'

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_physical_leak_overrides_test_flag(self, mock_try_get):
        """A real leak alongside a test leak keeps test_leak=Disabled so policy still applies."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)
        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR)
        lc.leakage_sensors[0].is_test_leak = lambda: True
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['test_leak'] == 'Disabled'

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_injected_critical_ignored_with_physical_minor(self, mock_try_get):
        """An injected CRITICAL leak does not raise the aggregate above the physical MINOR."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)
        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.CRITICAL)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR)
        lc.leakage_sensors[0].is_test_leak = lambda: True
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['device_leak_status'] == thermalctld.SystemLeakStatus.MINOR
        assert sys_fvs['test_leak'] == 'Disabled'
        # The masked test CRITICAL is not logged or tracked
        assert not self._event_logged(updater.event_logger.log_error, 'CRITICAL leak reported')
        assert 'leakage1' not in updater.critical_sensors

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_reads_each_sensor_once(self, mock_try_get):
        """Each sensor is read once per cycle, so a leak appearing mid-cycle cannot mix two readings."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)
        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.CRITICAL)
        lc.leakage_sensors[0].is_test_leak = lambda: True
        lc.make_sensor_leak(0)
        # Second sensor starts leaking only on its second read
        lc.leakage_sensors[1].is_leak = mock.MagicMock(side_effect=[False, True])
        lc.leakage_sensors[1].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.CRITICAL)

        updater._refresh_leak_status()
        assert lc.leakage_sensors[1].is_leak.call_count == 1
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['test_leak'] == 'Enabled'

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_physical_first_then_injected_critical(self, mock_try_get):
        """Order does not matter: a real MINOR seen before an injected CRITICAL still wins."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)
        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.CRITICAL)
        lc.leakage_sensors[1].is_test_leak = lambda: True
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['device_leak_status'] == thermalctld.SystemLeakStatus.MINOR
        assert sys_fvs['test_leak'] == 'Disabled'
        assert not self._event_logged(updater.event_logger.log_error, 'CRITICAL leak reported')
        assert 'leakage2' not in updater.critical_sensors
        sensor_fvs = [c[0][1].fv_dict for c in updater.sensor_table.set.call_args_list
                      if c[0][0] == 'leakage2'][-1]
        assert sensor_fvs['test_leak'] == 'Enabled'
        assert sensor_fvs['leak_source'] == 'test'

    @mock.patch('thermalctld.try_get')
    def test_restart_with_persisted_test_critical_then_physical_minor(self, mock_try_get):
        """After a restart, a real MINOR replacing a persisted test CRITICAL is not promoted to CRITICAL."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)
        updater.sensor_table.set('leakage1', thermalctld.swsscommon.FieldValuePairs([
            ('name', 'leakage1'), ('leaking', 'Yes'), ('leak_severity', 'CRITICAL'),
            ('test_leak', 'Enabled'), ('timestamp', '20250101 00:05:00'),
        ]))
        updater._restore_state_from_db()
        updater.log_error = mock.MagicMock()
        updater.log_notice = mock.MagicMock()
        updater.event_logger = mock.MagicMock()
        updater.sensor_table = mock.MagicMock()
        updater.system_table = mock.MagicMock()
        mock_try_get.side_effect = lambda func, default: func()
        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR)
        lc.make_sensor_leak(0)

        updater._refresh_leak_status()
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['device_leak_status'] == thermalctld.SystemLeakStatus.MINOR
        assert sys_fvs['test_leak'] == 'Disabled'
        sensor_fvs = [c[0][1].fv_dict for c in updater.sensor_table.set.call_args_list
                      if c[0][0] == 'leakage1'][-1]
        assert sensor_fvs['leak_severity'] == 'MINOR'
        assert sensor_fvs['leak_source'] == 'physical'

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_stale_test_leak_republished(self, mock_try_get):
        """The first refresh publishes test_leak even if the status matches a restored one."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)
        updater.last_leak_status = thermalctld.SystemLeakStatus.CRITICAL
        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.CRITICAL)
        lc.make_sensor_leak(0)

        updater._refresh_leak_status()
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['test_leak'] == 'Disabled'

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_critical_precedence_over_major(self, mock_try_get):
        """CRITICAL wins over the MAJOR aggregate: a CRITICAL sensor alongside a
        minor leak that has escalated past MAX-T stays CRITICAL, and no MAJOR
        system-leak event is emitted."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.CRITICAL)
        # Minor leak with a short MAX-T so it escalates on the second poll.
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR, max_minor=1)
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.CRITICAL

        time.sleep(2)
        updater._refresh_leak_status()

        # The minor leak has now escalated (MAJOR condition true), but CRITICAL
        # takes precedence and no MAJOR system event must be logged.
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.CRITICAL
        assert not self._event_logged(updater.event_logger.log_warning,
                                      'MAJOR system leak detected')

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_major_to_critical_transition(self, mock_try_get):
        """Two minor leaks aggregate to MAJOR; when one sensor then goes CRITICAL
        the system transitions MAJOR -> CRITICAL and logs the CRITICAL event."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR)
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

        # One sensor escalates to CRITICAL on the next poll.
        lc.leakage_sensors[0].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.CRITICAL)
        updater._refresh_leak_status()

        assert updater.last_leak_status == thermalctld.SystemLeakStatus.CRITICAL
        assert self._event_logged(updater.event_logger.log_error,
                                  'CRITICAL system leak detected')
        assert self._event_logged(updater.event_logger.log_notice,
                                  'MAJOR system leak cleared')

        statuses = [dict(c[0][1].fv_dict)['device_leak_status']
                    for c in updater.system_table.set.call_args_list]
        assert statuses == ['MAJOR', 'CRITICAL']

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_critical_to_major_downgrade(self, mock_try_get):
        """A CRITICAL sensor is downgraded to MINOR while a second minor leak
        remains; the system falls CRITICAL -> MAJOR and logs the MAJOR event."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.CRITICAL)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR)
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.CRITICAL

        # Platform downgrades the critical sensor to MINOR -> two minors -> MAJOR.
        lc.leakage_sensors[0].get_leak_severity = mock.MagicMock(return_value=LeakSeverity.MINOR)
        updater._refresh_leak_status()

        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR
        assert self._event_logged(updater.event_logger.log_warning,
                                  'MAJOR system leak detected')
        assert self._event_logged(updater.event_logger.log_notice,
                                  'CRITICAL system leak cleared')

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_major_clears_to_minor(self, mock_try_get):
        """When one of two minor leaks recovers, the count drops below MIN-N and
        the system falls MAJOR -> MINOR, emitting the MAJOR-cleared notice."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR)
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

        lc.make_sensor_no_leak(1)
        updater._refresh_leak_status()

        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR
        assert self._event_logged(updater.event_logger.log_notice,
                                  'MAJOR system leak cleared')

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_major_clears_to_none(self, mock_try_get):
        """All leaks recover: MAJOR -> None, and SYSTEM_LEAK_STATUS is written as
        'None' on the clearing transition."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR)
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

        lc.make_sensor_no_leak(0)
        lc.make_sensor_no_leak(1)
        updater._refresh_leak_status()

        assert updater.last_leak_status is None
        assert self._event_logged(updater.event_logger.log_notice,
                                  'MAJOR system leak cleared')
        statuses = [dict(c[0][1].fv_dict)['device_leak_status']
                    for c in updater.system_table.set.call_args_list]
        assert statuses == ['MAJOR', 'None']

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_major_threshold_boundary(self, mock_try_get):
        """With MIN-N=3, two concurrent minor leaks stay MINOR (just below) while
        a third pushes the aggregate to MAJOR (exactly at the threshold)."""
        mock_chassis = MockChassis()
        mock_chassis._liquid_cooling = MockLiquidCooling(num_sensors=3)
        lc = mock_chassis.get_liquid_cooling()
        lc.get_major_leak_num_min_sensors = mock.MagicMock(return_value=3)
        updater = self._make_updater(mock_chassis, mock_try_get)

        for sensor in lc.leakage_sensors:
            self._set_sensor(sensor, LeakSeverity.MINOR)

        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)
        updater._refresh_leak_status()
        # Two minors, MIN-N=3 -> still MINOR (just below threshold).
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR

        lc.make_sensor_leak(2)
        updater._refresh_leak_status()
        # Third minor reaches MIN-N -> MAJOR (exactly at threshold).
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_faulty_sensor_not_counted_toward_major(self, mock_try_get):
        """A faulty sensor must not contribute to the MIN-N minor count: one real
        minor leak plus one faulty sensor stays MINOR (MIN-N=2), not MAJOR."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR)
        lc.make_sensor_leak(0)
        # Second sensor is faulty (and would-be leaking) — must be ignored.
        lc.leakage_sensors[1].is_leak_sensor_ok = mock.MagicMock(return_value=False)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()

        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR
        assert 'leakage2' in updater.faulty_sensors
        assert not self._event_logged(updater.event_logger.log_warning,
                                      'MAJOR system leak detected')

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_escalation_logged_once(self, mock_try_get):
        """A single minor leak past MAX-T escalates to MAJOR and logs the
        escalation exactly once; subsequent polls do not re-log or rewrite."""
        mock_chassis = MockChassis()
        mock_chassis._liquid_cooling = MockLiquidCooling(num_sensors=1)
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR, max_minor=1)
        lc.make_sensor_leak(0)

        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR

        time.sleep(2)
        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR
        writes_after_escalation = updater.system_table.set.call_count

        # Third poll: unchanged MAJOR — no new escalation warning, no DB rewrite.
        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR
        escalation_logs = [c for c in updater.event_logger.log_warning.call_args_list
                           if 'escalated from MINOR to MAJOR' in c[0][0]]
        assert len(escalation_logs) == 1
        major_detected = [c for c in updater.event_logger.log_warning.call_args_list
                          if 'MAJOR system leak detected' in c[0][0]]
        assert len(major_detected) == 1
        assert updater.system_table.set.call_count == writes_after_escalation

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_physical_replacing_test_leak_restarts_timer(self, mock_try_get):
        """A physical MINOR replacing an expired test MINOR on the same sensor, without a
        clear poll, does not inherit the test's start time or escalation."""
        mock_chassis = MockChassis()
        mock_chassis._liquid_cooling = MockLiquidCooling(num_sensors=1)
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR, max_minor=1)
        lc.leakage_sensors[0].is_test_leak = lambda: True
        lc.make_sensor_leak(0)
        updater._refresh_leak_status()
        time.sleep(2)
        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

        lc.leakage_sensors[0].is_test_leak = lambda: False
        updater._refresh_leak_status()
        sys_fvs = updater.system_table.set.call_args[0][1].fv_dict
        assert sys_fvs['device_leak_status'] == thermalctld.SystemLeakStatus.MINOR
        assert sys_fvs['test_leak'] == 'Disabled'

        time.sleep(2)
        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_major_both_triggers(self, mock_try_get):
        """MIN-N count and time-based escalation can both be true at once; the
        system stays MAJOR and the MAJOR event is logged only once."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR, max_minor=1)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR, max_minor=1)
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        # Two minors already meet MIN-N -> MAJOR by count.
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR

        time.sleep(2)
        updater._refresh_leak_status()
        # Now both also escalated by time; still MAJOR, still one detection log.
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR
        major_detected = [c for c in updater.event_logger.log_warning.call_args_list
                          if 'MAJOR system leak detected' in c[0][0]]
        assert len(major_detected) == 1

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_escalation_when_min_n_zero_single_sensor(self, mock_try_get):
        """With MIN-N=0 the count rule is off, but a single long-standing minor leak
        still escalates to MAJOR after MAX-T elapses."""
        mock_chassis = MockChassis()
        mock_chassis._liquid_cooling = MockLiquidCooling(num_sensors=1)
        lc = mock_chassis.get_liquid_cooling()
        lc.get_major_leak_num_min_sensors = mock.MagicMock(return_value=0)
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR, max_minor=1)
        lc.make_sensor_leak(0)

        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MINOR

        time.sleep(2)
        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR
        assert len(updater.escalated_sensors) == 1

    @mock.patch('thermalctld.try_get')
    def test_resolve_major_leak_min_override_below_floor_ignored(self, mock_try_get):
        """An override below MAJOR_LEAK_MIN_SENSORS_FLOOR is rejected with a
        warning and the platform default MIN-N is used instead."""
        mock_chassis = MockChassis()
        updater = self._make_updater(mock_chassis, mock_try_get)
        updater.policy_table.get = mock.MagicMock(
            return_value=(True, (('system_major_leak_num_min_sensors', '1'),)))

        assert updater._resolve_major_leak_min() == 2  # falls back to platform default
        assert any('must be >=' in c[0][0] for c in updater.log_warning.call_args_list)

    @mock.patch('thermalctld.try_get')
    def test_resolve_major_leak_min_invalid_override_ignored(self, mock_try_get):
        """A non-integer override is rejected with a warning and the platform
        default MIN-N is used."""
        mock_chassis = MockChassis()
        updater = self._make_updater(mock_chassis, mock_try_get)
        updater.policy_table.get = mock.MagicMock(
            return_value=(True, (('system_major_leak_num_min_sensors', 'abc'),)))

        assert updater._resolve_major_leak_min() == 2
        assert any('Invalid' in c[0][0] for c in updater.log_warning.call_args_list)

    @mock.patch('thermalctld.try_get')
    def test_resolve_major_leak_min_platform_default_below_floor(self, mock_try_get):
        """A platform default below the floor (and no override) clamps to 0, i.e.
        the MAJOR classification is not applied."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        lc.get_major_leak_num_min_sensors = mock.MagicMock(return_value=1)
        updater = self._make_updater(mock_chassis, mock_try_get)
        updater.policy_table.get = mock.MagicMock(return_value=(False, tuple()))

        assert updater._resolve_major_leak_min() == 0

    @mock.patch('thermalctld.try_get')
    def test_refresh_status_major_idempotent_no_rewrite(self, mock_try_get):
        """Staying MAJOR across polls writes SYSTEM_LEAK_STATUS only on the
        transition, not on every unchanged cycle."""
        mock_chassis = MockChassis()
        lc = mock_chassis.get_liquid_cooling()
        updater = self._make_updater(mock_chassis, mock_try_get)

        self._set_sensor(lc.leakage_sensors[0], LeakSeverity.MINOR)
        self._set_sensor(lc.leakage_sensors[1], LeakSeverity.MINOR)
        lc.make_sensor_leak(0)
        lc.make_sensor_leak(1)

        updater._refresh_leak_status()
        assert updater.last_leak_status == thermalctld.SystemLeakStatus.MAJOR
        writes = updater.system_table.set.call_count

        updater._refresh_leak_status()
        # Unchanged MAJOR -> no additional SYSTEM_LEAK_STATUS write.
        assert updater.system_table.set.call_count == writes

    def test_run(self):
        """Test run method normal execution"""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.task_worker = mock.MagicMock()

        liquid_cooling_updater.run()

        assert liquid_cooling_updater.thread_id is not None
        assert liquid_cooling_updater.task_worker.call_count == 1
        assert liquid_cooling_updater.exc is None
        assert not liquid_cooling_updater.task_stopping_event.is_set()

    def test_run_with_exception(self):
        """Test run method exception handling"""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        test_exception = Exception("Test exception for liquid cooling")

        liquid_cooling_updater.task_worker = mock.MagicMock(side_effect=test_exception)

        liquid_cooling_updater.run()

        assert liquid_cooling_updater.thread_id is not None
        assert liquid_cooling_updater.task_worker.call_count == 1
        assert liquid_cooling_updater.exc is test_exception
        assert liquid_cooling_updater.task_stopping_event.is_set()

    @mock.patch('time.sleep')
    def test_task_worker(self, mock_sleep):
        """Test task_worker method logic"""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_debug = mock.MagicMock()
        liquid_cooling_updater.update = mock.MagicMock()

        stopping_event = threading.Event()

        def side_effect_sleep(interval):
            stopping_event.set()

        mock_sleep.side_effect = side_effect_sleep

        liquid_cooling_updater.task_worker(stopping_event)

        assert liquid_cooling_updater.log_debug.call_count == 2
        expected_calls = [
            mock.call("Start liquid cooling updating"),
            mock.call("End liquid cooling updating")
        ]
        liquid_cooling_updater.log_debug.assert_has_calls(expected_calls)

        assert liquid_cooling_updater.update.call_count == 1

        assert mock_sleep.call_count == 1
        mock_sleep.assert_called_with(0.5)

    @mock.patch('time.sleep')
    def test_task_worker_early_stop(self, mock_sleep):
        """Test task_worker method stops when task_stopping_event is set"""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_debug = mock.MagicMock()
        liquid_cooling_updater.update = mock.MagicMock()

        stopping_event = threading.Event()

        def side_effect_update():
            liquid_cooling_updater.task_stopping_event.set()

        liquid_cooling_updater.update.side_effect = side_effect_update

        liquid_cooling_updater.task_worker(stopping_event)

        assert liquid_cooling_updater.log_debug.call_count == 2
        expected_calls = [
            mock.call("Start liquid cooling updating"),
            mock.call("End liquid cooling updating")
        ]
        liquid_cooling_updater.log_debug.assert_has_calls(expected_calls)

        assert liquid_cooling_updater.update.call_count == 1

        assert mock_sleep.call_count == 0

    @mock.patch('time.sleep')
    def test_task_worker_survives_update_exception(self, mock_sleep):
        """A platform error in update() is caught so the monitoring thread stays alive."""
        mock_chassis = MockChassis()
        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)

        liquid_cooling_updater.log_debug = mock.MagicMock()
        liquid_cooling_updater.log_error = mock.MagicMock()
        liquid_cooling_updater.update = mock.MagicMock(
            side_effect=Exception("boom from platform plugin"))

        stopping_event = threading.Event()

        def side_effect_sleep(interval):
            stopping_event.set()

        mock_sleep.side_effect = side_effect_sleep

        # Must not raise, must complete one cycle and go back to sleep (thread alive).
        liquid_cooling_updater.task_worker(stopping_event)

        assert liquid_cooling_updater.update.call_count == 1
        assert liquid_cooling_updater.log_error.call_count == 1
        assert 'Error during liquid cooling update cycle' in \
            liquid_cooling_updater.log_error.call_args[0][0]
        assert mock_sleep.call_count == 1
        assert liquid_cooling_updater.exc is None
        assert not liquid_cooling_updater.task_stopping_event.is_set()

    @mock.patch('thermalctld.try_get')
    def test_faulty_sensor_logged_to_event_log(self, mock_try_get):
        """A faulty leak sensor and its recovery are recorded to the durable event log."""
        mock_chassis = MockChassis()
        mock_chassis.get_liquid_cooling().leakage_sensors[0].is_leak_sensor_ok = \
            mock.MagicMock(return_value=False)

        liquid_cooling_updater = thermalctld.LiquidCoolingUpdater(mock_chassis, 0.5)
        liquid_cooling_updater.event_logger = mock.MagicMock()
        liquid_cooling_updater.sensor_table = mock.MagicMock()
        liquid_cooling_updater.system_table = mock.MagicMock()
        mock_try_get.side_effect = lambda func, default: func()

        liquid_cooling_updater._refresh_leak_status()

        liquid_cooling_updater.event_logger.log_error.assert_any_call(
            'Liquid cooling leakage sensor leakage1 reported faulty')

        # Recovery is also written to the event log.
        mock_chassis.get_liquid_cooling().leakage_sensors[0].is_leak_sensor_ok = \
            mock.MagicMock(return_value=True)
        liquid_cooling_updater._refresh_leak_status()

        liquid_cooling_updater.event_logger.log_notice.assert_any_call(
            'Liquid cooling leaking sensor leakage1 recovered from fault')

    def test_restart_state_restored_via_constructor(self):
        """State persisted in STATE_DB is restored by __init__ itself (production path)."""
        shared = {}
        table_cls = thermalctld.swsscommon.Table

        def shared_table(db, name):
            return shared.setdefault(name, table_cls(db, name))

        start_str = (datetime.now() - timedelta(seconds=3600)).strftime('%Y%m%d %H:%M:%S')
        with mock.patch.object(thermalctld.swsscommon, 'Table', side_effect=shared_table):
            shared_table(None, thermalctld.LiquidCoolingUpdater.SYSTEM_LEAK_STATUS_TABLE_NAME).set(
                'system', thermalctld.swsscommon.FieldValuePairs([
                    ('device_leak_status', 'CRITICAL'), ('timestamp', start_str)]))
            shared_table(None, thermalctld.LiquidCoolingUpdater.LIQUID_COOLING_INFO_TABLE_NAME).set(
                'leakage1', thermalctld.swsscommon.FieldValuePairs([
                    ('name', 'leakage1'), ('leaking', 'Yes'), ('leak_status', 'Yes'),
                    ('leak_sensor_status', 'Good'), ('type', 'mock_sensor'),
                    ('location', 'unknown'), ('leak_severity', 'CRITICAL'),
                    ('timestamp', start_str)]))

            restarted = thermalctld.LiquidCoolingUpdater(MockChassis(), 0.5)

        assert restarted.last_leak_status == thermalctld.SystemLeakStatus.CRITICAL
        assert 'leakage1' in restarted.leaking_sensors
        assert 'leakage1' in restarted.latched_critical_sensors

class TestThermalMonitor(object):
    """
    Test cases to cover functionality in ThermalMonitor class
    """
    def test_main(self):
        mock_chassis = MockChassis()
        thermal_monitor = thermalctld.ThermalMonitor(mock_chassis, 5, 60, 30)
        thermal_monitor.fan_updater.update = mock.MagicMock()
        thermal_monitor.temperature_updater.update = mock.MagicMock()

        thermal_monitor.main()
        assert thermal_monitor.fan_updater.update.call_count == 1
        assert thermal_monitor.temperature_updater.update.call_count == 1


def test_insufficient_fan_number():
    fan_status1 = thermalctld.FanStatus()
    fan_status2 = thermalctld.FanStatus()

    fan_status1.set_presence(False)
    fan_status2.set_fault_status(False)
    assert thermalctld.FanStatus.get_bad_fan_count() == 2
    assert fan_status1.get_bad_fan_count() == 2
    assert fan_status2.get_bad_fan_count() == 2

    thermalctld.FanStatus.reset_fan_counter()
    assert thermalctld.FanStatus.get_bad_fan_count() == 0
    assert fan_status1.get_bad_fan_count() == 0
    assert fan_status2.get_bad_fan_count() == 0

    chassis = MockChassis()
    chassis.make_absent_fan()
    chassis.make_faulty_fan()
    fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
    fan_updater.update()
    assert fan_updater.log_warning.call_count == 3
    expected_calls = [
        mock.call('Fan removed warning: FanDrawer 0 fan 1 was removed from the system, potential overheat hazard'),
        mock.call('Fan fault warning: FanDrawer 1 fan 1 is broken'),
        mock.call('Insufficient number of working fans warning: 2 fans are not working')
    ]
    assert fan_updater.log_warning.mock_calls == expected_calls

    fan_list = chassis.get_all_fans()
    fan_list[0].set_presence(True)
    fan_updater.update()
    assert fan_updater.log_notice.call_count == 1
    fan_updater.log_warning.assert_called_with('Insufficient number of working fans warning: 1 fan is not working')

    fan_list[1].set_status(True)
    fan_updater.update()
    assert fan_updater.log_notice.call_count == 3
    expected_calls = [
            mock.call('Fan removed warning cleared: FanDrawer 0 fan 1 was inserted'),
            mock.call('Fan fault warning cleared: FanDrawer 1 fan 1 is back to normal'),
        mock.call('Insufficient number of working fans warning cleared: all fans are back to normal')
    ]
    assert fan_updater.log_notice.mock_calls == expected_calls


def test_temperature_status_set_over_temper():
    temperature_status = thermalctld.TemperatureStatus()
    ret = temperature_status.set_over_temperature(thermalctld.NOT_AVAILABLE, thermalctld.NOT_AVAILABLE)
    assert not ret

    ret = temperature_status.set_over_temperature(thermalctld.NOT_AVAILABLE, 0)
    assert not ret

    ret = temperature_status.set_over_temperature(0, thermalctld.NOT_AVAILABLE)
    assert not ret

    ret = temperature_status.set_over_temperature(2, 1)
    assert ret
    assert temperature_status.over_temperature

    ret = temperature_status.set_over_temperature(1, 2)
    assert ret
    assert not temperature_status.over_temperature


def test_temperstatus_set_under_temper():
    temperature_status = thermalctld.TemperatureStatus()
    ret = temperature_status.set_under_temperature(thermalctld.NOT_AVAILABLE, thermalctld.NOT_AVAILABLE)
    assert not ret

    ret = temperature_status.set_under_temperature(thermalctld.NOT_AVAILABLE, 0)
    assert not ret

    ret = temperature_status.set_under_temperature(0, thermalctld.NOT_AVAILABLE)
    assert not ret

    ret = temperature_status.set_under_temperature(1, 2)
    assert ret
    assert temperature_status.under_temperature

    ret = temperature_status.set_under_temperature(2, 1)
    assert ret
    assert not temperature_status.under_temperature


def test_temperature_status_set_not_available():
    THERMAL_NAME = 'Chassis 1 Thermal 1'
    temperature_status = thermalctld.TemperatureStatus()
    temperature_status.temperature = 20.0

    temperature_status.set_temperature(THERMAL_NAME, thermalctld.NOT_AVAILABLE)
    assert temperature_status.temperature is None
    assert temperature_status.log_warning.call_count == 1
    temperature_status.log_warning.assert_called_with('Temperature of {} became unavailable'.format(THERMAL_NAME))


class TestTemperatureUpdater(object):
    """
    Test cases to cover functionality in TemperatureUpdater class
    """
    @mock.patch.object(daemon_base, "db_connect")
    def test_redis_connections(self, connect):
        thermalctld.TemperatureUpdater(MockChassis(), threading.Event())
        connect.assert_called_once_with("STATE_DB", use_tcp=False, authenticate=True)

    def test_deinit(self):
        chassis = MockChassis()
        temp_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temp_updater.temperature_status_dict = {'key1': 'value1', 'key2': 'value2'}
        temp_updater.table = Table("STATE_DB", "xtable")
        temp_updater.table._del = mock.MagicMock()
        temp_updater.table.getKeys = mock.MagicMock(return_value=['key1','key2'])
        temp_updater.phy_entity_table = Table("STATE_DB", "ytable")
        # Pre-populate physical entity table so .get() returns non-None
        temp_updater.phy_entity_table.mock_dict['key1'] = {}
        temp_updater.phy_entity_table.mock_dict['key2'] = {}
        temp_updater.phy_entity_table.mock_dict['keyredundant'] = {}
        temp_updater.phy_entity_table._del = mock.MagicMock()
        temp_updater.chassis_table = Table("STATE_DB", "ctable")
        temp_updater.chassis_table._del = mock.MagicMock()
        temp_updater.is_chassis_system = True
        temp_updater.is_chassis_upd_required = True

        temp_updater.__del__()

        # Verify temperature table entries are deleted
        assert temp_updater.table.getKeys.call_count == 1
        assert temp_updater.table._del.call_count == 2
        expected_calls = [mock.call('key1'), mock.call('key2')]
        temp_updater.table._del.assert_has_calls(expected_calls, any_order=True)

        # Verify chassis table entries are deleted
        assert temp_updater.chassis_table._del.call_count == 2

        # Verify only physical entity entries matching table keys are deleted (not redundant)
        assert temp_updater.phy_entity_table._del.call_count == 2
        temp_updater.phy_entity_table._del.assert_has_calls(expected_calls, any_order=True)

    def test_deinit_exception(self):
        chassis = MockChassis()
        temp_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temp_updater.temperature_status_dict = {'key1': 'value1', 'key2': 'value2'}
        temp_updater.table = Table("STATE_DB", "xtable")
        temp_updater.table._del = mock.MagicMock()
        temp_updater.table.getKeys = mock.MagicMock(return_value=['key1','key2'])
        temp_updater.phy_entity_table = Table("STATE_DB", "ytable")
        # Pre-populate physical entity table so .get() returns non-None
        temp_updater.phy_entity_table.mock_dict['key1'] = {}
        temp_updater.phy_entity_table.mock_dict['key2'] = {}
        temp_updater.phy_entity_table._del = mock.MagicMock()
        temp_updater.chassis_table = Table("STATE_DB", "ctable")
        temp_updater.chassis_table._del = mock.Mock()
        temp_updater.chassis_table._del.side_effect = Exception('test')
        temp_updater.is_chassis_system = True
        temp_updater.is_chassis_upd_required = True

        temp_updater.__del__()

        # Verify temperature table entries are deleted
        assert temp_updater.table.getKeys.call_count == 1
        assert temp_updater.table._del.call_count == 2
        expected_calls = [mock.call('key1'), mock.call('key2')]
        temp_updater.table._del.assert_has_calls(expected_calls, any_order=True)

        # Verify chassis_table is set to None after exception
        assert temp_updater.chassis_table is None

    def test_over_temper(self):
        chassis = MockChassis()
        chassis.make_over_temper_thermal()
        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temperature_updater.log_warning.reset_mock()
        temperature_updater.update()
        thermal_list = chassis.get_all_thermals()
        assert temperature_updater.log_warning.call_count == 1
        temperature_updater.log_warning.assert_called_with('High temperature warning: chassis 1 Thermal 1 current temperature 3C, high threshold 2C')

        thermal_list[0].make_normal_temper()
        temperature_updater.update()
        assert temperature_updater.log_notice.call_count == 1
        temperature_updater.log_notice.assert_called_with('High temperature warning cleared: chassis 1 Thermal 1 temperature restored to 2C, high threshold 3C')

    def test_under_temper(self):
        chassis = MockChassis()
        chassis.make_under_temper_thermal()
        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temperature_updater.log_warning.reset_mock()
        temperature_updater.update()
        thermal_list = chassis.get_all_thermals()
        assert temperature_updater.log_warning.call_count == 1
        temperature_updater.log_warning.assert_called_with('Low temperature warning: chassis 1 Thermal 1 current temperature 1C, low threshold 2C')

        thermal_list[0].make_normal_temper()
        temperature_updater.update()
        assert temperature_updater.log_notice.call_count == 1
        temperature_updater.log_notice.assert_called_with('Low temperature warning cleared: chassis 1 Thermal 1 temperature restored to 2C, low threshold 1C')

    def test_update_psu_thermals(self):
        chassis = MockChassis()
        psu = MockPsu()
        mock_thermal = MockThermal()
        psu._thermal_list.append(mock_thermal)
        chassis._psu_list.append(psu)
        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temperature_updater.log_warning.reset_mock()
        temperature_updater.update()
        assert temperature_updater.log_warning.call_count == 0

        mock_thermal.get_temperature = mock.MagicMock(side_effect=Exception("Test message"))
        temperature_updater.update()
        assert temperature_updater.log_warning.call_count == 1

        # TODO: Clean this up once we no longer need to support Python 2
        if sys.version_info.major == 3:
            temperature_updater.log_warning.assert_called_with("Failed to update thermal status for PSU 1 Thermal 1 - Exception('Test message')")
        else:
            temperature_updater.log_warning.assert_called_with("Failed to update thermal status for PSU 1 Thermal 1 - Exception('Test message',)")

    def test_update_thermal_with_exception(self):
        chassis = MockChassis()
        chassis.make_error_thermal()
        thermal = MockThermal()
        thermal.make_over_temper()
        chassis.get_all_thermals().append(thermal)

        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temperature_updater.log_warning.reset_mock()
        temperature_updater.update()
        assert temperature_updater.log_warning.call_count == 2

        # TODO: Clean this up once we no longer need to support Python 2
        if sys.version_info.major == 3:
            expected_calls = [
                mock.call("Failed to update thermal status for chassis 1 Thermal 1 - Exception('Failed to get temperature')"),
                mock.call('High temperature warning: chassis 1 Thermal 2 current temperature 3C, high threshold 2C')
            ]
        else:
            expected_calls = [
                mock.call("Failed to update thermal status for chassis 1 Thermal 1 - Exception('Failed to get temperature',)"),
                mock.call('High temperature warning: chassis 1 Thermal 2 current temperature 3C, high threshold 2C')
            ]
        assert temperature_updater.log_warning.mock_calls == expected_calls

    def test_update_module_thermals(self):
        chassis = MockChassis()
        chassis.make_module_thermal()
        chassis.set_modular_chassis(True)
        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temperature_updater.update()
        # make_module_thermal adds 1 module thermal + 1 PSU thermal
        # (SFP thermals are not polled by thermalctld)
        assert len(temperature_updater.all_thermals) == 2

        chassis._module_list = []
        temperature_updater.update()
        assert len(temperature_updater.all_thermals) == 0

    def test_remove_thermal_from_db_exceptions(self):
        """Test _remove_thermal_from_db handles exceptions gracefully"""
        chassis = MockChassis()
        chassis.set_modular_chassis(True)
        chassis.set_my_slot(1)

        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())

        # Mock table to raise exception on _del
        temperature_updater.table = mock.MagicMock()
        temperature_updater.table._del.side_effect = Exception("Redis error")

        temperature_updater.chassis_table = mock.MagicMock()
        temperature_updater.chassis_table._del.side_effect = Exception("Chassis DB error")

        # Create a mock thermal
        thermal = MockThermal()
        thermal._name = 'Test Thermal'

        # Should not raise exception
        temperature_updater._remove_thermal_from_db(thermal, 'Test Parent', 0)

    def test_collect_thermals_returns_true(self):
        """Test _collect_thermals returns True when processing completes normally"""
        chassis = MockChassis()
        thermal = MockThermal(1)
        chassis._thermal_list.append(thermal)
        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temperature_updater._refresh_temperature_status = mock.MagicMock()
        available = set()
        result = temperature_updater._collect_thermals(available, 'chassis 1', [thermal])
        assert result is True
        assert len(available) == 1
        assert temperature_updater._refresh_temperature_status.call_count == 1

    def test_collect_thermals_stops_on_event(self):
        """Test _collect_thermals returns False when task_stopping_event is set"""
        chassis = MockChassis()
        stopping_event = threading.Event()
        stopping_event.set()
        thermal = MockThermal(1)
        temperature_updater = thermalctld.TemperatureUpdater(chassis, stopping_event)
        temperature_updater._refresh_temperature_status = mock.MagicMock()
        available = set()
        result = temperature_updater._collect_thermals(available, 'chassis 1', [thermal])
        assert result is False
        assert len(available) == 0
        assert temperature_updater._refresh_temperature_status.call_count == 0

    def test_update_stops_during_chassis_thermals(self):
        """Test update() returns early when _collect_thermals returns False for chassis thermals"""
        chassis = MockChassis()
        chassis._thermal_list.append(MockThermal(1))
        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        temperature_updater._collect_thermals = mock.MagicMock(return_value=False)
        temperature_updater.update()
        assert temperature_updater._collect_thermals.call_count == 1

    def test_update_stops_during_psu_thermals(self):
        """Test update() returns early when _collect_thermals returns False for PSU thermals"""
        chassis = MockChassis()
        psu = MockPsu()
        psu._thermal_list.append(MockThermal(1))
        chassis._psu_list.append(psu)
        temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        # First call (chassis thermals) succeeds, second (PSU thermals) fails
        temperature_updater._collect_thermals = mock.MagicMock(side_effect=[True, False])
        temperature_updater.update()
        assert temperature_updater._collect_thermals.call_count == 2


# DPU chassis-related tests
def test_dpu_chassis_thermals():
    chassis = MockChassis()
    # Modular chassis (Not a dpu chassis) No Change in TemperatureUpdater Behaviour
    chassis.set_modular_chassis(True)
    chassis.set_my_slot(1)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    assert temperature_updater.chassis_table
    # DPU chassis TemperatureUpdater without is_smartswitch False return - No update to CHASSIS_STATE_DB
    chassis.set_modular_chassis(False)
    chassis.set_dpu(True)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    assert not temperature_updater.chassis_table
    # DPU chassis TemperatureUpdater without get_dpu_id implmenetation- No update to CHASSIS_STATE_DB
    chassis.set_smartswitch(True)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    assert not temperature_updater.chassis_table
    # DPU chassis TemperatureUpdater with get_dpu_id implemented - Update data to CHASSIS_STATE_DB
    dpu_id = 1
    chassis.set_dpu_id(dpu_id)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    assert temperature_updater.chassis_table
    # Table name in chassis state db = TEMPERATURE_INFO_0 for dpu_id 0
    assert temperature_updater.chassis_table.table_name == f"{TEMPER_INFO_TABLE_NAME}_{dpu_id}"
    temperature_updater.table = Table("STATE_DB", "xtable")
    temperature_updater.table._del = mock.MagicMock()


def test_dpu_chassis_state_deinit():
    # Confirm that the chassis_table entries for DPU Chassis are removed on deletion
    chassis = MockChassis()
    chassis.set_smartswitch(True)
    chassis.set_modular_chassis(False)
    chassis.set_dpu(True)
    chassis.set_dpu_id(1)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    assert temperature_updater.chassis_table
    temperature_updater.table = Table("STATE_DB", "xtable")
    temperature_updater.phy_entity_table = None
    temperature_updater.table.getKeys = mock.MagicMock(return_value=['key1', 'key2'])
    temperature_updater.table._del = mock.MagicMock()
    temperature_updater.chassis_table = Table("CHASSIS_STATE_DB", "ctable")
    temperature_updater.chassis_table._del = mock.MagicMock()
    temperature_updater.__del__()
    assert temperature_updater.chassis_table._del.call_count == 2
    expected_calls = [mock.call('key1'), mock.call('key2')]
    temperature_updater.chassis_table._del.assert_has_calls(expected_calls, any_order=True)


def test_updater_dpu_thermal_check_chassis_table():
    chassis = MockChassis()

    thermal1 = MockThermal()
    chassis.get_all_thermals().append(thermal1)

    chassis.set_dpu(True)
    chassis.set_smartswitch(True)
    chassis.set_dpu_id(1)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    temperature_updater.update()
    assert temperature_updater.chassis_table.get_size() == chassis.get_num_thermals()

    thermal2 = MockThermal()
    chassis.get_all_thermals().append(thermal2)
    temperature_updater.update()
    assert temperature_updater.chassis_table.get_size() == chassis.get_num_thermals()


# Modular chassis-related tests


def test_updater_thermal_check_modular_chassis():
    chassis = MockChassis()
    assert chassis.is_modular_chassis() == False

    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    assert temperature_updater.chassis_table == None

    chassis.set_modular_chassis(True)
    chassis.set_my_slot(-1)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    assert temperature_updater.chassis_table == None

    my_slot = 1
    chassis.set_my_slot(my_slot)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
    assert temperature_updater.chassis_table != None
    assert temperature_updater.chassis_table.table_name == '{}_{}'.format(TEMPER_INFO_TABLE_NAME, str(my_slot))


def test_updater_thermal_check_chassis_table():
    chassis = MockChassis()

    thermal1 = MockThermal()
    chassis.get_all_thermals().append(thermal1)

    chassis.set_modular_chassis(True)
    chassis.set_my_slot(1)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())

    temperature_updater.update()
    assert temperature_updater.chassis_table.get_size() == chassis.get_num_thermals()

    thermal2 = MockThermal()
    chassis.get_all_thermals().append(thermal2)
    temperature_updater.update()
    assert temperature_updater.chassis_table.get_size() == chassis.get_num_thermals()


def test_updater_thermal_check_min_max():
    chassis = MockChassis()

    thermal = MockThermal(1)
    chassis.get_all_thermals().append(thermal)

    chassis.set_modular_chassis(True)
    chassis.set_my_slot(1)
    temperature_updater = thermalctld.TemperatureUpdater(chassis, threading.Event())

    temperature_updater.update()
    slot_dict = dict(temperature_updater.chassis_table.get(thermal.get_name())[1])
    assert slot_dict['minimum_temperature'] == str(thermal.get_minimum_recorded())
    assert slot_dict['maximum_temperature'] == str(thermal.get_maximum_recorded())


def test_signal_handler():
    # Test SIGHUP
    daemon_thermalctld = thermalctld.ThermalControlDaemon(5, 60, 30)
    daemon_thermalctld.stop_event.set = mock.MagicMock()
    daemon_thermalctld.log_info = mock.MagicMock()
    daemon_thermalctld.log_warning = mock.MagicMock()
    daemon_thermalctld.thermal_manager.stop = mock.MagicMock()
    daemon_thermalctld.signal_handler(thermalctld.signal.SIGHUP, None)
    daemon_thermalctld.deinit() # Deinit becuase the test will hang if we assert
    assert daemon_thermalctld.log_info.call_count == 1
    daemon_thermalctld.log_info.assert_called_with("Caught signal 'SIGHUP' - ignoring...")
    assert daemon_thermalctld.log_warning.call_count == 0
    assert daemon_thermalctld.stop_event.set.call_count == 0
    assert daemon_thermalctld.thermal_manager.stop.call_count == 0
    assert thermalctld.exit_code == thermalctld.ERR_UNKNOWN

    # Test SIGINT
    daemon_thermalctld = thermalctld.ThermalControlDaemon(5, 60, 30)
    daemon_thermalctld.stop_event.set = mock.MagicMock()
    daemon_thermalctld.log_info = mock.MagicMock()
    daemon_thermalctld.log_warning = mock.MagicMock()
    daemon_thermalctld.thermal_manager.stop = mock.MagicMock()
    test_signal = thermalctld.signal.SIGINT
    daemon_thermalctld.signal_handler(test_signal, None)
    daemon_thermalctld.deinit() # Deinit becuase the test will hang if we assert
    assert daemon_thermalctld.log_info.call_count == 1
    daemon_thermalctld.log_info.assert_called_with("Caught signal 'SIGINT' - exiting...")
    assert daemon_thermalctld.log_warning.call_count == 0
    assert daemon_thermalctld.stop_event.set.call_count == 1
    assert daemon_thermalctld.thermal_manager.stop.call_count == 1
    assert thermalctld.exit_code == (128 + test_signal)

    # Test SIGTERM
    thermalctld.exit_code = thermalctld.ERR_UNKNOWN
    daemon_thermalctld = thermalctld.ThermalControlDaemon(5, 60, 30)
    daemon_thermalctld.stop_event.set = mock.MagicMock()
    daemon_thermalctld.log_info = mock.MagicMock()
    daemon_thermalctld.log_warning = mock.MagicMock()
    daemon_thermalctld.thermal_manager.stop = mock.MagicMock()
    test_signal = thermalctld.signal.SIGTERM
    daemon_thermalctld.signal_handler(test_signal, None)
    daemon_thermalctld.deinit() # Deinit becuase the test will hang if we assert
    assert daemon_thermalctld.log_info.call_count == 1
    daemon_thermalctld.log_info.assert_called_with("Caught signal 'SIGTERM' - exiting...")
    assert daemon_thermalctld.log_warning.call_count == 0
    assert daemon_thermalctld.stop_event.set.call_count == 1
    assert daemon_thermalctld.thermal_manager.stop.call_count == 1
    assert thermalctld.exit_code == (128 + test_signal)

    # Test an unhandled signal
    thermalctld.exit_code = thermalctld.ERR_UNKNOWN
    daemon_thermalctld = thermalctld.ThermalControlDaemon(5, 60, 30)
    daemon_thermalctld.stop_event.set = mock.MagicMock()
    daemon_thermalctld.log_info = mock.MagicMock()
    daemon_thermalctld.log_warning = mock.MagicMock()
    daemon_thermalctld.thermal_manager.stop = mock.MagicMock()
    daemon_thermalctld.signal_handler(thermalctld.signal.SIGUSR1, None)
    daemon_thermalctld.deinit() # Deinit becuase the test will hang if we assert
    assert daemon_thermalctld.log_warning.call_count == 1
    daemon_thermalctld.log_warning.assert_called_with("Caught unhandled signal 'SIGUSR1' - ignoring...")
    assert daemon_thermalctld.log_info.call_count == 0
    assert daemon_thermalctld.stop_event.set.call_count == 0
    assert daemon_thermalctld.thermal_manager.stop.call_count == 0
    assert thermalctld.exit_code == thermalctld.ERR_UNKNOWN


def test_daemon_run():
    daemon_thermalctld = thermalctld.ThermalControlDaemon(5, 60, 30)
    daemon_thermalctld.stop_event.wait = mock.MagicMock(return_value=True)
    daemon_thermalctld.thermal_manager.get_interval = mock.MagicMock(return_value=60)
    ret = daemon_thermalctld.run()
    daemon_thermalctld.deinit() # Deinit becuase the test will hang if we assert
    assert ret is False

    daemon_thermalctld = thermalctld.ThermalControlDaemon(5, 60, 30)
    daemon_thermalctld.stop_event.wait = mock.MagicMock(return_value=False)
    daemon_thermalctld.thermal_manager.get_interval = mock.MagicMock(return_value=60)
    ret = daemon_thermalctld.run()
    daemon_thermalctld.deinit() # Deinit becuase the test will hang if we assert
    assert ret is True


def test_try_get():
    def good_callback():
        return 'good result'

    def unimplemented_callback():
        raise NotImplementedError

    ret = thermalctld.try_get(good_callback)
    assert ret == 'good result'

    ret = thermalctld.try_get(unimplemented_callback)
    assert ret == thermalctld.NOT_AVAILABLE

    ret = thermalctld.try_get(unimplemented_callback, 'my default')
    assert ret == 'my default'


def test_update_entity_info():
    mock_table = mock.MagicMock()
    mock_fan = MockFan()
    expected_fvp = thermalctld.swsscommon.FieldValuePairs(
        [('position_in_parent', '1'),
         ('parent_name', 'Parent Name')
         ])

    thermalctld.update_entity_info(mock_table, 'Parent Name', 'Key Name', mock_fan, 1)
    assert mock_table.set.call_count == 1
    mock_table.set.assert_called_with('Key Name', expected_fvp)


@mock.patch('thermalctld.ThermalControlDaemon.run')
def test_main(mock_run):
    mock_run.return_value = False

    sys.argv = ['thermalctld']

    ret = thermalctld.main()
    assert mock_run.call_count == 1
    assert  ret != 0

class TestThermalControlDaemon(object):
    """
    Test cases to cover functionality in ThermalControlDaemon class
    """
    def test_get_chassis_exception(self):
        """Test ThermalControlDaemon initialization when get_chassis() raises exception"""
        with mock.patch('thermalctld.sonic_platform.platform.Platform') as mock_platform_class, \
              mock.patch.object(thermalctld.ThermalControlDaemon, 'log_error') as mock_log_error:
            # Mock Platform to raise exception on get_chassis()
            mock_platform_instance = mock.MagicMock()
            mock_platform_instance.get_chassis.side_effect = Exception("Failed to initialize chassis")
            mock_platform_class.return_value = mock_platform_instance

            # ThermalControlDaemon should raise SystemExit with CHASSIS_GET_ERROR code when chassis initialization fails
            with pytest.raises(SystemExit) as exc_info:
                daemon_thermalctld = thermalctld.ThermalControlDaemon(5, 60, 30)

            # Verify it exits with the correct error code
            assert exc_info.value.code == thermalctld.CHASSIS_GET_ERROR

            # Verify chassis initialization failure was logged
            mock_log_error.assert_called()
            expected_msg = "Failed to get chassis due to Exception('Failed to initialize chassis')"
            assert any(
                expected_msg in call_args[0]
                for call_args, _ in mock_log_error.call_args_list
            ), "Expected chassis initialization error not found in log_error calls"

    def test_get_chassis_success(self):
        """Test ThermalControlDaemon initialization when get_chassis() succeeds"""
        with mock.patch('thermalctld.sonic_platform.platform.Platform') as mock_platform_class, \
              mock.patch.object(thermalctld.ThermalControlDaemon, 'log_error') as mock_log_error:
            # Mock Platform to return chassis successfully
            mock_chassis = mock.MagicMock()
            mock_platform_instance = mock.MagicMock()
            mock_platform_instance.get_chassis.return_value = mock_chassis
            mock_platform_class.return_value = mock_platform_instance

            daemon_thermalctld = thermalctld.ThermalControlDaemon(5, 60, 30)

            # Verify chassis was set correctly
            assert daemon_thermalctld.chassis is mock_chassis

            # Verify no chassis initialization error was logged
            for call_args in mock_log_error.call_args_list:
                args, _ = call_args
                assert "Failed to get chassis due to" not in args[0]

            # Clean up
            daemon_thermalctld.deinit()


class TestParsePollingIntervals(object):
    """Tests for _parse_platform_json_polling_intervals()"""

    def _mock_platform_json(self, data):
        """Helper: return patch context managers for os.path.isfile + builtins.open."""
        import io, json as _json
        content = _json.dumps(data)
        mock_open = mock.mock_open(read_data=content)
        return (
            mock.patch('thermalctld.os.path.isfile', return_value=True),
            mock.patch('builtins.open', mock_open),
        )

    def test_returns_defaults_when_no_platform_json(self):
        with mock.patch('thermalctld.os.path.isfile', return_value=False):
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result == {'fan_drawer': None, 'psu': None, 'thermals': {}}

    def test_returns_defaults_on_exception(self):
        with mock.patch('thermalctld.os.path.isfile', return_value=True), \
             mock.patch('builtins.open', side_effect=Exception("file not found")):
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result == {'fan_drawer': None, 'psu': None, 'thermals': {}}

    def test_parses_fan_drawer_interval(self):
        p1, p2 = self._mock_platform_json({'fan_drawers': [{'polling_interval': '10'}]})
        with p1, p2:
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result['fan_drawer'] == 10.0

    def test_parses_psu_interval(self):
        p1, p2 = self._mock_platform_json({'psus': [{'polling_interval': '30'}]})
        with p1, p2:
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result['psu'] == 30.0

    def test_parses_thermal_intervals(self):
        p1, p2 = self._mock_platform_json({
            'thermals': [
                {'name': 'CPU Temp', 'polling_interval': '5'},
                {'name': 'GPU Temp', 'polling_interval': '15'},
            ]
        })
        with p1, p2:
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result['thermals'] == {'CPU Temp': 5.0, 'GPU Temp': 15.0}

    def test_skips_empty_polling_interval(self):
        p1, p2 = self._mock_platform_json({
            'fan_drawers': [{'polling_interval': ''}],
            'psus': [{'polling_interval': ''}],
            'thermals': [{'name': 'T1', 'polling_interval': ''}],
        })
        with p1, p2:
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result == {'fan_drawer': None, 'psu': None, 'thermals': {}}

    def test_skips_invalid_polling_interval(self):
        p1, p2 = self._mock_platform_json({
            'fan_drawers': [{'polling_interval': 'abc'}],
            'psus': [{'polling_interval': 'xyz'}],
            'thermals': [{'name': 'T1', 'polling_interval': 'bad'}],
        })
        with p1, p2:
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result == {'fan_drawer': None, 'psu': None, 'thermals': {}}

    def test_skips_named_fan_drawer_entries(self):
        """Entries with 'name' are devices, not config — should be skipped."""
        p1, p2 = self._mock_platform_json({
            'fan_drawers': [
                {'name': 'FanDrawer 1', 'polling_interval': '10'},
            ]
        })
        with p1, p2:
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result['fan_drawer'] is None

    def test_thermals_without_name_skipped(self):
        p1, p2 = self._mock_platform_json({
            'thermals': [{'polling_interval': '5'}]
        })
        with p1, p2:
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result['thermals'] == {}

    def test_parses_chassis_nested_structure(self):
        """Real platform.json nests components under a 'chassis' key."""
        p1, p2 = self._mock_platform_json({
            'chassis': {
                'name': 'TestChassis',
                'fan_drawers': [{'polling_interval': '10'}, {'name': 'FD1'}],
                'psus': [{'polling_interval': '30'}, {'name': 'PSU1'}],
                'thermals': [{'name': 'CPU', 'polling_interval': '5'}],
            },
            'interfaces': {}
        })
        with p1, p2:
            result = thermalctld._parse_platform_json_polling_intervals()
        assert result['fan_drawer'] == 10.0
        assert result['psu'] == 30.0
        assert result['thermals'] == {'CPU': 5.0}


class TestShouldUpdateThermal(object):
    """Tests for TemperatureUpdater._should_update_thermal()"""

    def test_always_true_when_no_interval_configured(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        assert updater._should_update_thermal('Unknown Thermal') is True

    def test_default_interval_throttles_unconfigured_thermals(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(
            chassis, threading.Event(), default_interval=60)
        # First call always returns True (last time is 0)
        assert updater._should_update_thermal('Unknown Thermal') is True
        # Immediately after, should be throttled
        assert updater._should_update_thermal('Unknown Thermal') is False

    def test_default_interval_allows_after_elapsed(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(
            chassis, threading.Event(), default_interval=1)
        updater._should_update_thermal('Unknown Thermal')
        updater._last_thermal_update_times['Unknown Thermal'] = time.time() - 2
        assert updater._should_update_thermal('Unknown Thermal') is True

    def test_true_on_first_call(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(
            chassis, threading.Event(), thermal_intervals={'CPU Temp': 10})
        assert updater._should_update_thermal('CPU Temp') is True

    def test_false_before_interval_elapses(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(
            chassis, threading.Event(), thermal_intervals={'CPU Temp': 100})
        updater._should_update_thermal('CPU Temp')  # first call sets timestamp
        assert updater._should_update_thermal('CPU Temp') is False

    def test_true_after_interval_elapses(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(
            chassis, threading.Event(), thermal_intervals={'CPU Temp': 1})
        updater._should_update_thermal('CPU Temp')
        # Fake that last update was 2 seconds ago
        updater._last_thermal_update_times['CPU Temp'] = time.time() - 2
        assert updater._should_update_thermal('CPU Temp') is True

    def test_explicit_interval_overrides_default(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(
            chassis, threading.Event(),
            thermal_intervals={'CPU Temp': 5}, default_interval=60)
        updater._should_update_thermal('CPU Temp')
        # CPU Temp uses explicit 5s, not default 60s
        updater._last_thermal_update_times['CPU Temp'] = time.time() - 6
        assert updater._should_update_thermal('CPU Temp') is True


class TestPsuIntervalGating(object):
    """Tests for PSU thermal polling interval gating in TemperatureUpdater.update()"""

    def test_psu_thermals_skipped_before_interval(self):
        chassis = MockChassis()
        psu = MockPsu()
        psu._thermal_list.append(MockThermal())
        chassis._psu_list.append(psu)

        updater = thermalctld.TemperatureUpdater(
            chassis, threading.Event(), psu_interval=300)
        updater._refresh_temperature_status = mock.MagicMock()

        # First update — should refresh PSU thermals (last_psu_thermal_update == 0)
        updater.update()
        first_count = updater._refresh_temperature_status.call_count
        assert first_count > 0

        updater._refresh_temperature_status.reset_mock()

        # Second update — PSU interval not yet elapsed, PSU thermals should be
        # collected (tracked in available_thermals) but NOT refreshed.
        # Chassis thermals still refresh.
        updater.update()
        # Only chassis thermals refreshed (0 chassis thermals here, so 0 calls)
        assert updater._refresh_temperature_status.call_count == 0

    def test_psu_thermals_refreshed_after_interval(self):
        chassis = MockChassis()
        psu = MockPsu()
        psu._thermal_list.append(MockThermal())
        chassis._psu_list.append(psu)

        updater = thermalctld.TemperatureUpdater(
            chassis, threading.Event(), psu_interval=1)
        updater._refresh_temperature_status = mock.MagicMock()

        updater.update()
        updater._refresh_temperature_status.reset_mock()

        # Fake that last PSU update was 2 seconds ago
        updater._last_psu_thermal_update = time.time() - 2
        updater.update()
        assert updater._refresh_temperature_status.call_count > 0

    def test_psu_thermals_always_refreshed_when_no_interval(self):
        chassis = MockChassis()
        psu = MockPsu()
        psu._thermal_list.append(MockThermal())
        chassis._psu_list.append(psu)

        updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        updater._refresh_temperature_status = mock.MagicMock()

        updater.update()
        first_count = updater._refresh_temperature_status.call_count
        updater._refresh_temperature_status.reset_mock()

        updater.update()
        assert updater._refresh_temperature_status.call_count == first_count


class TestThermalMonitorPollingIntervals(object):
    """Tests for ThermalMonitor with polling_intervals parameter"""

    def test_fan_update_interval_from_fan_drawer(self):
        chassis = MockChassis()
        monitor = thermalctld.ThermalMonitor(
            chassis, 5, 60, 30,
            polling_intervals={'fan_drawer': 10, 'psu': None, 'thermals': {}})
        assert monitor._fan_update_interval == 10

    def test_fan_update_interval_from_min_of_fan_drawer_and_psu(self):
        chassis = MockChassis()
        monitor = thermalctld.ThermalMonitor(
            chassis, 5, 60, 30,
            polling_intervals={'fan_drawer': 20, 'psu': 15, 'thermals': {}})
        assert monitor._fan_update_interval == 15

    def test_fan_update_interval_defaults_to_update_interval(self):
        chassis = MockChassis()
        monitor = thermalctld.ThermalMonitor(chassis, 5, 60, 30)
        assert monitor._fan_update_interval == 60

    def test_update_interval_adjusted_for_fast_polling(self):
        chassis = MockChassis()
        monitor = thermalctld.ThermalMonitor(
            chassis, 5, 60, 30,
            polling_intervals={'fan_drawer': 10, 'psu': None, 'thermals': {}})
        assert monitor.update_interval == 10

    def test_update_interval_not_adjusted_when_polling_is_slower(self):
        chassis = MockChassis()
        monitor = thermalctld.ThermalMonitor(
            chassis, 5, 60, 30,
            polling_intervals={'fan_drawer': 120, 'psu': None, 'thermals': {}})
        assert monitor.update_interval == 60

    def test_main_skips_fan_update_before_interval(self):
        chassis = MockChassis()
        monitor = thermalctld.ThermalMonitor(
            chassis, 5, 60, 30,
            polling_intervals={'fan_drawer': 300, 'psu': None, 'thermals': {}})
        monitor.fan_updater.update = mock.MagicMock()
        monitor.temperature_updater.update = mock.MagicMock()

        # First call — should update fans (last_fan_update == 0)
        monitor.main()
        assert monitor.fan_updater.update.call_count == 1

        monitor.fan_updater.update.reset_mock()

        # Second call immediately — should skip fans
        monitor.main()
        assert monitor.fan_updater.update.call_count == 0
        # Temperature always updates
        assert monitor.temperature_updater.update.call_count == 2

    def test_main_updates_fans_after_interval(self):
        chassis = MockChassis()
        monitor = thermalctld.ThermalMonitor(
            chassis, 5, 60, 30,
            polling_intervals={'fan_drawer': 1, 'psu': None, 'thermals': {}})
        monitor.fan_updater.update = mock.MagicMock()
        monitor.temperature_updater.update = mock.MagicMock()

        monitor.main()
        monitor.fan_updater.update.reset_mock()

        # Fake that last fan update was 2 seconds ago
        monitor._last_fan_update = time.time() - 2
        monitor.main()
        assert monitor.fan_updater.update.call_count == 1

    def test_main_throttles_fan_update_at_default_interval(self):
        chassis = MockChassis()
        monitor = thermalctld.ThermalMonitor(chassis, 5, 60, 30)
        monitor.fan_updater.update = mock.MagicMock()
        monitor.temperature_updater.update = mock.MagicMock()

        # First call — should update fans (last_fan_update == 0)
        monitor.main()
        assert monitor.fan_updater.update.call_count == 1

        monitor.fan_updater.update.reset_mock()

        # Second call immediately — should skip fans (default 60s not elapsed)
        monitor.main()
        assert monitor.fan_updater.update.call_count == 0

        # After interval elapses, should update again
        monitor._last_fan_update = time.time() - 61
        monitor.main()
        assert monitor.fan_updater.update.call_count == 1


class TestCollectFansEarlyReturn(object):
    """Tests for FanUpdater._collect_fans() task_stopping_event handling"""

    def test_collect_fans_returns_false_on_stopping_event(self):
        chassis = MockChassis()
        stopping_event = threading.Event()
        stopping_event.set()  # Pre-set stopping event
        fan_updater = thermalctld.FanUpdater(chassis, stopping_event)
        fan_drawer = MockFanDrawer(0)
        fan_drawer._fan_list.append(MockFan())
        result = fan_updater._collect_fans(fan_drawer, 0, thermalctld.FanType.DRAWER)
        assert result is False

    def test_collect_fans_returns_true_normally(self):
        chassis = MockChassis()
        fan_updater = thermalctld.FanUpdater(chassis, threading.Event())
        fan_updater._refresh_fan_status = mock.MagicMock()
        fan_drawer = MockFanDrawer(0)
        fan_drawer._fan_list.append(MockFan())
        result = fan_updater._collect_fans(fan_drawer, 0, thermalctld.FanType.DRAWER)
        assert result is True
        assert fan_updater._refresh_fan_status.call_count == 1


class TestCollectThermalsEarlyReturn(object):
    """Tests for TemperatureUpdater._collect_thermals()"""

    def test_collect_thermals_returns_false_on_stopping_event(self):
        chassis = MockChassis()
        stopping_event = threading.Event()
        stopping_event.set()
        updater = thermalctld.TemperatureUpdater(chassis, stopping_event)
        available = set()
        result = updater._collect_thermals(available, 'test', [MockThermal()])
        assert result is False

    def test_collect_thermals_no_refresh_when_false(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        updater._refresh_temperature_status = mock.MagicMock()
        updater.phy_entity_table = mock.MagicMock()
        available = set()
        result = updater._collect_thermals(available, 'PSU 1', [MockThermal()], refresh=False)
        assert result is True
        assert len(available) == 1
        updater._refresh_temperature_status.assert_not_called()
        # Entity info should still be updated even without temperature refresh
        updater.phy_entity_table.set.assert_called()


class TestTemperatureUpdaterBmcMirror(object):
    """
    Tests for pushing TEMPERATURE_INFO from Switch-Host to BMC's STATE_DB
    via daemon_base.db_connect_remote (pmon-bmc-design §2.4.1).
    """

    @mock.patch.object(thermalctld.device_info, 'is_switch_host', return_value=False)
    @mock.patch.object(thermalctld.device_info, 'get_bmc_address', return_value='10.0.0.1')
    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote')
    def test_init_skipped_when_not_switch_host(self, mock_remote, mock_addr, mock_is_sh):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        assert updater.bmc_temperature_table is None
        mock_remote.assert_not_called()

    @mock.patch.object(thermalctld.device_info, 'is_switch_host', return_value=True)
    @mock.patch.object(thermalctld.device_info, 'get_bmc_address', return_value=None)
    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote')
    def test_init_skipped_when_no_bmc_address(self, mock_remote, mock_addr, mock_is_sh):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        assert updater.bmc_temperature_table is None
        mock_remote.assert_not_called()

    @mock.patch.object(thermalctld.device_info, 'is_switch_host', return_value=True)
    @mock.patch.object(thermalctld.device_info, 'get_bmc_address', return_value='10.0.0.1')
    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote')
    @mock.patch.object(thermalctld.swsscommon, 'Table')
    def test_init_opens_remote_bmc_table(self, mock_table_cls, mock_remote, mock_addr, mock_is_sh):
        mock_remote.return_value = mock.MagicMock(name='remote_conn')
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        mock_remote.assert_called_once_with(thermalctld.STATE_DB_ID, '10.0.0.1')
        # The Table constructor is invoked for local STATE_DB, phy_entity, and BMC mirror.
        # Verify at least one call used the remote connection + TEMPERATURE_INFO name.
        calls = [c for c in mock_table_cls.call_args_list
                 if c.args and c.args[0] is mock_remote.return_value]
        assert len(calls) == 1
        assert calls[0].args[1] == thermalctld.TemperatureUpdater.TEMPER_INFO_TABLE_NAME
        assert updater.bmc_temperature_table is not None
        assert updater._bmc_addr == '10.0.0.1'

    @mock.patch.object(thermalctld.device_info, 'is_switch_host', return_value=True)
    @mock.patch.object(thermalctld.device_info, 'get_bmc_address', return_value='10.0.0.1')
    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote',
                       side_effect=Exception('boom'))
    def test_init_handles_remote_connect_failure(self, mock_remote, mock_addr, mock_is_sh):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        assert updater.bmc_temperature_table is None
        # _bmc_addr is set so a later lazy reconnect can be attempted.
        assert updater._bmc_addr == '10.0.0.1'

    def _make_switch_host_updater(self):
        with mock.patch.object(thermalctld.device_info, 'is_switch_host', return_value=True), \
             mock.patch.object(thermalctld.device_info, 'get_bmc_address', return_value='10.0.0.1'), \
             mock.patch.object(thermalctld.daemon_base, 'db_connect_remote',
                               return_value=mock.MagicMock()):
            updater = thermalctld.TemperatureUpdater(MockChassis(), threading.Event())
        updater.bmc_temperature_table = mock.MagicMock()
        updater._bmc_addr = '10.0.0.1'
        return updater

    def test_bmc_table_set_noop_when_not_switch_host(self):
        chassis = MockChassis()
        updater = thermalctld.TemperatureUpdater(chassis, threading.Event())
        # Not switch-host: _bmc_addr is None, set is a no-op.
        assert updater._bmc_addr is None
        updater._bmc_table_set('Thermal 1', mock.MagicMock())  # must not raise

    def test_bmc_table_set_forwards_to_remote_table(self):
        updater = self._make_switch_host_updater()
        fvs = mock.MagicMock(name='fvs')
        updater._bmc_table_set('Thermal 1', fvs)
        updater.bmc_temperature_table.set.assert_called_once_with('Thermal 1', fvs)

    def test_bmc_table_set_reconnects_once_on_failure(self):
        updater = self._make_switch_host_updater()
        # First attempt raises, second attempt (after reconnect) succeeds.
        first_table = updater.bmc_temperature_table
        first_table.set.side_effect = Exception('disconnect')
        reconnected = mock.MagicMock()
        with mock.patch.object(thermalctld.device_info, 'is_switch_host', return_value=True), \
             mock.patch.object(thermalctld.device_info, 'get_bmc_address', return_value='10.0.0.1'), \
             mock.patch.object(thermalctld.daemon_base, 'db_connect_remote',
                               return_value=mock.MagicMock()), \
             mock.patch.object(thermalctld.swsscommon, 'Table',
                               return_value=reconnected):
            updater._bmc_table_set('Thermal 1', 'fvs')
        # First table cleared, reconnect set the new one, second set call succeeded.
        reconnected.set.assert_called_once_with('Thermal 1', 'fvs')

    def test_bmc_table_del_clears_handle_on_error(self):
        updater = self._make_switch_host_updater()
        updater.bmc_temperature_table._del = mock.MagicMock(side_effect=Exception('x'))
        updater._bmc_table_del('Thermal 1')
        assert updater.bmc_temperature_table is None

    @mock.patch('thermalctld.try_get')
    def test_refresh_temperature_tees_to_bmc(self, mock_try_get):
        mock_try_get.side_effect = lambda func, default=thermalctld.NOT_AVAILABLE: func()
        updater = self._make_switch_host_updater()
        updater.table = mock.MagicMock()
        updater.is_chassis_upd_required = False
        thermal = MockThermal()
        updater._refresh_temperature_status('Chassis 1', thermal, 0)
        # Local + BMC mirror both received the same row.
        assert updater.table.set.called
        assert updater.bmc_temperature_table.set.called
        local_name, local_fvs = updater.table.set.call_args[0]
        bmc_name, bmc_fvs = updater.bmc_temperature_table.set.call_args[0]
        assert local_name == bmc_name
        assert local_fvs is bmc_fvs


class TestThermalMonitorSwitchHostCritical(object):
    """
    Tests for the BMC-side monitor in ThermalMonitor that watches the
    TEMPERATURE_INFO table (populated by both the BMC and Switch-Host) and
    logs CRITICAL breaches into /host/bmc/event.log.
    """

    def _make_monitor(self):
        """Build a ThermalMonitor with init side-effects bypassed."""
        with mock.patch.object(thermalctld, 'FanUpdater'), \
             mock.patch.object(thermalctld, 'TemperatureUpdater'), \
             mock.patch.object(thermalctld.device_info, 'is_switch_bmc', return_value=False):
            # is_switch_bmc=False keeps the monitor disabled during construction;
            # tests will inject mocks directly afterwards.
            tm = thermalctld.ThermalMonitor(MockChassis(), 5, 60, 30)
        return tm

    def test_init_skipped_on_switch_host(self):
        with mock.patch.object(thermalctld, 'FanUpdater'), \
             mock.patch.object(thermalctld, 'TemperatureUpdater'), \
             mock.patch.object(thermalctld.device_info, 'is_switch_bmc', return_value=False):
            tm = thermalctld.ThermalMonitor(MockChassis(), 5, 60, 30)
        assert tm._switch_host_thermal_table is None

    def test_init_skipped_when_no_bmc(self):
        with mock.patch.object(thermalctld, 'FanUpdater'), \
             mock.patch.object(thermalctld, 'TemperatureUpdater'), \
             mock.patch.object(thermalctld.device_info, 'is_switch_bmc', return_value=False):
            tm = thermalctld.ThermalMonitor(MockChassis(), 5, 60, 30)
        assert tm._switch_host_thermal_table is None

    def test_init_enabled_on_bmc(self):
        with mock.patch.object(thermalctld, 'FanUpdater'), \
             mock.patch.object(thermalctld.device_info, 'is_switch_bmc', return_value=True), \
             mock.patch.object(thermalctld.swsscommon, 'Table') as mock_table_cls:
            tm = thermalctld.ThermalMonitor(MockChassis(), 5, 60, 30)
        mirror_calls = [c for c in mock_table_cls.call_args_list
                        if c.args and c.args[1] == 'TEMPERATURE_INFO']
        assert len(mirror_calls) >= 1
        assert tm._switch_host_thermal_table is not None
        assert tm._sw_host_thermal_event_logger is not None

    def test_check_logs_critical_on_high_threshold_breach(self):
        tm = self._make_monitor()
        tm._switch_host_thermal_table = mock.MagicMock()
        tm._sw_host_thermal_event_logger = mock.MagicMock()
        tm._switch_host_thermal_table.getKeys.return_value = ['Thermal 1']
        tm._switch_host_thermal_table.get.return_value = (True, [
            ('temperature', '105.0'),
            ('critical_high_threshold', '100.0'),
            ('critical_low_threshold', '-15.0'),
            ('high_threshold', '90.0'),
        ])
        tm._check_switch_host_thermals()
        tm._sw_host_thermal_event_logger.log_error.assert_called_once()
        msg = tm._sw_host_thermal_event_logger.log_error.call_args.args[0]
        assert 'CRITICAL chassis thermal: Thermal 1' in msg
        assert '105.0' in msg
        assert 'critical_high_threshold 100.0' in msg
        assert tm._switch_host_thermal_state['Thermal 1'] is True

    def test_check_logs_critical_on_low_threshold_breach(self):
        tm = self._make_monitor()
        tm._switch_host_thermal_table = mock.MagicMock()
        tm._sw_host_thermal_event_logger = mock.MagicMock()
        tm._switch_host_thermal_table.getKeys.return_value = ['Thermal 2']
        tm._switch_host_thermal_table.get.return_value = (True, [
            ('temperature', '-20.0'),
            ('critical_high_threshold', '100.0'),
            ('critical_low_threshold', '-15.0'),
        ])
        tm._check_switch_host_thermals()
        tm._sw_host_thermal_event_logger.log_error.assert_called_once()
        assert 'critical_low_threshold -15.0' in \
            tm._sw_host_thermal_event_logger.log_error.call_args.args[0]

    def test_check_does_not_log_within_thresholds(self):
        tm = self._make_monitor()
        tm._switch_host_thermal_table = mock.MagicMock()
        tm._sw_host_thermal_event_logger = mock.MagicMock()
        tm._switch_host_thermal_table.getKeys.return_value = ['Thermal 1']
        tm._switch_host_thermal_table.get.return_value = (True, [
            ('temperature', '50.0'),
            ('critical_high_threshold', '100.0'),
            ('critical_low_threshold', '-15.0'),
        ])
        tm._check_switch_host_thermals()
        tm._sw_host_thermal_event_logger.log_error.assert_not_called()
        assert tm._switch_host_thermal_state.get('Thermal 1', False) is False

    def test_check_only_logs_on_transition(self):
        tm = self._make_monitor()
        tm._switch_host_thermal_table = mock.MagicMock()
        tm._sw_host_thermal_event_logger = mock.MagicMock()
        tm._switch_host_thermal_table.getKeys.return_value = ['Thermal 1']
        tm._switch_host_thermal_table.get.return_value = (True, [
            ('temperature', '105.0'),
            ('critical_high_threshold', '100.0'),
        ])
        # First call enters critical → 1 log_error.
        tm._check_switch_host_thermals()
        # Second call still critical → no additional log.
        tm._check_switch_host_thermals()
        assert tm._sw_host_thermal_event_logger.log_error.call_count == 1

    def test_check_logs_recovery_on_clear(self):
        tm = self._make_monitor()
        tm._switch_host_thermal_table = mock.MagicMock()
        tm._sw_host_thermal_event_logger = mock.MagicMock()
        tm._switch_host_thermal_state = {'Thermal 1': True}  # was critical
        tm._switch_host_thermal_table.getKeys.return_value = ['Thermal 1']
        tm._switch_host_thermal_table.get.return_value = (True, [
            ('temperature', '50.0'),
            ('critical_high_threshold', '100.0'),
        ])
        tm._check_switch_host_thermals()
        # Recovery is silent — only critical-breach transitions are logged.
        tm._sw_host_thermal_event_logger.log_notice.assert_not_called()
        tm._sw_host_thermal_event_logger.log_error.assert_not_called()
        assert tm._switch_host_thermal_state['Thermal 1'] is False

    def test_check_handles_missing_temperature(self):
        tm = self._make_monitor()
        tm._switch_host_thermal_table = mock.MagicMock()
        tm._sw_host_thermal_event_logger = mock.MagicMock()
        tm._switch_host_thermal_table.getKeys.return_value = ['Thermal 1']
        tm._switch_host_thermal_table.get.return_value = (True, [
            ('temperature', 'N/A'),
            ('critical_high_threshold', '100.0'),
        ])
        tm._check_switch_host_thermals()
        tm._sw_host_thermal_event_logger.log_error.assert_not_called()

    def test_check_noop_when_disabled(self):
        tm = self._make_monitor()
        assert tm._switch_host_thermal_table is None
        # Must not raise.
        tm._check_switch_host_thermals()

    def test_check_drops_state_for_disappeared_sensors(self):
        tm = self._make_monitor()
        tm._switch_host_thermal_table = mock.MagicMock()
        tm._sw_host_thermal_event_logger = mock.MagicMock()
        tm._switch_host_thermal_state = {'Thermal 1': True, 'Old': True}
        tm._switch_host_thermal_table.getKeys.return_value = ['Thermal 1']
        tm._switch_host_thermal_table.get.return_value = (True, [
            ('temperature', '50.0'),
            ('critical_high_threshold', '100.0'),
        ])
        tm._check_switch_host_thermals()
        assert 'Old' not in tm._switch_host_thermal_state

    def test_critical_breach_logs_to_both_syslog_and_event_log(self):
        """A single breach log call must tee to both syslog and event.log."""
        import tempfile

        tm = self._make_monitor()
        tm._switch_host_thermal_table = mock.MagicMock()
        with tempfile.NamedTemporaryFile(suffix='.log', delete=False) as f:
            tmp_log = f.name
        try:
            # Clear the THERMALCTLD_UNIT_TESTING gate and pretend Switch-BMC
            # so the file handler is actually attached; restore on exit.
            prev = os.environ.pop('THERMALCTLD_UNIT_TESTING', None)
            try:
                with mock.patch.object(thermalctld.device_info, 'is_switch_bmc',
                                       return_value=True):
                    tm._sw_host_thermal_event_logger = thermalctld.EventLogger(
                        'thermalctld-test', log_file=tmp_log)
            finally:
                if prev is not None:
                    os.environ['THERMALCTLD_UNIT_TESTING'] = prev
            tm._sw_host_thermal_event_logger.set_min_log_priority_info()
            tm._sw_host_thermal_event_logger._syslog = mock.MagicMock()

            tm._switch_host_thermal_table.getKeys.return_value = ['Thermal X']
            tm._switch_host_thermal_table.get.return_value = (True, [
                ('temperature', '110.0'),
                ('critical_high_threshold', '100.0'),
            ])
            tm._check_switch_host_thermals()

            assert tm._sw_host_thermal_event_logger._syslog.syslog.called
            with open(tmp_log) as fh:
                contents = fh.read()
            assert 'CRITICAL chassis thermal: Thermal X' in contents
            assert '110.0' in contents
        finally:
            os.unlink(tmp_log)

    def test_event_logger_skips_file_tee_when_not_switch_bmc(self):
        """Non-Switch-BMC must not attach FileHandler or log open failures."""
        # Path whose parent does not exist so FileHandler would fail without the guard.
        missing_log = '/tmp/thermalctld-no-such-dir/event.log'
        logger_name = 'thermalctld-non-bmc-test.event_log'
        logging.getLogger(logger_name).handlers.clear()

        prev = os.environ.pop('THERMALCTLD_UNIT_TESTING', None)
        try:
            with mock.patch.object(thermalctld.device_info, 'is_switch_bmc',
                                   return_value=False), \
                 mock.patch.object(thermalctld.EventLogger, 'log_error') as mock_log_error:
                event_logger = thermalctld.EventLogger(
                    'thermalctld-non-bmc-test', log_file=missing_log)

            assert event_logger._file_logger.handlers == []
            mock_log_error.assert_not_called()
        finally:
            if prev is not None:
                os.environ['THERMALCTLD_UNIT_TESTING'] = prev
            logging.getLogger(logger_name).handlers.clear()


class TestBmcFwInventoryPublisher(object):
    """Switch-Host NOS and BIOS versions published to BMC_FW_INVENTORY in the BMC's STATE_DB."""

    @staticmethod
    def _make_publisher(tmp_path, bmc_addr='10.0.0.1', is_switch_host=True, bios='1.2.3\n'):
        bios_file = tmp_path / 'bios_version'
        if bios is not None:
            bios_file.write_text(bios)
        with mock.patch.object(thermalctld.device_info, 'is_switch_host', return_value=is_switch_host), \
             mock.patch.object(thermalctld.device_info, 'get_bmc_address', return_value=bmc_addr), \
             mock.patch.object(thermalctld.device_info, 'get_sonic_version_info',
                               return_value={'build_version': 'SONiC.master.1-abcdef'}), \
             mock.patch.object(thermalctld.BmcFwInventoryPublisher, 'BIOS_VERSION_PATH', str(bios_file)):
            return thermalctld.BmcFwInventoryPublisher()

    @staticmethod
    def _rows(table):
        return {c.args[0]: c.args[1].fv_dict for c in table.set.call_args_list}

    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote')
    def test_nothing_is_published_off_a_switch_host(self, mock_remote, tmp_path):
        for kwargs in ({'is_switch_host': False}, {'bmc_addr': None}):
            publisher = self._make_publisher(tmp_path, **kwargs)
            publisher.update()
            assert publisher.versions == {}
        mock_remote.assert_not_called()

    @mock.patch.object(thermalctld.swsscommon, 'Table')
    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote')
    def test_missing_rows_are_published(self, mock_remote, mock_table_cls, tmp_path):
        table = mock_table_cls.return_value
        table.get.return_value = (False, ())
        self._make_publisher(tmp_path).update()
        mock_remote.assert_called_once_with(thermalctld.STATE_DB_ID, '10.0.0.1')
        mock_table_cls.assert_called_once_with(mock_remote.return_value, 'BMC_FW_INVENTORY')
        assert self._rows(table) == {
            'SONIC_OS': {'version': 'SONiC.master.1-abcdef'},
            'BIOS': {'version': '1.2.3'},
        }

    @mock.patch.object(thermalctld.swsscommon, 'Table')
    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote')
    def test_rows_already_on_the_bmc_are_not_written_again(self, mock_remote, mock_table_cls, tmp_path):
        table = mock_table_cls.return_value
        table.get.side_effect = lambda key: (True, (('version', {'SONIC_OS': 'SONiC.master.1-abcdef',
                                                                 'BIOS': 'old'}[key]),))
        self._make_publisher(tmp_path).update()
        assert self._rows(table) == {'BIOS': {'version': '1.2.3'}}

    @mock.patch.object(thermalctld.swsscommon, 'Table')
    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote')
    def test_an_unknown_version_is_not_published(self, mock_remote, mock_table_cls, tmp_path):
        table = mock_table_cls.return_value
        table.get.return_value = (False, ())
        self._make_publisher(tmp_path, bios=None).update()
        assert self._rows(table) == {'SONIC_OS': {'version': 'SONiC.master.1-abcdef'}}

    @mock.patch.object(thermalctld.swsscommon, 'Table')
    @mock.patch.object(thermalctld.daemon_base, 'db_connect_remote')
    def test_an_unreachable_bmc_is_retried_on_the_next_round(self, mock_remote, mock_table_cls, tmp_path):
        table = mock_table_cls.return_value
        table.get.side_effect = Exception('link down')
        publisher = self._make_publisher(tmp_path)
        publisher.log_warning = mock.MagicMock()
        publisher.update()
        publisher.update()
        assert publisher.table is None
        # The failure is logged once while the BMC stays unreachable.
        assert publisher.log_warning.call_count == 1
        table.get.side_effect = None
        table.get.return_value = (False, ())
        publisher.update()
        assert mock_remote.call_count == 3
        assert set(self._rows(table)) == {'SONIC_OS', 'BIOS'}

    def test_thermal_monitor_runs_the_publisher(self):
        with mock.patch.object(thermalctld, 'FanUpdater'), \
             mock.patch.object(thermalctld, 'TemperatureUpdater'), \
             mock.patch.object(thermalctld, 'BmcFwInventoryPublisher') as mock_publisher_cls, \
             mock.patch.object(thermalctld.device_info, 'is_switch_bmc', return_value=False):
            thermalctld.ThermalMonitor(MockChassis(), 5, 60, 30).main()
        mock_publisher_cls.return_value.update.assert_called_once()
