# -*- coding: utf-8 -*-
"""REST API: история звонков, контакты, чат.

Миксин главного окна PhoneMain (application.py)."""

import csv

from tinydb import TinyDB

import log
import paths


class ApiDataMixin:
    def apiGetHistory(self, limit=50):
        """Return call history from calls.json. limit=max number of entries. Each entry includes id (doc_id)."""
        try:
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    all_entries = list(reversed(dbcalls.all()))[:max(1, int(limit))]
                return [{
                    'id': e.doc_id,
                    'type': e.get('type', ''),
                    'number': e.get('number', ''),
                    'calltime': e.get('calltime', 0),
                    'reason': e.get('Reason', '')
                } for e in all_entries]
        except Exception:
            return []

    def apiRemoveHistoryEntry(self, entry_id):
        """Remove single history entry by id (doc_id)."""
        try:
            cid = int(entry_id)
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    dbcalls.remove(doc_ids=[cid])
            return True
        except Exception as e:
            log.debug_print('apiRemoveHistoryEntry error: %s' % e)
            return False

    def apiClearHistory(self):
        """Remove all history entries."""
        try:
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    dbcalls.truncate()
                return True
        except Exception as e:
            log.debug_print('apiClearHistory error: %s' % e)
            return False

    def apiGetContacts(self):
        """Return list of contacts from contacts.json. Each item: id (doc_id), name, number."""
        try:
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                contacts = db.all()
                return [{
                    'id': c.doc_id,
                    'name': c.get('name', '').strip(),
                    'number': c.get('number', '').strip(),
                } for c in contacts]
        except Exception:
            return []

    def apiAddContact(self, name, number):
        """Add contact. Returns contact id (doc_id) or None on error."""
        if not (name or number):
            return None
        try:
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                doc_id = db.insert({'name': (name or '').strip(), 'number': (number or '').strip()})
                self._updateContactsList()
                return doc_id
        except Exception as e:
            log.debug_print('apiAddContact error: %s' % e)
            return None

    def apiEditContact(self, contact_id, name=None, number=None):
        """Edit contact by id (doc_id). Pass only fields to change."""
        try:
            cid = int(contact_id)
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                contact = db.get(doc_id=cid)
                if not contact:
                    return False
                updates = {}
                if name is not None:
                    updates['name'] = (name or '').strip()
                if number is not None:
                    updates['number'] = (number or '').strip()
                if updates:
                    db.update(updates, doc_ids=[cid])
                    self._updateContactsList()
                return True
        except Exception as e:
            log.debug_print('apiEditContact error: %s' % e)
            return False

    def apiRemoveContact(self, contact_id):
        """Remove contact by id (doc_id)."""
        try:
            cid = int(contact_id)
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                db.remove(doc_ids=[cid])
                self._updateContactsList()
                return True
        except Exception as e:
            log.debug_print('apiRemoveContact error: %s' % e)
            return False

    def apiImportContacts(self, file_path):
        """Import contacts from CSV file. Returns count of imported contacts."""
        try:
            imported = 0
            with open(file_path, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                with TinyDB(paths.CONTACTS_DB_PATH) as db:
                    for row in reader:
                        name = row.get('name', row.get('Name', ''))
                        number = row.get('number', row.get('Number', row.get('phone', row.get('Phone', ''))))
                        if name and number:
                            db.insert({'name': name, 'number': str(number)})
                            imported += 1
            self._updateContactsList()
            return imported
        except Exception as e:
            log.debug_print('apiImportContacts error: %s' % e)
            return -1

    def apiExportContacts(self, file_path):
        """Export contacts to CSV file. Returns count of exported contacts."""
        try:
            with TinyDB(paths.CONTACTS_DB_PATH) as db:
                contacts = db.all()
            with open(file_path, 'w', encoding='utf-8', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=['name', 'number'])
                writer.writeheader()
                for contact in contacts:
                    writer.writerow({'name': contact.get('name', ''), 'number': contact.get('number', '')})
            return len(contacts)
        except Exception as e:
            log.debug_print('apiExportContacts error: %s' % e)
            return -1

    def apiSendChatMessage(self, account_name, number, message):
        """Send SIP MESSAGE. Returns True on success."""
        try:
            acc = self._findAccountByName(account_name)
            if not acc:
                return False
            # Build SIP URI
            if number.startswith('sip:') or number.startswith('sips:'):
                uri = number
            else:
                added = ';transport=TLS' if acc.cfg.transport == 'TLS' else ''
                uri = 'sip:%s@%s:%s%s' % (number, acc.cfg.regServer, acc.cfg.regPort, added)
            ch = acc.findChat(uri)
            if not ch:
                ch = acc.newChat(uri)
            ch.sendMessage(message)
            return True
        except Exception as e:
            log.debug_print('apiSendChatMessage error: %s' % e)
            return False

    def apiGetChatHistory(self, account_name, number, limit=50):
        """Get chat history for a number. Returns list of messages."""
        try:
            acc = self._findAccountByName(account_name)
            if not acc:
                return []
            # Build SIP URI
            if number.startswith('sip:') or number.startswith('sips:'):
                uri = number
            else:
                added = ';transport=TLS' if acc.cfg.transport == 'TLS' else ''
                uri = 'sip:%s@%s:%s%s' % (number, acc.cfg.regServer, acc.cfg.regPort, added)
            ch = acc.findChat(uri)
            if not ch:
                return []
            # Chat history is stored in chat object
            # This is a placeholder - actual implementation depends on chat.py structure
            return []
        except Exception as e:
            log.debug_print('apiGetChatHistory error: %s' % e)
            return []
