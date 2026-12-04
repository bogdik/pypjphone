# -*- coding: utf-8 -*-
"""Небольшие модальные диалоги главного окна."""
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox as msgbox

from tinydb import TinyDB

import paths
import log


# Chat open dialog: enter SIP URI or pick buddy/contact
class ChatOpenDialog(tk.Toplevel):
    def __init__(self, parent, acc):
        tk.Toplevel.__init__(self, parent)
        self.transient(parent)
        self.parent = parent
        self.acc = acc
        self.title('Open Chat')
        self.geometry('360x280')
        self.resizable(True, True)
        self.uri = ''
        self.isOk = False
        ttk.Label(self, text='SIP URI (e.g. sip:user@server):').grid(row=0, column=0, sticky='w', padx=10, pady=8)
        self.uriVar = tk.StringVar(value='')
        self.uriEntry = ttk.Entry(self, textvariable=self.uriVar, width=40)
        self.uriEntry.grid(row=1, column=0, padx=10, pady=2, sticky='ew')
        ttk.Label(self, text='Or pick buddy/contact:').grid(row=2, column=0, sticky='w', padx=10, pady=8)
        self.listbox = tk.Listbox(self, height=8, selectmode=tk.SINGLE)
        self.listbox.grid(row=3, column=0, padx=10, pady=2, sticky='nsew')
        scrl = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self.listbox.yview)
        scrl.grid(row=3, column=1, sticky='ns')
        self.listbox.configure(yscrollcommand=scrl.set)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)
        for bud in acc.buddyList:
            self.listbox.insert(tk.END, bud.cfg.uri)
        try:
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                for c in db.all():
                    uri = 'sip:%s@%s' % (c.get('number', ''), acc.cfg.regServer)
                    self.listbox.insert(tk.END, uri)
        except Exception:
            log.swallowed()
        self.listbox.bind('<Double-1>', lambda e: self._onPick())
        btnFrame = ttk.Frame(self)
        btnFrame.grid(row=4, column=0, columnspan=2, pady=10)
        ttk.Button(btnFrame, text='OK', command=self.onOk, width=10).pack(side='left', padx=5)
        ttk.Button(btnFrame, text='Cancel', command=self.onCancel, width=10).pack(side='left', padx=5)
        self.uriEntry.focus_set()
        self.bind('<Return>', lambda e: self.onOk())
        self.bind('<Escape>', lambda e: self.onCancel())

    def _onPick(self):
        sel = self.listbox.curselection()
        if sel:
            self.uriVar.set(self.listbox.get(sel[0]))

    def doModal(self):
        self.grab_set()
        self.parent.wait_window(self)
        return self.isOk

    def onOk(self):
        self.uri = self.uriVar.get().strip()
        if not self.uri:
            msgbox.showwarning('Chat', 'Enter SIP URI or pick a contact')
            return
        if not self.uri.startswith('sip:') and not self.uri.startswith('sips:'):
            self.uri = 'sip:' + self.uri
        self.isOk = True
        self.destroy()

    def onCancel(self):
        self.destroy()


# Contact Dialog for adding/editing contacts
class ContactDialog(tk.Toplevel):
    def __init__(self, parent, contact=None):
        tk.Toplevel.__init__(self, parent)
        self.transient(parent)
        self.parent = parent
        self.title('Edit Contact' if contact else 'Add Contact')
        self.geometry('300x120')
        self.resizable(False, False)
        
        self.name = contact.get('name', '') if contact else ''
        self.number = contact.get('number', '') if contact else ''
        self.isOk = False
        
        # Name
        ttk.Label(self, text='Name:').grid(row=0, column=0, sticky='e', padx=10, pady=10)
        self.nameVar = tk.StringVar(value=self.name)
        self.nameEntry = ttk.Entry(self, textvariable=self.nameVar, width=25)
        self.nameEntry.grid(row=0, column=1, padx=10, pady=10)
        
        # Number
        ttk.Label(self, text='Number:').grid(row=1, column=0, sticky='e', padx=10, pady=5)
        self.numberVar = tk.StringVar(value=self.number)
        self.numberEntry = ttk.Entry(self, textvariable=self.numberVar, width=25)
        self.numberEntry.grid(row=1, column=1, padx=10, pady=5)
        
        # Buttons
        btnFrame = ttk.Frame(self)
        btnFrame.grid(row=2, column=0, columnspan=2, pady=10)
        ttk.Button(btnFrame, text='OK', command=self.onOk, width=10).pack(side='left', padx=5)
        ttk.Button(btnFrame, text='Cancel', command=self.onCancel, width=10).pack(side='left', padx=5)
        
        self.nameEntry.focus_set()
        self.bind('<Return>', lambda e: self.onOk())
        self.bind('<Escape>', lambda e: self.onCancel())
    
    def doModal(self):
        self.grab_set()
        self.parent.wait_window(self)
        return self.isOk
    
    def onOk(self):
        self.name = self.nameVar.get().strip()
        self.number = self.numberVar.get().strip()
        if not self.name or not self.number:
            msgbox.showwarning('Validation', 'Name and Number are required')
            return
        self.isOk = True
        self.destroy()
    
    def onCancel(self):
        self.destroy()
