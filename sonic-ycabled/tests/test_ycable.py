from ycable.ycable_utilities.y_cable_helper import *
from ycable.ycable import *
from .mock_swsscommon import Table
from sonic_platform_base.sfp_base import SfpBase
from swsscommon import swsscommon
from sonic_py_common import daemon_base
import copy
import os
import sys
import time
import traceback

if sys.version_info >= (3, 3):
    from unittest.mock import MagicMock, call, patch
else:
    from mock import MagicMock, call, patch


daemon_base.db_connect = MagicMock()
swsscommon.Table = MagicMock()
swsscommon.ProducerStateTable = MagicMock()
swsscommon.SubscriberStateTable = MagicMock()
swsscommon.SonicDBConfig = MagicMock()
#swsscommon.Select = MagicMock()

sys.modules['sonic_y_cable'] = MagicMock()
sys.modules['sonic_y_cable.y_cable'] = MagicMock()

test_path = os.path.dirname(os.path.abspath(__file__))
modules_path = os.path.dirname(test_path)
scripts_path = os.path.join(modules_path, "ycable")
sys.path.insert(0, modules_path)

os.environ["YCABLE_UNIT_TESTING"] = "1"


class TestYcableScript(object):

    @patch("sonic_py_common.multi_asic.get_front_end_namespaces", return_value=["asic0", "asic1"])
    @patch("sonic_py_common.multi_asic.is_multi_asic", return_value=True)
    @patch.object(daemon_base, "db_connect")
    def test_log_configuration_authenticates_each_namespace(self, connect, _is_multi_asic, _namespaces):
        y_cable_table_helper.DaemonYcableTableHelper()

        assert [connection for connection in connect.call_args_list if connection.args[0] == "CONFIG_DB"] == [
            call("CONFIG_DB", "asic0", use_tcp=False, authenticate=True),
            call("CONFIG_DB", "asic1", use_tcp=False, authenticate=True),
        ]

    @patch("time.sleep", side_effect=Exception("Ignore it for just breaking the thread"))
    def test_ycable_info_helper_class_run(self, mocked_sleep):
        with patch('ycable.ycable.platform_sfputil') as patched_util:
            patched_util.logical.return_value = ['Ethernet0', 'Ethernet4']
            patched_util.get_asic_id_for_logical_port.return_value = 0
            y_cable_presence = [True]
            stopping_event = MagicMock()
            sfp_error_event = MagicMock()
            Y_cable_state_task = YcableStateUpdateTask(sfp_error_event, y_cable_presence)
            Y_cable_state_task.task_process = MagicMock()
            Y_cable_state_task.task_stopping_event = MagicMock()
            Y_cable_state_task.start()
            Y_cable_state_task.join()
            Y_cable_task = YcableInfoUpdateTask(y_cable_presence)
            Y_cable_task.task_thread = MagicMock()
            Y_cable_task.task_stopping_event = MagicMock()
            Y_cable_task.task_stopping_event.is_set = MagicMock()
            Y_cable_task.start()
            Y_cable_task.join()
            Y_cable_state_task.task_stopping_event.return_value.is_set.return_value = True
            #Y_cable_state_task.task_worker(stopping_event, sfp_error_event, y_cable_presence)
            # For now just check if exception is thrown for UT purposes
            try:
                Y_cable_task.task_worker([True])
            except Exception as e:
                pass

    @patch("swsscommon.swsscommon.Select", MagicMock())
    @patch("swsscommon.swsscommon.Select.addSelectable", MagicMock())
    @patch("swsscommon.swsscommon.Select.select", MagicMock())
    def test_ycable_helper_class_run_loop(self):
        Y_cable_task = YCableTableUpdateTask()
        Y_cable_cli_task = YCableCliUpdateTask()
        Y_cable_task.task_stopping_event = MagicMock()
        Y_cable_cli_task.task_stopping_event = MagicMock()
        Y_cable_task.task_thread = MagicMock()
        Y_cable_task.task_thread.start = MagicMock()
        Y_cable_task.task_thread.join = MagicMock()
        #Y_cable_task.task_stopping_event.return_value.is_set.return_value = False
        swsscommon.SubscriberStateTable.return_value.pop.return_value = (True, True, {"read_side": "2"})
        Y_cable_task.task_worker()
        Y_cable_task.start()
        Y_cable_task.join()
        Y_cable_cli_task.task_cli_worker()
        Y_cable_cli_task.start()
        Y_cable_cli_task.join()


    @patch("swsscommon.swsscommon.Select", MagicMock())
    @patch("swsscommon.swsscommon.Select.addSelectable", MagicMock())
    def test_ycable_helper_class_run(self):
        Y_cable_task = YCableTableUpdateTask()
        Y_cable_task.task_stopping_event = MagicMock()
        Y_cable_task.task_thread = MagicMock()
        Y_cable_task.task_thread.start = MagicMock()
        Y_cable_task.task_thread.join = MagicMock()
        Y_cable_task.task_stopping_event.return_value.is_set.return_value = True
        Y_cable_task.task_worker()
        Y_cable_task.start()
        Y_cable_task.join()

    def test_detect_port_in_error_status(self):

        mock_obj = MagicMock()
        mock_obj.get = MagicMock(return_value=(True, {"status": "2"}))
        rc = detect_port_in_error_status("Ethernet0", mock_obj)

        assert(rc == True)

    def test_put_all_values_from_list_to_db(self):

        mock_obj = MagicMock()
        mock_obj.get = MagicMock(return_value=(True, {"status": "2"}))
        res = ["1", "2"]
        rc = put_all_values_from_list_to_db(res, mock_obj, "Ethernet0")

        assert(rc == None)

    def test_put_all_values_from_dict_to_db(self):

        mock_obj = MagicMock()
        mock_obj.get = MagicMock(return_value=(True, {"status": "2"}))
        res = {"1": "2"}
        rc = put_all_values_from_dict_to_db(res, mock_obj, "Ethernet0")

        assert(rc == None)

    @patch('ycable.ycable_utilities.y_cable_helper.y_cable_platform_sfputil', MagicMock(return_value=[0]))
    @patch('ycable.ycable_utilities.y_cable_helper.y_cable_wrapper_get_presence', MagicMock(return_value=True))
    @patch('ycable.ycable_utilities.y_cable_helper.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('ycable.ycable_utilities.y_cable_helper.get_muxcable_info', MagicMock(return_value={'tor_active': 'self',
                                                                                               'time_post': '2022-Sep-23 00:09:16.968812',
                                                                                               'mux_direction': 'self',
                                                                                               'manual_switch_count': '7',
                                                                                               'auto_switch_count': '71',
                                                                                               'link_status_self': 'up',
                                                                                               'link_status_peer': 'up',
                                                                                               'link_status_nic': 'up',
                                                                                               'nic_lane1_active': 'True',
                                                                                               'nic_lane2_active': 'True',
                                                                                               'nic_lane3_active': 'True',
                                                                                               'nic_lane4_active': 'True',
                                                                                               'self_eye_height_lane1': '500',
                                                                                               'self_eye_height_lane2': '510',
                                                                                               'peer_eye_height_lane1': '520',
                                                                                               'peer_eye_height_lane2': '530',
                                                                                               'nic_eye_height_lane1': '742',
                                                                                               'nic_eye_height_lane2': '750',
                                                                                               'internal_temperature': '28',
                                                                                               'internal_voltage': '3.3',
                                                                                               'nic_temperature': '20',
                                                                                               'nic_voltage': '2.7',
                                                                                               'version_nic_active': '1.6MS',
                                                                                               'version_nic_inactive': '1.7MS',
                                                                                               'version_nic_next': '1.7MS',
                                                                                               'version_self_active': '1.6MS',
                                                                                               'version_self_inactive': '1.7MS',
                                                                                               'version_self_next': '1.7MS',
                                                                                               'version_peer_active': '1.6MS',
                                                                                               'version_peer_inactive': '1.7MS',
                                                                                               'version_peer_next': '1.7MS'}))
    def test_post_port_mux_info_to_db(self):
        logical_port_name = "Ethernet0"
        asic_index = 0
        y_cable_tbl = {}
        mux_tbl = {}
        test_db = "TEST_DB"
        status = True
        fvs = [('state', "auto"), ('read_side', 1), ('soc_ipv4', '192.168.0.1/32')]
        y_cable_tbl[asic_index] = swsscommon.Table(
            test_db[asic_index], "Y_CABLE_TABLE")
        y_cable_tbl[asic_index].get.return_value = (status, fvs)
        mux_tbl[asic_index] = swsscommon.Table(
            test_db[asic_index], "Y_CABLE_TABLE")
        rc = post_port_mux_info_to_db(logical_port_name, mux_tbl,asic_index, y_cable_tbl, 'active-standby')
        assert(rc != -1)

    @patch('ycable.ycable_utilities.y_cable_helper.y_cable_platform_sfputil', MagicMock(return_value=[0]))
    @patch('ycable.ycable_utilities.y_cable_helper.y_cable_wrapper_get_presence', MagicMock(return_value=True))
    @patch('ycable.ycable_utilities.y_cable_helper.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('ycable.ycable_utilities.y_cable_helper.get_muxcable_static_info', MagicMock(return_value={'read_side': 'self',
                                                                                                      'nic_lane1_precursor1': '1',
                                                                                                      'nic_lane1_precursor2': '-7',
                                                                                                      'nic_lane1_maincursor': '-1',
                                                                                                      'nic_lane1_postcursor1': '11',
                                                                                                      'nic_lane1_postcursor2': '11',
                                                                                                      'nic_lane2_precursor1': '12',
                                                                                                      'nic_lane2_precursor2': '7',
                                                                                                      'nic_lane2_maincursor': '7',
                                                                                                      'nic_lane2_postcursor1': '7',
                                                                                                      'nic_lane2_postcursor2': '7',
                                                                                                      'tor_self_lane1_precursor1': '17',
                                                                                                      'tor_self_lane1_precursor2': '17',
                                                                                                      'tor_self_lane1_maincursor': '17',
                                                                                                      'tor_self_lane1_postcursor1': '17',
                                                                                                      'tor_self_lane1_postcursor2': '17',
                                                                                                      'tor_self_lane2_precursor1': '7',
                                                                                                      'tor_self_lane2_precursor2': '7',
                                                                                                      'tor_self_lane2_maincursor': '7',
                                                                                                      'tor_self_lane2_postcursor1': '7',
                                                                                                      'tor_self_lane2_postcursor2': '7',
                                                                                                      'tor_peer_lane1_precursor1': '7',
                                                                                                      'tor_peer_lane1_precursor2': '7',
                                                                                                      'tor_peer_lane1_maincursor': '17',
                                                                                                      'tor_peer_lane1_postcursor1': '7',
                                                                                                      'tor_peer_lane1_postcursor2': '17',
                                                                                                      'tor_peer_lane2_precursor1': '7',
                                                                                                      'tor_peer_lane2_precursor2': '7',
                                                                                                      'tor_peer_lane2_maincursor': '17',
                                                                                                      'tor_peer_lane2_postcursor1': '7',
                                                                                                      'tor_peer_lane2_postcursor2': '17'}))
    def test_post_port_mux_static_info_to_db(self):
        logical_port_name = "Ethernet0"
        mux_tbl = Table("STATE_DB", y_cable_helper.MUX_CABLE_STATIC_INFO_TABLE)
        y_cable_tbl = Table("STATE_DB", "Y_CABLE_STATIC_INFO_TABLE")
        rc = post_port_mux_static_info_to_db(logical_port_name, mux_tbl, y_cable_tbl)
        assert(rc != -1)

    def test_y_cable_helper_format_mapping_identifier1(self):
        rc = format_mapping_identifier("ABC        ")
        assert(rc == "abc")

    def test_y_cable_wrapper_get_transceiver_info(self):
        with patch('ycable.ycable_utilities.y_cable_helper.y_cable_platform_sfputil') as patched_util:
            patched_util.get_transceiver_info_dict.return_value = {'manufacturer': 'Microsoft',
                                                                   'model': 'model1'}

            transceiver_dict = y_cable_wrapper_get_transceiver_info(1)
            vendor = transceiver_dict.get('manufacturer')
            model = transceiver_dict.get('model')

        assert(vendor == "Microsoft")
        assert(model == "model1")

    def test_y_cable_wrapper_get_presence(self):
        with patch('ycable.ycable_utilities.y_cable_helper.y_cable_platform_sfputil') as patched_util:
            patched_util.get_presence.return_value = True

            presence = y_cable_wrapper_get_presence(1)

        assert(presence == True)

    @patch('ycable.ycable_utilities.y_cable_helper.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('ycable.ycable_utilities.y_cable_helper.y_cable_wrapper_get_presence', MagicMock(return_value=True))
    def test_get_ycable_physical_port_from_logical_port(self):
        instance = get_ycable_physical_port_from_logical_port("Ethernet0")

        assert(instance == 0)

    @patch('ycable.ycable_utilities.y_cable_helper.logical_port_name_to_physical_port_list', MagicMock(return_value=[0]))
    @patch('ycable.ycable_utilities.y_cable_helper.y_cable_wrapper_get_presence', MagicMock(return_value=True))
    def test_get_ycable_port_instance_from_logical_port(self):

        with patch('ycable.ycable_utilities.y_cable_helper.y_cable_port_instances') as patched_util:
            patched_util.get.return_value = 0
            instance = get_ycable_port_instance_from_logical_port("Ethernet0")

        assert(instance == 0)

    def test_set_show_firmware_fields(self):

        mux_info_dict = {}
        ycable_show_fw_res_tbl = Table("STATE_DB", "XCVRD_SHOW_FW_RES")
        mux_info_dict['version_self_active'] = '0.8'
        mux_info_dict['version_self_inactive'] = '0.7'
        mux_info_dict['version_self_next'] = '0.7'
        mux_info_dict['version_peer_active'] = '0.8'
        mux_info_dict['version_peer_inactive'] = '0.7'
        mux_info_dict['version_peer_next'] = '0.7'
        mux_info_dict['version_nic_active'] = '0.8'
        mux_info_dict['version_nic_inactive'] = '0.7'
        mux_info_dict['version_nic_next'] = '0.7'
        rc = set_show_firmware_fields("Ethernet0", mux_info_dict, ycable_show_fw_res_tbl)

        assert(rc == 0)

    @patch('sonic_py_common.multi_asic.is_multi_asic', MagicMock(return_value=False))
    @patch('ycable.ycable_utilities.y_cable_helper.init_ports_status_for_y_cable', MagicMock())
    @patch('sonic_platform_base.sonic_sfp.sfputilhelper.SfpUtilHelper')
    @patch('sonic_py_common.device_info.get_path_to_port_config_file', return_value='/tmp/port_config.ini')
    def test_DaemonYcable_init_deinit(self, mock_port_config, mock_sfputil):
        ycable = DaemonYcable(SYSLOG_IDENTIFIER)
        metadata = ycable.table_helper.get_metadata_tbl()[0]
        with patch.object(metadata, 'get', return_value=(True, [('platform', 'x86_64-kvm_x86_64-r0')])):
            ycable.init()
        mock_port_config.assert_called_once_with(use_tcp=False)
        mock_sfputil.return_value.read_porttab_mappings.assert_called_once_with('/tmp/port_config.ini', 0)
        ycable.deinit()
        sig = "event"
        frame = MagicMock()
        ycable.signal_handler(sig, frame)

    @patch('sonic_py_common.device_info.get_paths_to_platform_and_hwsku_dirs', MagicMock(return_value=('/tmp', None)))
    @patch('swsscommon.swsscommon.WarmStart', MagicMock())
    @patch('ycable.ycable.platform_sfputil', MagicMock())
    @patch('ycable.ycable.DaemonYcable.load_platform_util', MagicMock())
    @patch('ycable.ycable.YcableInfoUpdateTask', MagicMock())
    @patch('ycable.ycable.YcableStateUpdateTask', MagicMock())
    @patch('ycable.ycable_utilities.y_cable_helper.init_ports_status_for_y_cable', MagicMock())
    def test_DaemonYcable_init_deinit_full(self):
        ycable = DaemonYcable(SYSLOG_IDENTIFIER)
        ycable.init = MagicMock()
        ycable.init.return_value = MagicMock()
        ycable.stop_event = MagicMock()
        ycable.stop_event.wait.return_value = True
        ycable.run()
        # TODO: fow now we only simply call ycable.init/deinit without any further check, it only makes sure that
        # ycable.init/deinit will not raise unexpected exception. In future, probably more check will be added

    @patch('ycable.ycable_utilities.y_cable_helper.change_ports_status_for_y_cable_change_event', MagicMock(return_value=0))
    def test_handle_state_update_task(self):
        
        port = "Ethernet0"
        fvp_dict = {}
        state_db = {}
        y_cable_presence = False
        stopping_event = None
        op = swsscommon.SET_COMMAND
        port_tbl, port_tbl_keys, loopback_tbl, loopback_keys, hw_mux_cable_tbl, hw_mux_cable_tbl_peer, y_cable_tbl, static_tbl, mux_tbl, grpc_client, fwd_state_response_tbl = {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}
        rc = handle_state_update_task(op, port, fvp_dict, y_cable_presence, port_tbl, port_tbl_keys, loopback_tbl, loopback_keys, hw_mux_cable_tbl, hw_mux_cable_tbl_peer, y_cable_tbl, static_tbl, mux_tbl, grpc_client, fwd_state_response_tbl, state_db, stopping_event)
        assert(rc == None)

    def test_handle_state_update_task_ignores_update_for_initialized_y_cable(self):
        fvp_dict = {
            'type': 'QSFP-DD',
            'manufacturer': 'microsoft',
            'active_apsel_hostlane1': '1',
            'host_lane_count': '8',
            'media_lane_count': '4',
        }

        with patch(
                'ycable.ycable_utilities.y_cable_helper.is_initialized_y_cable',
                return_value=True), patch(
                'ycable.ycable_utilities.y_cable_helper.change_ports_status_for_y_cable_change_event') as change_status:
            handle_state_update_task(
                swsscommon.SET_COMMAND, "Ethernet0", fvp_dict, False,
                {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, None)

        change_status.assert_not_called()

    def test_handle_state_update_task_processes_update_for_uninitialized_y_cable(self):
        fvp_dict = {
            'type': 'QSFP-DD',
            'manufacturer': 'microsoft',
            'active_apsel_hostlane1': '1',
        }

        with patch(
                'ycable.ycable_utilities.y_cable_helper.is_initialized_y_cable',
                return_value=False), patch(
                'ycable.ycable_utilities.y_cable_helper.change_ports_status_for_y_cable_change_event') as change_status:
            handle_state_update_task(
                swsscommon.SET_COMMAND, "Ethernet0", fvp_dict, False,
                {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, None)

        change_status.assert_called_once()

    def test_handle_state_update_task_retries_cmis_update_after_failed_y_cable_init(self):
        fvp_dict = {'active_apsel_hostlane1': '1'}

        with patch(
                'ycable.ycable_utilities.y_cable_helper.is_initialized_y_cable',
                return_value=False), patch(
                'ycable.ycable_utilities.y_cable_helper.change_ports_status_for_y_cable_change_event') as change_status:
            handle_state_update_task(
                swsscommon.SET_COMMAND, "Ethernet0", fvp_dict, False,
                {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, None)

        change_status.assert_called_once()


    @patch('ycable.ycable_utilities.y_cable_helper.change_ports_status_for_y_cable_change_event', MagicMock(return_value=0))
    def test_handle_state_update_task_with_delete(self):
        
        port = "Ethernet0"
        fvp_dict = {}
        state_db = {}
        y_cable_presence = False
        stopping_event = None
        op = swsscommon.DEL_COMMAND
        port_tbl, port_tbl_keys, loopback_tbl, loopback_keys, hw_mux_cable_tbl, hw_mux_cable_tbl_peer, y_cable_tbl, static_tbl, mux_tbl, grpc_client, fwd_state_response_tbl = {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}
        rc = handle_state_update_task(op, port, fvp_dict, y_cable_presence, port_tbl, port_tbl_keys, loopback_tbl, loopback_keys, hw_mux_cable_tbl, hw_mux_cable_tbl_peer, y_cable_tbl, static_tbl, mux_tbl, grpc_client, fwd_state_response_tbl, state_db, stopping_event)
        assert(rc == None)

    @patch('swsscommon.swsscommon.Select.addSelectable', MagicMock())
    @patch('swsscommon.swsscommon.Select.TIMEOUT', MagicMock(return_value=None))
    @patch('swsscommon.swsscommon.CastSelectableToRedisSelectObj', MagicMock())
    @patch('swsscommon.swsscommon.SubscriberStateTable')
    @patch('swsscommon.swsscommon.Select.select')
    def test_ycable_helper_state_update_task(self, mock_select, mock_sub_table):

        mock_selectable = MagicMock()
        mock_selectable.pop = MagicMock(
            side_effect=[('Ethernet0', swsscommon.SET_COMMAND, (('state', 'active'), )), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False), (False, False, False)])
        mock_select.return_value = (swsscommon.Select.OBJECT, mock_selectable)
        mock_sub_table.return_value = mock_selectable

        y_cable_presence = [True]
        stopping_event = MagicMock()
        sfp_error_event = MagicMock()
        Y_cable_task = YcableStateUpdateTask(sfp_error_event, y_cable_presence)
        Y_cable_task.task_stopping_event.is_set = MagicMock(side_effect=[False, True])
        mock_table = MagicMock()
        """mock_table.getKeys = MagicMock(return_value=['Ethernet0', 'Ethernet4'])
        mock_table.get = MagicMock(
            side_effect=[(True, (('index', 1), )), (True, (('index', 2), ))])
        mock_swsscommon_table.return_value = mock_table
        """
        Y_cable_task.task_worker(stopping_event, sfp_error_event, y_cable_presence)
        assert swsscommon.Select.select.call_count == 1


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


class TestYcableScriptException(object):

    @patch("swsscommon.swsscommon.Select", MagicMock(side_effect=NotImplementedError))
    @patch("swsscommon.swsscommon.Select.addSelectable", MagicMock(side_effect=NotImplementedError))
    @patch("swsscommon.swsscommon.Select.select", MagicMock(side_effect=NotImplementedError))
    def test_ycable_helper_class_run_loop_with_exception(self):



        Y_cable_cli_task = YCableCliUpdateTask()
        expected_exception_start = None
        expected_exception_join = None
        trace = None
        try:
            Y_cable_cli_task.start()
            Y_cable_cli_task.task_cli_worker()
        except Exception as e1:
            expected_exception_start  = e1
            trace = traceback.format_exc()


        try:
            Y_cable_cli_task.join()
        except Exception as e2:
            expected_exception_join = e2

        assert(type(expected_exception_start) == type(expected_exception_join))
        assert(expected_exception_start.args == expected_exception_join.args)
        assert("NotImplementedError" in str(trace) and "effect" in str(trace))
        assert("sonic-ycabled/ycable/ycable_utilities/y_cable_helper.py" in str(trace))
        assert("swsscommon.Select" in str(trace))


class TestYcableAsyncScript(object):

    @patch("swsscommon.swsscommon.Select", MagicMock(side_effect=NotImplementedError))
    @patch("swsscommon.swsscommon.Select.addSelectable", MagicMock(side_effect=NotImplementedError))
    @patch("swsscommon.swsscommon.Select.select", MagicMock(side_effect=NotImplementedError))
    @patch("swsscommon.swsscommon.Table.get", MagicMock(
                    return_value=[(True, (('state', "auto"), ("soc_ipv4", "192.168.0.1/32"))), (True, (('index', 2), ))]))
    @patch("ycable.ycable_utilities.y_cable_helper.setup_grpc_channel_for_port", MagicMock(side_effect=NotImplementedError))
    @patch("ycable.ycable_utilities.y_cable_helper.y_cable_platform_sfputil")
    def test_ycable_helper_async_client_run_loop_with_exception(self, sfputil):


        sfputil.logical = ["Ethernet0", "Ethernet4"]
        sfputil.get_asic_id_for_logical_port = MagicMock(return_value=0)
        Y_cable_async_task = YCableAsyncNotificationTask()
        expected_exception_start = None
        expected_exception_join = None
        trace = None
        try:
            Y_cable_async_task.start()
            Y_cable_async_task.task_worker()
            Y_cable_async_task.join()
        except Exception as e1:
            expected_exception_start  = e1
            trace = traceback.format_exc()


         

        assert("NotImplementedError" in str(trace) and "effect" in str(trace))
        assert("sonic-ycabled/ycable/ycable_utilities/y_cable_helper.py" in str(trace))
        assert("setup_grpc_channel_for_port" in str(trace))


class TestYcableActiveActiveHelper(object):

    def test_get_soc_ip_for_grpc_prefers_ipv4(self):
        soc_ip, soc_ip_field = get_soc_ip_for_grpc({
            'soc_ipv4': '192.168.0.1/32',
            'soc_ipv6': 'fc02:1000::1/128'
        })

        assert(soc_ip == '192.168.0.1')
        assert(soc_ip_field == 'soc_ipv4')

    def test_get_soc_ip_for_grpc_falls_back_to_ipv6(self):
        soc_ip, soc_ip_field = get_soc_ip_for_grpc({
            'soc_ipv6': 'fc02:1000::1/128'
        })

        assert(soc_ip == 'fc02:1000::1')
        assert(soc_ip_field == 'soc_ipv6')

    def test_format_grpc_target_for_ipv6(self):
        assert(format_grpc_target('fc02:1000::1', GRPC_PORT) == '[fc02:1000::1]:50075')

    def test_format_grpc_target_for_ipv4(self):
        assert(format_grpc_target('192.168.0.1', GRPC_PORT) == '192.168.0.1:50075')

    @patch("ycable.ycable.platform_sfputil")
    def test_check_presence_for_active_active_cable_type(self, sfputil):


        y_cable_tbl = {}
        test_db = "TEST_DB"
        status = True
        asic_index = 0
        fvs = [('state', "auto"), ('read_side', 1), ('soc_ipv4', '192.168.0.1/32')]
        y_cable_tbl[asic_index] = swsscommon.Table(
            test_db[asic_index], "Y_CABLE_TABLE")
        y_cable_tbl[asic_index] = swsscommon.Table(
            test_db[asic_index], "Y_CABLE_TABLE")
        y_cable_tbl[asic_index].get.return_value = (status, fvs)

        sfputil.logical = ["Ethernet0", "Ethernet4"]
        sfputil.get_asic_id_for_logical_port = MagicMock(return_value=0)
        rc = check_presence_for_active_active_cable_type(y_cable_tbl)

        assert(rc == False)

    @patch('ycable.ycable_utilities.y_cable_helper.check_mux_cable_port_type', MagicMock(return_value=(True,"active-active")))
    @patch("ycable.ycable.platform_sfputil")
    def test_check_presence_for_active_active_cable_type(self, sfputil):


        y_cable_tbl = {}
        test_db = "TEST_DB"
        status = True
        asic_index = 0
        fvs = [('state', "auto"), ('read_side', 1), ('soc_ipv4', '192.168.0.1/32')]
        y_cable_tbl[asic_index] = swsscommon.Table(
            test_db[asic_index], "Y_CABLE_TABLE")
        y_cable_tbl[asic_index] = swsscommon.Table(
            test_db[asic_index], "Y_CABLE_TABLE")
        y_cable_tbl[asic_index].get.return_value = (status, fvs)

        sfputil.logical = ["Ethernet0", "Ethernet4"]
        sfputil.get_asic_id_for_logical_port = MagicMock(return_value=0)
        rc = check_presence_for_active_active_cable_type(y_cable_tbl)

        assert(rc == True)
