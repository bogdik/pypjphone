# -*- coding: utf-8 -*-
"""REST API: звонки, медиа, видео, очередь команд главного потока.

Миксин главного окна PhoneMain (application.py)."""

from tinydb import Query
from tinydb import TinyDB
from tkinter import messagebox as msgbox
import pjsua2 as pj

from phone.utils import call_allows_reinvite
import log
import paths


class ApiCallsMixin:
    def _processApiQueue(self):
        """Run commands from REST API queue (called from main thread)."""
        if not getattr(self, '_api_queue', None):
            return
        try:
            import queue
            while True:
                item = self._api_queue.get_nowait()
                fn, args, event, result_holder = item
                try:
                    result_holder['result'] = fn(*args)
                except Exception as e:
                    result_holder['error'] = str(e)
                event.set()
        except queue.Empty:
            pass
        except Exception:
            log.swallowed()

    def apiGetStatus(self):
        """Return status dict for REST API (call from main thread)."""
        accs = []
        for acc in self.accList:
            reg = 'unknown'
            try:
                if acc.isValid():
                    ai = acc.getInfo()
                    reg = 'registered' if getattr(ai, 'regIsActive', False) else 'unregistered'
            except Exception:
                log.swallowed()
            accs.append({
                'name': acc.cfg.name,
                'uri': getattr(acc.cfg, 'idUri', ''),
                'dnd': getattr(acc.cfg, 'dnd', False),
                'auto_answer': getattr(acc.cfg, 'autoAnswer', False),
                'registration': reg
            })
        calls = []
        for keyAcc, accs_calls in list(getattr(self, 'activeCalls', {}).items()):
            for key, c in list(accs_calls.items()):
                try:
                    calls.append({
                        'account': keyAcc, 'call_id': key,
                        'number': c.get('number', ''), 'state': c.get('state', ''),
                        'recording': getattr(c.get('call'), 'recording', False)
                    })
                except Exception:
                    log.swallowed()
        incoming = []
        if getattr(self, 'incomingNeed', None):
            for inc in self.incomingNeed:
                try:
                    n = inc.get('dialog') and getattr(inc['dialog'], 'number', '') or ''
                    incoming.append({'number': n})
                except Exception:
                    log.swallowed()
        dial_state = 'idle'
        if getattr(self, 'dial', None) and self.dial['bg'] == 'red':
            dial_state = 'in_call'
        selected_acc = None
        try:
            cur = self._getSelectedAccount()
            if cur:
                selected_acc = cur.cfg.name
        except Exception:
            log.swallowed()
        mute_mic = False
        mute_speaker = False
        call = self._getActiveCall()
        if call:
            mute_mic = bool(call.get('rxMute', False))   # mic = capture (rx)
            mute_speaker = bool(call.get('txMute', False))  # speaker = play (tx)
        return {
            'accounts': accs, 'calls': calls, 'incoming': incoming, 'dial_state': dial_state,
            'selected_account': selected_acc, 'mute': mute_mic, 'mute_mic': mute_mic, 'mute_speaker': mute_speaker
        }

    def apiMakeCall(self, account_name, number):
        """Select account and make call (call from main thread)."""
        try:
            for acc_item in self.tv.get_children(''):
                if self.tv.item(acc_item, 'text') == account_name:
                    self.tv.selection_set(acc_item)
                    self._changeAccLine(force=True)
                    break
            self.c.set(number)
            self.makeCall(forced=True)
            return True
        except Exception:
            return False

    def apiHangup(self):
        try:
            self.hangupCall()
            return True
        except Exception:
            return False

    def apiAnswer(self):
        try:
            if self.incomingNeed and len(self.incomingNeed) > 0:
                d = self.incomingNeed[0].get('dialog')
                if d and hasattr(d, 'onOk'):
                    d.onOk()
                    return True
            return False
        except Exception:
            return False

    def apiReject(self):
        """Reject first incoming call (Decline). Call from main thread."""
        if not getattr(self, 'incomingNeed', None) or len(self.incomingNeed) == 0:
            return False
        d = self.incomingNeed[0].get('dialog')
        if d and hasattr(d, 'onCancel'):
            try:
                d.onCancel()
                return True
            except Exception:
                log.swallowed()
        return False

    def apiHold(self, hold):
        """Set hold state for current call. hold=True to hold, False to unhold. Call from main thread."""
        call = self._getActiveCall()
        if not call or not call_allows_reinvite(call['call']):
            return False
        try:
            if bool(hold):
                if not getattr(call['call'], 'onhold', False):
                    call['call'].setHold(pj.CallOpParam(True))
                    call['state'] = 'OnHold'
                    call['call'].onhold = True
                    if getattr(self, 'clean', None):
                        self.clean.config(image=self.unholdImg)
            else:
                if getattr(call['call'], 'onhold', False):
                    call_prm = pj.CallOpParam(True)
                    call_prm.opt.flag = pj.PJSUA_CALL_UNHOLD
                    call['call'].reinvite(call_prm)
                    call['state'] = 'Active'
                    call['call'].onhold = False
                    if getattr(self, 'clean', None):
                        self.clean.config(image=self.holdImg)
            return True
        except Exception:
            return False

    def apiRedial(self, account_name=None):
        """Redial last outgoing call number. Returns True if call was made."""
        try:
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    q = Query()
                    res = dbcalls.search(q.type == 'Outgoing')
                if not res:
                    return False
                # Get last outgoing call number
                last_call = list(reversed(res))[0]
                number = last_call.get('number', '')
                if not number:
                    return False
                # Use provided account or selected account
                if account_name:
                    acc = self._findAccountByName(account_name)
                else:
                    acc = self._getSelectedAccount()
                if not acc:
                    return False
                acc.onOutgoingCall(number)
                return True
        except Exception as e:
            log.debug_print('apiRedial error: %s' % e)
            return False

    def apiTransfer(self, number):
        """Blind transfer current call to number. Call from main thread."""
        call = self._getActiveCall()
        if not call or not number:
            return False
        try:
            acc = call['call'].acc
            if not acc:
                return False
            added = ';transport=TLS' if getattr(acc.cfg, 'transport', '') == 'TLS' else ''
            uri = 'sip:%s@%s:%s%s' % (number.strip(), acc.cfg.regServer, acc.cfg.regPort, added)
            cparam = pj.CallOpParam(True)
            cparam.statusCode = pj.PJSIP_SC_DECLINE
            call['call'].xfer(uri, cparam)
            cparam.statusCode = pj.PJSIP_SC_OK
            call['call'].hangup(cparam)
            return True
        except Exception:
            return False

    def apiSendDtmf(self, digits):
        """Send DTMF digits to current call. Call from main thread."""
        if not digits:
            return False
        call = self._getActiveCall()
        if not call:
            return False
        try:
            self._sendDtmfForCall(call['call'], digits, acc=getattr(call['call'], 'acc', None))
            return True
        except Exception:
            return False

    def apiConference(self, account_name=None):
        """Join all active calls of the account into a local audio conference. Call from main thread."""
        try:
            calls = self._getActiveCallsForAccount(account_name)
            if len(calls) < 2:
                return False

            # Соединяем аудио‑медиа каждого звонка со всеми остальными (двунаправленно)
            for i in range(len(calls)):
                m1 = self._getCallAudioMedia(calls[i])
                if not m1:
                    continue
                for j in range(i + 1, len(calls)):
                    m2 = self._getCallAudioMedia(calls[j])
                    if not m2 or m1 is m2:
                        continue
                    try:
                        m1.startTransmit(m2)
                    except Exception:
                        log.swallowed()
                    try:
                        m2.startTransmit(m1)
                    except Exception:
                        log.swallowed()
            return True
        except Exception:
            return False

    def apiToggleMute(self):
        try:
            self.changeCaptureMute()  # mic = capture (rx)
            return True
        except Exception:
            return False

    def apiSetMute(self, muted):
        """Set microphone (rx/capture) mute state for current call. muted=True to mute, False to unmute. Call from main thread."""
        call = self._getActiveCall()
        if not call:
            return False
        try:
            muted = bool(muted)
            if muted and not call.get('rxMute'):
                call['rxMute'] = True
                call['call'].media.adjustRxLevel(0)
                if getattr(self, 'capture', None):
                    self.capture.config(image=self.captureOffImg)
            elif not muted and call.get('rxMute'):
                call['rxMute'] = False
                self.changeVolumeCapture()
                if getattr(self, 'capture', None):
                    self.capture.config(image=self.captureOnImg)
            return True
        except Exception:
            return False

    def apiGetMute(self):
        """Return current microphone (rx/capture) mute state. True when in call and mic muted."""
        call = self._getActiveCall()
        if not call:
            return False
        return bool(call.get('rxMute', False))

    def apiSetSpeakerMute(self, muted):
        """Set speakers (tx/play) mute state for current call. muted=True to mute, False to unmute. Call from main thread."""
        call = self._getActiveCall()
        if not call:
            return False
        try:
            muted = bool(muted)
            if muted and not call.get('txMute'):
                call['txMute'] = True
                call['call'].media.adjustTxLevel(0)
                if getattr(self, 'play', None):
                    self.play.config(image=self.playOffImg)
            elif not muted and call.get('txMute'):
                call['txMute'] = False
                self.changeVolumePlay()
                if getattr(self, 'play', None):
                    self.play.config(image=self.playOnImg)
            return True
        except Exception:
            return False

    def apiGetSpeakerMute(self):
        """Return current speakers (tx/play) mute state. True when in call and speakers muted."""
        call = self._getActiveCall()
        if not call:
            return False
        return bool(call.get('txMute', False))

    def apiToggleRecord(self):
        try:
            self.toggleRecording(silent=True)
            return True
        except Exception:
            return False

    def apiGetRecordStatus(self):
        """Return current recording status. Returns dict with 'recording' (bool) and optionally 'file' (str)."""
        call = self._getActiveCall()
        if not call:
            return {'recording': False}
        call_obj = call.get('call')
        if not call_obj:
            return {'recording': False}
        recording = bool(getattr(call_obj, 'recording', False))
        result = {'recording': recording}
        if recording:
            recording_file = getattr(call_obj, 'recordingFile', None)
            if recording_file:
                result['file'] = recording_file
        return result

    def apiGetVolume(self):
        """Get current volume levels. Returns dict with 'playback' and 'capture' (0-100)."""
        call = self._getActiveCall()
        if not call:
            return {'playback': 100, 'capture': 100}
        return {
            'playback': call.get('txVolume', 100),
            'capture': call.get('rxVolume', 100)
        }

    def apiSetVolume(self, playback=None, capture=None):
        """Set volume levels. playback and capture: 0-100. Returns True on success."""
        call = self._getActiveCall()
        if not call:
            return False
        try:
            if playback is not None:
                playback = max(0, min(100, int(playback)))
                call['call'].media.adjustTxLevel(round(playback / 100, 1))
                call['txVolume'] = playback
                if playback == 0:
                    call['txMute'] = True
                else:
                    call['txMute'] = False
            if capture is not None:
                capture = max(0, min(100, int(capture)))
                call['call'].media.adjustRxLevel(round(capture / 100, 1))
                call['rxVolume'] = capture
                if capture == 0:
                    call['rxMute'] = True
                else:
                    call['rxMute'] = False
            return True
        except Exception as e:
            log.debug_print('apiSetVolume error: %s' % e)
            return False

    def apiSetVideo(self, enabled):
        """Enable/disable video for active call. Returns True on success."""
        call = self._getActiveCall()
        if not call:
            return False
        if enabled and not self._hasVideoDevice():
            msgbox.showinfo(self.title(), 'Video device not found')
            return False
        try:
            call_obj = call.get('call')
            if not call_obj or not getattr(call_obj, 'videoWindow', None):
                return False
            # При включении создаём/показываем наше окно и привязываем к нему pj.VideoWindow.
            # При выключении просто скрываем окно (вызов остаётся аудио).
            if enabled:
                self._attachCallVideoWindow(call_obj, show=True)
            else:
                self._detachCallVideoWindow(call_obj, destroy=False)
            return True
        except Exception as e:
            log.debug_print('apiSetVideo error: %s' % e)
            return False

    def apiGetVideo(self):
        """Get video status for active call. Returns dict with 'enabled' (bool)."""
        call = self._getActiveCall()
        if not call:
            return {'enabled': False}
        try:
            call_obj = call.get('call')
            if not call_obj or not getattr(call_obj, 'videoWindow', None):
                return {'enabled': False}
            vw = call_obj.videoWindow
            enabled = False
            if vw:
                try:
                    info = vw.getInfo()
                    enabled = bool(info.show)
                except Exception:
                    # Если getInfo() недоступен, считаем, что видео активно при наличии окна
                    enabled = True
            # Дополнительно учитываем состояние нашего Tk‑окна под видео
            if hasattr(self, '_video_windows'):
                key = self._getVideoWindowKey(call_obj)
                data = self._video_windows.get(key)
                top = data.get('toplevel') if data else None
                try:
                    if top and bool(top.winfo_exists()) and top.state() == 'withdrawn':
                        enabled = False
                except Exception:
                    log.swallowed()
            return {'enabled': enabled}
        except Exception as e:
            log.debug_print('apiGetVideo error: %s' % e)
            return {'enabled': False}

    def apiGetCallInfo(self, account_name=None, call_id=None):
        """Get detailed call information. If account/call_id not provided, returns info for active call."""
        try:
            if account_name and call_id is not None:
                # Find call by account and call_id
                call = self.activeCalls.get(account_name, {}).get(int(call_id))
                if not call:
                    return None
                # Extract account from activeCalls key
                acc_name = account_name
                cid = int(call_id)
            else:
                # Get active call
                call = self._getActiveCall()
                if not call:
                    return None
                # Extract account and call_id from activeNow
                if getattr(self, 'activeNow', None):
                    parts = self.activeNow.split("^")
                    if len(parts) == 2:
                        acc_name = parts[0]
                        cid = int(parts[1])
                    else:
                        acc_name = ''
                        cid = 0
                else:
                    acc_name = ''
                    cid = 0
            call_obj = call.get('call')
            if not call_obj:
                return None
            info = {
                'account': acc_name,
                'call_id': cid,
                'number': call.get('number', ''),
                'state': call.get('state', ''),
                'codec': getattr(call_obj, 'lastCodec', ''),
                'codec_rate': getattr(call_obj, 'lastCodecRate', 0),
                'connected': getattr(call_obj, 'connected', False),
                'onhold': getattr(call_obj, 'onhold', False),
                'recording': getattr(call_obj, 'recording', False),
                'rxMute': call.get('rxMute', False),
                'txMute': call.get('txMute', False),
                'rxVolume': call.get('rxVolume', 100),
                'txVolume': call.get('txVolume', 100),
            }
            # Try to get call duration
            try:
                if call_obj.isActive():
                    ci = call_obj.getInfo()
                    if ci.connectDuration.sec > 0:
                        info['duration'] = ci.connectDuration.sec
            except Exception:
                log.swallowed()
            return info
        except Exception as e:
            log.debug_print('apiGetCallInfo error: %s' % e)
            return None
