# -*- coding: utf-8 -*-
"""Звонки: набор, линии звонков в дереве аккаунтов, DTMF, отслеживание состояния.

Миксин главного окна PhoneMain (application.py)."""

import datetime
import os
import time

from tinydb import TinyDB
from tkinter import messagebox as msgbox
import pjsua2 as pj
import tkinter as tk

from phone.compat import dtmf_inband
from phone.compat import rest_api
from phone.utils import call_allows_reinvite
from phone.utils import parse_number_and_dtmf
import account
import endpoint
import log
import paths


class CallsMixin:
    # Период проверки состояния звонков, мс
    CALL_WATCH_INTERVAL_MS = 100

    def startCallWatcher(self):
        """Запустить слежение за звонками по таймеру Tk в главном потоке.

        Раньше это был отдельный поток: он трогал виджеты Tk и объекты pjsua2 не из главного
        потока, а при любом исключении молча умирал до перезапуска программы.
        """
        self._lastCallWatch = time.monotonic()
        self.after(self.CALL_WATCH_INTERVAL_MS, self._callWatcherTick)

    def _callWatcherTick(self):
        if self.quitting:
            return
        now = time.monotonic()
        elapsed = now - getattr(self, '_lastCallWatch', now)
        self._lastCallWatch = now
        self.watchCallsOnce(elapsed)
        self.after(self.CALL_WATCH_INTERVAL_MS, self._callWatcherTick)

    def watchCallsOnce(self, elapsed):
        """Один проход по активным звонкам: завершённые — в историю и из UI, активные — обновить статус."""
        if not self.activeCalls:
            return
        for keyAcc, accs in list(self.activeCalls.items()):
            for key, call in list(accs.items()):
                try:
                    self._watchOneCall(keyAcc, key, call, elapsed)
                except Exception:
                    # Полный трейсбек — один раз на звонок, дальше (10 раз в секунду) — с ограничением частоты
                    if not call.get('_watchFailed'):
                        call['_watchFailed'] = True
                        log.exception('call watcher failed for %s^%s' % (keyAcc, key))
                    else:
                        log.swallowed()

    def _watchOneCall(self, keyAcc, key, call, elapsed):
        try:
            is_active = call['call'].isActive()
        except Exception:
            is_active = False
        if not is_active:
            # Сразу планируем убрать строку в UI по (keyAcc, key) — пока они есть из цикла
            reason = getattr(call['call'], 'lastReason', '') or ''
            # id первого звонка в pjsua = 0, а _deleteCallLine считает 0 недействительным
            # и ищет линию по номеру — поэтому передаём номер (caller_id).
            number = call.get('number')
            self.after(0, lambda kA=keyAcc, k=key, r=reason, n=number: self._removeCallLineUi(kA, k, r, caller_id=n))
            # Запись могла быть уже удалена в watchLevel — тогда только линия уйдёт выше
            if keyAcc not in self.activeCalls or key not in self.activeCalls[keyAcc]:
                return
            # Stop recording before removing call (callback may not run in time)
            if getattr(call['call'], 'recording', False):
                try:
                    call['call'].stopRecording()
                except Exception:
                    log.swallowed()
            toDb = self.activeCalls[keyAcc][key]
            if rest_api:
                rest_api.send_event(self, "call_ended",
                    number=toDb.get('number', ''),
                    direction=toDb.get('type', ''),
                    reason=getattr(call['call'], 'lastReason', ''),
                    duration=toDb.get('calltime', 0),
                    account=keyAcc)
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    dbcalls.insert({'type': toDb['type'], 'timestart': toDb['timestart'], 'calltime': toDb['calltime'],'Reason': call['call'].lastReason, 'number': toDb['number']})
            try:
                self.cb_refresh()
            except Exception:
                log.swallowed()
            # Убрать из incomingNeed, если звонок не дождались (завершился на той стороне)
            if getattr(self, 'incomingNeed', None):
                self.incomingNeed[:] = [inc for inc in self.incomingNeed if inc.get('call') != call['call']]
            self.activeCalls.get(keyAcc, {}).pop(key, None)
            if not self.activeCalls.get(keyAcc):
                self.activeCalls.pop(keyAcc, None)
            # Управление Conf-режимом:
            remaining = self.activeCalls.get(keyAcc, {})
            if not remaining:
                # Совсем нет звонков — очищаем аккаунт и Conf-режим
                self.activeCalls.pop(keyAcc, None)
                if getattr(self, '_conf_accounts', None) and keyAcc in self._conf_accounts:
                    self._conf_accounts.discard(keyAcc)
                    self._updateConfButtonIcon()
            elif getattr(self, '_conf_accounts', None) and keyAcc in self._conf_accounts and len(remaining) < 2:
                # Остался только один звонок — считаем конференцию завершённой для аккаунта
                self._conf_accounts.discard(keyAcc)
                # Восстанавливаем типы и Vector (UI‑часть оставляем, разрыв аудио‑моста больше не трогаем из фонового потока)
                for cid, info in list(remaining.items()):
                    if info.get('type') == 'Conf' and info.get('orig_type'):
                        info['type'] = info['orig_type']
                        info.pop('orig_type', None)
                        vec = 'In' if info['type'] == 'Incoming' else 'Out'
                        for acc in self.tv.get_children():
                            if self.tv.item(acc, 'text') == keyAcc:
                                for line in self.tv.get_children(acc):
                                    if self.tv.item(line, 'text') == f"{keyAcc}^{cid}":
                                        vals = list(self.tv.item(line, 'values'))
                                        if vals:
                                            vals[0] = vec
                                            self.tv.item(line, values=vals)
                                        break
                # Аудио‑мост между звонками при завершении одного из них pjsua сам корректно деинициализирует,
                # поэтому явный _breakConferenceForAccount() из фонового потока больше не вызываем.
                self._updateConfButtonIcon()
        else:
            # Реальное прошедшее время, а не +0.1 за проход (иначе время звонка уплывает)
            self.activeCalls[keyAcc][key]['calltime'] = call['calltime'] + elapsed
            if self.activeCalls[keyAcc][key]['state'] == 'Progress' and call['call'].active == True:
                self.rdel.state(["!disabled"])
                self.activeCalls[keyAcc][key]['state'] = 'Active'
            elif self.activeCalls[keyAcc][key]['state'] == 'Progress' and not call['call'].active == True:
                self.stscall["fg"] = "orange"
                self.stscall["text"] = "Dialing: "+self.activeCalls[keyAcc][key]['number']
                self.rdel.state(["disabled"])
            else:
                if not self.dial['bg'] == 'green':
                    tm = int(self.activeCalls[keyAcc][key]['calltime'])
                    conversion = datetime.timedelta(seconds=tm)
                    taster = str(conversion)
                    if tm < 36000:
                        taster = "0"+str(conversion)
                    self.stscall["fg"] = "green"
                    codec = ""
                    if call['call'].lastCodec:
                        codec = "("+call['call'].lastCodec+") "
                    self.stscall["text"] = codec+"Active call: "+self.activeCalls[keyAcc][key]['number']+" " +taster
                else:
                    self.stscall["text"] = ""

    def _onChangeDial(self, ev=None):
        if not self.c.get():
            if self.dial['bg'] != 'red':
                self.rdel.config(image=self.redial)
                self.rdButt = True
        else:
            self.rdel.config(image=self.back)
            self.rdButt = False

    def _onAnswerIncoming(self, ev=None):
        """F1: accept incoming call if dialog is shown."""
        if self.incomingNeed and len(self.incomingNeed) > 0:
            d = self.incomingNeed[0].get('dialog')
            if d and hasattr(d, 'onOk'):
                try:
                    d.onOk()
                except Exception:
                    log.swallowed()

    def hangupCall(self, ev=None):
        if self.tab_control.index(self.tab_control.select()) == 0:
            if self.dial['bg'] == 'red':
                self.press(self.dial['text'], self.dial)

    def makeCall(self, ev=None, forced=False, with_video=False):
        if self.c.get() and (self.tab_control.index(self.tab_control.select()) == 0 or forced):
            raw = self.c.get()
            sip_number, dtmf_after_connect = parse_number_and_dtmf(raw)
            self.c.set("")
            if not sip_number:
                return
            acc = self._getSelectedAccount()
            if not acc:
                msgbox.showinfo(self.title(), 'Select an account first')
                return
            self._lastSelectedAccountName = (acc.cfg.name or '').strip()
            acc.onOutgoingCall(sip_number, dtmf_after_connect=dtmf_after_connect, with_video=with_video)
            self.rdel.config(image=self.transfer)
            self.clean.config(image=self.holdImg)

    def _selectAccount(self, acc_name):
        """Выбрать аккаунт в дереве по имени (после завершения звонка — вернуться на последний активный)."""
        name = (acc_name or '').strip()
        if name:
            acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == name), None)
            if acc_obj and self.tv.exists(str(acc_obj.randId)):
                self.tv.selection_set((str(acc_obj.randId),))
                self._changeAccLine(force=True)
                return
        roots = self.tv.get_children('')
        if roots:
            self.tv.selection_set(roots[0])
            self._changeAccLine(force=True)

    def selectCallLine(self, acc_name, call_id):
        """Сделать активной линию звонка в списке (аккаунт acc_name, call_id)."""
        try:
            acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == (acc_name or '').strip()), None)
            if not acc_obj:
                return
            acc_iid = str(acc_obj.randId)
            if not self.tv.exists(acc_iid):
                return
            self.tv.item(acc_iid, open=True)
            line_text = str(acc_name) + '^' + str(call_id)
            for line in self.tv.get_children(acc_iid):
                if self.tv.item(line, 'text') == line_text:
                    self.tv.selection_set((line,))
                    self.tv.see(line)
                    self.tv.focus_set()
                    self.activeNow = line_text
                    self._changeAccLine(force=True)
                    self.aanswBtn.state(["disabled"])
                    return
        except Exception:
            log.swallowed()

    def _deleteCallLine(self, keyAcc, call_id=None, caller_id=None):
        """Удалить линию: по (keyAcc, call_id) если call_id валиден; при DISCONNECTED call_id=0 — по (keyAcc, caller_id), ищем линию где values = (In/Out, caller_id)."""
        def clear_selection_if_needed(deleted_iid):
            if self.activeNow == deleted_iid:
                self.activeNow = ""
                # Вернуть фокус на последний активный аккаунт, иначе keyAcc, иначе первый в дереве
                target_name = (getattr(self, '_lastSelectedAccountName', '') or '').strip()
                if not target_name:
                    target_name = (str(keyAcc) or '').strip()
                chosen = False
                if target_name:
                    acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == target_name), None)
                    if acc_obj and self.tv.exists(str(acc_obj.randId)):
                        self.tv.selection_set((str(acc_obj.randId),))
                        chosen = True
                if not chosen:
                    roots = self.tv.get_children('')
                    if roots:
                        self.tv.selection_set(roots[0])
                self._changeAccLine(force=True)

        try:
            key_acc = (str(keyAcc) or '').strip()
            if not key_acc:
                return False
            # 1) По call_id (iid = acc^call_id), если есть и не 0
            if call_id is not None and call_id != 0:
                line_iid = str(key_acc) + '^' + str(call_id)
                if self.tv.exists(line_iid):
                    self.tv.delete(line_iid)
                    clear_selection_if_needed(line_iid)
                    return True
                for acc_iid in self.tv.get_children(''):
                    if (self.tv.item(acc_iid, 'text') or '').strip() != key_acc:
                        continue
                    for line in list(self.tv.get_children(acc_iid)):
                        if str(line) == line_iid or (self.tv.item(line, 'text') or '') == line_iid:
                            self.tv.delete(line)
                            clear_selection_if_needed(line)
                            return True
                        parts = (str(line) if '^' in str(line) else (self.tv.item(line, 'text') or '')).split('^', 1)
                        if len(parts) == 2 and (parts[0] or '').strip() == key_acc:
                            rid = parts[1]
                            if rid == str(call_id) or (str(rid).isdigit() and str(call_id).isdigit() and int(rid) == int(call_id)):
                                self.tv.delete(line)
                                clear_selection_if_needed(line)
                                return True
                    break
            # 2) По caller_id (при call_id=0 в DISCONNECTED): ищем линию с номером caller_id под аккаунтом key_acc
            if caller_id is not None and caller_id is not False and str(caller_id).strip():
                caller_str = str(caller_id).strip()
                acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == key_acc), None)
                if acc_obj:
                    acc_iid = str(acc_obj.randId)
                    if self.tv.exists(acc_iid):
                        for line in list(self.tv.get_children(acc_iid)):
                            vals = self.tv.item(line, 'values')
                            if isinstance(vals, (list, tuple)) and len(vals) >= 2 and str(vals[1]).strip() == caller_str:
                                self.tv.delete(line)
                                clear_selection_if_needed(line)
                                return True
            return False
        except Exception:
            return False

    def _restoreAccountSelectionAfterCallEnd(self, keyAcc):
        """После завершения звонка: сбросить activeNow если он указывал на этот аккаунт, выбрать последний активный или первый."""
        key_a = (str(keyAcc) or '').strip()
        if not key_a:
            return
        if getattr(self, 'activeNow', '') and (self.activeNow == key_a or self.activeNow.startswith(key_a + '^')):
            self.activeNow = ""
        target_name = (getattr(self, '_lastSelectedAccountName', '') or '').strip() or key_a
        acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == target_name), None)
        if acc_obj and self.tv.exists(str(acc_obj.randId)):
            self.tv.selection_set((str(acc_obj.randId),))
        else:
            roots = self.tv.get_children('')
            if roots:
                self.tv.selection_set(roots[0])
        self._changeAccLine(force=True)

    def _removeCallLineUi(self, keyAcc, call_id, reason='', caller_id=None):
        """Удалить линию: по call_id (iid=acc^call_id) или при call_id=0 по caller_id (номер в values)."""
        self._deleteCallLine(keyAcc, call_id=call_id, caller_id=caller_id)
        self._restoreAccountSelectionAfterCallEnd(keyAcc)
        if reason and '200' not in reason:
            self.stscall["text"] = "Reason: " + reason
        else:
            self.stscall["text"] = ""

    def addRingingLine(self, acc_name, call_id, number):
        """Добавить линию входящего в список при игноре (крестик): по клику откроется окно приёма."""
        try:
            acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == (acc_name or '').strip()), None)
            if not acc_obj:
                return
            acc_iid = str(acc_obj.randId)
            if not self.tv.exists(acc_iid):
                return
            self.tv.item(acc_iid, open=True)
            line_text = (str(acc_name) or '').strip() + '^' + str(call_id)
            if self.tv.exists(line_text):
                log.debug_print("[ADD RINGING] line already exists iid=%r" % line_text)
                return
            self.tv.insert(acc_iid, 'end', iid=line_text, text=line_text, values=('In', number), open=True)
            log.debug_print("[ADD RINGING] ADDED LINE iid=%r under acc_iid=%r" % (line_text, acc_iid))
        except Exception as e:
            log.debug_print("[ADD RINGING] Exception: %r" % e)

    def addCallLineAndSelect(self, acc_name, call_id, number):
        """После ответа: если линия уже есть (добавлена при игноре) — только выделить; иначе добавить и выделить (без дубля)."""
        try:
            acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == (acc_name or '').strip()), None)
            if not acc_obj:
                return
            acc_iid = str(acc_obj.randId)
            if not self.tv.exists(acc_iid):
                return
            self.tv.item(acc_iid, open=True)
            line_text = str(acc_name) + '^' + str(call_id)
            if self.tv.exists(line_text):
                self.tv.selection_set((line_text,))
                self.tv.see(line_text)
                self.tv.focus_set()
                self.activeNow = line_text
                self._changeAccLine(force=True)
                self.aanswBtn.state(["disabled"])
                return
            self.tv.insert(acc_iid, 'end', iid=line_text, text=line_text, values=('In', number), open=True)
            self.tv.selection_set((line_text,))
            self.tv.see(line_text)
            self.tv.focus_set()
            self.activeNow = line_text
            self._changeAccLine(force=True)
            self.aanswBtn.state(["disabled"])
        except Exception:
            log.swallowed()

    def _changeAccLine(self, ev=None, getActiveCall=False, force=False):
        try:
            sel_iid = self.tv.selection()[0]
            selected = self.tv.item(sel_iid, 'text') or ''
        except Exception:
            return False
        # Если text пустой (при show='') — линия может быть дочерним узлом; попробовать по parent + incomingNeed
        if not selected and sel_iid:
            try:
                parent_iid = self.tv.parent(sel_iid)
                if parent_iid and getattr(self, 'incomingNeed', None):
                    acc_obj = next((a for a in self.accList if str(a.randId) == str(parent_iid)), None)
                    if acc_obj:
                        for inc in self.incomingNeed:
                            if inc.get('dialog') is None and getattr(inc.get('call'), 'acc', None) == acc_obj:
                                if inc.get('call') and acc_obj.cfg.name in self.activeCalls:
                                    for cid, ent in self.activeCalls[acc_obj.cfg.name].items():
                                        if ent.get('call') == inc.get('call') and ent.get('state') == 'Ringing':
                                            selected = str(acc_obj.cfg.name) + '^' + str(cid)
                                            break
                                break
            except Exception:
                log.swallowed()
        nochange = False
        if self.activeNow != selected or force:
            if self.activeNow and "^" in self.activeNow:
                call_parts = self.activeNow.split("^")
                if len(call_parts) == 2 and call_parts[0] in self.activeCalls and int(call_parts[1]) in self.activeCalls[call_parts[0]]:
                    call = self.activeCalls[call_parts[0]][int(call_parts[1])]
                    # Сохраняем уровни и иконки (mute) уходящего звонка для последующего восстановления
                    call['txVolume'] = self.sliderPlay.get()
                    call['rxVolume'] = self.sliderCapture.get()
                    # txMute/rxMute уже обновляются в changePlayMute/changeCaptureMute и при движении слайдера — не перезаписываем
                    # Не ставить на HOLD только в режиме конференции (явно включён Conf и 2+ звонка на аккаунте)
                    acc_name_prev = call_parts[0]
                    in_conf_mode = bool(
                        getattr(self, '_conf_accounts', None) and acc_name_prev in self._conf_accounts
                        and len(self.activeCalls.get(acc_name_prev, {})) >= 2
                    )
                    if not in_conf_mode and call_allows_reinvite(call['call']):
                        try:
                            call['call'].setHold(pj.CallOpParam(True))
                            call['state'] = 'OnHold'
                            if getattr(call['call'], 'onhold', None) is not None:
                                call['call'].onhold = True
                        except Exception:
                            # Сервер может не поддерживать HOLD — не помечаем звонок как on hold, не повторяем
                            nochange = True
            if "^" in selected:
                call_parts = selected.split("^")
                if len(call_parts) != 2 or call_parts[0] not in self.activeCalls:
                    return False
                acc_calls = self.activeCalls[call_parts[0]]
                key_raw = call_parts[1]
                call = acc_calls.get(int(key_raw)) if key_raw.isdigit() else acc_calls.get(key_raw)
                if not call and key_raw.isdigit():
                    call = acc_calls.get(key_raw)
                if not call:
                    return False
                # Входящий в состоянии Ringing: по клику — убрать линию (по которой кликнули) и открыть окно приёма
                if call.get('state') == 'Ringing' and getattr(self, 'incomingNeed', None):
                    for i, inc in enumerate(self.incomingNeed):
                        if inc.get('call') == call['call'] and inc.get('dialog') is None:
                            if i != 0:
                                self.incomingNeed[0], self.incomingNeed[i] = self.incomingNeed[i], self.incomingNeed[0]
                            key_acc, key_id = call_parts[0], call_parts[1]
                            try:
                                parent_iid = self.tv.parent(sel_iid)
                                if parent_iid:
                                    self.tv.delete(sel_iid)
                                    if self.activeNow == selected:
                                        self.activeNow = ""
                                    acc_obj = next((a for a in self.accList if str(a.randId) == str(parent_iid)), None)
                                    if acc_obj:
                                        self.tv.selection_set((str(acc_obj.randId),))
                                        self._changeAccLine(force=True)
                            except Exception:
                                self._deleteCallLine(key_acc, int(key_id) if key_id.isdigit() else key_id)
                            account.DialogInCall(call['call'].acc)
                            return True
                if call['state'] == 'OnHold' or getattr(call['call'], 'onhold', False):
                    # Unhold только при реальной смене линии (не при force=True refresh), и только если звонок в CONFIRMED
                    if selected != self.activeNow and call_allows_reinvite(call['call']):
                        try:
                            call_prm = pj.CallOpParam(True)
                            call_prm.opt.flag = pj.PJSUA_CALL_UNHOLD
                            call['call'].reinvite(call_prm)
                            call['state'] = 'Active'
                            if getattr(call['call'], 'onhold', None) is not None:
                                call['call'].onhold = False
                        except Exception:
                            nochange = True
                # Восстанавливаем уровни и иконки динамика/микрофона для выбранного звонка
                tx = call.get('txVolume', 100)
                rx = call.get('rxVolume', 100)
                tx_mute = bool(call.get('txMute', False))
                rx_mute = bool(call.get('rxMute', False))
                self.sliderPlay.set(tx)
                self.play.config(image=self.playOffImg if tx_mute else self.playOnImg)
                self.sliderCapture.set(rx)
                self.capture.config(image=self.captureOffImg if rx_mute else self.captureOnImg)

                def _apply_restored_levels():
                    try:
                        c = call.get('call')
                        if not c or not getattr(c, 'media', None):
                            return
                        # как в changePlayMute/changeCaptureMute: 0 для mute
                        c.media.adjustTxLevel(0 if tx_mute else round(tx / 100.0, 1))
                        c.media.adjustRxLevel(0 if rx_mute else round(rx / 100.0, 1))
                    except Exception:
                        log.swallowed()

                _apply_restored_levels()
                # после unhold медиа поднимается с задержкой — повторно применяем уровни
                self.after(250, _apply_restored_levels)
                self.dial['bg'] = 'red'
                acc_name = call_parts[0] if len(call_parts) == 2 else (call['call'].acc.cfg.name if call.get('call') and call['call'].acc else None)
                # "Hangup all" только в режиме конференции (явно включён Conf и 2+ звонка)
                in_conf_mode = bool(getattr(self, '_conf_accounts', None) and acc_name and acc_name in self._conf_accounts and len(self.activeCalls.get(acc_name, {})) >= 2)
                if in_conf_mode:
                    self.dial["text"] = "Hangup all"
                else:
                    self.dial["text"] = "Hangup"
                self.rdel.config(image=self.transfer)
                self.clean.config(image=self.holdImg)
                # Кнопка слева теперь Conf, её не блокируем; AutoAnswer по-прежнему недоступен во время звонка
                self.aanswBtn.state(["disabled"])
                if hasattr(self.recordBtn, 'state'):
                    self.recordBtn.state(["!disabled"])
                else:
                    self.recordBtn.config(state='normal')
                    if call['call'].acc:
                        # Во время активного звонка кнопка играет роль Conf, но иконку DND оставляем как индикатор режима DND аккаунта
                        if call['call'].acc.cfg.dnd:
                            self.dndBtn.config(image=self.dndOnImg)
                        else:
                            self.dndBtn.config(image=self.dndOffImg)
                    if call['call'].acc.cfg.autoAnswer:
                        self.aanswBtn.config(image=self.aanswOnImg)
                    else:
                        self.aanswBtn.config(image=self.aanswOffImg)
            else:
                self.dial['bg'] = 'green'
                self.dial["text"] = "Dial"
                self.pbPlay['value'] = 0
                self.pbCapture['value'] = 0
                self.sliderPlay.set(100)
                self.play.config(image=self.playOnImg)
                self.sliderCapture.set(100)
                self.capture.config(image=self.captureOnImg)
                self.clean.config(image=self.cleanImg)
                self.rdel.config(image=self.redial)
                self.rdel.state(["!disabled"])
                self.dndBtn.state(["!disabled"])
                self.aanswBtn.state(["!disabled"])
                if hasattr(self.recordBtn, 'state'):
                    self.recordBtn.state(["disabled"])
                else:
                    self.recordBtn.config(state='disabled')
                acc = self._getSelectedAccount()
                if acc:
                    if acc.cfg.dnd:
                        self.dndBtn.config(image=self.dndOnImg)
                    else:
                        self.dndBtn.config(image=self.dndOffImg)
                    if acc.cfg.autoAnswer:
                        self.aanswBtn.config(image=self.aanswOnImg)
                    else:
                        self.aanswBtn.config(image=self.aanswOffImg)
            # Всегда обновлять activeNow при смене линии, иначе при ошибке setHold/reinvite будем повторять операцию в цикле
            self.activeNow = selected
        elif self.activeNow != "" and getActiveCall:
            call = self.activeNow.split("^")
            try:
                call = self.activeCalls[call[0]][int(call[1])]
            except Exception as e:
                return False
            if call['call'].isActive:
                return call
            return False
        elif self.activeNow == "":
            self.dial['bg'] = 'green'
            self.dial["text"] = "Dial"
            self.sliderPlay.set(100)
            self.pbPlay['value'] = 0
            self.pbCapture['value'] = 0
            self.play.config(image=self.playOnImg)
            self.sliderCapture.set(100)
            self.capture.config(image=self.captureOnImg)
            self.clean.config(image=self.cleanImg)
            self.rdel.config(image=self.redial)
            self.rdel.state(["!disabled"])
            if hasattr(self.recordBtn, 'state'):
                self.recordBtn.state(["disabled"])
            else:
                self.recordBtn.config(state='disabled')
        # В конце всегда обновляем иконку DND/Conf в зависимости от режима
        self._updateConfButtonIcon()

    def watchLevel(self):
        #print("WatchLVL")
        if self.incomingNeed:
            call = self.incomingNeed[0]
            if call['call'].incomingRing:
                player = pj.AudioMediaPlayer()
                if call['call'].acc.cfg.ringtone:
                    if os.path.exists(call['call'].acc.cfg.ringtone):
                        player.createPlayer(call['call'].acc.cfg.ringtone)
                    else:
                        player.createPlayer("ring.wav")
                else:
                    player.createPlayer("ring.wav")
                adev = pj.ExtraAudioDevice(0, 0)
                if self.appConfig.dring.id != -2:
                    adev = pj.ExtraAudioDevice(self.appConfig.dring.id, 0)
                adev.open()
                player.startTransmit(adev)
                call['call'].incomingRingExtra = adev
                call['call'].playerIncoming = player
                call['call'].incomingRing = False
                call['call'].incomingDialog = None
            else:
                if call['call']:
                    if not call['call'].isActive():
                        call = self.incomingNeed.pop(0)
                        # Сразу берём аккаунт и id из call — по ним убираем строку (activeCalls мог уже очистить watcher)
                        try:
                            c = call.get('call')
                            acc = getattr(c, 'acc', None)
                            key_acc = (getattr(getattr(acc, 'cfg', None), 'name', None) or '').strip() if acc else ''
                            key_id = c.getId() if c else None
                        except Exception:
                            key_acc, key_id = '', None
                        number = call.get('number') or (call.get('dialog') and getattr(call['dialog'], 'number', '')) or ''
                        timestart = call.get('timestart') or (call.get('dialog') and getattr(call['dialog'], 'timestart', 0)) or 0
                        if self.minimized:
                            self._notify_tray("Missed call", "From " + number)
                        if rest_api:
                            rest_api.send_event(self, "incoming_missed", number=number)
                        dlg = call.get('dialog')
                        if dlg:
                            try:
                                dlg.destroy()
                            except tk.TclError:
                                pass
                        with self._calls_db_lock:
                            with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                                dbcalls.insert(
                                    {'type': "Incoming", 'timestart': timestart, 'calltime': 0,
                                     'Reason': call['call'].lastReason, 'number': number})
                        try:
                            call['call'].incomingRingExtra = None
                            call['call'].playerIncoming = None
                        except Exception as e:
                            log.swallowed()
                        if key_acc:
                            self.activeCalls.get(key_acc, {}).pop(key_id, None)
                            if not self.activeCalls.get(key_acc):
                                self.activeCalls.pop(key_acc, None)
                        if key_acc and key_id is not None:
                            reason = getattr(call['call'], 'lastReason', '') or ''
                            self._removeCallLineUi(key_acc, key_id, reason)

        call = self._changeAccLine(getActiveCall = True)
        # Only touch call media when call is really active (isActive()); avoids PJ_EINVAL after hangup
        if call and call['call'].active and not call['call'].onhold and call['call'].isActive():
            if getattr(call['call'], 'media', None):
                try:
                    self.pbPlay['value'] = call['call'].media.getTxLevel() * 2.5
                    self.pbCapture['value'] = call['call'].media.getRxLevel() * 2.5
                except Exception:
                    log.swallowed()
            # Record button: enable (active call) and show red when recording or auto-record is on
            if hasattr(self.recordBtn, 'state'):
                self.recordBtn.state(["!disabled"])
            else:
                self.recordBtn.config(state='normal')
            rec_active = call['call'].recording or getattr(call['call'].acc.cfg, 'autoRecord', False)
            if getattr(self, '_recOnImg', None):
                if rec_active:
                    self.recordBtn.config(image=self._recOnImg)
                elif getattr(self, '_recOffImg', None):
                    self.recordBtn.config(image=self._recOffImg)
            else:
                # Text button fallback
                if rec_active:
                    self.recordBtn.config(bg='red', fg='white')
                else:
                    self.recordBtn.config(bg='SystemButtonFace', fg='black')
            #print(self.ep.srtpCryptoEnum())
        else:
            # No active call: disable record button and show inactive
            if getattr(self, '_recOffImg', None):
                self.recordBtn.config(image=self._recOffImg)
            else:
                self.recordBtn.config(bg='SystemButtonFace', fg='black')
            if hasattr(self.recordBtn, 'state'):
                self.recordBtn.state(["disabled"])
            else:
                self.recordBtn.config(state='disabled')
        if "Reason: " in self.stscall["text"]:
            if self.lastReasonTime < 50:
                self.stscall["fg"] = "red"
                self.lastReasonTime = self.lastReasonTime + 1
            else:
                self.stscall["fg"] = "black"
                self.stscall["text"] = ""
                self.lastReasonTime = 0

        self._schedule_pending_dtmf()

    def _schedule_pending_dtmf(self):
        """Для исходящих с pending_dtmf: отправить DTMF только после answer (абонент ответил, CONFIRMED)."""
        if not getattr(self, 'activeCalls', None):
            return
        for keyAcc, accs in list(self.activeCalls.items()):
            for key, call in list(accs.items()):
                seq = call.get('pending_dtmf')
                if not seq or not call.get('call'):
                    continue
                try:
                    if not call['call'].isActive():
                        continue
                    if not getattr(call['call'], 'connected', False):
                        continue
                except Exception:
                    continue
                # Абонент ответил (connected) — планируем отправку (пауза перед каждой группой, затем цифры)
                call['pending_dtmf'] = None
                acc = call['call'].acc
                delay = 0
                for pause_ms, digits in seq:
                    delay += pause_ms
                    d = (digits or '').strip()
                    if d:
                        self.after(delay, lambda c=call, dig=d, a=acc: self._sendDtmfForCall(c['call'], dig, a))
                break
            else:
                continue
            break

    def press(self, value, el=None):
        if self.tab_control.index(self.tab_control.select()) == 0:
            if (value == "R" or value == "RDEL") and self.dial['bg'] != 'red':
                self.c.set(self.c.get()[:-1])
                if not self.c.get():
                    self.rdel.config(image=self.redial)
                    if value == "RDEL":
                        return True
                    if self.rdButt:
                        self.c.current(0)
                        if self.c.get():
                            self.press("Dial", self.dial)
                    self.rdButt = True

            elif value == "C" and self.dial['bg'] != 'red':
                self.c.set("")
                self.rdel.config(image=self.redial)
                self.rdButt = True
            elif el and el['bg'] != 'red':
                if not self.c.get():
                    return
                self.makeCall()
                el['bg'] = 'red'
                self.dial["text"] = "Hangup"
                self.rdel.config(image=self.transfer)
                self.rdButt = False
                self.clean.config(image=self.holdImg)
            else:
                actacc = self.activeNow
                if actacc and self.dial['bg'] == 'red':
                    call = self.activeNow.split("^")
                    if len(call) == 2 and call[0] in self.activeCalls and int(call[1]) in self.activeCalls[call[0]]:
                        call = self.activeCalls[call[0]][int(call[1])]
                        if el and el['bg'] != 'green':
                            selected = self.tv.item(self.tv.selection()[0], 'text')
                            call_parts = selected.split("^")
                            if len(call_parts) == 2 and call_parts[0] in self.activeCalls and int(call_parts[1]) in self.activeCalls[call_parts[0]]:
                                call_info = self.activeCalls[call_parts[0]][int(call_parts[1])]
                                # Если несколько звонков и текст "Hangup all" — рвём все звонки аккаунта
                                if self.dial['text'] == "Hangup all":
                                    acc_name = call_parts[0]
                                    for cid, info in list(self.activeCalls.get(acc_name, {}).items()):
                                        try:
                                            pj_call = info.get('call')
                                            if pj_call and getattr(pj_call, 'isActive', lambda: False)():
                                                pj_call.hangup(pj.CallOpParam(True))
                                        except Exception:
                                            log.swallowed()
                                else:
                                    # Обычный Hangup: только текущий вызов
                                    pj_call = call_info.get('call')
                                    was_ringing = call_info.get('state') == 'Ringing'
                                    try:
                                        if pj_call:
                                            try:
                                                if getattr(pj_call, 'isActive', lambda: False)():
                                                    pj_call.hangup(pj.CallOpParam(True))
                                            except Exception:
                                                log.swallowed()
                                        if was_ringing:
                                            # Входящий (Ringing): сразу убрать из incomingNeed и UI
                                            if getattr(self, 'incomingNeed', None):
                                                for i, inc in enumerate(list(self.incomingNeed)):
                                                    if inc.get('call') == pj_call:
                                                        self.incomingNeed.pop(i)
                                                        break
                                            acc_name = call_parts[0]
                                            key = int(call_parts[1])
                                            self.activeCalls.get(acc_name, {}).pop(key, None)
                                            if not self.activeCalls.get(acc_name):
                                                self.activeCalls.pop(acc_name, None)
                                            for acc_item in self.tv.get_children():
                                                if self.tv.item(acc_item, 'text') == acc_name:
                                                    for line in list(self.tv.get_children(acc_item)):
                                                        if self.tv.item(line, 'text') == f"{acc_name}^{key}":
                                                            self.tv.delete(line)
                                                            break
                                                    break
                                            if self.activeNow == f"{acc_name}^{key}":
                                                self.activeNow = ""
                                                target = (getattr(self, '_lastSelectedAccountName', '') or '').strip() or acc_name
                                                if target:
                                                    self._selectAccount(target)
                                                sel = self.tv.selection()
                                                if not sel or self.tv.parent(sel[0]):
                                                    roots = self.tv.get_children('')
                                                    if roots:
                                                        self.tv.selection_set(roots[0])
                                                self._changeAccLine(force=True)
                                    except Exception:
                                        log.swallowed()
                            el['bg'] = 'green'
                            self.dial["text"] = "Dial"
                            self._updateConfButtonIcon()
                            return True
                        if value != "+" and value != "C" and value != "R":
                            if call['call'].isActive and call['call'].connected:
                                self._sendDtmfForCall(call['call'], value, acc=getattr(call['call'], 'acc', None))
                        elif value == "C":
                            if call_allows_reinvite(call['call']):
                                try:
                                    if not getattr(call['call'], 'onhold', False):
                                        call['call'].setHold(pj.CallOpParam(True))
                                        call['state'] = 'OnHold'
                                        call['call'].onhold = True
                                        self.clean.config(image=self.unholdImg)
                                    else:
                                        call_prm = pj.CallOpParam(True)
                                        call_prm.opt.flag = pj.PJSUA_CALL_UNHOLD
                                        call['call'].reinvite(call_prm)
                                        call['state'] = 'Active'
                                        call['call'].onhold = False
                                        self.clean.config(image=self.holdImg)
                                except Exception:
                                    log.swallowed()
                        elif value == "R":
                            if call['call'].isActive and call['call'].connected:
                                log.debug_print("Call Dialog")
                                account.DialogTransfer(self, call['call'])
                    return True
                if not self.in_C_focus:
                    self.c.set(self.c.get()+value)
                if self.c.get():
                    self.rdel.config(image=self.back)
                    self.rdButt = False
                else:
                    self.rdel.config(image=self.redial)
                    self.rdButt = True

    def _sendDtmfForCall(self, pj_call, digits, acc=None):
        """Отправить DTMF в звонок: auto (RFC2833 затем SIP INFO), inband (своя генерация), rfc2833, sip_info."""
        digits = str(digits).strip()
        if not digits:
            return
        try:
            if not (getattr(pj_call, 'isActive', False) and getattr(pj_call, 'connected', False)):
                return
        except Exception:
            return
        acc = acc or getattr(pj_call, 'acc', None)
        if not acc:
            return
        m = getattr(acc.cfg, 'dtmfMethod', 'auto') or 'auto'
        ep = getattr(endpoint, 'Endpoint', None) and getattr(endpoint.Endpoint, 'instance', None)
        try:
            if m == 'inband' and dtmf_inband:
                dtmf_inband.send_inband_dtmf_async(self, pj_call, digits, endpoint=ep)
                if rest_api:
                    rest_api.send_event(self, "dtmf_sent", account=acc.cfg.name, digits=digits)
                return
            dtmf = pj.CallSendDtmfParam()
            dtmf.digits = digits
            if m == 'auto':
                try:
                    dtmf.method = pj.PJSUA_DTMF_METHOD_RFC2833
                    pj_call.sendDtmf(dtmf)
                except pj.Error:
                    dtmf.method = pj.PJSUA_DTMF_METHOD_SIP_INFO
                    pj_call.sendDtmf(dtmf)
            else:
                if m == 'sip_info':
                    dtmf.method = pj.PJSUA_DTMF_METHOD_SIP_INFO
                elif m == 'inband':
                    dtmf.method = getattr(pj, 'PJSUA_DTMF_METHOD_INBAND', 2)
                else:
                    dtmf.method = pj.PJSUA_DTMF_METHOD_RFC2833
                pj_call.sendDtmf(dtmf)
            if dtmf_inband and ep:
                dtmf_inband.play_local_dtmf_async(self, ep, digits)
            if rest_api:
                rest_api.send_event(self, "dtmf_sent", account=acc.cfg.name, digits=digits)
        except pj.Error:
            pass  # сессия уже завершена или звонок недоступен

    def _getActiveCall(self):
        """Return current active call dict (from activeNow) or None. Call from main thread."""
        if not getattr(self, 'activeNow', None) or not getattr(self, 'activeCalls', None):
            return None
        try:
            parts = self.activeNow.split("^")
            if len(parts) != 2:
                return None
            call = self.activeCalls[parts[0]][int(parts[1])]
            if call and call.get('call'):
                is_active = getattr(call['call'], 'isActive', None)
                if callable(is_active):
                    if is_active():
                        return call
                elif is_active:
                    return call
        except Exception:
            log.swallowed()
        return None
