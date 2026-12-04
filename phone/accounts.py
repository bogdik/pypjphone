# -*- coding: utf-8 -*-
"""Дерево аккаунтов и быстрого набора (buddies), контекстные меню.

Миксин главного окна PhoneMain (application.py)."""

from tkinter import messagebox as msgbox
import pjsua2 as pj
import tkinter as tk

from buddyconfig import BuddyConfig
from phone.compat import rest_api
import account
import accountconfig
import accountsetting
import buddy
import log


class AccountsMixin:
    def addBuddy(self, ev=None):
        acc = self._getSelectedAccount()
        cfg = BuddyConfig()
        if not acc:
            msgbox.showinfo(self.title(), 'No accounts for add fast dial buttons')
            return
        dlg = buddy.SettingDialog(self, cfg, acc)
        if dlg.doModal():
            self._createBuddy(acc, cfg, None)
            self.saveConfig()

    def _createAcc(self, acc_cfg):
        # Не переопределяем выбор камеры/рендер‑устройств здесь — используем то,
        # что уже сохранено в конфиге (config.conf) или задано по умолчанию.
        # Но выключаем autoShowIncoming, чтобы pjsua2 сам не открывал SDL‑окна:
        # видеопотоком управляет наше GUI (иначе при HOLD/UNHOLD аудио‑звонков
        # могут всплывать лишние SDL‑окна при приходе видео в SDP).
        try:
            vc = getattr(acc_cfg, 'videoConfig', None)
            if vc is not None and hasattr(vc, 'autoShowIncoming'):
                vc.autoShowIncoming = False
        except Exception:
            log.swallowed()
        acc = account.Account(self)
        acc.cfg = acc_cfg
        self.accList.append(acc)
        self.saveConfig()
        self.updateAccount(acc)
        acc.create(acc.cfg)
        acc.cfgChanged = False
        self.updateAccount(acc)

    def _onMenuAddAccount(self):
        cfg = accountconfig.AccountConfig()
        dlg = accountsetting.Dialog(self, cfg, self.appConfig)
        if dlg.doModal():
            self._createAcc(cfg)

    def updateAccount(self, acc):
        if acc.deleting:
            return	# ignore
        self.saveConfig()
        iid = str(acc.randId)
        text = acc.cfg.name.strip()
        status = acc.statusText().strip()
        values = (text, status)
        if self.tv.exists(iid):
            self.tv.item(iid, text=text, values=values)
        else:
            self.tv.insert('', 'end',  iid, open=True, values=values)

    def _createContextMenu(self):
        top = self.winfo_toplevel()
        # Create Account context menu
        self.accMenu = tk.Menu(self.top, tearoff=False)
        # Labels, must match with _onAccContextMenu()
        labels = ['Unregister', 'Reregister', '-',  'Online', 'Invisible', 'Away', 'Busy', '-',  'Settings...', '-', 'Delete...']
        for label in labels:
            if label == '-':
                self.accMenu.add_separator()
            else:
                cmd = lambda arg=label: self._onAccContextMenu(arg)
                self.accMenu.add_command(label=label, command=cmd)
        # Меню для входящего (заигноренного) звонка: Answer, Answer with Video, Decline
        self.incomingCallMenu = tk.Menu(self.top, tearoff=False)
        self.incomingCallMenu.add_command(label='Answer', command=lambda: self._onIncomingCallContextMenu('answer'))
        self.incomingCallMenu.add_command(label='Answer with Video', command=lambda: self._onIncomingCallContextMenu('answer_video'))
        self.incomingCallMenu.add_command(label='Decline', command=lambda: self._onIncomingCallContextMenu('decline'))
        # Меню для активного звонка (не Ringing): Add to conference / Remove from conference
        self.callLineMenu = tk.Menu(self.top, tearoff=False)
        self.callLineMenu.add_command(label='Add to conference', command=lambda: self._onCallLineContextMenu('add_to_conference'))
        self.callLineMenu.add_command(label='Remove from conference', command=lambda: self._onCallLineContextMenu('remove_from_conference'))

    def _getSelectedAccount(self):
        items = self.tv.selection()
        if not items and self.accList:
            self.tv.selection_set(self.tv.get_children()[0])
            items = self.tv.selection()
        try:
            iid = int(items[0])
            log.debug_print(iid)
            parent_iid = self.tv.parent(iid)
            if parent_iid:
                iid = parent_iid
        except Exception as e:
            return None
        accs = [acc for acc in self.accList if acc.randId == iid]
        if not accs:
            return None
        acc_obj = accs[0]
        try:
            self._lastSelectedAccountName = (acc_obj.cfg.name or '').strip()
        except Exception:
            log.swallowed()
        return acc_obj

    def _onAccContextMenu(self, label):
        acc = self._getSelectedAccount()
        if not acc:
            return

        if label == 'Unregister':
            try:
                acc.setRegistration(False)
                if rest_api:
                    rest_api.send_event(self, 'account_unregistered', account=acc.cfg.name)
            except Exception as e:
                log.debug_print("acc not register")
        elif label == 'Reregister':
            acc.setRegistration(True)
            if rest_api:
                rest_api.send_event(self, 'account_registered', account=acc.cfg.name)
        elif label == 'Online':
            ps = pj.PresenceStatus()
            ps.status = pj.PJSUA_BUDDY_STATUS_ONLINE
            acc.setOnlineStatus(ps)
            self.updateAccount(acc)
            if rest_api:
                rest_api.send_event(self, 'presence_changed', account=acc.cfg.name, status='online')
        elif label == 'Invisible':
            ps = pj.PresenceStatus()
            ps.status = pj.PJSUA_BUDDY_STATUS_OFFLINE
            acc.setOnlineStatus(ps)
            self.updateAccount(acc)
            if rest_api:
                rest_api.send_event(self, 'presence_changed', account=acc.cfg.name, status='invisible')
        elif label == 'Away':
            ps = pj.PresenceStatus()
            ps.status = pj.PJSUA_BUDDY_STATUS_ONLINE
            ps.activity = pj.PJRPID_ACTIVITY_AWAY
            ps.note = "Away"
            acc.setOnlineStatus(ps)
            self.updateAccount(acc)
            if rest_api:
                rest_api.send_event(self, 'presence_changed', account=acc.cfg.name, status='away')
        elif label == 'Busy':
            ps = pj.PresenceStatus()
            ps.status = pj.PJSUA_BUDDY_STATUS_ONLINE
            ps.activity = pj.PJRPID_ACTIVITY_BUSY
            ps.note = "Busy"
            acc.setOnlineStatus(ps)
            self.updateAccount(acc)
            if rest_api:
                rest_api.send_event(self, 'presence_changed', account=acc.cfg.name, status='busy')
        elif label == 'Settings...':
            self.cfgChanged = False
            dlg = accountsetting.Dialog(self, acc.cfg, self.appConfig)
            if dlg.doModal():
                self.updateAccount(acc)
                acc.modify(acc.cfg)
        elif label == 'Delete...':
            msg = "Do you really want to delete account '%s'?" % acc.cfg.idUri
            if msgbox.askquestion('Delete account?', msg, default=msgbox.NO) != u'yes':
                return
            iid = str(acc.randId)
            self.accList.remove(acc)
            try:
                acc.setRegistration(False)
            except Exception as e:
                log.debug_print("acc not register")
            acc.deleting = True
            del acc
            self.cfgChanged = True
            self.tv.delete((iid,))
            self.saveConfig()
        else:
            assert not ("Unknown menu " + label)

    def _onIncomingCallContextMenu(self, action):
        """Ответ или отказ по правому клику на заигноренном входящем (Ringing)."""
        ctx = getattr(self, '_contextMenuCall', None)
        if not ctx or len(ctx) != 3:
            return
        keyAcc, key, call = ctx
        if call.get('state') != 'Ringing' or not getattr(self, 'incomingNeed', None):
            return
        # Найти запись в incomingNeed и поставить на первое место
        for i, inc in enumerate(self.incomingNeed):
            if inc.get('call') == call['call']:
                if i != 0:
                    self.incomingNeed[0], self.incomingNeed[i] = self.incomingNeed[i], self.incomingNeed[0]
                break
        else:
            return
        acc = call['call'].acc
        if action == 'decline':
            self.apiReject()
            return
        if action in ('answer', 'answer_video'):
            d = account.DialogInCall(acc)
            d._answer(with_video=(action == 'answer_video'))

    def _onCallLineContextMenu(self, action):
        """Add to conference / Remove from conference по правому клику на линии звонка."""
        ctx = getattr(self, '_contextMenuCall', None)
        if not ctx or len(ctx) != 3:
            return
        keyAcc, key, call_info = ctx
        if action == 'add_to_conference':
            self._conf_accounts.add(keyAcc)
            acc_calls = self.activeCalls.get(keyAcc, {})
            for cid, info in list(acc_calls.items()):
                if info.get('type') != 'Conf':
                    if 'orig_type' not in info:
                        info['orig_type'] = info.get('type')
                    info['type'] = 'Conf'
                    for acc_item in self.tv.get_children():
                        if self.tv.item(acc_item, 'text') == keyAcc:
                            for line in self.tv.get_children(acc_item):
                                if self.tv.item(line, 'text') == f"{keyAcc}^{cid}":
                                    vals = list(self.tv.item(line, 'values'))
                                    if vals:
                                        vals[0] = 'Conf'
                                        self.tv.item(line, values=vals)
                                    break
            try:
                self.apiConference(keyAcc)
            except Exception:
                log.swallowed()
            self._updateConfButtonIcon()
        elif action == 'remove_from_conference':
            self._conf_accounts.discard(keyAcc)
            acc_calls = self.activeCalls.get(keyAcc, {})
            for cid, info in list(acc_calls.items()):
                if info.get('type') == 'Conf' and info.get('orig_type'):
                    info['type'] = info['orig_type']
                    info.pop('orig_type', None)
                    vec = 'In' if info['type'] == 'Incoming' else 'Out'
                    for acc_item in self.tv.get_children():
                        if self.tv.item(acc_item, 'text') == keyAcc:
                            for line in self.tv.get_children(acc_item):
                                if self.tv.item(line, 'text') == f"{keyAcc}^{cid}":
                                    vals = list(self.tv.item(line, 'values'))
                                    if vals:
                                        vals[0] = vec
                                        self.tv.item(line, values=vals)
                                    break
            try:
                self._breakConferenceForAccount(keyAcc)
            except Exception:
                log.swallowed()
            self._updateConfButtonIcon()

    def _onBuddyContextMenu(self, label, bud):
        if not bud:
            return
        acc = bud.account

        if label == 'Transfer':
            self.transferBuddy(bud)
        elif label == 'Send instant message':
            chat = acc.findChat(bud.cfg.uri)
            if not chat: chat = acc.newChat(bud.cfg.uri)
            chat.showWindow(True)
        elif label == 'Subscribe':
            bud.subscribePresence(True)
        elif label == 'Unsubscribe':
            bud.subscribePresence(False)
        elif label == 'Settings...':
            subs = bud.cfg.subscribe
            uri = bud.cfg.uri
            dlg = buddy.SettingDialog(self, bud.cfg, acc)
            if dlg.doModal():
                self.updateBuddy(bud)
                # URI updated?
                if uri != bud.cfg.uri:
                    bud.button["text"] = bud.cfg.name
                    bud.updatePresence()
                    if bud.cfg.type == "BLF":
                        bud.subscribePresence(False)
                    cfg = bud.cfg
                    # del old
                    iid = 'buddy' + str(bud.randId)
                    bud.button.destroy()
                    acc.buddyList.remove(bud)
                    del bud
                    # add new
                    self._createBuddy(acc, cfg, None)
                    self.saveConfig()
                # presence subscribe setting updated
                elif subs != bud.cfg.subscribe:
                    bud.subscribePresence(bud.cfg.subscribe)
        elif label == 'Delete...':
            msg = "Do you really want to delete buddy '%s' for account %s?" % (bud.cfg.name, bud.account.cfg.name)
            if msgbox.askquestion('Delete buddy?', msg, default=msgbox.NO) != u'yes':
                return
            iid = 'buddy' + str(bud.randId)
            acc.buddyList.remove(bud)
            bud.button.destroy()
            del bud
        else:
            assert not ("Unknown menu " + label)

    def _onBuddyRightClick(self,event, bud):
        self.buddyMenu = tk.Menu(self.top, tearoff=False)
        if bud.cfg.type=="BLF":
            labels = ['Send instant message', '-',
                      'Subscribe', 'Unsubscribe', '-',
                      'Settings...', '-',
                      'Delete...']
        else:
            labels = ['Send instant message', '-',
                      'Settings...', '-',
                      'Delete...']
        if ((bud.cfg.type == "BLF" and not bud.buttonRing and not bud.buttonBusy) or bud.cfg.type == "Speed Dial") and self.activeNow and self.dial['bg'] == 'red':
            currCall = self._changeAccLine(getActiveCall=True)['call']
            if currCall and currCall.active:
                labels.insert(0, "Transfer")

        for label in labels:
            if label == '-':
                self.buddyMenu.add_separator()
            else:
                cmd = lambda arg=label: self._onBuddyContextMenu(arg, bud=bud)
                self.buddyMenu.add_command(label=label, command=cmd)
        self.buddyMenu.post(event.x_root, event.y_root)

    def changeAccToBuddy(self, bud, accs):
        for acc in accs:
            if self.tv.item(acc, 'text') == bud.account.cfg.name:
                self.tv.selection_set(acc)
                self._changeAccLine(force=True)

    def transferBuddy(self, bud):
        actacc = self.activeNow
        if actacc and self.dial['bg'] == 'red':
            currCall = self._changeAccLine(getActiveCall=True)['call']
            if currCall and currCall.active:
                addedtocall = ""
                if currCall.acc.cfg.transport == "TLS":
                    addedtocall = ";transport=TLS"
                cparam = pj.CallOpParam(True)
                cparam.statusCode = pj.PJSIP_SC_DECLINE
                currCall.xfer('sip:' + bud.cfg.number + '@' + currCall.acc.cfg.regServer + ':' + str(currCall.acc.cfg.regPort) + addedtocall, cparam)
                cparam.statusCode = pj.PJSIP_SC_OK
                currCall.hangup(cparam)

    def clickBuddy(self, bud):
        if bud.cfg.type == "BLF" and not bud.buttonBusy and not bud.buttonRing:
            self.changeAccToBuddy(bud, self.tv.get_children())
            self.c.set(bud.cfg.number)
            self.press("Dial", self.dial)
        elif bud.cfg.type == "BLF" and bud.buttonRing and str(bud.account.cfg.pickupPref):
            self.changeAccToBuddy(bud, self.tv.get_children())
            self.c.set(str(bud.account.cfg.pickupPref)+bud.cfg.number)
            self.press("Dial", self.dial)
        elif bud.cfg.type == "Speed Dial":
            self.changeAccToBuddy(bud, self.tv.get_children())
            self.c.set(bud.cfg.number)
            self.press("Dial", self.dial)
        elif bud.cfg.type == "Transfer":
            self.transferBuddy(bud)

    def updateBuddy(self, bud, id=None):
        iid = 'buddy' + str(bud.randId)
        textURI = bud.cfg.uri
        status = bud.statusText()
        log.debug_print(bud.account.cfg.name + "^" + textURI)
        if not bud.button:
            bud.button=tk.Button(self.right_frame, text=bud.cfg.name, command=lambda: self.clickBuddy(bud))
            bud.button.bind('<3>', lambda event: self._onBuddyRightClick(event=event,bud=bud))
            bud.button.grid(row=id, column=0, sticky='nswe')
            #self.tf.item(bud.account.cfg.name+"^"+textURI, text="", values=values)
        else:
            #self.tf.insert('', 'end',  bud.account.cfg.name+"^"+textURI, open=True, text="", values=values,tags=(bud.account.cfg.name+"^"+textURI))
            #self.tf.tag_configure(bud.account.cfg.name+"^"+textURI, background='red')
            pass

    def _createBuddy(self, acc, buddy_cfg, id):
        bud = buddy.Buddy(self)
        bud.cfg = buddy_cfg
        bud.account = acc
        bud.create(acc, bud.cfg)
        self.updateBuddy(bud,id)
        acc.buddyList.append(bud)

    def _onTvRightClick(self, event):
        iid = self.tv.identify_row(event.y)
        if iid:
            self.tv.selection_set((iid,))
            try:
                text = self.tv.item(iid, 'text')
            except Exception:
                text = ''
            if '^' in text and getattr(self, 'activeCalls', None):
                parts = text.split('^', 1)
                if len(parts) == 2:
                    keyAcc, keyStr = parts[0], parts[1]
                    try:
                        key = int(keyStr)
                        call = self.activeCalls.get(keyAcc, {}).get(key)
                        if call and call.get('state') == 'Ringing':
                            self._contextMenuCall = (keyAcc, key, call)
                            self.incomingCallMenu.post(event.x_root, event.y_root)
                            return
                        if call and call.get('state') != 'Ringing':
                            # Активный/удержанный звонок — меню Add/Remove from conference
                            self._contextMenuCall = (keyAcc, key, call)
                            self.callLineMenu.post(event.x_root, event.y_root)
                            return
                    except (ValueError, TypeError):
                        pass
            self._contextMenuCall = None
            acc = self._getSelectedAccount()
            if acc:
                self.accMenu.post(event.x_root, event.y_root)
            elif getattr(self, 'buddyMenu', None):
                self.buddyMenu.post(event.x_root, event.y_root)

    def _onTvLeftClick(self, event):
        """Клик по списку: если кликнули по линии входящего (Ringing) — убрать линию и открыть окно приёма."""
        try:
            iid = self.tv.identify_row(event.y)
            log.debug_print("[TV CLICK] event.y=%r identify_row=%r" % (event.y, iid))
            if not getattr(self, 'incomingNeed', None) or not getattr(self, 'activeCalls', None):
                log.debug_print("[TV CLICK] no incomingNeed or activeCalls, return")
                return
            if not iid:
                log.debug_print("[TV CLICK] no iid, return")
                return
            parent_iid = self.tv.parent(iid)
            log.debug_print("[TV CLICK] parent_iid=%r" % parent_iid)
            if not parent_iid:
                log.debug_print("[TV CLICK] no parent (account node?), return")
                return
            line_text = iid if '^' in iid else (self.tv.item(iid, 'text') or '')
            log.debug_print("[TV CLICK] line_text=%r" % line_text)
            if '^' not in line_text:
                log.debug_print("[TV CLICK] no ^ in line_text, return")
                return
            parts = line_text.split('^', 1)
            acc_name, key_str = parts[0].strip(), parts[1].strip()
            acc_calls = self.activeCalls.get(acc_name, {})
            call = acc_calls.get(int(key_str)) if key_str.isdigit() else acc_calls.get(key_str)
            if not call:
                call = acc_calls.get(key_str)
            if not call:
                for cid, ent in acc_calls.items():
                    if str(cid) == key_str:
                        call = ent
                        break
            if not call and acc_calls:
                for cid, ent in acc_calls.items():
                    if ent.get('state') == 'Ringing':
                        call = ent
                        break
            if not call:
                acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == acc_name), None)
                if acc_obj:
                    for inc in self.incomingNeed:
                        if inc.get('dialog') is None and getattr(inc.get('call'), 'acc', None) == acc_obj:
                            pj_call = inc.get('call')
                            if pj_call:
                                for cid, ent in acc_calls.items():
                                    if ent.get('call') == pj_call:
                                        call = ent
                                        break
                            break
            log.debug_print("[TV CLICK] acc_name=%r key_str=%r call=%r state=%r" % (acc_name, key_str, bool(call), call.get('state') if call else None))
            if not call or call.get('state') != 'Ringing':
                log.debug_print("[TV CLICK] not Ringing or no call, return")
                return
            for i, inc in enumerate(self.incomingNeed):
                if inc.get('call') == call['call'] and inc.get('dialog') is None:
                    log.debug_print("[TV CLICK] OPEN DIALOG acc=%s" % (call['call'].acc.cfg.name,))
                    if i != 0:
                        self.incomingNeed[0], self.incomingNeed[i] = self.incomingNeed[i], self.incomingNeed[0]
                    self.tv.delete(iid)
                    if self.activeNow == line_text:
                        self.activeNow = ""
                    self.tv.selection_set((parent_iid,))
                    self._changeAccLine(force=True)
                    account.DialogInCall(call['call'].acc)
                    break
            else:
                log.debug_print("[TV CLICK] Ringing but no matching inc in incomingNeed (dialog not None?)")
        except Exception as e:
            log.debug_print("[TV CLICK] Exception: %r" % e)
