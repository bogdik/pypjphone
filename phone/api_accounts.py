# -*- coding: utf-8 -*-
"""REST API: аккаунты, buddies, DND/автоответ, регистрация, presence.

Миксин главного окна PhoneMain (application.py)."""

import pjsua2 as pj

from buddyconfig import BuddyConfig
from phone.compat import rest_api
import accountconfig
import log


class ApiAccountsMixin:
    def _findAccountByName(self, account_name):
        for acc in self.accList:
            if (acc.cfg.name or '').strip() == (account_name or '').strip():
                return acc
        return None

    def _findBuddyById(self, acc, buddy_id):
        """Find buddy in account by randId (or by id from API)."""
        bid = int(buddy_id) if buddy_id is not None else None
        if bid is None:
            return None
        for bud in (acc.buddyList or []):
            if getattr(bud, 'randId', None) == bid:
                return bud
        return None

    def apiGetBuddies(self, account_name):
        """Return list of fast dial entries for account. Each item: id, name, number, type, uri."""
        acc = self._findAccountByName(account_name)
        if not acc:
            return None
        result = []
        for bud in (acc.buddyList or []):
            result.append({
                'id': getattr(bud, 'randId', 0),
                'name': (bud.cfg.name or '').strip(),
                'number': (bud.cfg.number or '').strip(),
                'type': (bud.cfg.type or 'Speed Dial').strip(),
                'uri': (bud.cfg.uri or '').strip(),
            })
        return result

    def apiAddBuddy(self, account_name, name=None, number=None, entry_type='Speed Dial', config_dict=None):
        """Add fast dial entry. name, number required; entry_type: Speed Dial, Transfer, BLF. Or pass config_dict with name, number, type."""
        if config_dict:
            name = config_dict.get('name') or config_dict.get('number') or ''
            number = config_dict.get('number') or config_dict.get('name') or ''
            entry_type = config_dict.get('type') or config_dict.get('entry_type') or 'Speed Dial'
        acc = self._findAccountByName(account_name)
        if not acc or not (name or number):
            return False
        try:
            added = ';transport=TLS' if (acc.cfg.transport == 'TLS') else ''
            uri = 'sip:%s@%s:%s%s' % (
                (number or '').strip(),
                acc.cfg.regServer or '',
                int(acc.cfg.regPort) if acc.cfg.regPort else 5060,
                added,
            )
            cfg = BuddyConfig()
            cfg.uri = uri
            cfg.name = (name or number or '').strip()
            cfg.number = (number or '').strip()
            cfg.type = (entry_type or 'Speed Dial').strip()
            cfg.subscribe = (cfg.type == 'BLF')
            self._createBuddy(acc, cfg, None)
            self.saveConfig()
            return True
        except Exception as e:
            log.debug_print('apiAddBuddy error: %s' % e)
            return False

    def apiEditBuddy(self, account_name, buddy_id, name=None, number=None, entry_type=None, config_dict=None):
        """Edit fast dial entry by id. Pass only fields to change. Or pass config_dict with name, number, type."""
        if config_dict:
            if name is None:
                name = config_dict.get('name')
            if number is None:
                number = config_dict.get('number')
            if entry_type is None:
                entry_type = config_dict.get('type') or config_dict.get('entry_type')
        acc = self._findAccountByName(account_name)
        bud = self._findBuddyById(acc, buddy_id) if acc else None
        if not bud:
            return False
        try:
            cfg = bud.cfg
            new_name = (name if name is not None else cfg.name or '').strip()
            new_number = (number if number is not None else cfg.number or '').strip()
            new_type = (entry_type if entry_type is not None else cfg.type or 'Speed Dial').strip()
            added = ';transport=TLS' if (acc.cfg.transport == 'TLS') else ''
            new_uri = 'sip:%s@%s:%s%s' % (
                new_number,
                acc.cfg.regServer or '',
                int(acc.cfg.regPort) if acc.cfg.regPort else 5060,
                added,
            )
            uri_changed = (new_uri != (cfg.uri or ''))
            cfg.name = new_name
            cfg.number = new_number
            cfg.type = new_type
            cfg.subscribe = (new_type == 'BLF')
            cfg.uri = new_uri
            if uri_changed:
                iid = 'buddy' + str(bud.randId)
                if getattr(bud, 'button', None):
                    bud.button.destroy()
                acc.buddyList.remove(bud)
                try:
                    bud.setSubscription(False)
                except Exception:
                    log.swallowed()
                bud.deleting = True
                self._createBuddy(acc, cfg, None)
            else:
                self.updateBuddy(bud, None)
            self.saveConfig()
            return True
        except Exception as e:
            log.debug_print('apiEditBuddy error: %s' % e)
            return False

    def apiRemoveBuddy(self, account_name, buddy_id):
        """Remove fast dial entry by id."""
        acc = self._findAccountByName(account_name)
        bud = self._findBuddyById(acc, buddy_id) if acc else None
        if not bud:
            return False
        try:
            iid = 'buddy' + str(bud.randId)
            acc.buddyList.remove(bud)
            if bud.button:
                bud.button.destroy()
            try:
                bud.setSubscription(False)
            except Exception:
                log.swallowed()
            bud.deleting = True
            self.saveConfig()
            return True
        except Exception as e:
            log.debug_print('apiRemoveBuddy error: %s' % e)
            return False

    def apiSetDnd(self, account_name, enabled):
        acc = self._findAccountByName(account_name)
        if not acc:
            return False
        acc.cfg.dnd = bool(enabled)
        cur = self._getSelectedAccount()
        if cur and cur.cfg.name == acc.cfg.name:
            if acc.cfg.presConfig.publishEnabled:
                self._onAccContextMenu("Busy" if acc.cfg.dnd else "Online")
            self._updateConfButtonIcon()
        self.saveConfig()
        if rest_api:
            rest_api.send_event(self, 'dnd_changed', account=acc.cfg.name, enabled=acc.cfg.dnd)
        try:
            self._changeAccLine(force=True)
        except Exception:
            log.swallowed()
        return True

    def apiGetDnd(self, account_name):
        acc = self._findAccountByName(account_name)
        return bool(acc and getattr(acc.cfg, 'dnd', False)) if acc else None

    def apiSetAutoAnswer(self, account_name, enabled):
        acc = self._findAccountByName(account_name)
        if not acc:
            return False
        acc.cfg.autoAnswer = bool(enabled)
        cur = self._getSelectedAccount()
        if cur and cur.cfg.name == acc.cfg.name:
            self.aanswBtn.config(image=self.aanswOnImg if acc.cfg.autoAnswer else self.aanswOffImg)
        self.saveConfig()
        if rest_api:
            rest_api.send_event(self, 'autoanswer_changed', account=acc.cfg.name, enabled=acc.cfg.autoAnswer)
        try:
            self._changeAccLine(force=True)
        except Exception:
            log.swallowed()
        return True

    def apiGetAutoAnswer(self, account_name):
        acc = self._findAccountByName(account_name)
        return bool(acc and getattr(acc.cfg, 'autoAnswer', False)) if acc else None

    def apiRegister(self, account_name):
        """Включить регистрацию аккаунта (Reregister)."""
        acc = self._findAccountByName(account_name)
        if not acc:
            return False
        try:
            acc.setRegistration(True)
            return True
        except Exception:
            return False

    def apiUnregister(self, account_name):
        """Отключить регистрацию аккаунта (Unregister)."""
        acc = self._findAccountByName(account_name)
        if not acc:
            return False
        try:
            acc.setRegistration(False)
            return True
        except Exception:
            return False

    def apiSetPresence(self, account_name, status):
        """Установить статус присутствия: online, invisible, away, busy."""
        acc = self._findAccountByName(account_name)
        if not acc:
            return False
        s = (status or '').strip().lower()
        if s not in ('online', 'invisible', 'away', 'busy'):
            s = 'online'
        try:
            # Включить публикацию присутствия, иначе setOnlineStatus не отобразится
            if not acc.cfg.presConfig.publishEnabled:
                acc.cfg.presConfig.publishEnabled = True
                try:
                    acc.modify(acc.cfg)
                    self.saveConfig()
                except Exception:
                    log.swallowed()
            ps = pj.PresenceStatus()
            if s == 'invisible':
                ps.status = pj.PJSUA_BUDDY_STATUS_OFFLINE
                ps.statusText = "Invisible"
            elif s == 'away':
                ps.status = pj.PJSUA_BUDDY_STATUS_ONLINE
                ps.activity = pj.PJRPID_ACTIVITY_AWAY
                ps.note = "Away"
                ps.statusText = "Away"
            elif s == 'busy':
                ps.status = pj.PJSUA_BUDDY_STATUS_ONLINE
                ps.activity = pj.PJRPID_ACTIVITY_BUSY
                ps.note = "Busy"
                ps.statusText = "Busy"
            else:
                ps.status = pj.PJSUA_BUDDY_STATUS_ONLINE
                ps.statusText = "Online"
            acc.setOnlineStatus(ps)
            self.updateAccount(acc)
            # Повторное обновление UI после обработки pjsip (статус может прийти асинхронно)
            self.after(300, lambda a=acc: self.updateAccount(a) if not getattr(a, 'deleting', True) else None)
            if rest_api:
                rest_api.send_event(self, 'presence_changed', account=acc.cfg.name, status=s)
            return True
        except Exception as e:
            log.debug_print('apiSetPresence error: %s' % e)
            return False

    def apiSelectAccount(self, account_name):
        for item in self.tv.get_children(''):
            if self.tv.item(item, 'text') == (account_name or '').strip():
                self.tv.selection_set((item,))
                self._changeAccLine(force=True)
                return True
        return False

    def apiRemoveAccount(self, account_name):
        acc = self._findAccountByName(account_name)
        if not acc:
            return False
        try:
            iid = str(acc.randId)
            self.accList.remove(acc)
            try:
                acc.setRegistration(False)
            except Exception:
                log.swallowed()
            acc.deleting = True
            self.cfgChanged = True
            self.tv.delete(iid)
            self.saveConfig()
            return True
        except Exception:
            return False

    def _applyAccountExtraConfig(self, cfg, config_dict, default_cfg=None):
        """Применить SIP Features, Media (SRTP), NAT из config_dict к cfg. default_cfg — для edit (значения по умолчанию)."""
        def _srtp_use(v):
            if v is None and default_cfg:
                return getattr(default_cfg.mediaConfig, 'srtpUse', pj.PJMEDIA_SRTP_DISABLED)
            if isinstance(v, int):
                return v
            s = (v or '').lower().strip()
            if s in ('mandatory', '1'): return pj.PJMEDIA_SRTP_MANDATORY
            if s in ('optional', '2'): return pj.PJMEDIA_SRTP_OPTIONAL
            return pj.PJMEDIA_SRTP_DISABLED
        def _srtp_secure(v):
            if v is None and default_cfg:
                return getattr(default_cfg.mediaConfig, 'srtpSecureSignaling', 0)
            if isinstance(v, int): return max(0, min(2, v))
            s = (v or '').lower().strip()
            if s in ('tls', '1'): return 1
            if s in ('sips', '2'): return 2
            return 0
        def _prack(v):
            if v is None and default_cfg:
                return getattr(default_cfg.callConfig, 'prackUse', pj.PJSUA_100REL_NOT_USED)
            if isinstance(v, int): return v
            s = (v or '').lower().strip()
            if 'optional' in s or s == '1': return pj.PJSUA_100REL_OPTIONAL
            if 'mandatory' in s or 'required' in s or s == '2': return pj.PJSUA_100REL_MANDATORY
            return pj.PJSUA_100REL_NOT_USED
        def _timer_use(v):
            if v is None and default_cfg:
                return getattr(default_cfg.callConfig, 'timerUse', pj.PJSUA_SIP_TIMER_OPTIONAL)
            if isinstance(v, int): return v
            s = (v or '').lower().strip()
            if s in ('optional', '1'): return pj.PJSUA_SIP_TIMER_OPTIONAL
            if s in ('required', '2'): return pj.PJSUA_SIP_TIMER_REQUIRED
            if s in ('always', '3'): return pj.PJSUA_SIP_TIMER_ALWAYS
            return pj.PJSUA_SIP_TIMER_INACTIVE
        def _stun_use(v):
            if v is None and default_cfg: return getattr(default_cfg.natConfig, 'sipStunUse', pj.PJSUA_STUN_USE_DEFAULT)
            if isinstance(v, int): return v
            if (v or '').lower().strip() in ('disable', 'disabled', '0'): return pj.PJSUA_STUN_USE_DISABLED
            return pj.PJSUA_STUN_USE_DEFAULT
        def _turn_conn(v):
            if v is None and default_cfg: return getattr(default_cfg.natConfig, 'turnConnType', pj.PJ_TURN_TP_UDP)
            if isinstance(v, int): return v
            if (v or '').upper().strip() == 'TCP': return pj.PJ_TURN_TP_TCP
            return pj.PJ_TURN_TP_UDP
        # SIP Features
        cfg.callConfig.prackUse = _prack(config_dict.get('prack_use') or config_dict.get('prackUse') or config_dict.get('100rel'))
        cfg.callConfig.timerUse = _timer_use(config_dict.get('timer_use') or config_dict.get('timerUse') or config_dict.get('session_timer'))
        cfg.callConfig.timerSessExpiresSec = int(config_dict.get('timer_expires') or config_dict.get('timerExpires') or (default_cfg.callConfig.timerSessExpiresSec if default_cfg else 1800))
        cfg.presConfig.publishEnabled = bool(config_dict.get('publish_enabled') or config_dict.get('publishEnabled') or config_dict.get('presence') or (default_cfg.presConfig.publishEnabled if default_cfg else False))
        cfg.mwiConfig.enabled = bool(config_dict.get('mwi_enabled') or config_dict.get('mwiEnabled') or (default_cfg.mwiConfig.enabled if default_cfg else False))
        # NAT (SIP tab)
        _cr = config_dict.get('contact_rewrite', config_dict.get('contactRewrite'))
        cfg.natConfig.contactRewriteUse = 1 if (bool(_cr) if 'contact_rewrite' in config_dict or 'contactRewrite' in config_dict else (default_cfg.natConfig.contactRewriteUse != 0 if default_cfg else True)) else 0
        _vr = config_dict.get('via_rewrite', config_dict.get('viaRewrite'))
        cfg.natConfig.viaRewriteUse = 1 if (bool(_vr) if 'via_rewrite' in config_dict or 'viaRewrite' in config_dict else (default_cfg.natConfig.viaRewriteUse != 0 if default_cfg else True)) else 0
        _sr = config_dict.get('sdp_rewrite', config_dict.get('sdpNatRewriteUse'))
        cfg.natConfig.sdpNatRewriteUse = 1 if (bool(_sr) if 'sdp_rewrite' in config_dict or 'sdpNatRewriteUse' in config_dict else (default_cfg.natConfig.sdpNatRewriteUse != 0 if default_cfg else False)) else 0
        _so = config_dict.get('sip_outbound', config_dict.get('sipOutboundUse'))
        cfg.natConfig.sipOutboundUse = 1 if (bool(_so) if 'sip_outbound' in config_dict or 'sipOutboundUse' in config_dict else (default_cfg.natConfig.sipOutboundUse != 0 if default_cfg else True)) else 0
        cfg.natConfig.udpKaIntervalSec = int(config_dict.get('udp_ka_interval') or config_dict.get('udpKaIntervalSec') or (default_cfg.natConfig.udpKaIntervalSec if default_cfg else 15))
        # Media (SRTP, RTP, lock codec, IPv6)
        cfg.mediaConfig.transportConfig.port = int(config_dict.get('media_port') or config_dict.get('rtp_port') or config_dict.get('mediaPort') or (default_cfg.mediaConfig.transportConfig.port if default_cfg else 4000))
        cfg.mediaConfig.transportConfig.portRange = int(config_dict.get('media_port_range') or config_dict.get('port_range') or config_dict.get('mediaPortRange') or (default_cfg.mediaConfig.transportConfig.portRange if default_cfg else 0))
        cfg.mediaConfig.lockCodecEnabled = bool(config_dict.get('lock_codec', config_dict.get('lockCodec'))) if 'lock_codec' in config_dict or 'lockCodec' in config_dict else (default_cfg.mediaConfig.lockCodecEnabled if default_cfg else False)
        cfg.mediaConfig.srtpUse = _srtp_use(config_dict.get('srtp_use') or config_dict.get('srtp') or config_dict.get('srtpUse'))
        cfg.mediaConfig.srtpSecureSignaling = _srtp_secure(config_dict.get('srtp_secure_signaling') or config_dict.get('srtp_signaling') or config_dict.get('srtpSecureSignaling'))
        cfg.mediaConfig.ipv6Use = pj.PJSUA_IPV6_ENABLED if (config_dict.get('ipv6_use', config_dict.get('ipv6Use')) if 'ipv6_use' in config_dict or 'ipv6Use' in config_dict else (default_cfg.mediaConfig.ipv6Use == pj.PJSUA_IPV6_ENABLED if default_cfg else False)) else pj.PJSUA_IPV6_DISABLED
        # NAT (STUN, ICE, TURN)
        cfg.natConfig.sipStunUse = _stun_use(config_dict.get('sip_stun_use') or config_dict.get('sipStunUse'))
        cfg.natConfig.mediaStunUse = _stun_use(config_dict.get('media_stun_use') or config_dict.get('mediaStunUse'))
        cfg.natConfig.iceEnabled = bool(config_dict.get('ice_enabled', config_dict.get('iceEnabled'))) if 'ice_enabled' in config_dict or 'iceEnabled' in config_dict else (default_cfg.natConfig.iceEnabled if default_cfg else False)
        cfg.natConfig.iceAggressiveNomination = bool(config_dict.get('ice_aggressive', config_dict.get('iceAggressiveNomination'))) if 'ice_aggressive' in config_dict or 'iceAggressiveNomination' in config_dict else (default_cfg.natConfig.iceAggressiveNomination if default_cfg else False)
        _iau = config_dict.get('ice_always_update', config_dict.get('iceAlwaysUpdate'))
        cfg.natConfig.iceAlwaysUpdate = bool(_iau) if 'ice_always_update' in config_dict or 'iceAlwaysUpdate' in config_dict else (bool(getattr(default_cfg.natConfig, 'iceAlwaysUpdate', True)) if default_cfg else True)
        cfg.natConfig.iceMaxHostCands = 0 if (config_dict.get('ice_no_host_cands', config_dict.get('iceNoHostCands')) if 'ice_no_host_cands' in config_dict or 'iceNoHostCands' in config_dict else (getattr(default_cfg.natConfig, 'iceMaxHostCands', -1) == 0 if default_cfg else False)) else -1
        cfg.natConfig.turnEnabled = bool(config_dict.get('turn_enabled', config_dict.get('turnEnabled'))) if 'turn_enabled' in config_dict or 'turnEnabled' in config_dict else (default_cfg.natConfig.turnEnabled if default_cfg else False)
        cfg.natConfig.turnServer = (config_dict.get('turn_server') or config_dict.get('turnServer') or (default_cfg.natConfig.turnServer if default_cfg else '')).strip()
        cfg.natConfig.turnConnType = _turn_conn(config_dict.get('turn_conn_type') or config_dict.get('turnConnType'))
        cfg.natConfig.turnUserName = (config_dict.get('turn_username') or config_dict.get('turnUserName') or (default_cfg.natConfig.turnUserName if default_cfg else '')).strip()
        cfg.natConfig.turnPassword = (config_dict.get('turn_password') or config_dict.get('turnPassword') or (default_cfg.natConfig.turnPassword if default_cfg else '')).strip()
        if hasattr(cfg.natConfig, 'turnPasswordType'):
            cfg.natConfig.turnPasswordType = 0

    def apiAddAccount(self, name=None, reg_server=None, reg_port=5060, proxy_server='', transport='', config_dict=None):
        """
        Add account. Can be called with:
        - Old style: apiAddAccount(name, reg_server, reg_port, proxy_server, transport)
        - New style: apiAddAccount(config_dict={...}) with full AccountConfig fields
        """
        try:
            cfg = accountconfig.AccountConfig()
            
            if config_dict:
                # Новый способ: полный JSON со всеми параметрами
                cfg.name = (config_dict.get('name') or '').strip()
                cfg.regServer = (config_dict.get('reg_server') or config_dict.get('regServer') or '').strip()
                _rp = config_dict.get('reg_port') or config_dict.get('regPort') or 5060
                cfg.regPort = int(_rp) if _rp else 5060
                cfg.proxyServer = (config_dict.get('proxy_server') or config_dict.get('proxyServer') or '').strip()
                _tr = (config_dict.get('transport') or '').strip().upper()
                cfg.transport = 'TLS' if _tr == 'TLS' else (_tr or '')
                cfg.pickupPref = (config_dict.get('pickup_pref') or config_dict.get('pickupPref') or '').strip()
                cfg.ringtone = (config_dict.get('ringtone') or '').strip()
                cfg.recordingPath = (config_dict.get('recording_path') or config_dict.get('recordingPath') or 'Rec').strip()
                cfg.autoRecord = bool(config_dict.get('auto_record') or config_dict.get('autoRecord') or False)
                cfg.dnd = bool(config_dict.get('dnd') or False)
                cfg.autoAnswer = bool(config_dict.get('auto_answer') or config_dict.get('autoAnswer') or False)
                cfg.autoTransfer = (config_dict.get('auto_transfer') or config_dict.get('autoTransfer') or '').strip()
                cfg.priority = int(config_dict.get('priority') or 0)
                
                # Auth credentials
                username = config_dict.get('username') or config_dict.get('auth_username') or ''
                password = config_dict.get('password') or config_dict.get('auth_password') or ''
                if username:
                    cred = pj.AuthCredInfo()
                    cred.scheme = "digest"
                    cred.realm = "*"
                    cred.username = username
                    cred.data = password
                    cfg.sipConfig.authCreds.append(cred)
                
                # Registrar URI и idUri. Login (или username) — user part SIP identity.
                if cfg.regServer:
                    added = ';transport=TLS' if cfg.transport == 'TLS' else ''
                    cfg.regConfig.registrarUri = 'sip:%s:%s%s' % (cfg.regServer, cfg.regPort, added)
                    if not cfg.name:
                        cfg.name = (username or cfg.regServer.split('.')[0] or '').strip()
                    _login = (config_dict.get('login') or config_dict.get('login_username') or username or cfg.name or '').strip()
                    base_uri = config_dict.get('id_uri') or config_dict.get('idUri') or ('sip:%s@%s' % (_login, cfg.regServer))
                    cfg.idUri = base_uri if not added else (base_uri.split(';')[0] + added)
                else:
                    return False
            else:
                # Старый способ (для обратной совместимости)
                if not name or not reg_server:
                    return False
                cfg.name = (name or '').strip()
                cfg.regServer = (reg_server or '').strip()
                cfg.regPort = int(reg_port) if reg_port else 5060
                cfg.proxyServer = (proxy_server or '').strip()
                cfg.transport = (transport or '').strip()
                cfg.idUri = 'sip:%s@%s' % (cfg.name, cfg.regServer)
                added = ';transport=TLS' if cfg.transport == 'TLS' else ''
                cfg.regConfig.registrarUri = 'sip:%s:%s%s' % (cfg.regServer, cfg.regPort, added)
            
            if not cfg.name or not cfg.regServer:
                return False
            
            if config_dict:
                self._applyAccountExtraConfig(cfg, config_dict, default_cfg=None)
            self._createAcc(cfg)
            return True
        except Exception as e:
            log.debug_print(f"apiAddAccount error: {e}")
            return False

    def apiEditAccount(self, account_name, config_dict=None):
        """
        Edit existing account. Requires account_name and config_dict with Account Settings parameters.
        """
        if not config_dict:
            return False
        
        acc = self._findAccountByName(account_name)
        if not acc:
            return False
        
        try:
            # Создаём новую конфигурацию из config_dict
            cfg = accountconfig.AccountConfig()
            
            # Копируем все параметры из config_dict
            cfg.name = (config_dict.get('name') or acc.cfg.name or '').strip()
            cfg.regServer = (config_dict.get('reg_server') or config_dict.get('regServer') or acc.cfg.regServer or '').strip()
            cfg.regPort = int(config_dict.get('reg_port') or config_dict.get('regPort') or acc.cfg.regPort or 5060)
            cfg.proxyServer = (config_dict.get('proxy_server') or config_dict.get('proxyServer') or acc.cfg.proxyServer or '').strip()
            cfg.transport = (config_dict.get('transport') or acc.cfg.transport or '').strip()
            cfg.pickupPref = (config_dict.get('pickup_pref') or config_dict.get('pickupPref') or acc.cfg.pickupPref or '').strip()
            cfg.ringtone = (config_dict.get('ringtone') or acc.cfg.ringtone or '').strip()
            cfg.recordingPath = (config_dict.get('recording_path') or config_dict.get('recordingPath') or acc.cfg.recordingPath or 'Rec').strip()
            cfg.autoRecord = bool(config_dict.get('auto_record') if 'auto_record' in config_dict or 'autoRecord' in config_dict else acc.cfg.autoRecord)
            cfg.dnd = bool(config_dict.get('dnd') if 'dnd' in config_dict else acc.cfg.dnd)
            cfg.autoAnswer = bool(config_dict.get('auto_answer') if 'auto_answer' in config_dict or 'autoAnswer' in config_dict else acc.cfg.autoAnswer)
            cfg.autoTransfer = (config_dict.get('auto_transfer') or config_dict.get('autoTransfer') or acc.cfg.autoTransfer or '').strip()
            cfg.priority = int(config_dict.get('priority') if 'priority' in config_dict else acc.cfg.priority)
            
            # Auth credentials - если указаны, заменяем, иначе копируем старые
            username = config_dict.get('username') or config_dict.get('auth_username') or ''
            password = config_dict.get('password') or config_dict.get('auth_password') or ''
            if username:
                cfg.sipConfig.authCreds.clear()
                cred = pj.AuthCredInfo()
                cred.scheme = "digest"
                cred.realm = "*"
                cred.username = username
                cred.data = password
                cfg.sipConfig.authCreds.append(cred)
            else:
                # Копируем существующие credentials
                cfg.sipConfig.authCreds.clear()
                for old_cred in acc.cfg.sipConfig.authCreds:
                    cred = pj.AuthCredInfo()
                    cred.scheme = old_cred.scheme
                    cred.realm = old_cred.realm
                    cred.username = old_cred.username
                    cred.data = old_cred.data
                    cred.dataType = old_cred.dataType
                    cfg.sipConfig.authCreds.append(cred)
            
            # Registrar URI и idUri. Login — user part SIP identity; при edit сохраняем старый, если не задан.
            if cfg.regServer:
                added = ';transport=TLS' if cfg.transport == 'TLS' else ''
                cfg.regConfig.registrarUri = 'sip:%s:%s%s' % (cfg.regServer, cfg.regPort, added)
                if not cfg.name:
                    cfg.name = (username or cfg.regServer.split('.')[0] or '').strip()
                _user = (config_dict.get('login') or config_dict.get('login_username') or username or '').strip()
                if not _user and acc.cfg.sipConfig.authCreds:
                    _user = (acc.cfg.sipConfig.authCreds[0].username or '').strip()
                if not _user and getattr(acc.cfg, 'idUri', None) and '@' in acc.cfg.idUri:
                    _user = (acc.cfg.idUri.split('sip:')[1].split('@')[0] if 'sip:' in acc.cfg.idUri else '').strip()
                base_uri = config_dict.get('id_uri') or config_dict.get('idUri') or ('sip:%s@%s' % (_user or cfg.name, cfg.regServer))
                cfg.idUri = base_uri if not added else (base_uri.split(';')[0] + added)
            else:
                return False
            
            if not cfg.name or not cfg.regServer:
                return False
            
            self._applyAccountExtraConfig(cfg, config_dict, default_cfg=acc.cfg)
            # Обновляем конфигурацию аккаунта
            acc.cfg = cfg
            acc.cfgChanged = True
            
            # Если аккаунт валиден, применяем изменения через modify
            if acc.isValid():
                try:
                    acc.modify(cfg)
                except Exception as e:
                    log.debug_print(f"apiEditAccount modify error: {e}")
                    # Если modify не сработал, пересоздаём аккаунт
                    try:
                        acc.setRegistration(False)
                        acc.shutdown()
                    except Exception:
                        log.swallowed()
                    acc.create(cfg)
            else:
                # Если аккаунт не валиден, просто создаём его
                acc.create(cfg)
            
            acc.cfgChanged = False
            self.saveConfig()
            self.updateAccount(acc)
            return True
        except Exception as e:
            log.debug_print(f"apiEditAccount error: {e}")
            return False
