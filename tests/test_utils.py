# -*- coding: utf-8 -*-
"""Юнит-тесты функций без GUI и pjsua2. Запуск: python -m unittest discover tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from phone.utils import get_local_ip_for_sip_server, parse_number_and_dtmf  # noqa: E402


class ParseNumberAndDtmfTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(parse_number_and_dtmf(''), ('', None))
        self.assertEqual(parse_number_and_dtmf(None), ('', None))
        self.assertEqual(parse_number_and_dtmf('   '), ('', None))

    def test_plain_number(self):
        self.assertEqual(parse_number_and_dtmf(' 79001234567 '), ('79001234567', None))

    def test_comma_means_one_second_pause(self):
        self.assertEqual(parse_number_and_dtmf('79001234567,9,0'),
                         ('79001234567', [(1000, '9'), (1000, '0')]))

    def test_explicit_pause_in_ms(self):
        self.assertEqual(parse_number_and_dtmf('7900,(900)9,8'),
                         ('7900', [(900, '9'), (1000, '8')]))

    def test_empty_segment_is_pause_only(self):
        self.assertEqual(parse_number_and_dtmf('100,,5'), ('100', [(1000, ''), (1000, '5')]))

    def test_invalid_dtmf_chars_are_dropped(self):
        self.assertEqual(parse_number_and_dtmf('100,1x2*#Az'), ('100', [(1000, '12*#A')]))


class LocalIpTest(unittest.TestCase):
    def test_loopback_and_empty_hosts(self):
        for host in ('', '  ', '127.0.0.1', 'localhost', None):
            self.assertIsNone(get_local_ip_for_sip_server(host))


if __name__ == '__main__':
    unittest.main()
