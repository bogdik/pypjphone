# -*- coding: utf-8 -*-
"""Вспомогательные функции без зависимости от GUI."""
import re
import socket


def get_local_ip_for_sip_server(host, port=5060):
    """Return the local IP that would be used to reach host:port (for SDP publicAddress)."""
    if not host or host.strip() in ('', '127.0.0.1', 'localhost'):
        return None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect((host.strip(), port))
        ip = s.getsockname()[0]
        s.close()
        return ip if ip and ip != '127.0.0.1' else None
    except Exception:
        return None


def call_allows_reinvite(pj_call):
    """re-INVITE/setHold допустимы только в состоянии CONFIRMED (иначе PJ_EINVALIDOP)."""
    import pjsua2 as pj  # локально: модуль должен импортироваться без pjsua2 (тесты)
    try:
        if not getattr(pj_call, 'isActive', lambda: False)():
            return False
        ci = pj_call.getInfo()
        return getattr(ci, 'state', None) == pj.PJSIP_INV_STATE_CONFIRMED
    except Exception:
        return False


def parse_number_and_dtmf(number_str):
    """
    Разбор номера с опциональной DTMF-последовательностью после установления соединения.
    Формат: номер[,пауза_и_цифры][,пауза_и_цифры]...
    - Запятая = пауза 1 сек (1000 мс) перед следующей группой цифр.
    - (мс) перед группой = пауза в миллисекундах, например (900)9 = 900 мс, затем отправить "9".
    - Примеры: "79001234567,9,0" -> пауза 1с, 9, пауза 1с, 0.
               "7900,(900)9,8" -> пауза 900 мс, 9, пауза 1с, 8.
    Возвращает (sip_number, dtmf_sequence или None). dtmf_sequence = [(pause_ms, digits), ...].
    """
    s = (number_str or '').strip()
    if not s:
        return ('', None)
    parts = s.split(',')
    sip_number = parts[0].strip()
    if len(parts) == 1:
        return (sip_number, None)
    dtmf_sequence = []
    for segment in parts[1:]:
        segment = segment.strip()
        if not segment:
            dtmf_sequence.append((1000, ''))  # только пауза 1 сек
            continue
        m = re.match(r'^\((\d+)\)\s*(.*)$', segment)
        if m:
            pause_ms = int(m.group(1))
            digits = m.group(2).strip()
        else:
            pause_ms = 1000
            digits = segment
        # Оставляем только допустимые DTMF-символы: 0-9 * # A-D a-d
        digits = ''.join(c for c in digits if c in '0123456789*#ABCDabcd')
        dtmf_sequence.append((pause_ms, digits))
    return (sip_number, dtmf_sequence if dtmf_sequence else None)
