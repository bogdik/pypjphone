# -*- coding: utf-8 -*-
"""Вкладка «Contacts»: список, редактирование, импорт/экспорт CSV, открытие чата.

Миксин главного окна PhoneMain (application.py)."""

import csv

from tinydb import TinyDB
from tkinter import filedialog as fd
from tkinter import messagebox as msgbox
import tkinter as tk

from phone.dialogs import ContactDialog
import paths


class ContactsMixin:
    def _onChat(self):
        """Open chat with the number from the dial field (same as for calls)."""
        acc = self._getSelectedAccount()
        if not acc:
            msgbox.showinfo(self.title(), 'Select an account first')
            return
        number = self.c.get().strip()
        if not number:
            msgbox.showinfo(self.title(), 'Enter number in the dial field (same as for call)')
            return
        # Build SIP URI like for calls
        if number.startswith('sip:') or number.startswith('sips:'):
            uri = number
        else:
            added = ';transport=TLS' if acc.cfg.transport == 'TLS' else ''
            uri = 'sip:%s@%s:%s%s' % (number, acc.cfg.regServer, acc.cfg.regPort, added)
        ch = acc.findChat(uri)
        if not ch:
            ch = acc.newChat(uri)
        ch.showWindow(show_text_chat=True)

    # === Contacts Methods ===
    def _createContactsContextMenu(self):
        self.menuContacts = tk.Menu(self.tvcontacts, tearoff=False)
        labels = ['Call', 'Chat', 'Edit', 'Delete']
        for label in labels:
            cmd = lambda arg=label: self._onContactContextMenu(arg)
            self.menuContacts.add_command(label=label, command=cmd)

    def _onContactRightClick(self, event):
        iid = self.tvcontacts.identify_row(event.y)
        if iid:
            self.tvcontacts.selection_set((iid,))
            self.menuContacts.post(event.x_root, event.y_root)

    def _onContactContextMenu(self, label):
        if label == 'Call':
            self._onContactCall()
        elif label == 'Chat':
            self._onContactChat()
        elif label == 'Edit':
            self._onEditContact()
        elif label == 'Delete':
            self._onDeleteContact()

    def _onContactCall(self, ev=None):
        selection = self.tvcontacts.selection()
        if not selection:
            return
        acc = self._getSelectedAccount()
        if not acc:
            msgbox.showinfo(self.title(), 'No account selected')
            return
        number = self.tvcontacts.item(selection[0])['values'][1]
        self.c.set(str(number))
        self.tab_control.select(self.tab1)
        self.makeCall(forced=True)

    def _onContactChat(self):
        selection = self.tvcontacts.selection()
        if not selection:
            return
        acc = self._getSelectedAccount()
        if not acc:
            msgbox.showinfo(self.title(), 'No account selected')
            return
        number = str(self.tvcontacts.item(selection[0])['values'][1])
        if number.startswith('sip:') or number.startswith('sips:'):
            uri = number
        else:
            added = ';transport=TLS' if acc.cfg.transport == 'TLS' else ''
            uri = 'sip:%s@%s:%s%s' % (number, acc.cfg.regServer, acc.cfg.regPort, added)
        ch = acc.findChat(uri)
        if not ch:
            ch = acc.newChat(uri)
        ch.showWindow(show_text_chat=True)

    def _updateContactsList(self, ev=None):
        self.tvcontacts.delete(*self.tvcontacts.get_children())
        search = self.findcontacts.get().lower()
        with TinyDB(paths.CONTACTS_DB_PATH) as db:
            for contact in db.all():
                name = contact.get('name', '')
                number = contact.get('number', '')
                if search:
                    if search in name.lower() or search in str(number).lower():
                        self.tvcontacts.insert("", tk.END, iid=contact.doc_id, values=(name, number))
                else:
                    self.tvcontacts.insert("", tk.END, iid=contact.doc_id, values=(name, number))

    def _onAddContact(self):
        dlg = ContactDialog(self, None)
        if dlg.doModal():
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                db.insert({'name': dlg.name, 'number': dlg.number})
            self._updateContactsList()

    def _onEditContact(self):
        selection = self.tvcontacts.selection()
        if not selection:
            msgbox.showinfo(self.title(), 'Select a contact to edit')
            return
        doc_id = int(selection[0])
        with TinyDB(paths.CONTACTS_DB_PATH) as db:
            contact = db.get(doc_id=doc_id)
        if not contact:
            return
        dlg = ContactDialog(self, contact)
        if dlg.doModal():
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                db.update({'name': dlg.name, 'number': dlg.number}, doc_ids=[doc_id])
            self._updateContactsList()

    def _onDeleteContact(self):
        selection = self.tvcontacts.selection()
        if not selection:
            msgbox.showinfo(self.title(), 'Select a contact to delete')
            return
        doc_id = int(selection[0])
        name = self.tvcontacts.item(selection[0])['values'][0]
        if msgbox.askquestion('Delete contact?', f"Delete contact '{name}'?", default=msgbox.NO) != 'yes':
            return
        with TinyDB(paths.CONTACTS_DB_PATH) as db:
            db.remove(doc_ids=[doc_id])
        self._updateContactsList()

    def _onImportContacts(self):
        filename = fd.askopenfilename(
            title='Import Contacts',
            filetypes=[('CSV files', '*.csv'), ('All files', '*.*')]
        )
        if not filename:
            return
        try:
            imported = 0
            with open(filename, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                with TinyDB(paths.CONTACTS_DB_PATH) as db:
                    for row in reader:
                        name = row.get('name', row.get('Name', ''))
                        number = row.get('number', row.get('Number', row.get('phone', row.get('Phone', ''))))
                        if name and number:
                            db.insert({'name': name, 'number': str(number)})
                            imported += 1
            self._updateContactsList()
            msgbox.showinfo('Import', f'Imported {imported} contacts')
        except Exception as e:
            msgbox.showerror('Import Error', str(e))

    def _onExportContacts(self):
        filename = fd.asksaveasfilename(
            title='Export Contacts',
            defaultextension='.csv',
            filetypes=[('CSV files', '*.csv'), ('All files', '*.*')]
        )
        if not filename:
            return
        try:
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                contacts = db.all()
            with open(filename, 'w', encoding='utf-8', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=['name', 'number'])
                writer.writeheader()
                for contact in contacts:
                    writer.writerow({'name': contact.get('name', ''), 'number': contact.get('number', '')})
            msgbox.showinfo('Export', f'Exported {len(contacts)} contacts to {filename}')
        except Exception as e:
            msgbox.showerror('Export Error', str(e))
