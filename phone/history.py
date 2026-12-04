# -*- coding: utf-8 -*-
"""Вкладка «Calls»: история звонков, автодополнение номера.

Миксин главного окна PhoneMain (application.py)."""

from tinydb import Query
from tinydb import TinyDB
from tkinter import messagebox as msgbox
import tkinter as tk

from phone.dialogs import ContactDialog
import paths
import log


class CallHistoryMixin:
    def cb_unfocus(self, ev=None):
        self.in_C_focus = False

    def cb_refresh(self, ev=None, onlyVals=False):
        self.in_C_focus = True
        try:
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    q = Query()
                    res = dbcalls.search(q.type == 'Outgoing')
            vals = []
            if res:
                res = list(reversed(res))[:5]
                for el in res:
                    vals.append(el['number'])
            if onlyVals:
                return vals
            self.c['values'] = vals
        except Exception:
            if onlyVals:
                return []
            try:
                self.c['values'] = []
            except Exception:
                log.swallowed()

    def tabchange(self, ev=None):
        tab_index = self.tab_control.index(self.tab_control.select())
        if tab_index == 1:
            self.updatetvcalls()
        elif tab_index == 2:
            self._updateContactsList()

    def updatetvcalls(self, search=None):
        self.tvcalls.delete(*self.tvcalls.get_children())
        try:
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    all_entries = list(reversed(dbcalls.all()))
        except Exception:
            all_entries = []
        for el in (all_entries if all_entries else []):
                doc_id = getattr(el, 'doc_id', None)
                if el["type"] == "Outgoing":
                    tp = "Out"
                else:
                    tp = "In"
                minutes = str(int(int(el["calltime"])/60))
                secs = str(int(int(el["calltime"])%60))
                if int(minutes) < 10:
                    minutes = "0"+minutes
                if int(secs) < 10:
                    secs = "0" + secs
                time = minutes + ":" + secs
                if self.findcals.get():
                    find = self.findcals.get()
                    if find in tp or find in el["number"] or find in time or find in el["Reason"]:
                        self.tvcalls.insert("", tk.END, iid=str(doc_id) if doc_id is not None else "", values=(tp, el["number"], time, el["Reason"]))
                else:
                    self.tvcalls.insert("", tk.END, iid=str(doc_id) if doc_id is not None else "", values=(tp, el["number"], time, el["Reason"]))
        try:
            self._createContextMenuCalls()
        except Exception:
            log.swallowed()
        self.tvcalls.bind('<3>', self._onTvRightClickCalls)

    def _onTvRightClickCalls(self, event):
        iid = self.tvcalls.identify_row(event.y)
        #iid = self.tv.identify('item', event.x, event.y)
        if iid:
            self.tvcalls.selection_set((iid,))
            acc = self._getSelectedAccount()
            if acc:
                self.menuCalls.post(event.x_root, event.y_root)

    def _createContextMenuCalls(self):
        self.menuCalls = tk.Menu(self.tvcalls, tearoff=False)
        labels = ['Call', 'Chat', 'Add to Contacts', '-', 'Delete', '-', 'Delete All...']
        for label in labels:
            if label == '-':
                self.menuCalls.add_separator()
            else:
                cmd = lambda arg=label: self._onAccContextMenuCall(arg)
                self.menuCalls.add_command(label=label, command=cmd)

    def _onAccContextMenuCall(self, label):
        acc = self._getSelectedAccount()
        if not acc:
            return
        selection = self.tvcalls.selection()
        if not selection and label not in ('Delete All...',):
            return

        if label == 'Call':
            slct = self.tvcalls.item(selection[0])['values'][1]
            self.c.set(slct)
            self.tab_control.select(self.tab1)
        elif label == 'Add to Contacts':
            number = str(self.tvcalls.item(selection[0])['values'][1])
            dlg = ContactDialog(self, {'name': '', 'number': number})
            if dlg.doModal():
                with TinyDB(paths.CONTACTS_DB_PATH) as db:
                    db.insert({'name': dlg.name, 'number': dlg.number})
                msgbox.showinfo('Contact', f"Contact '{dlg.name}' added")
        elif label == 'Chat':
            number = str(self.tvcalls.item(selection[0])['values'][1])
            if number.startswith('sip:') or number.startswith('sips:'):
                uri = number
            else:
                added = ';transport=TLS' if acc.cfg.transport == 'TLS' else ''
                uri = 'sip:%s@%s:%s%s' % (number, acc.cfg.regServer, acc.cfg.regPort, added)
            ch = acc.findChat(uri)
            if not ch:
                ch = acc.newChat(uri)
            ch.showWindow(show_text_chat=True)
        elif label == 'Delete':
            # Delete selected entry from calls history (iid = doc_id)
            iid = selection[0]
            try:
                with self._calls_db_lock:
                    with TinyDB(paths.CALLS_DB_PATH) as db:
                        db.remove(doc_ids=[int(iid)])
            except (ValueError, KeyError, Exception):
                pass
            self.updatetvcalls()
        elif label == 'Delete All...':
            if msgbox.askquestion('Delete All', 'Delete entire call history?', default=msgbox.NO) != 'yes':
                return
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as db:
                    db.purge()
            self.updatetvcalls()
            self.cb_refresh()
        else:
            assert not ("Unknown menu " + label)
