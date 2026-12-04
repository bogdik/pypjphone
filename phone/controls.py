# -*- coding: utf-8 -*-
"""Кнопки управления: DND, автоответ, запись, громкость/mute, конференция.

Миксин главного окна PhoneMain (application.py)."""

from tkinter import messagebox as msgbox
import pjsua2 as pj

from phone.compat import rest_api
from phone.utils import call_allows_reinvite
import log


class ControlsMixin:
            #print(self.activeCalls)

    def dnd(self, ev=None):
        acc = self._getSelectedAccount()
        if acc:
            if acc.cfg.dnd:
                acc.cfg.dnd = False
                self.saveConfig()
                if acc.cfg.presConfig.publishEnabled:
                    self._onAccContextMenu("Online")

            else:
                acc.cfg.dnd = True
                if acc.cfg.autoAnswer:
                    self.aansw()
                else:
                    self.saveConfig()
                if acc.cfg.presConfig.publishEnabled:
                    self._onAccContextMenu("Busy")
            if rest_api:
                rest_api.send_event(self, 'dnd_changed', account=acc.cfg.name, enabled=acc.cfg.dnd)
            # Обновить иконку с учётом режима (DND или Conf)
            self._updateConfButtonIcon()

    def aansw(self, ev=None):
        acc = self._getSelectedAccount()
        if acc:
            if acc.cfg.autoAnswer:
                acc.cfg.autoAnswer = False
                self.aanswBtn.config(image=self.aanswOffImg)
                self.saveConfig()
            else:
                acc.cfg.autoAnswer = True
                self.aanswBtn.config(image=self.aanswOnImg)
                if acc.cfg.dnd:
                    self.dnd()
                else:
                    self.saveConfig()
            if rest_api:
                rest_api.send_event(self, 'autoanswer_changed', account=acc.cfg.name, enabled=acc.cfg.autoAnswer)

    def toggleRecording(self, ev=None, silent=False):
        """Toggle recording. silent=True: do not show popup with filename (e.g. when stopping via API)."""
        call = self._changeAccLine(getActiveCall=True)
        if not call:
            if not silent:
                msgbox.showinfo(self.title(), 'No active call to record')
            return
        if call['call'].recording:
            # Stop recording
            if call['call'].stopRecording():
                if rest_api:
                    rest_api.send_event(self, "recording_stopped",
                        number=call.get('number', ''),
                        file=getattr(call['call'], 'recordingFile', ''))
                if self._recOffImg:
                    self.recordBtn.config(image=self._recOffImg)
                else:
                    self.recordBtn.config(bg='SystemButtonFace', fg='black')
                if not silent:
                    msgbox.showinfo('Recording', f"Recording saved to:\n{call['call'].recordingFile}")
        else:
            # Start recording
            number = call.get('number', 'unknown')
            if call['call'].startRecording(number):
                if rest_api:
                    rest_api.send_event(self, "recording_started", number=number)
                if self._recOnImg:
                    self.recordBtn.config(image=self._recOnImg)
                else:
                    self.recordBtn.config(bg='red', fg='white')
            else:
                if not silent:
                    msgbox.showerror('Recording', 'Failed to start recording')

    def changePlayMute(self, ev=None):
        call=self._changeAccLine(getActiveCall=True)
        if call:
            if not call['txMute']:
                self.play.config(image=self.playOffImg)
                call['txMute'] = True
                call['call'].media.adjustTxLevel(0)
            else:
                self.play.config(image=self.playOnImg)
                call['txMute'] = False
                self.changeVolumePlay()

    def changeCaptureMute(self, ev=None):
        call=self._changeAccLine(getActiveCall=True)
        if call:
            if not call['rxMute']:
                self.capture.config(image=self.captureOffImg)
                call['rxMute'] = True
                call['call'].media.adjustRxLevel(0)
            else:
                self.capture.config(image=self.captureOnImg)
                call['rxMute'] = False
                self.changeVolumeCapture()

    def changeVolumePlay(self, ev=None):
        call = self._changeAccLine(getActiveCall=True)
        if call:
            if call['txMute'] and self.sliderPlay.get():
                self.play.config(image=self.playOnImg)
                call['txMute'] = False
            if self.sliderPlay.get() == 0:
                self.play.config(image=self.playOffImg)
                call['txMute'] = True
            try:
                call['call'].media.adjustTxLevel(round(self.sliderPlay.get()/100, 1))
                call['txVolume'] = self.sliderPlay.get()
            except Exception as e:
                call['call'].media.adjustTxLevel(100)
                self.sliderPlay.set(100)
                self.play.config(image=self.playOnImg)
                call['txMute'] = False

    def changeVolumeCapture(self, ev=None):
        call = self._changeAccLine(getActiveCall=True)
        if call:
            if call['rxMute'] and self.sliderCapture.get():
                self.capture.config(image=self.captureOnImg)
                call['rxMute'] = False
            if self.sliderCapture.get() == 0:
                self.capture.config(image=self.captureOffImg)
                call['rxMute'] = True
            try:
                call['call'].media.adjustRxLevel(round(self.sliderCapture.get()/100, 1))
                call['rxVolume'] = self.sliderCapture.get()
            except Exception as e:
                call['call'].media.adjustRxLevel(100)
                self.sliderCapture.set(100)
                self.capture.config(image=self.captureOnImg)
                call['rxMute'] = False

    def _onToggleMic(self, ev=None):
        """F2: toggle microphone (tx mute) for active call."""
        self.changePlayMute()

    def _onDndOrConf(self):
        """Без активного звонка — обычный DND, при активном звонке — локальная конференция для аккаунта."""
        call = self._getActiveCall()
        if not call or not call.get('call'):
            # Нет активного звонка — ведём себя как исходный dnd()
            res = self.dnd()
            self._updateConfButtonIcon()
            return res
        # Есть активный звонок: включаем/выключаем конференцию для аккаунта
        acc_name = None
        try:
            parts = (self.activeNow or '').split('^')
            if len(parts) == 2:
                acc_name = parts[0]
        except Exception:
            acc_name = None
        if not acc_name:
            return
        # Кнопка Conf всегда «собирает» текущие звонки в конференцию (без ручного OFF).
        # Выход из конференции теперь только авто, когда звонков < 2 (см. CallsMixin.watchCallsOnce).
        self._conf_accounts.add(acc_name)
        acc_calls = self.activeCalls.get(acc_name, {}) if getattr(self, 'activeCalls', None) else {}
        for cid, info in list(acc_calls.items()):
            if info.get('type') != 'Conf':
                if 'orig_type' not in info:
                    info['orig_type'] = info.get('type')
                info['type'] = 'Conf'
                for acc_item in self.tv.get_children():
                    if self.tv.item(acc_item, 'text') == acc_name:
                        for line in self.tv.get_children(acc_item):
                            if self.tv.item(line, 'text') == f"{acc_name}^{cid}":
                                vals = list(self.tv.item(line, 'values'))
                                if vals:
                                    vals[0] = 'Conf'
                                    self.tv.item(line, values=vals)
                                break
        try:
            self.apiConference(acc_name)
        except Exception:
            log.swallowed()
        self._updateConfButtonIcon()

    def _getCallAudioMedia(self, pj_call):
        """Получить AudioMedia звонка для конференции: через getInfo/getMedia (как в доке PJSIP)."""
        try:
            ci = pj_call.getInfo()
            for i in range(ci.media.size()):
                if ci.media[i].type == pj.PJMEDIA_TYPE_AUDIO and \
                        (ci.media[i].status == pj.PJSUA_CALL_MEDIA_ACTIVE or ci.media[i].status == pj.PJSUA_CALL_MEDIA_REMOTE_HOLD):
                    med = pj_call.getMedia(i)
                    if med:
                        return pj.AudioMedia.typecastFromMedia(med)
        except Exception:
            log.swallowed()
        return getattr(pj_call, 'media', None)

    def _getActiveCallsForAccount(self, account_name=None):
        """Return list of pj.Call objects for active calls of given account (or current active account)."""
        if not getattr(self, 'activeCalls', None):
            return []
        acc_name = (account_name or '').strip()
        if not acc_name:
            active_now = getattr(self, 'activeNow', '') or ''
            if '^' in active_now:
                acc_name = active_now.split('^', 1)[0]
        if not acc_name:
            return []
        calls = []
        acc_calls = self.activeCalls.get(acc_name, {})
        for _cid, cinfo in list(acc_calls.items()):
            pj_call = cinfo.get('call')
            if not pj_call:
                continue
            try:
                if not pj_call.isActive():
                    continue
            except Exception:
                continue
            # Если звонок на HOLD — снимаем HOLD для конференции только когда звонок в CONFIRMED
            if call_allows_reinvite(pj_call) and (getattr(pj_call, 'onhold', False) or cinfo.get('state') == 'OnHold'):
                try:
                    call_prm = pj.CallOpParam(True)
                    call_prm.opt.flag = pj.PJSUA_CALL_UNHOLD
                    pj_call.reinvite(call_prm)
                    cinfo['state'] = 'Active'
                    pj_call.onhold = False
                except Exception:
                    log.swallowed()
            media = self._getCallAudioMedia(pj_call)
            if not media:
                continue
            calls.append(pj_call)
        return calls

    def _breakConferenceForAccount(self, account_name=None):
        """Отключить мост между звонками (используется при выходе из конференции)."""
        try:
            calls = self._getActiveCallsForAccount(account_name)
            if len(calls) < 2:
                return
            for i in range(len(calls)):
                m1 = self._getCallAudioMedia(calls[i])
                if not m1:
                    continue
                for j in range(i + 1, len(calls)):
                    m2 = self._getCallAudioMedia(calls[j])
                    if not m2 or m1 is m2:
                        continue
                    try:
                        m1.stopTransmit(m2)
                    except Exception:
                        log.swallowed()
                    try:
                        m2.stopTransmit(m1)
                    except Exception:
                        log.swallowed()
        except Exception:
            log.swallowed()

    def _updateConfButtonIcon(self):
        """Обновить иконку левой нижней кнопки:
        - нет активного звонка → обычный DND (dndOff/dndOn)
        - есть активный звонок → всегда иконка конференции (conf.png / conf_on.png)
        """
        if not getattr(self, 'dndBtn', None):
            return
        acc = self._getSelectedAccount()
        call = self._getActiveCall()
        has_call = bool(call)
        acc_name = None
        if call and call.get('call') and getattr(call['call'], 'acc', None):
            try:
                acc_name = call['call'].acc.cfg.name
            except Exception:
                acc_name = None
        elif acc:
            acc_name = acc.cfg.name
        in_conf = bool(acc_name and getattr(self, '_conf_accounts', None) and acc_name in self._conf_accounts)

        if has_call:
            # Во время активного звонка левая кнопка всегда показывает Conf:
            # серые люди — режим ещё не включён, жёлтые — конференция активна.
            if in_conf:
                img = getattr(self, 'confOnImg', None) or getattr(self, 'confOffImg', None) or self.dndOffImg
            else:
                img = getattr(self, 'confOffImg', None) or self.dndOffImg
            self.dndBtn.config(image=img)
        else:
            # Нет активного звонка — обычный DND‑индикатор аккаунта
            if acc and getattr(acc.cfg, 'dnd', False):
                self.dndBtn.config(image=self.dndOnImg)
            else:
                self.dndBtn.config(image=self.dndOffImg)

    def _onConference(self):
        """UI handler: create local conference for current account's active calls."""
        self.apiConference(None)
