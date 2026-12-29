"""Unit tests for per-port CMIS transceiver probe retries and fallback handling."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from xcvrd import xcvrd  # noqa: F401
from xcvrd.cmis import cmis_manager_task
from xcvrd.cmis.cmis_manager_task import CmisManagerTask
from xcvrd.xcvrd_utilities import common


@pytest.fixture
def probe_ctx(monkeypatch):
    task = object.__new__(CmisManagerTask)
    api = MagicMock()
    api.get_module_type_abbreviation.return_value = 'CPO'
    api.is_flat_memory.return_value = False
    api.is_coherent_module.return_value = False
    api.get_application_advertisement.return_value = {}
    sfp = MagicMock()
    sfp.get_presence.return_value = True
    sfp.get_xcvr_api.return_value = api
    info = {
        'index': 1,
        'asic_id': 0,
        'speed': 400000,
        'lanes': '0,1,2,3',
        'subport': 0,
        'host_tx_ready': 'true',
        'admin_status': 'up',
    }
    task.port_dict = {'Ethernet0': info}
    task.port_obj_dict = {1: sfp}
    task.xcvr_table_helper = MagicMock()
    task.get_host_lane_count = MagicMock(return_value=4)
    task.process_cmis_state_machine = MagicMock()
    task.log_notice = MagicMock()
    task.log_error = MagicMock()

    state = {'value': common.CMIS_STATE_INSERTED}
    monkeypatch.setattr(
        common, 'get_cmis_state_from_state_db', lambda lport, table: state['value']
    )

    def set_state(lport, value):
        state['value'] = value

    task.update_port_transceiver_status_table_sw_cmis_state = MagicMock(side_effect=set_state)
    clock = MagicMock(return_value=100.0)
    monkeypatch.setattr(cmis_manager_task, 'time', SimpleNamespace(monotonic=clock))
    return SimpleNamespace(task=task, api=api, sfp=sfp, info=info, state=state, clock=clock)


def _configure_failure(ctx, failure_kind):
    if failure_kind == 'api_none':
        ctx.sfp.get_xcvr_api.return_value = None
    elif failure_kind == 'module_type_none':
        ctx.api.get_module_type_abbreviation.return_value = None
    elif failure_kind == 'flat_memory_none':
        ctx.api.is_flat_memory.return_value = None


def _clear_failure(ctx, failure_kind):
    if failure_kind == 'api_none':
        ctx.sfp.get_xcvr_api.return_value = ctx.api
    elif failure_kind == 'module_type_none':
        ctx.api.get_module_type_abbreviation.return_value = 'CPO'
    elif failure_kind == 'flat_memory_none':
        ctx.api.is_flat_memory.return_value = False


@pytest.mark.parametrize('failure_kind', ['api_none', 'module_type_none', 'flat_memory_none'])
@pytest.mark.parametrize('cmis_state', [common.CMIS_STATE_INSERTED, common.CMIS_STATE_DP_INIT])
def test_transient_probe_failure_defers_and_rate_limits(probe_ctx, failure_kind, cmis_state):
    ctx = probe_ctx
    ctx.state['value'] = cmis_state
    ctx.info['cmis_retries'] = 2
    _configure_failure(ctx, failure_kind)

    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.state['value'] == cmis_state
    assert ctx.info['cmis_retries'] == 2
    assert ctx.info['xcvr_probe_retries'] == 1
    ctx.task.process_cmis_state_machine.assert_not_called()
    ctx.task.update_port_transceiver_status_table_sw_cmis_state.assert_not_called()

    ctx.clock.return_value = 100.5
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.info['xcvr_probe_retries'] == 1
    assert ctx.sfp.get_xcvr_api.call_count == 1

    ctx.clock.return_value = 101.0
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.info['xcvr_probe_retries'] == 2
    assert ctx.sfp.get_xcvr_api.call_count == 2


@pytest.mark.parametrize('failure_kind', ['api_none', 'module_type_none', 'flat_memory_none'])
def test_transient_probe_recovers_on_next_retry(probe_ctx, failure_kind):
    ctx = probe_ctx
    _configure_failure(ctx, failure_kind)

    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.state['value'] == common.CMIS_STATE_INSERTED
    ctx.task.process_cmis_state_machine.assert_not_called()

    ctx.clock.return_value = 101.0
    _clear_failure(ctx, failure_kind)
    ctx.task.process_single_lport('Ethernet0', ctx.info)

    assert 'xcvr_probe_retries' not in ctx.info
    assert 'xcvr_probe_next_retry' not in ctx.info
    ctx.task.process_cmis_state_machine.assert_called_once_with('Ethernet0')


@pytest.mark.parametrize(
    'failure_kind, expected_state',
    [
        ('api_none', common.CMIS_STATE_READY),
        ('module_type_none', common.CMIS_STATE_FAILED),
        ('flat_memory_none', common.CMIS_STATE_FAILED),
    ],
)
def test_persistent_probe_failure_exhausts_retries(probe_ctx, failure_kind, expected_state):
    ctx = probe_ctx
    _configure_failure(ctx, failure_kind)

    for attempt in range(ctx.task.CMIS_XCVR_PROBE_MAX_RETRIES):
        ctx.clock.return_value = 100.0 + attempt * ctx.task.CMIS_XCVR_PROBE_RETRY_INTERVAL_SECS
        ctx.task.process_single_lport('Ethernet0', ctx.info)
        assert ctx.state['value'] == common.CMIS_STATE_INSERTED
        assert ctx.info['xcvr_probe_retries'] == attempt + 1

    ctx.clock.return_value = (
        100.0 + ctx.task.CMIS_XCVR_PROBE_MAX_RETRIES * ctx.task.CMIS_XCVR_PROBE_RETRY_INTERVAL_SECS
    )
    ctx.task.process_single_lport('Ethernet0', ctx.info)

    assert ctx.state['value'] == expected_state
    assert 'xcvr_probe_retries' not in ctx.info
    assert 'xcvr_probe_next_retry' not in ctx.info
    ctx.task.log_error.assert_called_once()
    ctx.task.process_cmis_state_machine.assert_not_called()


def test_module_type_checked_before_flat_memory_fallback(probe_ctx):
    ctx = probe_ctx
    ctx.api.get_module_type_abbreviation.return_value = None
    ctx.api.is_flat_memory.return_value = True

    ctx.task.process_single_lport('Ethernet0', ctx.info)

    assert ctx.state['value'] == common.CMIS_STATE_INSERTED
    assert ctx.info['xcvr_probe_retries'] == 1
    ctx.api.is_flat_memory.assert_not_called()

    ctx.clock.return_value = 101.0
    ctx.api.get_module_type_abbreviation.return_value = 'CPO'
    ctx.api.is_flat_memory.return_value = False
    ctx.task.process_single_lport('Ethernet0', ctx.info)

    ctx.task.process_cmis_state_machine.assert_called_once_with('Ethernet0')


def test_probe_retry_budget_shared_across_fields(probe_ctx):
    ctx = probe_ctx
    ctx.api.get_module_type_abbreviation.return_value = None
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.info['xcvr_probe_retries'] == 1

    ctx.clock.return_value = 101.0
    ctx.api.get_module_type_abbreviation.return_value = 'CPO'
    ctx.api.is_flat_memory.return_value = None
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.info['xcvr_probe_retries'] == 2


@pytest.mark.parametrize(
    'setup_case',
    ['flat_memory', 'non_cmis', 'attr_error'],
)
def test_confirmed_skip_cases_mark_ready_immediately(probe_ctx, setup_case):
    ctx = probe_ctx
    ctx.info['xcvr_probe_retries'] = 1
    if setup_case == 'flat_memory':
        ctx.api.get_module_type_abbreviation.return_value = 'QSFP-DD'
        ctx.api.is_flat_memory.return_value = True
    elif setup_case == 'non_cmis':
        ctx.api.get_module_type_abbreviation.return_value = 'SFP'
    elif setup_case == 'attr_error':
        ctx.api.get_module_type_abbreviation.side_effect = AttributeError

    ctx.task.process_single_lport('Ethernet0', ctx.info)

    assert ctx.state['value'] == common.CMIS_STATE_READY
    ctx.task.process_cmis_state_machine.assert_not_called()

    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert 'xcvr_probe_retries' not in ctx.info


def test_removal_and_reinit_clear_probe_retry_state(probe_ctx):
    ctx = probe_ctx
    ctx.api.get_module_type_abbreviation.return_value = None
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.info['xcvr_probe_retries'] == 1

    ctx.clock.return_value = 100.5
    ctx.sfp.get_presence.return_value = False
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.state['value'] == common.CMIS_STATE_REMOVED

    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert 'xcvr_probe_retries' not in ctx.info
    assert 'xcvr_probe_next_retry' not in ctx.info

    ctx.sfp.get_presence.return_value = True
    ctx.task.force_cmis_reinit('Ethernet0')
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.info['xcvr_probe_retries'] == 1

    ctx.task.force_cmis_reinit('Ethernet0')
    assert 'xcvr_probe_retries' not in ctx.info
    assert 'xcvr_probe_next_retry' not in ctx.info


def _setup_inserted_state_ctx(ctx, monkeypatch):
    ctx.info.update({
        'api': ctx.api,
        'host_lane_count': 4,
        'speed': 400000,
        'subport': 0,
        'cmis_retries': 0,
    })
    ctx.task.is_fast_reboot_enabled_for_lport = MagicMock(return_value=False)
    ctx.task.get_cmis_max_host_lanes_mask = MagicMock(return_value=0x0F)
    ctx.task.get_cmis_host_lanes_mask = MagicMock(return_value=0x0F)
    ctx.task.get_cmis_media_lanes_mask = MagicMock(return_value=0x0F)
    ctx.task.is_decommission_required = MagicMock(return_value=False)
    ctx.task.decomm_pending_dict = {}
    ctx.api.get_media_lane_count.return_value = 4
    ctx.api.get_media_lane_assignment_option.return_value = 1
    monkeypatch.setattr(common, 'is_cmis_api', lambda _: True)


def test_handle_cmis_inserted_retries_empty_app_advertisement_and_recovers(probe_ctx, monkeypatch):
    ctx = probe_ctx
    _setup_inserted_state_ctx(ctx, monkeypatch)
    del ctx.task.process_cmis_state_machine
    ctx.api.get_module_state.return_value = 'ModuleReady'
    ctx.api.get_datapath_state.return_value = {}

    ctx.api.get_application_advertisement.return_value = {}
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.api.get_application_advertisement.call_count == 1
    assert ctx.state['value'] == common.CMIS_STATE_INSERTED
    assert ctx.info['cmis_retries'] == 1
    assert ctx.info['xcvr_probe_next_retry'] == 101.0

    ctx.api.get_application_advertisement.return_value = {
        2: {
            'host_lane_count': 4,
            'host_electrical_interface_id': '400GAUI-4 C2M',
        }
    }
    ctx.clock.return_value = 100.5
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.api.get_application_advertisement.call_count == 1
    assert ctx.state['value'] == common.CMIS_STATE_INSERTED

    ctx.clock.return_value = 101.0
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.api.get_application_advertisement.call_count == 2
    assert ctx.info['appl'] == 2
    assert ctx.state['value'] == common.CMIS_STATE_DP_PRE_INIT_CHECK


def test_handle_cmis_inserted_fails_on_non_matching_or_exhausted_app_advertisement(
    probe_ctx, monkeypatch
):
    ctx = probe_ctx
    _setup_inserted_state_ctx(ctx, monkeypatch)

    ctx.api.get_application_advertisement.return_value = {}
    ctx.info['cmis_retries'] = ctx.task.CMIS_MAX_RETRIES
    assert ctx.task.handle_cmis_inserted_state('Ethernet0') is False
    assert ctx.api.get_application_advertisement.call_count == 1
    assert ctx.state['value'] == common.CMIS_STATE_FAILED

    ctx.state['value'] = common.CMIS_STATE_INSERTED
    ctx.info['cmis_retries'] = 0
    ctx.api.get_application_advertisement.return_value = {
        1: {
            'host_lane_count': 8,
            'host_electrical_interface_id': '400GAUI-8 C2M',
        }
    }
    assert ctx.task.handle_cmis_inserted_state('Ethernet0') is False
    assert ctx.api.get_application_advertisement.call_count == 2
    assert ctx.state['value'] == common.CMIS_STATE_FAILED


def test_get_cmis_application_desired_optional_appl_dict(monkeypatch):
    api = MagicMock()
    matching_dict = {
        3: {
            'host_lane_count': 4,
            'host_electrical_interface_id': '400GAUI-4 C2M',
        }
    }
    api.get_application_advertisement.return_value = matching_dict
    monkeypatch.setattr(common, 'is_cmis_api', lambda _: True)

    assert common.get_cmis_application_desired(api, 4, 400000) == 3
    assert api.get_application_advertisement.call_count == 1

    assert common.get_cmis_application_desired(api, 4, 400000, appl_dict=matching_dict) == 3
    assert common.get_cmis_application_desired(api, 4, 400000, appl_dict={}) is None
    assert common.get_cmis_application_desired(api, 4, 400000, appl_dict=None) is None
    assert api.get_application_advertisement.call_count == 1


@pytest.mark.parametrize('flat_memory, expected', [(True, False), (None, None)])
def test_is_cmis_application_update_required_rejects_flat_or_unknown_memory(
    probe_ctx, flat_memory, expected
):
    ctx = probe_ctx
    ctx.api.is_flat_memory.return_value = flat_memory

    assert ctx.task.is_cmis_application_update_required(ctx.api, 1, 0x0F) is expected
    ctx.api.get_application.assert_not_called()
    if flat_memory is True:
        ctx.task.log_error.assert_called_once()
    else:
        ctx.task.log_error.assert_not_called()


def _setup_dp_pre_init_check_ctx(ctx):
    ctx.state['value'] = common.CMIS_STATE_DP_PRE_INIT_CHECK
    ctx.info.update({
        'api': ctx.api,
        'host_lanes_mask': 0x0F,
        'appl': 2,
        'cmis_retries': 0,
    })
    ctx.api.get_application.return_value = 1
    ctx.api.get_module_state.return_value = 'ModuleReady'
    ctx.api.get_datapath_state.return_value = {}
    ctx.task.is_warm_restart_for_lport = MagicMock(return_value=False)
    ctx.task.is_fast_reboot_enabled_for_lport = MagicMock(return_value=False)
    ctx.task.is_module_precoding_update_required = MagicMock(return_value=False)
    ctx.task.post_port_active_apsel_to_db = MagicMock()
    ctx.task.post_port_info_after_power_up_to_db = MagicMock()
    ctx.task.decomm_pending_dict = {}


def test_dp_pre_init_check_defers_on_flat_memory_none_and_recovers(probe_ctx):
    ctx = probe_ctx
    _setup_dp_pre_init_check_ctx(ctx)

    ctx.api.is_flat_memory.return_value = None
    assert ctx.task.handle_cmis_dp_pre_init_check_state('Ethernet0') is False
    assert ctx.state['value'] == common.CMIS_STATE_DP_PRE_INIT_CHECK
    assert ctx.info['xcvr_probe_retries'] == 1
    assert ctx.info['xcvr_probe_next_retry'] == 101.0
    ctx.api.get_application.assert_not_called()

    ctx.api.is_flat_memory.return_value = False
    assert ctx.task.handle_cmis_dp_pre_init_check_state('Ethernet0') is True
    assert ctx.state['value'] == common.CMIS_STATE_DP_DEINIT
    assert 'xcvr_probe_retries' not in ctx.info
    assert 'xcvr_probe_next_retry' not in ctx.info
    assert ctx.api.get_application.call_count == 4


def test_dp_pre_init_check_exhausts_retries_on_persistent_flat_memory_none(probe_ctx):
    ctx = probe_ctx
    _setup_dp_pre_init_check_ctx(ctx)
    ctx.api.is_flat_memory.return_value = None

    for attempt in range(ctx.task.CMIS_XCVR_PROBE_MAX_RETRIES):
        ctx.clock.return_value = 100.0 + attempt * ctx.task.CMIS_XCVR_PROBE_RETRY_INTERVAL_SECS
        assert ctx.task.handle_cmis_dp_pre_init_check_state('Ethernet0') is False
        assert ctx.state['value'] == common.CMIS_STATE_DP_PRE_INIT_CHECK
        assert ctx.info['xcvr_probe_retries'] == attempt + 1

    ctx.clock.return_value = (
        100.0 + ctx.task.CMIS_XCVR_PROBE_MAX_RETRIES * ctx.task.CMIS_XCVR_PROBE_RETRY_INTERVAL_SECS
    )
    assert ctx.task.handle_cmis_dp_pre_init_check_state('Ethernet0') is False
    assert ctx.state['value'] == common.CMIS_STATE_FAILED
    assert 'xcvr_probe_retries' not in ctx.info
    assert 'xcvr_probe_next_retry' not in ctx.info
    ctx.api.get_application.assert_not_called()


def test_process_single_lport_reuses_flat_memory_in_dp_pre_init_check(probe_ctx):
    ctx = probe_ctx
    _setup_dp_pre_init_check_ctx(ctx)
    del ctx.task.process_cmis_state_machine

    ctx.api.is_flat_memory.return_value = None
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.state['value'] == common.CMIS_STATE_DP_PRE_INIT_CHECK
    assert ctx.info['xcvr_probe_retries'] == 1
    assert ctx.api.is_flat_memory.call_count == 1
    assert 'is_flat_memory' not in ctx.info
    ctx.api.get_application.assert_not_called()

    ctx.clock.return_value = 101.0
    ctx.api.is_flat_memory.return_value = False
    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.state['value'] == common.CMIS_STATE_DP_DEINIT
    assert ctx.api.is_flat_memory.call_count == 2
    assert 'is_flat_memory' not in ctx.info
    assert 'xcvr_probe_retries' not in ctx.info
    assert ctx.api.get_application.call_count == 4


def test_transient_flat_memory_none_recovers_to_flat_memory_without_paged_init(probe_ctx):
    ctx = probe_ctx
    ctx.api.is_flat_memory.return_value = None

    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert ctx.state['value'] == common.CMIS_STATE_INSERTED
    assert ctx.info['xcvr_probe_retries'] == 1
    ctx.task.process_cmis_state_machine.assert_not_called()

    ctx.clock.return_value = 101.0
    ctx.api.is_flat_memory.return_value = True
    ctx.task.process_single_lport('Ethernet0', ctx.info)

    assert ctx.state['value'] == common.CMIS_STATE_READY
    ctx.task.process_cmis_state_machine.assert_not_called()

    ctx.task.process_single_lport('Ethernet0', ctx.info)
    assert 'xcvr_probe_retries' not in ctx.info
    assert 'xcvr_probe_next_retry' not in ctx.info
    ctx.task.process_cmis_state_machine.assert_not_called()
