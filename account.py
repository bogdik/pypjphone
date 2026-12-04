import sys
import time
from tinydb import TinyDB
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox as msgbox

import random
import pjsua2 as pj
import accountsetting
from accountconfig import AccountConfig
import log
import paths
import call
import chat
try:
    import rest_api
except ImportError:
    rest_api = None

write = getattr(sys.stdout, 'write', lambda s: None)

class DialogTransfer(tk.Toplevel):

    def __init__(self, parent, currCall):
        self.parent = parent
        self.timestart = time.time()

        tk.Toplevel.__init__(self, self.parent)
        self.currCall = currCall
        ci = self.currCall.getInfo()
        self.number = ci.remoteContact.split("@")[0].split(":")[1]
        self.transient(self.parent)
        self.numTransfer = tk.StringVar(value="")
        self.geometry("300x200+300+300")
        self.title('Transfer Call')
        self.frm = ttk.Frame(self, relief=tk.RAISED, borderwidth=1)
        msg = "Сall from %s transfer to" % self.number
        lbl = ttk.Label(self.frm, text=msg)
        lbl.config(anchor=tk.CENTER)
        lbl.pack(anchor='center')
        num = ttk.Entry(self.frm, textvariable=self.numTransfer, width=32)
        num.pack(anchor='center')
        self.frm.pack(fill=tk.BOTH, expand=True)
        self.closeButton = ttk.Button(self, text="Cancel", command=self.onCancel)
        self.closeButton.pack(side=tk.RIGHT, padx=5, pady=5)
        self.okButton = ttk.Button(self, text="Transfer", command=self.onOk)
        self.okButton.pack(side=tk.RIGHT)

    def onOk(self):
        addedtocall = ""
        if self.currCall.acc.cfg.transport == "TLS":
            addedtocall = ";transport=TLS"
        cparam=pj.CallOpParam(True)
        cparam.statusCode = pj.PJSIP_SC_DECLINE
        self.currCall.xfer('sip:' + self.numTransfer.get() + '@' + self.currCall.acc.cfg.regServer + ':' + str(self.currCall.acc.cfg.regPort) + addedtocall,
                  cparam)
        cparam.statusCode = pj.PJSIP_SC_OK
        self.currCall.hangup(cparam)
        self.destroy()

    def onCancel(self):
        self.destroy()


def _parse_display_name(remote_uri):
    """Из 'Display Name' <sip:user@host> или sip:user@host извлечь отображаемое имя."""
    if not remote_uri:
        return ''
    s = (remote_uri or '').strip()
    if '<' in s and '>' in s:
        name = s.split('<')[0].strip().strip('"')
        if name:
            return name
    # иначе номер/часть до @
    for sep in ('@', ':', '<'):
        if sep in s:
            part = s.split(sep)[0].strip().strip('"')
            if part and not part.startswith('sip'):
                return part
    return s or ''


class DialogInCall(tk.Toplevel):
    """
    Окно входящего вызова в стиле MicroSIP: Display Name, SIP, To:, Answer / Answer with Video / Decline.
    """
    def __init__(self, parent):
        self.parent = parent
        self.timestart = time.time()
        tk.Toplevel.__init__(self, self.parent.app)
        self.currCall = self.parent.app.incomingNeed[0]['call']
        ci = self.currCall.getInfo()
        self.number = (ci.remoteContact or '').split("@")[0].split(":")[-1] if (ci.remoteContact or '').find("@") >= 0 else (ci.remoteContact or '')
        self.currCall.peerUri = getattr(ci, 'remoteUri', None) or getattr(ci, 'remoteContact', '') or ''
        remote_uri = getattr(ci, 'remoteUri', None) or getattr(ci, 'remoteContact', '') or ''
        local_uri = getattr(ci, 'localUri', None) or self.parent.cfg.idUri or ''
        display_name = _parse_display_name(remote_uri) or self.number or remote_uri
        caller_sip = remote_uri if remote_uri else ('sip:' + self.number if self.number else '')
        self.transient(self.parent.app)
        self.resizable(False, False)
        self.geometry("380x280+300+300")
        self.title('Incoming Call')
        self.protocol('WM_DELETE_WINDOW', self._onCloseWindow)
        if getattr(self.parent.app, 'always_on_top_incoming', False):
            self.attributes('-topmost', True)

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)

        # Крупно: имя звонящего (Display Name)
        lbl_name = ttk.Label(frm, text=display_name, font=('', 14, 'bold'))
        lbl_name.pack(anchor=tk.CENTER, pady=(0, 4))

        # Строка: SIP звонящего
        lbl_sip = ttk.Label(frm, text=caller_sip, font=('', 9))
        lbl_sip.pack(anchor=tk.CENTER, pady=2)

        # Строка: To: наш URI
        to_text = (local_uri or '').strip()
        if to_text:
            lbl_to = ttk.Label(frm, text='To: ' + to_text, font=('', 9))
            lbl_to.pack(anchor=tk.CENTER, pady=2)

        # Кнопки: Answer (зелёный), Answer with Video (оранжевый), Decline (красный)
        btn_frm = ttk.Frame(frm)
        btn_frm.pack(pady=16)
        btn_accept = tk.Button(btn_frm, text="Answer", width=10, bg='#2e7d32', fg='white', activebackground='#1b5e20', activeforeground='white', relief=tk.RAISED, bd=2, command=lambda: self._answer(with_video=False), cursor='hand2')
        btn_accept.pack(side=tk.LEFT, padx=4)
        btn_video = tk.Button(btn_frm, text="Answer with Video", width=18, bg='#ef6c00', fg='white', activebackground='#e65100', activeforeground='white', relief=tk.RAISED, bd=2, command=lambda: self._answer(with_video=True), cursor='hand2')
        btn_video.pack(side=tk.LEFT, padx=4)
        btn_decline = tk.Button(btn_frm, text="Decline", width=10, bg='#c62828', fg='white', activebackground='#b71c1c', activeforeground='white', relief=tk.RAISED, bd=2, command=self.onCancel, cursor='hand2')
        btn_decline.pack(side=tk.LEFT, padx=4)

        # Подсказка: закрыть окно = только скрыть попап, звонок продолжает звонить (ответить можно из главного окна)
        hint = ttk.Label(frm, text='close window to ignore (call keeps ringing)', font=('', 8), foreground='gray')
        hint.pack(side=tk.BOTTOM, pady=(8, 0))

        self.parent.app.incomingNeed[0]['dialog'] = self
        self.parent.app.incomingNeed[0]['number'] = self.number
        self.parent.app.incomingNeed[0]['timestart'] = self.timestart

    def _onCloseWindow(self):
        """Закрытие окна по крестику = игнор: скрыть попап и остановить рингтон, звонок не отклонять — ответить можно из списка."""
        if getattr(self, '_closed', False):
            return
        self._closed = True
        # Остановить рингтон при игноре
        try:
            if getattr(self.currCall, 'playerIncoming', None) and getattr(self.currCall, 'incomingRingExtra', None):
                self.currCall.playerIncoming.stopTransmit(self.currCall.incomingRingExtra)
            self.currCall.playerIncoming = None
            if getattr(self.currCall, 'incomingRingExtra', None):
                self.currCall.incomingRingExtra.close()
            self.currCall.incomingRingExtra = None
        except Exception:
            log.swallowed()
        # Убрать ссылку на диалог
        if getattr(self.parent.app, 'incomingNeed', None) and len(self.parent.app.incomingNeed) > 0 and self.parent.app.incomingNeed[0].get('dialog') == self:
            self.parent.app.incomingNeed[0]['dialog'] = None
        # Добавить звонок в список как "In" (звенит): по клику откроется окно приёма снова
        self.parent.app.addRingingLine(self.parent.cfg.name, self.parent.prm.callId, self.number)
        if rest_api:
            rest_api.send_event(self.parent.app, "incoming_ignored", account=self.parent.cfg.name, number=self.number)
        self.destroy()

    def _answer(self, with_video=True):
        if with_video:
            try:
                if not self.parent.app._hasVideoDevice():
                    msgbox.showinfo(self.parent.app.title(), 'Video device not found, answering with audio only')
                    with_video = False
                else:
                    self.parent.app._applyVideoCaptureDevice(self.parent)
            except Exception:
                with_video = False
        # Помечаем, что этот звонок изначально с видео (или без) — onCallMediaState будет учитывать это.
        try:
            setattr(self.currCall, 'enable_video', bool(with_video))
        except Exception:
            log.swallowed()
        self.parent.call_prm.statusCode = pj.PJSIP_SC_OK
        self.parent.call_prm.opt.audioCount = 1
        self.parent.call_prm.opt.videoCount = 1 if with_video else 0
        if self.parent.cfg.name not in self.parent.app.activeCalls:
            self.parent.app.activeCalls[self.parent.cfg.name] = {}
        entry = self.parent.app.activeCalls[self.parent.cfg.name].get(self.parent.prm.callId)
        if entry:
            entry['state'] = 'Active'
            entry.update({'call': self.currCall, 'number': self.number, 'timestart': self.timestart})
        else:
            self.parent.app.activeCalls[self.parent.cfg.name][self.parent.prm.callId] = {
                'type': 'Incoming', 'call': self.currCall, 'timestart': self.timestart, 'calltime': 0,
                'state': 'Active', 'rxMute': False, 'rxVolume': 100, 'txMute': False, 'txVolume': 100, 'number': self.number
            }
        keyAcc, key = self.parent.cfg.name, self.parent.prm.callId
        try:
            if getattr(self.currCall, 'playerIncoming', None) and getattr(self.currCall, 'incomingRingExtra', None):
                self.currCall.playerIncoming.stopTransmit(self.currCall.incomingRingExtra)
            self.currCall.playerIncoming = None
            if getattr(self.currCall, 'incomingRingExtra', None):
                self.currCall.incomingRingExtra.close()
            self.currCall.incomingRingExtra = None
        except Exception:
            log.swallowed()
        self.currCall.answer(self.parent.call_prm)
        self.parent.app.incomingNeed.pop(0)

        # Изначальная логика: линия добавляется после приёма — одна линия, сразу делаем её активной
        self.parent.app.addCallLineAndSelect(keyAcc, key, self.number)
        if rest_api:
            rest_api.send_event(self.parent.app, "call_answered", account=self.parent.cfg.name, number=self.number)
        self.destroy()

    def onCancel(self):
        if getattr(self, '_declined', False):
            try:
                self.destroy()
            except tk.TclError:
                pass
            return
        self._declined = True  # явный Decline — отклоняем звонок
        try:
            self.parent.call_prm.statusCode = pj.PJSIP_SC_BUSY_HERE
            self.currCall.hangup(self.parent.call_prm)
        except Exception:
            log.swallowed()
        try:
            if getattr(self.currCall, 'playerIncoming', None) and getattr(self.currCall, 'incomingRingExtra', None):
                self.currCall.playerIncoming.stopTransmit(self.currCall.incomingRingExtra)
            self.currCall.playerIncoming = None
            if getattr(self.currCall, 'incomingRingExtra', None):
                self.currCall.incomingRingExtra.close()
            self.currCall.incomingRingExtra = None
        except Exception:
            log.swallowed()
        if getattr(self.parent.app, 'incomingNeed', None) and len(self.parent.app.incomingNeed) > 0 and self.parent.app.incomingNeed[0].get('dialog') == self:
            self.parent.app.incomingNeed.pop(0)
        try:
            lock = getattr(self.parent.app, '_calls_db_lock', None)
            if lock:
                with lock:
                    with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                        dbcalls.insert(
                            {'type': "Incoming", 'timestart': self.timestart, 'calltime': 0,
                             'Reason': getattr(self.currCall, 'lastReason', ''), 'number': self.number})
            else:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    dbcalls.insert(
                        {'type': "Incoming", 'timestart': self.timestart, 'calltime': 0,
                         'Reason': getattr(self.currCall, 'lastReason', ''), 'number': self.number})
        except Exception:
            log.swallowed()
        self.destroy()


# Account class
class Account(pj.Account):
    """
    High level Python Account object, derived from pjsua2's Account object.
    """
    def __init__(self, app):
        pj.Account.__init__(self)
        self.app = app
        self.randId = random.randint(1, 9999)
        self.cfg = AccountConfig()
        self.prm = None
        self.call_prm = None
        self.cfgChanged = False
        self.buddyList = []
        self.chatList = []
        self.deleting = False

    def statusText(self):
        status = '?'
        if self.isValid():
            ai = self.getInfo()
            if ai.regLastErr:
                status = self.app.ep.utilStrError(ai.regLastErr)
            elif ai.regIsActive:
                if ai.onlineStatus:
                    if len(ai.onlineStatusText):
                        status = ai.onlineStatusText
                    else:
                        status = "Online"
                else:
                    status = "Registered"
            else:
                if ai.regIsConfigured:
                    if ai.regStatus/100 == 2:
                        status = "Unregistered"
                    else:
                        status = ai.regStatusText
                else:
                    status = "Doesn't register"
        else:
            status = '- not created -'
        return status

    @log.pj_callback
    def onRegState(self, prm):
        self.app.updateAccount(self)

    def onOutgoingCall(self, number, dtmf_after_connect=None, with_video=False):
        log.debug_print("Outgoing call")
        if with_video:
            self.app._applyVideoCaptureDevice(self)
        c = call.Call(self)
        # Помечаем, что этот звонок изначально с видео (или без) — onCallMediaState будет учитывать это.
        try:
            setattr(c, 'enable_video', bool(with_video))
        except Exception:
            log.swallowed()
        addedtocall = ""
        if self.cfg.transport == "TLS":
            addedtocall = ";transport=TLS"
        dest_uri = 'sip:'+number+'@'+self.cfg.regServer+':'+str(self.cfg.regPort)+addedtocall
        c.peerUri = dest_uri
        call_param = pj.CallOpParam(True)
        call_param.opt.audioCount = 1
        call_param.opt.videoCount = 1 if with_video else 0
        c.makeCall(dest_uri, call_param)
        self.app.dial["bg"] = "red"
        self.app.dial["text"]="Hangup"
        if not self.cfg.name in self.app.activeCalls.keys():
            self.app.activeCalls[self.cfg.name] = {}
        entry = {'type': 'Outgoing', 'call': c, 'timestart': time.time(), 'calltime': 0,'state': 'Progress', 'rxMute': False, 'rxVolume': 100,'txMute': False,'txVolume': 100, 'number': number}
        if getattr(self.app, '_conf_accounts', None) and self.cfg.name in self.app._conf_accounts:
            entry['orig_type'] = entry['type']
            entry['type'] = 'Conf'
        if dtmf_after_connect:
            entry['pending_dtmf'] = dtmf_after_connect
        self.app.activeCalls[self.cfg.name][c.getId()] = entry
        vec = 'Out'
        if getattr(self.app, '_conf_accounts', None) and self.cfg.name in self.app._conf_accounts:
            vec = 'Conf'
        self.app.tv.insert(self.app.tv.selection()[0], 'end', text=str(self.cfg.name) + "^" + str(c.getId()), values=(vec, number), open=True)
        for keyAcc, accs in list(self.app.activeCalls.items()):
            for key, cl in list(accs.items()):
                accs = self.app.tv.get_children()
                for acc in accs:
                    if self.app.tv.item(acc, 'text') == keyAcc:
                        for line in self.app.tv.get_children(acc):
                            if self.app.tv.item(line, 'text') == str(keyAcc) + '^' + str(key):
                                log.debug_print("LINE STATUS ")
                                if self.app.tv.item(acc)['values'][1] == "Unregistered":
                                    #if msgbox.askquestion("Account unregistered", "Register account to out call?",default=msgbox.YES) == u'yes':
                                    self.app._onAccContextMenu('Reregister')
                                self.app.tv.selection_set(line)
                                # Конференционная кнопка остаётся активной; автoответ блокируем
                                self.app.aanswBtn.state(["disabled"])

        self.app.activeNow = str(self.cfg.name) + "^" + str(c.getId())
        if rest_api:
            payload = {"account": self.cfg.name, "number": number}
            if dtmf_after_connect:
                payload["dtmf_after_connect"] = [{"pause_ms": p, "digits": d} for p, d in dtmf_after_connect]
            rest_api.send_event(self.app, "outgoing_call", **payload)

        # Если для аккаунта уже включён Conf-режим — сразу сводим все его звонки в конференцию
        if getattr(self.app, '_conf_accounts', None) and self.cfg.name in self.app._conf_accounts:
            try:
                self.app.apiConference(self.cfg.name)
            except Exception:
                log.swallowed()

    @log.pj_callback
    def onIncomingCall(self, prm):
        log.debug_print("Incoming call")
        self.prm = prm
        c = call.Call(self, call_id=self.prm.callId)
        ci = c.getInfo()
        number = ci.remoteContact.split("@")[0].split(":")[1]
        if self.app.minimized:
            self.app._notify_tray("Incoming call", "From " + number)
            self.app.showWindow()
        if rest_api:
            rest_api.send_event(self.app, "incoming_call", account=self.cfg.name, number=number)
        self.call_prm = pj.CallOpParam(True)
        if self.cfg.dnd:
            c.statusCode = pj.PJSIP_SC_BUSY_HERE
            c.hangup(self.call_prm)
            try:
                lock = getattr(self.app, '_calls_db_lock', None)
                if lock:
                    with lock:
                        with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                            dbcalls.insert(
                                {'type': "Incoming", 'timestart': time.time(), 'calltime': 0,
                                 'Reason': c.lastReason, 'number': number})
                else:
                    with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                        dbcalls.insert(
                            {'type': "Incoming", 'timestart': time.time(), 'calltime': 0,
                             'Reason': c.lastReason, 'number': number})
            except Exception:
                log.swallowed()
            if rest_api:
                rest_api.send_event(self.app, "incoming_rejected", account=self.cfg.name, number=number, reason="dnd")
            return True
        if self.cfg.autoAnswer:
            if not self.cfg.name in self.app.activeCalls.keys():
                self.app.activeCalls[self.cfg.name] = {}
            c.peerUri = getattr(ci, 'remoteUri', None) or getattr(ci, 'remoteContact', '') or ''
            # Входящие не помечаем как Conf автоматически — только через правый клик "Add to conference"
            entry = {'type': 'Incoming',
                     'call': c,
                     'timestart': time.time(),
                     'calltime': 0,
                     'state': 'Active',
                     'rxMute': False,
                     'rxVolume': 100,
                     'txMute': False,
                     'txVolume': 100,
                     'number': number}
            self.app.activeCalls[self.cfg.name][self.prm.callId] = entry
            accs = self.app.tv.get_children()
            for acc in accs:
                if self.app.tv.item(acc, 'text') == self.cfg.name:
                    self.app.tv.insert(acc, 'end',
                                              text=str(self.cfg.name) + "^" + str(self.prm.callId),
                                              values=('In', number), open=True)
                    for keyAcc, accs in list(self.app.activeCalls.items()):
                        for key, cl in list(accs.items()):
                            accs = self.app.tv.get_children()
                            for acc in accs:
                                if self.app.tv.item(acc, 'text') == keyAcc:
                                    for line in self.app.tv.get_children(acc):
                                        if self.app.tv.item(line, 'text') == str(keyAcc) + '^' + str(key):
                                            self.app.tv.selection_set(line)
                                            self.app.activeNow = str(keyAcc) + '^' + str(key)
                                            self.app._changeAccLine(force=True)
                self.call_prm.statusCode = pj.PJSIP_SC_RINGING
                self.call_prm.opt.audioCount = 1
                self.call_prm.opt.videoCount = 1
                c.answer(self.call_prm)
                self.call_prm.statusCode = pj.PJSIP_SC_OK
                c.answer(self.call_prm)
                # Левая кнопка теперь Conf во время активного звонка, не блокируем её
                self.app.aanswBtn.state(["disabled"])
            if rest_api:
                rest_api.send_event(self.app, "call_answered", account=self.cfg.name, number=number)
            return True
        c.incomingRing = True
        self.call_prm.statusCode = pj.PJSIP_SC_RINGING
        self.call_prm.opt.audioCount = 1
        self.call_prm.opt.videoCount = 1
        c.answer(self.call_prm)
        self.app.incomingNeed.append({'call': c, 'dialog': None})
        # Входящий: только в activeCalls и диалог. Линию в список добавляем после ответа (в _answer), чтобы была одна линия и она сразу активна.
        if self.cfg.name not in self.app.activeCalls:
            self.app.activeCalls[self.cfg.name] = {}
        entry = {
            'type': 'Incoming', 'call': c, 'timestart': time.time(), 'calltime': 0,
            'state': 'Ringing', 'rxMute': False, 'rxVolume': 100, 'txMute': False, 'txVolume': 100, 'number': number}
        self.app.activeCalls[self.cfg.name][self.prm.callId] = entry
        DialogInCall(self)

    def findChat(self, uri_str):
        """Find chat by participant URI."""
        for ch in self.chatList:
            if ch.isUriParticipant(chat.ParseSipUri(uri_str)):
                return ch
        return None

    def newChat(self, uri):
        """Create new chat with participant URI (string or SipUri)."""
        ch = chat.Chat(self.app, self, uri)
        self.chatList.append(ch)
        return ch

    @log.pj_callback
    def onInstantMessage(self, prm):
        ch = self.findChat(prm.fromUri)
        if not ch:
            ch = self.newChat(prm.fromUri)
        ch.showWindow()
        ch.addMessage(prm.fromUri, prm.msgBody)

    @log.pj_callback
    def onInstantMessageStatus(self, prm):
        if prm.code / 100 == 2:
            return
        ch = self.findChat(prm.toUri)
        if not ch:
            return
        ch.addMessage(None, "Failed sending message to '%s': %s" % (prm.toUri, prm.reason))

    @log.pj_callback
    def onTypingIndication(self, prm):
        ch = self.findChat(prm.fromUri)
        if not ch:
            return
        ch.setTypingIndication(prm.fromUri, prm.isTyping)


# Account frame, to list accounts
class AccountListFrame(ttk.Frame):
    """
    This implements a Frame which contains account list and buttons to operate
    on them (Add, Modify, Delete, etc.).
    """
    def __init__(self, parent, app, acc_list = []):
        ttk.Frame.__init__(self, parent, name='acclist')
        self.app = app
        self.accList = acc_list
        self.accDeletedList = []
        self.pack(expand='yes', fill='both')
        self._createWidgets()
        for acc in self.accList:
            self._showAcc(acc)

    def _createWidgets(self):
        self.tv = ttk.Treeview(self, columns=('ID', 'Registrar', 'Default'), selectmode='browse')
        self.tv.heading('#0', text='Priority')
        self.tv.heading(0, text='ID')
        self.tv.heading(1, text='Registrar')
        self.tv.heading(2, text='Default?')
        self.tv.column('#0', width=60)
        self.tv.column(0, width=300)
        self.tv.column(1, width=200)
        self.tv.column(2, width=60)
        self.tv.grid(column=0, row=0, rowspan=4, padx=5, pady=5)

        ttk.Button(self, text='Add..', command=self._onBtnAdd).grid(column=1, row=0, padx=5)
        ttk.Button(self, text='Settings..', command=self._onBtnSettings).grid(column=1, row=1)
        ttk.Button(self, text='Set Default', command=self._onBtnSetDefault).grid(column=1, row=2)
        ttk.Button(self, text='Delete..', command=self._onBtnDelete).grid(column=1, row=3)

    def _showAcc(self, acc):
        is_default = 'Yes' if acc.isValid() and acc.isDefault() else ''
        values = (acc.cfg.idUri, acc.cfg.regConfig.registrarUri, is_default)
        self.tv.insert('', 0, str(acc.randId), open=True, text=str(acc.cfg.priority), values=values)

    def updateAccount(self, acc):
        is_default = 'Yes' if acc.isValid() and acc.isDefault() else ''
        values = (acc.cfg.idUri, acc.cfg.regConfig.registrarUri, is_default)
        self.tv.item(str(acc.randId), text=str(acc.cfg.priority), values=values)

    def _getSelectedAcc(self):
        items = self.tv.selection()
        if not items:
            return None
        iid = int(items[0])
        return [acc for acc in self.accList if acc.randId==iid][0]

    def _onBtnAdd(self):
        cfg = pj.AccountConfig()
        dlg = accountsetting.Dialog(self.master, cfg)
        if dlg.doModal():
            acc = Account(self.app)
            acc.cfg = cfg
            self._showAcc(acc)
            self.accList.append(acc)
            self.cfgChanged = True

    def _onBtnSettings(self):
        acc = self._getSelectedAcc()
        if not acc:
            return
        dlg = accountsetting.Dialog(self.master, acc.cfg)
        if dlg.doModal():
            self.updateAccount(acc)
            self.cfgChanged = True

    def _onBtnDelete(self):
        acc = self._getSelectedAcc()
        if not acc:
            return
        msg = "Do you really want to delete account '%s'" % acc.cfg.idUri
        if msgbox.askquestion('Delete account?', msg, default=msgbox.NO) != u'yes':
            return
        self.accList.remove(acc)
        self.accDeletedList.append(acc)
        self.tv.delete((str(acc.randId),))

    def _onBtnSetDefault(self):
        acc = self._getSelectedAcc()
        if not acc:
            return
        if acc.isValid():
            acc.setDefault()
        for acc in self.accList:
            self.updateAccount(acc)
