# -*- coding: utf-8 -*-
"""Тесты слежения за звонками (CallsMixin.watchCallsOnce) без Tk и pjsua2."""
import os
import tempfile
import threading
import unittest
from unittest import mock

import _stubs  # noqa: F401  (подменяет pjsua2)
import log
import paths
from phone import calls as calls_module
from phone.calls import CallsMixin
from tinydb import TinyDB


class FakeCall:
    def __init__(self, active=True, connected=True, reason='200 OK', codec='PCMU'):
        self._active = active
        self.active = connected
        self.lastReason = reason
        self.lastCodec = codec
        self.recording = False

    def isActive(self):
        return self._active


class BrokenCall(FakeCall):
    def isActive(self):
        return True

    @property
    def lastCodec(self):
        raise RuntimeError('codec lookup failed')

    @lastCodec.setter
    def lastCodec(self, value):
        pass


class FakeWidget(dict):
    def state(self, *_args):
        pass


class FakeApp(CallsMixin):
    def __init__(self):
        self.activeCalls = {}
        self.quitting = False
        self.incomingNeed = []
        self._conf_accounts = set()
        self._calls_db_lock = threading.Lock()
        self.stscall = FakeWidget()
        self.rdel = FakeWidget()
        self.dial = FakeWidget(bg='red')
        self.scheduled = []
        self.removed = []

    def after(self, _ms, fn=None):
        if fn is not None:
            self.scheduled.append(fn)

    def run_scheduled(self):
        pending, self.scheduled = self.scheduled, []
        for fn in pending:
            fn()

    def _removeCallLineUi(self, keyAcc, call_id, reason='', caller_id=None):
        self.removed.append((keyAcc, call_id, reason, caller_id))

    def cb_refresh(self, *args, **kwargs):
        pass

    def _updateConfButtonIcon(self):
        pass


def entry(call, number='101', state='Active', calltime=0.0):
    return {'type': 'Outgoing', 'call': call, 'timestart': 1700000000.0, 'calltime': calltime,
            'state': state, 'number': number}


class WatchCallsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db_path = os.path.join(tmp.name, 'calls.json')
        for target, value in ((paths, self.db_path), (calls_module.paths, self.db_path)):
            p = mock.patch.object(target, 'CALLS_DB_PATH', value)
            p.start()
            self.addCleanup(p.stop)
        for p in (mock.patch.object(calls_module, 'rest_api', None),
                  mock.patch.object(log, 'debug_print')):
            p.start()
            self.addCleanup(p.stop)
        self.app = FakeApp()

    def history(self):
        with TinyDB(self.db_path) as db:
            return db.all()

    def test_calltime_uses_real_elapsed_time(self):
        self.app.activeCalls = {'Demo': {0: entry(FakeCall(), calltime=10.0)}}
        self.app.watchCallsOnce(0.25)
        self.app.watchCallsOnce(0.5)
        self.assertAlmostEqual(self.app.activeCalls['Demo'][0]['calltime'], 10.75)
        self.assertIn('Active call: 101 00:00:10', self.app.stscall['text'])

    def test_progress_becomes_active_when_connected(self):
        self.app.activeCalls = {'Demo': {0: entry(FakeCall(connected=True), state='Progress')}}
        self.app.watchCallsOnce(0.1)
        self.assertEqual(self.app.activeCalls['Demo'][0]['state'], 'Active')

    def test_dialing_status_while_not_connected(self):
        self.app.activeCalls = {'Demo': {0: entry(FakeCall(connected=False), state='Progress')}}
        self.app.watchCallsOnce(0.1)
        self.assertEqual(self.app.stscall['text'], 'Dialing: 101')

    def test_finished_call_goes_to_history_and_line_is_removed(self):
        self.app.activeCalls = {'Demo': {0: entry(FakeCall(active=False), calltime=4.0)}}
        self.app.watchCallsOnce(0.1)
        self.assertEqual(self.app.activeCalls, {})
        rows = self.history()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['number'], rows[0]['calltime'], rows[0]['Reason']), ('101', 4.0, '200 OK'))
        self.app.run_scheduled()
        # id первого звонка = 0: линия удаляется по номеру
        self.assertEqual(self.app.removed, [('Demo', 0, '200 OK', '101')])

    def test_one_broken_call_does_not_stop_others(self):
        self.app.activeCalls = {'Demo': {0: entry(BrokenCall(), number='100'),
                                         1: entry(FakeCall(active=False), number='102')}}
        with mock.patch.object(log, 'exception') as log_exc:
            self.app.watchCallsOnce(0.1)
            self.app.watchCallsOnce(0.1)
        # сломанный звонок залогирован один раз, второй звонок всё равно обработан
        self.assertEqual(log_exc.call_count, 1)
        self.assertEqual([r['number'] for r in self.history()], ['102'])
        self.assertNotIn(1, self.app.activeCalls['Demo'])

    def test_tick_reschedules_itself_until_quitting(self):
        self.app.startCallWatcher()
        self.assertEqual(len(self.app.scheduled), 1)
        self.app.run_scheduled()
        self.assertEqual(len(self.app.scheduled), 1)
        self.app.quitting = True
        self.app.run_scheduled()
        self.assertEqual(self.app.scheduled, [])


if __name__ == '__main__':
    unittest.main()
