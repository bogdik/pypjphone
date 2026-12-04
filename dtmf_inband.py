# -*- coding: utf-8 -*-
# Inband DTMF: заранее генерируем WAV всех кнопок, при нажатии проигрываем в исходящий поток звонка.
# Все вызовы pjsua2 — только в главном потоке (app.after).
import os
import math
import wave
import log

# DTMF частоты (Hz): низкая + высокая для каждой клавиши
_DTMF_FREQS = {
    '0': (941, 1336), '1': (697, 1209), '2': (697, 1336), '3': (697, 1477),
    '4': (770, 1209), '5': (770, 1336), '6': (770, 1477), '7': (852, 1209),
    '8': (852, 1336), '9': (852, 1477), '*': (941, 1209), '#': (941, 1477),
    'a': (697, 1633), 'b': (770, 1633), 'c': (852, 1633), 'd': (941, 1633),
}
_SAMPLE_RATE = 8000
_TONE_MS = 120       # длительность тона (мс) — чтобы на удалённой стороне успевали услышать
_GAP_MS = 60         # пауза между цифрами (мс)
_BYTES_PER_SAMPLE = 2  # 16 bit

_cached_wav_dir = None
_cached_wav_files = {}  # digit -> path
_wavs_prepared = False


def _get_dtmf_wav_dir():
    """Папка в каталоге проекта для WAV файлов DTMF."""
    global _cached_wav_dir
    if _cached_wav_dir is None:
        base = os.path.dirname(os.path.abspath(__file__))
        _cached_wav_dir = os.path.join(base, "dtmf_wav")
        if not os.path.isdir(_cached_wav_dir):
            os.makedirs(_cached_wav_dir)
    return _cached_wav_dir


def prepare_all_dtmf_wavs():
    """Заранее сгенерировать WAV для всех DTMF кнопок (0-9, *, #). Вызывать при первом использовании inband."""
    global _wavs_prepared
    if _wavs_prepared:
        return
    for d in '0123456789*#':
        _make_dtmf_wav(d)
    _wavs_prepared = True


def _make_dtmf_wav(digit):
    """Сгенерировать WAV файл с одним DTMF тоном (стандартный формат через wave — для pjmedia)."""
    digit = str(digit).lower()
    if digit not in _DTMF_FREQS:
        return None
    if digit in _cached_wav_files:
        return _cached_wav_files[digit]
    low, high = _DTMF_FREQS[digit]
    n_samples = int(_SAMPLE_RATE * _TONE_MS / 1000.0)
    vol = 0.3
    frames = []
    for i in range(n_samples):
        t = i / float(_SAMPLE_RATE)
        s = vol * (math.sin(2 * math.pi * low * t) + math.sin(2 * math.pi * high * t)) / 2.0
        s = max(-1.0, min(1.0, s))
        frames.append(int(s * 32767))
    import struct
    buf = struct.pack('<%dh' % len(frames), *frames)
    wav_path = os.path.join(_get_dtmf_wav_dir(), "dtmf_%s.wav" % digit.replace('*', 's').replace('#', 'h'))
    with wave.open(wav_path, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(_BYTES_PER_SAMPLE)
        w.setframerate(_SAMPLE_RATE)
        w.writeframes(buf)
    _cached_wav_files[digit] = wav_path
    return wav_path


def _get_call_audio_media(pj_call):
    """Получить AudioMedia звонка (исходящий поток в удалённую сторону). Используем call.media если есть, иначе getMedia + typecast."""
    try:
        if getattr(pj_call, 'media', None):
            return pj_call.media
    except Exception:
        log.swallowed()
    try:
        import pjsua2 as pj
        ci = pj_call.getInfo()
        n = ci.media.size() if hasattr(ci.media, 'size') else len(ci.media)
        for i in range(n):
            if getattr(ci.media[i], 'type', 0) == getattr(pj, 'PJMEDIA_TYPE_AUDIO', 0):
                med = pj_call.getMedia(i)
                if med and hasattr(pj.AudioMedia, 'typecastFromMedia'):
                    return pj.AudioMedia.typecastFromMedia(med)
                if med:
                    return med
    except Exception:
        log.swallowed()
    return None


def _get_playback_media(endpoint):
    """Получить AudioMedia динамика (для локального проигрывания тона)."""
    try:
        if endpoint and hasattr(endpoint, 'audDevManager'):
            mgr = endpoint.audDevManager()
            if mgr and hasattr(mgr, 'getPlaybackDevMedia'):
                return mgr.getPlaybackDevMedia()
    except Exception:
        log.swallowed()
    return None


def _inband_stop_and_next(app):
    """Остановить тон, отключить плеер, через GAP_MS — следующая цифра. Один плеер на одну цифру."""
    state = getattr(app, '_dtmf_inband_state', None)
    if not state:
        return
    try:
        pl = state.get('player')
        if pl:
            pl.stopTransmit(state['call_media'])
            if state.get('playback_media'):
                try:
                    pl.stopTransmit(state['playback_media'])
                except Exception:
                    log.swallowed()
    except Exception:
        log.swallowed()
    state['player'] = None
    state['idx'] += 1
    app.after(_GAP_MS, lambda: _inband_play_one(app))


def _inband_play_one(app):
    """Одна цифра: новый плеер, загружаем заранее сгенерированный WAV, пускаем в звонок и в динамик."""
    import pjsua2 as pj
    state = getattr(app, '_dtmf_inband_state', None)
    if not state or state['idx'] >= len(state['digits']):
        try:
            del app._dtmf_inband_state
        except Exception:
            log.swallowed()
        return
    d = state['digits'][state['idx']].lower()
    if d not in _DTMF_FREQS:
        state['idx'] += 1
        app.after(0, lambda: _inband_play_one(app))
        return
    wav_path = _cached_wav_files.get(d) or _make_dtmf_wav(d)
    if not wav_path or not os.path.isfile(wav_path):
        state['idx'] += 1
        app.after(0, lambda: _inband_play_one(app))
        return
    try:
        player = pj.AudioMediaPlayer()
        player.createPlayer(wav_path, 0)
        player.startTransmit(state['call_media'])
        if state.get('playback_media'):
            player.startTransmit(state['playback_media'])
        state['player'] = player
    except Exception:
        state['idx'] += 1
        app.after(0, lambda: _inband_play_one(app))
        return
    app.after(_TONE_MS, lambda: _inband_stop_and_next(app))


def _inband_start(app, pj_call, digits, endpoint=None):
    """Старт: заранее генерируем все WAV, получаем исходящий поток звонка (call.media), по одной цифре — свой плеер."""
    digits = str(digits).strip()
    if not digits:
        return
    prepare_all_dtmf_wavs()
    call_media = _get_call_audio_media(pj_call)
    if not call_media:
        return
    digits_list = [c for c in digits.lower() if c in _DTMF_FREQS]
    if not digits_list:
        return
    playback_media = _get_playback_media(endpoint) if endpoint else None
    app._dtmf_inband_state = {
        'digits': digits_list,
        'idx': 0,
        'player': None,
        'call_media': call_media,
        'playback_media': playback_media,
        'pj_call': pj_call,
    }
    _inband_play_one(app)


def send_inband_dtmf_async(app, pj_call, digits, endpoint=None):
    """
    Запланировать отправку inband DTMF в главном потоке (через app.after).
    Тон уходит в звонок и в динамик (локально). endpoint — для getPlaybackDevMedia().
    """
    if not app or not getattr(app, 'after', None):
        return
    app.after(0, lambda: _inband_start(app, pj_call, digits, endpoint))


# --- Локальный тон в динамик (для rfc2833/sip_info/auto, чтобы слышать нажатие) ---

def _play_local_stop_and_next(app):
    state = getattr(app, '_dtmf_local_state', None)
    if not state:
        return
    try:
        state['player'].stopTransmit(state['playback_media'])
    except Exception:
        log.swallowed()
    state['idx'] += 1
    app.after(_GAP_MS, lambda: _play_local_next(app))


def _play_local_next(app):
    state = getattr(app, '_dtmf_local_state', None)
    if not state or state['idx'] >= len(state['digits']):
        try:
            del app._dtmf_local_state
        except Exception:
            log.swallowed()
        return
    d = state['digits'][state['idx']].lower()
    if d not in _DTMF_FREQS:
        state['idx'] += 1
        app.after(0, lambda: _play_local_next(app))
        return
    wav_path = _make_dtmf_wav(d)
    if not wav_path or not os.path.isfile(wav_path):
        state['idx'] += 1
        app.after(0, lambda: _play_local_next(app))
        return
    try:
        state['player'].createPlayer(wav_path, 0)
        state['player'].startTransmit(state['playback_media'])
    except Exception:
        state['idx'] += 1
        app.after(0, lambda: _play_local_next(app))
        return
    app.after(_TONE_MS, lambda: _play_local_stop_and_next(app))


def play_local_dtmf_async(app, endpoint, digits):
    """Проиграть DTMF тоны в динамик (локально). Для обратной связи при rfc2833/sip_info/auto."""
    if not app or not getattr(app, 'after', None):
        return
    playback_media = _get_playback_media(endpoint)
    if not playback_media:
        return
    prepare_all_dtmf_wavs()
    digits = str(digits).strip()
    digits_list = [c for c in digits.lower() if c in _DTMF_FREQS]
    if not digits_list:
        return
    try:
        import pjsua2 as pj
        player = pj.AudioMediaPlayer()
    except Exception:
        return
    app._dtmf_local_state = {
        'digits': digits_list,
        'idx': 0,
        'player': player,
        'playback_media': playback_media,
    }
    app.after(0, lambda: _play_local_next(app))
