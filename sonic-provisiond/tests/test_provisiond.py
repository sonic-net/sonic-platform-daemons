import importlib.machinery
import importlib.util
import os
import signal
import sys
from unittest.mock import MagicMock

import pytest

from . import mock_swsscommon
from .mock_module_base import ModuleBase

tests_path = os.path.dirname(os.path.abspath(__file__))
scripts_path = os.path.join(os.path.dirname(tests_path), "scripts")

loader = importlib.machinery.SourceFileLoader('provisiond', os.path.join(scripts_path, 'provisiond'))
spec = importlib.util.spec_from_loader('provisiond', loader)
provisiond = importlib.util.module_from_spec(spec)
sys.modules['provisiond'] = provisiond
loader.exec_module(provisiond)

READY = ModuleBase.MODULE_STATUS_PROVISION_READY
PENDING = ModuleBase.MODULE_STATUS_PROVISION_PENDING
ONLINE = ModuleBase.MODULE_STATUS_ONLINE
PROVISIONED = ModuleBase.MODULE_STATUS_PROVISIONED
LC = 'LINE-CARD0'


class FakeClock(object):
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class MockChassis(object):
    def __init__(self, names=(LC,), my_slot=1, supervisor_slot=1):
        self.names = list(names)
        self.modules = [MagicMock() for _ in self.names]
        for module in self.modules:
            module.provision_module.return_value = True
        self.my_slot = my_slot
        self.supervisor_slot = supervisor_slot

    def get_module_index(self, name):
        return self.names.index(name) if name in self.names else -1

    def get_module(self, index):
        return self.modules[index]

    def get_my_slot(self):
        return self.my_slot

    def get_supervisor_slot(self):
        return self.supervisor_slot


@pytest.fixture(autouse=True)
def reset_db():
    mock_swsscommon.reset()
    yield
    mock_swsscommon.reset()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def chassis():
    return MockChassis()


@pytest.fixture
def provisioner(chassis, clock):
    return provisiond.ModuleProvisioner(chassis, MagicMock(), time_fn=clock)


def test_provisions_on_transition_to_ready(provisioner, chassis):
    provisioner.update_status(LC, ONLINE)
    assert provisioner.process() is False

    provisioner.update_status(LC, READY)
    assert provisioner.process() is True
    chassis.modules[0].provision_module.assert_called_once()


def test_no_reprovision_while_ready_within_grace(provisioner, chassis, clock):
    provisioner.update_status(LC, READY)
    provisioner.process()

    clock.now += provisiond.PROVISION_READY_GRACE_SECS - 1
    provisioner.update_status(LC, READY)
    assert provisioner.process() is False
    assert chassis.modules[0].provision_module.call_count == 1


def test_still_ready_after_grace_retries_after_backoff(provisioner, chassis, clock):
    provisioner.update_status(LC, READY)
    provisioner.process()

    clock.now += provisiond.PROVISION_READY_GRACE_SECS
    assert provisioner.process() is False

    clock.now += provisiond.RETRY_BACKOFF_INITIAL_SECS - 1
    assert provisioner.process() is False
    clock.now += 1
    assert provisioner.process() is True
    assert chassis.modules[0].provision_module.call_count == 2


@pytest.mark.parametrize('outcome', [False, RuntimeError('boom')])
def test_failure_backs_off_then_gives_up(provisioner, chassis, clock, outcome):
    module = chassis.modules[0]
    if isinstance(outcome, Exception):
        module.provision_module.side_effect = outcome
    else:
        module.provision_module.return_value = outcome

    provisioner.update_status(LC, READY)
    for attempt in range(1, provisiond.MAX_PROVISION_ATTEMPTS + 1):
        assert provisioner.process() is True
        assert module.provision_module.call_count == attempt
        # Nothing happens again until the backoff for this attempt expires.
        assert provisioner.process() is False
        clock.now += provisiond.RETRY_BACKOFF_MAX_SECS

    assert provisioner.process() is False
    assert module.provision_module.call_count == provisiond.MAX_PROVISION_ATTEMPTS

    # Leaving ProvisionReady (e.g. card reseated) clears the give-up.
    provisioner.update_status(LC, ONLINE)
    provisioner.update_status(LC, READY)
    assert provisioner.process() is True


def test_not_implemented_is_not_retried(provisioner, chassis, clock):
    chassis.modules[0].provision_module.side_effect = NotImplementedError
    provisioner.update_status(LC, READY)
    assert provisioner.process() is True

    clock.now += provisiond.RETRY_BACKOFF_MAX_SECS
    assert provisioner.process() is False
    assert chassis.modules[0].provision_module.call_count == 1


def test_admin_down_module_is_skipped(provisioner, chassis):
    mock_swsscommon.Table(None, provisiond.CHASSIS_CFG_TABLE).set(LC, [('admin_status', 'down')])
    provisioner.update_status(LC, READY)
    assert provisioner.process() is False
    chassis.modules[0].provision_module.assert_not_called()

    mock_swsscommon.Table(None, provisiond.CHASSIS_CFG_TABLE)._del(LC)
    assert provisioner.process() is True


def test_unknown_module_is_not_provisioned(provisioner, chassis):
    provisioner.update_status('LINE-CARD9', READY)
    assert provisioner.process() is False
    chassis.modules[0].provision_module.assert_not_called()


@pytest.mark.parametrize('failing_call', ['get_module_index', 'get_module'])
def test_module_lookup_error_backs_off_and_other_modules_continue(clock, failing_call):
    chassis = MockChassis(names=(LC, 'LINE-CARD1'))
    real = getattr(chassis, failing_call)

    def flaky(arg):
        if arg in (LC, 0):
            raise RuntimeError('lookup failed')
        return real(arg)

    setattr(chassis, failing_call, flaky)
    provisioner = provisiond.ModuleProvisioner(chassis, MagicMock(), time_fn=clock)
    provisioner.update_status(LC, READY)
    provisioner.update_status('LINE-CARD1', READY)

    assert provisioner.process() is True
    chassis.modules[1].provision_module.assert_called_once()
    assert provisioner.modules[LC].attempts == 1
    assert not provisioner.modules[LC].gave_up

    setattr(chassis, failing_call, real)
    clock.now += provisiond.RETRY_BACKOFF_INITIAL_SECS
    assert provisioner.process() is True
    chassis.modules[0].provision_module.assert_called_once()


def test_pending_is_never_reprovisioned_and_warns_once(provisioner, chassis, clock):
    provisioner.update_status(LC, READY)
    provisioner.process()
    provisioner.update_status(LC, PENDING)

    clock.now += provisiond.PROVISION_PENDING_WARN_SECS - 1
    provisioner.process()
    provisioner.logger.log_warning.assert_not_called()

    clock.now += 7 * 24 * 3600
    assert provisioner.process() is False
    assert provisioner.process() is False
    assert chassis.modules[0].provision_module.call_count == 1
    assert provisioner.logger.log_warning.call_count == 1
    provisioner.logger.log_error.assert_not_called()


def test_fall_back_from_pending_counts_as_failed_attempt(provisioner, chassis, clock):
    module = chassis.modules[0]
    provisioner.update_status(LC, READY)
    for attempt in range(1, provisiond.MAX_PROVISION_ATTEMPTS + 1):
        assert provisioner.process() is True
        assert module.provision_module.call_count == attempt
        provisioner.update_status(LC, PENDING)
        provisioner.update_status(LC, READY)
        # No immediate retry: the fall back is subject to backoff.
        assert provisioner.process() is False
        clock.now += provisiond.RETRY_BACKOFF_MAX_SECS

    assert provisioner.process() is False
    assert module.provision_module.call_count == provisiond.MAX_PROVISION_ATTEMPTS


def test_provisioned_logs_reboot_required_once(provisioner):
    provisioner.update_status(LC, PENDING)
    provisioner.update_status(LC, PROVISIONED)
    provisioner.update_status(LC, PROVISIONED)
    assert provisioner.process() is False

    warnings = [c.args[0] for c in provisioner.logger.log_warning.call_args_list]
    assert len(warnings) == 1
    assert 'reboot is required' in warnings[0]


def test_leaving_provisioning_states_resets_attempts(provisioner, chassis, clock):
    chassis.modules[0].provision_module.return_value = False
    provisioner.update_status(LC, READY)
    provisioner.process()
    assert provisioner.modules[LC].attempts == 1

    provisioner.update_status(LC, PENDING)
    assert provisioner.modules[LC].attempts == 1

    provisioner.update_status(LC, ONLINE)
    provisioner.update_status(LC, READY)
    assert provisioner.process() is True
    assert chassis.modules[0].provision_module.call_count == 2


class ScriptedSelect(mock_swsscommon.Select):
    """Publishes one batch of STATE_DB notifications per blocking select()."""

    def __init__(self, daemon, batches, read_limit=None):
        super().__init__()
        self.daemon = daemon
        self.batches = list(batches)
        self.read_limit = read_limit

    def addSelectable(self, selectable):
        selectable.read_limit = self.read_limit
        super().addSelectable(selectable)

    @property
    def subscriber(self):
        return self.selectables[0]

    def select(self, timeout=-1):
        state, selectable = super().select(timeout)
        if state == self.OBJECT or timeout == 0:
            return state, selectable
        if not self.batches:
            self.daemon.stop.set()
            return self.TIMEOUT, None
        batch = self.batches.pop(0)
        if batch is not None:
            self.subscriber.unread.extend(batch)
        return super().select(timeout)


def _patch_select(monkeypatch, select):
    class SelectFactory(mock_swsscommon.Select):
        def __new__(cls):
            return select
    monkeypatch.setattr(provisiond.swsscommon, 'Select', SelectFactory)


def _event(status, name=LC):
    return (name, 'SET', ((provisiond.CHASSIS_MODULE_INFO_OPERSTATUS_FIELD, status),))


def _run(chassis, batches, monkeypatch, during_provision=None, read_limit=None):
    daemon = provisiond.ProvisiondDaemon('provisiond_test', chassis)
    select = ScriptedSelect(daemon, batches, read_limit)
    _patch_select(monkeypatch, select)
    if during_provision is not None:
        chassis.modules[0].provision_module.side_effect = lambda: during_provision(select) or True
    daemon.run()
    return daemon


def test_run_uses_latest_event_per_module(chassis, monkeypatch):
    _run(chassis, [[_event(READY), _event(ONLINE)]], monkeypatch)
    chassis.modules[0].provision_module.assert_not_called()


LC1 = 'LINE-CARD1'


@pytest.mark.parametrize('lc1_status_during_provision, lc1_calls', [
    # LINE-CARD1 left ProvisionReady while LINE-CARD0 provisioned; its stale
    # ProvisionReady must not be acted on.
    (ONLINE, 0),
    (PENDING, 0),
    # LINE-CARD1 is still ProvisionReady and is provisioned next.
    (READY, 1),
])
# read_limit=1: each select() reads only one queued notification, as when a
# large backlog builds up during provision_module().
@pytest.mark.parametrize('read_limit', [None, 1])
def test_run_applies_events_queued_during_provision(monkeypatch, lc1_status_during_provision, lc1_calls,
                                                    read_limit):
    chassis = MockChassis(names=(LC, LC1))

    def publish_during_provision(select):
        # chassisd keeps republishing LINE-CARD0 as ProvisionReady meanwhile.
        select.subscriber.unread.extend([_event(READY), _event(lc1_status_during_provision, LC1), _event(READY)])

    # The next chassisd cycle republishes LINE-CARD0, triggering another pass.
    _run(chassis, [[_event(READY), _event(READY, LC1)], [_event(READY)]], monkeypatch,
         during_provision=publish_during_provision, read_limit=read_limit)

    assert chassis.modules[0].provision_module.call_count == 1
    assert chassis.modules[1].provision_module.call_count == lc1_calls


def test_run_reprovisions_after_module_leaves_ready(chassis, monkeypatch):
    _run(chassis, [[_event(READY)], [_event(PENDING)], [_event(ONLINE)], [_event(READY)]], monkeypatch)
    assert chassis.modules[0].provision_module.call_count == 2


@pytest.mark.parametrize('my_slot, supervisor_slot', [
    (2, 1),
    (provisiond.INVALID_SLOT, provisiond.INVALID_SLOT),
    # ChassisBase's defaults return the NotImplementedError class.
    (NotImplementedError, NotImplementedError),
])
def test_run_does_nothing_off_supervisor(monkeypatch, my_slot, supervisor_slot):
    chassis = MockChassis(my_slot=my_slot, supervisor_slot=supervisor_slot)
    select = MagicMock()
    _patch_select(monkeypatch, select)
    provisiond.ProvisiondDaemon('provisiond_test', chassis).run()
    select.select.assert_not_called()


def test_fatal_signal_stops_daemon(chassis):
    daemon = provisiond.ProvisiondDaemon('provisiond_test', chassis)
    daemon.signal_handler(signal.SIGTERM, None)
    assert daemon.stop.is_set()
    assert provisiond.exit_code == 128 + signal.SIGTERM
    provisiond.exit_code = 0
