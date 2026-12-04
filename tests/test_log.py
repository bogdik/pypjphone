# -*- coding: utf-8 -*-
"""Тесты журналирования: подавленные исключения и защита колбэков pjsua2."""
import logging
import unittest
from unittest import mock

import _stubs  # noqa: F401  (подменяет pjsua2)
import log


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


class LogTestCase(unittest.TestCase):
    def setUp(self):
        self.handler = _ListHandler()
        log.logger.addHandler(self.handler)
        log._swallowed_seen.clear()
        self.addCleanup(log.logger.removeHandler, self.handler)
        self.addCleanup(log._swallowed_seen.clear)
        patcher = mock.patch.object(log, 'debug_print')
        patcher.start()
        self.addCleanup(patcher.stop)

    def messages(self):
        return [r.getMessage() for r in self.handler.records]


class SwallowedTest(LogTestCase):
    @staticmethod
    def _fail_here():
        try:
            raise ValueError('boom')
        except Exception:
            log.swallowed()

    def test_logs_type_message_and_place(self):
        self._fail_here()
        msgs = self.messages()
        self.assertEqual(len(msgs), 1)
        self.assertIn('ValueError: boom', msgs[0])
        self.assertIn('test_log.py:', msgs[0])
        self.assertIn('_fail_here()', msgs[0])

    def test_rate_limited_per_place_with_repeat_counter(self):
        with mock.patch.object(log.time, 'monotonic', return_value=1000.0):
            for _ in range(5):
                self._fail_here()
        self.assertEqual(len(self.messages()), 1)
        with mock.patch.object(log.time, 'monotonic', return_value=1000.0 + log.SWALLOW_LOG_INTERVAL + 1):
            self._fail_here()
        msgs = self.messages()
        self.assertEqual(len(msgs), 2)
        self.assertIn('+4 repeats', msgs[1])

    def test_outside_except_is_noop(self):
        log.swallowed()
        self.assertEqual(self.messages(), [])


class PjCallbackTest(LogTestCase):
    def test_exception_is_logged_not_raised(self):
        @log.pj_callback
        def onCallState(prm):
            raise RuntimeError('bad state')

        self.assertIsNone(onCallState(object()))
        self.assertEqual(len(self.handler.records), 1)
        record = self.handler.records[0]
        self.assertIn('onCallState', record.getMessage())
        self.assertIsNotNone(record.exc_info)

    def test_return_value_passes_through(self):
        @log.pj_callback
        def onBuddyState():
            return 42

        self.assertEqual(onBuddyState(), 42)
        self.assertEqual(self.handler.records, [])


if __name__ == '__main__':
    unittest.main()
