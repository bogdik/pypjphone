import os
import threading
import datetime

import pjsua2 as pj
import endpoint as ep
import log

# Default recordings folder (overridden per-account)
RECORDINGS_DIR = './recordings'

# Call class
class Call(pj.Call):
    """
    High level Python Call object, derived from pjsua2's Call object.
    """
    def __init__(self, acc, peer_uri='', chat=None, call_id = pj.PJSUA_INVALID_ID):
        pj.Call.__init__(self, acc, call_id)
        self.acc = acc
        self.peerUri = peer_uri
        self.chat = chat
        self.player = None
        self.incoming = False
        self.incomingRing = False
        self.incomingRingExtra = None
        self.incomingDialog = None
        self.playerIncoming = None
        self.connected = False
        self.lastReason = False
        self.lastReasonTime = False
        self.lastCodec = False
        self.lastCodecRate = False
        self.rejected = False
        self.active = False
        self.media = None
        self.onhold = False
        # Video
        self.videoWindow = None
        # Recording
        self.recorder = None
        self.recording = False
        self.recordingFile = None
        self._rec_lock = threading.Lock()

    def _getRecordingsDir(self):
        """Folder for this account's recordings. Default: Rec/AccountName."""
        base = getattr(self.acc.cfg, 'recordingPath', None) or 'Rec'
        base = base.strip() or 'Rec'
        if base == 'Rec' or not os.path.isabs(base):
            # Rec or relative -> Rec/AccountName under cwd
            acc_name = (getattr(self.acc.cfg, 'name', None) or 'Account').strip() or 'Account'
            dirpath = os.path.join(base, acc_name)
        else:
            dirpath = base
        if not os.path.exists(dirpath):
            os.makedirs(dirpath)
        return dirpath

    def _getRemoteNumber(self):
        """Get remote party number for filenames: from peerUri or from getInfo()."""
        number = (getattr(self, 'peerUri', '') or '').strip()
        if not number:
            try:
                ci = self.getInfo()
                number = (getattr(ci, 'remoteUri', '') or getattr(ci, 'remoteContact', '') or '').strip()
            except Exception:
                log.swallowed()
        if number and '@' in number:
            number = number.split('@')[0]
        if number and ':' in number:
            number = number.split(':', 1)[-1]
        return (number or '').strip() or 'unknown'

    def startRecording(self, number='unknown'):
        """Start recording the call to a WAV file"""
        if self.recording or not self.media:
            return False
        if number == 'unknown':
            number = self._getRemoteNumber()
        try:
            rec_dir = self._getRecordingsDir()
            timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
            self.recordingFile = os.path.join(rec_dir, f'{timestamp}_{number}.wav')
            self.recorder = pj.AudioMediaRecorder()
            self.recorder.createRecorder(self.recordingFile)
            # Record both sides: remote audio and local microphone
            self.media.startTransmit(self.recorder)
            ep.Endpoint.instance.audDevManager().getCaptureDevMedia().startTransmit(self.recorder)
            self.recording = True
            return True
        except Exception as e:
            log.debug_print(f"Recording error: {e}")
            self.recorder = None
            return False

    def stopRecording(self):
        """Stop recording. Stops capture first (always valid), then media (may be invalid after hangup).
        Protected by a lock so it is safe if called from multiple threads (callback + watcher)."""
        with self._rec_lock:
            if not self.recording or not self.recorder:
                return False
            # Detach recorder from this Call instance before touching PJ media,
            # so a second caller will see recording=False/recorder=None and do nothing.
            rec = self.recorder
            self.recorder = None
            self.recording = False
            try:
                # Stop capture first — always valid; avoids PJ_EINVAL if call media already destroyed
                ep.Endpoint.instance.audDevManager().getCaptureDevMedia().stopTransmit(rec)
                try:
                    if self.media:
                        self.media.stopTransmit(rec)
                except Exception:
                    log.swallowed()
                return True
            except Exception as e:
                log.debug_print(f"Stop recording error: {e}")
                return False

    def getPlayer(self):
         if self.acc.cfg.ringtone:
             if os.path.exists(self.acc.cfg.ringtone):
                 player = pj.AudioMediaPlayer.createPlayer(file_name=self.acc.cfg.ringtone)
             else:
                 player = pj.AudioMediaPlayer.createPlayer(file_name="ring.wav")
         else:
            player = pj.AudioMediaPlayer.createPlayer(file_name="ring.wav")
         ep.Endpoint.instance.audDevManager().getCaptureDevMedia().startTransmit(player)
         player.startTransmit(ep.Endpoint.instance.audDevManager().getPlaybackDevMedia())
         return True

    def _notifyVideoWindowCreated(self):
        """
        Сообщить главному окну, что для звонка появился pj.VideoWindow и его
        можно привязать к собственному Tk‑окну (без нативного floating‑окна pj).
        Вызывается из потока pjsua2, реальная работа переносится в GUI‑поток.
        """
        app = getattr(self.acc, 'app', None)
        vw = getattr(self, 'videoWindow', None)
        if not app or not vw:
            return
        try:
            app.after(0, lambda c=self: getattr(app, '_attachCallVideoWindow', lambda *_a, **_k: None)(c))
        except Exception:
            log.swallowed()

    def _notifyVideoWindowDestroyed(self):
        """
        Сообщить главному окну, что видео для этого звонка больше не нужно
        (например, звонок завершён) и связанное Tk‑окно можно закрыть.
        """
        app = getattr(self.acc, 'app', None)
        if not app:
            return
        try:
            app.after(0, lambda c=self: getattr(app, '_detachCallVideoWindow', lambda *_a, **_k: None)(c))
        except Exception:
            log.swallowed()

    @log.pj_callback
    def onCallState(self, prm):
        log.debug_print("CHANGE STATE")
        ci = self.getInfo()
        self.connected = ci.state == pj.PJSIP_INV_STATE_CONFIRMED
        self.rejected = ci.state == pj.PJSIP_INV_STATE_DISCONNECTED
        if self.chat:
            self.chat.updateCallState(self, ci)

        if ci.state == pj.PJSIP_INV_STATE_CONFIRMED:
            for i in range(ci.media.size()):
                # Видео: создаём окно только если звонок помечен как видео (enable_video=True).
                # Для аудио-вызовов (enable_video == False) дополнительно прячем стандартное SDL-окно pjsua.
                if ci.media[i].type == pj.PJMEDIA_TYPE_VIDEO:
                    vw = None
                    try:
                        vw = ci.media[i].videoWindow
                    except Exception:
                        vw = None
                    if ci.media[i].status == pj.PJSUA_CALL_MEDIA_ACTIVE and getattr(self, 'enable_video', False):
                        try:
                            self.videoWindow = vw
                            self._notifyVideoWindowCreated()
                        except Exception:
                            log.swallowed()
                    else:
                        # Любой другой статус (REMOTE_HOLD, INACTIVE и т.п.) или enable_video == False — прячем SDL-окно.
                        if vw is not None and getattr(ci.media[i], 'videoIncomingWindowId', -1) >= 0:
                            try:
                                vw.Show(False)
                            except Exception:
                                log.swallowed()
                        if getattr(self, 'videoWindow', None):
                            try:
                                self._notifyVideoWindowDestroyed()
                            except Exception:
                                log.swallowed()
                            self.videoWindow = None
                # Аудио
                if ci.media[i].type == pj.PJMEDIA_TYPE_AUDIO and \
                        (ci.media[i].status == pj.PJSUA_CALL_MEDIA_ACTIVE or ci.media[i].status == pj.PJSUA_CALL_MEDIA_REMOTE_HOLD) \
                        and self.getMedia(med_idx=i):
                    if self.player:
                        self.player.stopTransmit(ep.Endpoint.instance.audDevManager().getPlaybackDevMedia())
                        self.player = None
                    med = self.getMedia(med_idx=i)
                    si = self.getStreamInfo(i)
                    self.lastCodec = si.codecName
                    self.lastCodecRate = si.codecClockRate
                    am = pj.AudioMedia.typecastFromMedia(med)
                    self.media = am
                    ep.Endpoint.instance.audDevManager().getCaptureDevMedia().startTransmit(am)
                    am.startTransmit(ep.Endpoint.instance.audDevManager().getPlaybackDevMedia())
                    self.active = True
                    # Если аккаунт в режиме конференции — пересобрать мост через 300 ms (как pjsua auto_conf)
                    app = getattr(self.acc, 'app', None)
                    if app and getattr(app, '_conf_accounts', None) and (self.acc.cfg.name or '') in getattr(app, '_conf_accounts', set()):
                        try:
                            app.after(300, app.apiConference)
                        except Exception:
                            log.swallowed()
                    # Auto-record if account has autoRecord enabled
                    if getattr(self.acc.cfg, 'autoRecord', False) and not self.recording:
                        try:
                            self.startRecording(self._getRemoteNumber())
                        except Exception:
                            log.swallowed()
                if ci.media[i].status == pj.PJSUA_CALL_MEDIA_REMOTE_HOLD and not self.onhold:
                    # self.chat.addMessage(None, "'%s' sets call onhold" % (self.peerUri))
                    self.onhold = True
                elif ci.media[i].status == pj.PJSUA_CALL_MEDIA_ACTIVE and self.onhold:
                    # self.chat.addMessage(None, "'%s' sets call active" % (self.peerUri))
                    self.onhold = False
                    #raise Exception('onCallState done!')
        elif ci.state == pj.PJSIP_INV_STATE_CALLING:
            self.player = pj.ToneGenerator()
            self.tdesk = pj.ToneDesc()
            self.tdesk.freq1 = 440
            self.tdesk.freq2 = 480
            self.tdesk.on_msec = 2000
            self.tdesk.off_msec = 3500
            self.tgVector = pj.ToneDescVector()
            self.tgVector.append(self.tdesk)
            self.player.createToneGenerator()
            self.player.play(self.tgVector, True)
            self.player.startTransmit(ep.Endpoint.instance.audDevManager().getPlaybackDevMedia())

        elif ci.state == pj.PJSIP_INV_STATE_DISCONNECTED:
            self.lastReason = str(ci.lastStatusCode) + " " + ci.lastReason
            # Сразу сохраняем аккаунт и id — по ним убираем строку в UI (потом объект может быть невалиден)
            acc = getattr(self, 'acc', None)
            acc_name = (getattr(getattr(acc, 'cfg', None), 'name', None) or '') if acc else ''
            acc_name = (acc_name or '').strip()
            caller_id=False
            try:
                call_id = self.getId()
                if call_id==0:
                    caller_id = ci.remoteContact.split("@")[0].split(":")[1]
            except Exception:
                call_id = None
            reason = getattr(self, 'lastReason', '') or ''
            self.active = False  # immediately so watchLevel() never touches media
            if self.recording:
                self.stopRecording()
            self.media = None
            if self.player:
                self.player.stopTransmit(ep.Endpoint.instance.audDevManager().getPlaybackDevMedia())
                self.player = None
            # Удалить линию в UI по (аккаунт, id) — один вызов, линия с iid acc^id пропадёт
            app = getattr(self.acc, 'app', None)
            log.debug_print(">>>>>>>>>>>>>>>>>>>>>>>>>>-%s-%s-%s"%(acc_name,call_id,reason))
            if app:
                app.after(0, lambda an=acc_name, cid=call_id, r=reason, crid=caller_id: app._removeCallLineUi(an, cid, r, crid))
            # Закрытие окна входящего видео — по ключу, не по call (call после DISCONNECTED может быть удалён).
            try:
                app = getattr(self.acc, 'app', None)
                if app and getattr(app, '_detachCallVideoWindow_by_key', None):
                    try:
                        video_key = self.getId()
                    except Exception:
                        video_key = id(self)
                    app.after(0, lambda k=video_key: app._detachCallVideoWindow_by_key(k, True))
            except Exception:
                log.swallowed()
        '''elif ci.state == pj.PJSIP_INV_STATE_INCOMING:
            for i in range(ci.media.size()):
                self.player = pj.AudioMediaPlayer()
                self.player.createPlayer(file_name="ring.wav")
                self.player.startTransmit(ep.Endpoint.instance.audDevManager().getPlaybackDevMedia())
                self.player2 = pj.AudioMediaPlayer()
                med = self.getMedia(med_idx=i)
                am = pj.AudioMedia.typecastFromMedia(med)
                self.media = am
                ep.Endpoint.instance.audDevManager().getCaptureDevMedia().startTransmit(am)'''


    @log.pj_callback
    def onCallMediaState(self, prm):
        try:
            ci = self.getInfo()
        except Exception:
            if not self.connected:
                self.rejected = True
            return
        # Обрабатываем медиа независимо от состояния вызова (INCOMING, EARLY, CONFIRMED и т.п.),
        # чтобы окно с видео можно было встроить ещё до ответа.
        for i in range(ci.media.size()):
            # Видео
            if ci.media[i].type == pj.PJMEDIA_TYPE_VIDEO:
                vw = None
                try:
                    vw = ci.media[i].videoWindow
                except Exception:
                    vw = None
                if ci.media[i].status == pj.PJSUA_CALL_MEDIA_ACTIVE and getattr(self, 'enable_video', False):
                    # Видео активно и для звонка явно разрешено видео (вызов с видео или пользователь нажал камеру)
                    try:
                        self.videoWindow = vw
                        self._notifyVideoWindowCreated()
                    except Exception:
                        log.swallowed()
                else:
                    # Любой другой статус (REMOTE_HOLD, INACTIVE и т.п.) или enable_video == False.
                    # Прячем стандартное SDL-окно pjsua, если оно было открыто.
                    # Для отключённого видео (m=video 0) окна нет (id = -1): Show() на нём — assert в pjsua.
                    if vw is not None and getattr(ci.media[i], 'videoIncomingWindowId', -1) >= 0:
                        try:
                            vw.Show(False)
                        except Exception:
                            log.swallowed()
                    # И закрываем наше встроенное окно, если оно было.
                    if getattr(self, 'videoWindow', None):
                        try:
                            self._notifyVideoWindowDestroyed()
                        except Exception:
                            log.swallowed()
                        self.videoWindow = None
            # Аудио
            if ci.media[i].type == pj.PJMEDIA_TYPE_AUDIO and \
                    (ci.media[i].status == pj.PJSUA_CALL_MEDIA_ACTIVE or
                     ci.media[i].status == pj.PJSUA_CALL_MEDIA_REMOTE_HOLD) \
                    and self.getMedia(med_idx=i):
                med = self.getMedia(med_idx=i)
                am = pj.AudioMedia.typecastFromMedia(med)
                self.media = am
                ep.Endpoint.instance.audDevManager().getCaptureDevMedia().startTransmit(am)
                am.startTransmit(ep.Endpoint.instance.audDevManager().getPlaybackDevMedia())
                self.active = True
                # Если аккаунт в режиме конференции — пересобрать мост (как pjsua auto_conf)
                app = getattr(self.acc, 'app', None)
                if app and getattr(app, '_conf_accounts', None) and (self.acc.cfg.name or '') in getattr(app, '_conf_accounts', set()):
                    try:
                        app.after(300, app.apiConference)
                    except Exception:
                        log.swallowed()
                # Auto-record if account has autoRecord enabled
                if getattr(self.acc.cfg, 'autoRecord', False) and not self.recording:
                    try:
                        self.startRecording(self._getRemoteNumber())
                    except Exception:
                        log.swallowed()
            # Hold/active
            if ci.media[i].status == pj.PJSUA_CALL_MEDIA_REMOTE_HOLD and not self.onhold:
                self.onhold = True
            elif ci.media[i].status == pj.PJSUA_CALL_MEDIA_ACTIVE and self.onhold:
                self.onhold = False
        if self.chat:
            self.chat.updateCallMediaState(self, ci)

    @log.pj_callback
    def onInstantMessage(self, prm):
        # chat instance should have been initalized
        if not self.chat: return

        self.chat.addMessage(self.peerUri, prm.msgBody)
        self.chat.showWindow()

    @log.pj_callback
    def onInstantMessageStatus(self, prm):
        if prm.code/100 == 2: return
        # chat instance should have been initalized
        if not self.chat: return

        self.chat.addMessage(None, "Failed sending message to '%s' (%d): %s" % (self.peerUri, prm.code, prm.reason))

    @log.pj_callback
    def onTypingIndication(self, prm):
        # chat instance should have been initalized
        if not self.chat: return

        self.chat.setTypingIndication(self.peerUri, prm.isTyping)

    @log.pj_callback
    def onDtmfDigit(self, prm):
        #msgbox.showinfo("pygui", 'Got DTMF:' + prm.digit)
        pass

    @log.pj_callback
    def onCallMediaTransportState(self, prm):
        #msgbox.showinfo("pygui", "Media transport state")
        pass
