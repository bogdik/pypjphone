# -*- coding: utf-8 -*-
"""Видео: устройства захвата/рендера, окна видео звонков, встраивание SDL-окон.

Миксин главного окна PhoneMain (application.py)."""

import os

from tkinter import messagebox as msgbox
import pjsua2 as pj
import tkinter as tk

from phone.utils import call_allows_reinvite
from phone.utils import parse_number_and_dtmf
import log
import paths
import settings


class VideoMixin:
    def _applyVideoCaptureDevice(self, acc):
        """Установить камеру (videoConfig.defaultCaptureDevice) и вызвать modify().
        Используем выбранную в настройках камеру (dcamera). Если выбрано Default — берём устройство 0.
        """
        try:
            mgr = self.ep.vidDevManager()
            n = mgr.getDevCount()
            if n == 0:
                return
            dc = getattr(self.appConfig, 'dcamera', None)
            cam_id = int(getattr(dc, 'id', -2)) if dc is not None else -2
            # Default (-2) → явно ставим первую камеру (0), иначе pjmedia может не слать поток.
            if cam_id < 0 or cam_id >= n:
                cam_id = 0
            cfg = acc.cfg
            cfg.videoConfig.defaultCaptureDevice = cam_id
            acc.modify(cfg)
        except Exception as e:
            log.debug_print("---------------------------------------> VIDEO _applyVideoCaptureDevice failed: %s" % e)

    def apply_video_capture_to_accounts(self):
        """Применить выбранную в настройках камеру ко всем аккаунтам (после сохранения Settings)."""
        for acc in getattr(self, 'accList', []):
            try:
                self._applyVideoCaptureDevice(acc)
            except Exception as e:
                log.debug_print("---------------------------------------> apply_video_capture_to_accounts: %s" % e)

    def apply_h264_bitrate(self):
        """Применить битрейт H.264 из video_options.json (если задан)."""
        try:
            opts = settings._load_video_options()
            kbps = opts.get('h264_bitrate_kbps')
            if kbps is None:
                return
            rate = int(kbps) * 1000  # кбит/с -> бит/с
            if rate <= 0:
                return
            # Не вызывать getVideoCodecParam, если H264 нет в списке — иначе возможен вылет в нативке.
            has_h264 = False
            for c in self.ep.videoCodecEnum2():
                if getattr(c, 'codecId', None) == 'H264':
                    has_h264 = True
                    break
            if not has_h264:
                return
            param = self.ep.getVideoCodecParam("H264")
            param.encFmt.avgBps = rate
            param.encFmt.maxBps = rate
            self.ep.setVideoCodecParam("H264", param)
        except Exception as e:
            log.debug_print("---------------------------------------> apply_h264_bitrate: %s" % e)

    def _hasVideoDevice(self):
        """Проверить, есть ли хоть одно доступное видеоустройство или в настройках выбрана камера."""
        try:
            mgr = self.ep.vidDevManager()
            devs = mgr.enumDev2()
            n = devs.size() if hasattr(devs, 'size') else len(devs)
            if n > 0:
                return True
        except Exception as e:
            log.debug_print("---------------------------------------> _hasVideoDevice(enumDev2): %s" % e)
        # Камера выбрана в настройках — разрешаем видео (реальное устройство проверит pj при звонке)
        try:
            dc = getattr(self.appConfig, 'dcamera', None)
            if dc and getattr(dc, 'nameDev', None) and str(dc.nameDev).strip() != 'Default':
                return True
        except Exception as e:
            log.debug_print("---------------------------------------> _hasVideoDevice(dcamera): %s" % e)
        return False

    def _apply_default_video_render_device(self):
        """
        Для Windows: выбрать render‑устройство SDL (если есть) и проставить
        его как defaultRenderDevice во всех аккаунтах.

        В pjsua2 2.16 под Windows обычно доступны несколько видео‑устройств:
        - Capture (камера, DShow и т.п.)
        - Render (рендер окна: SDL, DirectShow и др.)
        Для корректной встройки видео‑окон мы предпочитаем SDL‑рендер.
        """
        try:
            import sys as _sys
            if _sys.platform != 'win32':
                return
            mgr = self.ep.vidDevManager()
            devs = mgr.enumDev2()
            n = devs.size() if hasattr(devs, 'size') else len(devs)
            if n <= 0:
                return
            sdl_render_ids = []
            any_render_ids = []
            for i in range(n):
                vi = devs[i]
                try:
                    dir_val = int(getattr(vi, 'dir', 0))
                except Exception:
                    dir_val = 0
                # Оставляем только устройства, у которых есть направление RENDER
                if not (dir_val & pj.PJMEDIA_DIR_RENDER):
                    continue
                dev_id = int(getattr(vi, 'id', -1))
                if dev_id < 0:
                    continue
                name = getattr(vi, 'name', '')
                driver = getattr(vi, 'driver', '')
                if isinstance(name, bytes):
                    name = name.decode("utf-8", "ignore")
                if isinstance(driver, bytes):
                    driver = driver.decode("utf-8", "ignore")
                joined = ("%s %s" % (name, driver)).lower()
                any_render_ids.append(dev_id)
                if "sdl" in joined:
                    sdl_render_ids.append(dev_id)
            render_id = None
            if sdl_render_ids:
                render_id = sdl_render_ids[0]
            elif any_render_ids:
                render_id = any_render_ids[0]
            if render_id is None:
                return
            # Применяем выбранный render‑девайс ко всем аккаунтам
            for acc in getattr(self, 'accList', []):
                try:
                    cfg = acc.cfg
                    if getattr(cfg.videoConfig, 'defaultRenderDevice', None) != render_id:
                        cfg.videoConfig.defaultRenderDevice = render_id
                        acc.modify(cfg)
                except Exception as e:
                    log.debug_print("---------------------------------------> _apply_default_video_render_device(acc): %s" % e)
        except Exception as e:
            log.debug_print("---------------------------------------> _apply_default_video_render_device: %s" % e)

    def _getVideoWindowKey(self, call_obj):
        """Получить стабильный ключ для окна видео по звонку."""
        if not call_obj:
            return None
        try:
            return call_obj.getId()
        except Exception:
            return id(call_obj)

    def _attachCallVideoWindow(self, call_obj, show=True):
        """
        Создать/переиспользовать Tk‑окно под видео для указанного звонка
        и привязать к нему pj.VideoWindow через setWindow().
        Вызывается только из GUI‑потока.
        """
        if not call_obj or not getattr(call_obj, 'videoWindow', None):
            return
        vw = call_obj.videoWindow
        if not vw:
            return
        key = self._getVideoWindowKey(call_obj)
        if key is None:
            return
        if not hasattr(self, '_video_windows'):
            self._video_windows = {}
        data = self._video_windows.get(key)
        top = data.get('toplevel') if data else None
        frame = data.get('frame') if data else None
        try:
            if top is not None and not bool(top.winfo_exists()):
                top = None
                frame = None
        except Exception:
            top = None
            frame = None
        if top is None or frame is None:
            top = tk.Toplevel(self)
            top.title('Video')
            top.geometry('640x480')
            frame = tk.Frame(top, bg='black')
            frame.pack(fill='both', expand=True)

            # Placeholder "no video" картинка + текст до появления видеопотока
            ph_img = None
            try:
                # Если файл есть — используем его как картинку.
                nv_path = paths.img_path("noVideo.png")
                if os.path.exists(nv_path):
                    ph_img = tk.PhotoImage(file=nv_path)
            except Exception:
                ph_img = None
            # Лейбл создаём всегда, даже без картинки.
            ph_label = tk.Label(
                frame,
                image=ph_img if ph_img is not None else None,
                text="Waiting video",
                compound="top",
                fg="white",
                bg="black",
            )
            ph_label.pack(expand=True)

            def _on_close(k=key):
                """
                Закрытие окна видео пользователем: отключаем видео в звонке
                (re-INVITE без видео) и уничтожаем окно.
                """
                data = getattr(self, '_video_windows', {}).get(k)
                call_for_key = data.get('call') if data else None
                if call_for_key is not None:
                    try:
                        self._disableVideoForCall(call_for_key)
                    except Exception:
                        # Fallback: просто спрятать окно
                        self._detachCallVideoWindow_by_key(k, destroy=False)
                else:
                    self._detachCallVideoWindow_by_key(k, destroy=False)

            top.protocol("WM_DELETE_WINDOW", _on_close)
            self._video_windows[key] = {
                'toplevel': top,
                'frame': frame,
                'call': call_obj,
                'placeholder_label': ph_label,
                'placeholder_img': ph_img,
            }

        data = self._video_windows.get(key, {})
        data.setdefault('call', call_obj)
        self._video_windows[key] = data

        # Включаем/показываем стандартное SDL‑окно PJSIP (до встраивания в наш фрейм).
        # После SetParent вызов Show() может дать PJ_EINVAL — это нормально, игнорируем.
        try:
            vw.Show(True)
        except (Exception, pj.Error):
            pass

        # Встраиваем окно входящего видео по HWND (get_hwnd вызывается при каждой попытке — окно может появиться с задержкой).
        try:
            def get_in_hwnd():
                try:
                    info = vw.getInfo()
                    h = getattr(info, 'winHandle', None)
                    return int(h) if h is not None else None
                except Exception:
                    return None
            self._schedule_embed_sdl_window_into_frame(frame, get_hwnd=get_in_hwnd)
        except Exception as e:
            log.debug_print('schedule_embed_sdl_window_into_frame error: %s' % e)
        if show and top is not None:
            try:
                top.deiconify()
            except Exception:
                log.swallowed()

    def _unembed_sdl_from_toplevel(self, top):
        """Перед destroy(): отвязать только SDL‑окна от фрейма (SetParent(0)). Tk‑виджеты не трогаем — иначе вылет."""
        try:
            import ctypes
            from ctypes import wintypes
        except ImportError:
            return
        try:
            if not top.winfo_exists():
                return
            children = top.winfo_children()
            if not children:
                return
            frame = children[0]
            parent_hwnd = int(frame.winfo_id())
        except Exception:
            return
        user32 = ctypes.windll.user32
        HWND = wintypes.HWND
        LPARAM = wintypes.LPARAM
        BOOL = wintypes.BOOL
        WNDENUMPROC = ctypes.WINFUNCTYPE(BOOL, HWND, LPARAM)
        sdl_only = []

        def enum_children(hwnd, lparam):
            try:
                buf = ctypes.create_unicode_buffer(256)
                if user32.GetClassNameW(hwnd, buf, 256):
                    cls = (buf.value or "").strip()
                    if cls.startswith("SDL") or "pjsua" in cls.lower() or "video" in cls.lower():
                        sdl_only.append(hwnd)
            except Exception:
                log.swallowed()
            return True

        try:
            user32.EnumChildWindows(parent_hwnd, WNDENUMPROC(enum_children), 0)
            embedded = getattr(self, '_embedded_sdl_hwnds', set())
            for ch in sdl_only:
                try:
                    if user32.IsWindow(ch):
                        user32.SetParent(ch, 0)
                    embedded.discard(ch)
                except Exception:
                    log.swallowed()
            self._embedded_sdl_hwnds = embedded
        except Exception:
            log.swallowed()

    def _detachCallVideoWindow_by_key(self, key, destroy=True):
        """Скрыть/удалить Tk‑окно под видео для звонка по ключу. Не вызываем vw.Show(False) из GUI — может блокировать."""
        if key is None:
            return
        if not getattr(self, '_video_windows', None):
            return
        data = self._video_windows.pop(key, None)
        if not data:
            return
        top = data.get('toplevel')
        lbl = data.get('placeholder_label')
        try:
            if lbl is not None:
                lbl.destroy()
        except Exception:
            log.swallowed()
        try:
            if top is not None:
                if destroy:
                    try:
                        top.withdraw()
                    except Exception:
                        log.swallowed()
                    def _do_destroy(t):
                        try:
                            try:
                                exists = t.winfo_exists()
                            except Exception:
                                exists = False
                            if not exists:
                                return
                            try:
                                self._unembed_sdl_from_toplevel(t)
                            except Exception:
                                log.swallowed()
                            try:
                                t.destroy()
                            except Exception:
                                log.swallowed()
                        except Exception:
                            log.swallowed()
                    self.after(400, lambda t=top: _do_destroy(t))
                else:
                    top.withdraw()
        except Exception:
            log.swallowed()

    def _detachCallVideoWindow(self, call_obj, destroy=True):
        """Скрыть/удалить Tk‑окно под видео для указанного звонка."""
        key = self._getVideoWindowKey(call_obj)
        self._detachCallVideoWindow_by_key(key, destroy=destroy)

    # --- Встраивание SDL‑окна видео в наш Tk‑фрейм (WinAPI) ---

    def _embed_sdl_window_into_frame(self, frame, hwnd=None, force_size=None):
        """
        Сделать окно дочерним для Tk‑фрейма frame (SetParent + стили).
        hwnd: если задан — встраиваем именно это окно.
        force_size: (width, height) — зафиксировать размер встраиваемого окна (опционально).
        Работает только под Windows.
        """
        try:
            import ctypes
            from ctypes import wintypes
        except ImportError:
            return False

        user32 = ctypes.windll.user32

        HWND = wintypes.HWND
        LPARAM = wintypes.LPARAM
        BOOL = wintypes.BOOL

        WNDENUMPROC = ctypes.WINFUNCTYPE(BOOL, HWND, LPARAM)

        embedded = getattr(self, '_embedded_sdl_hwnds', set())
        sdl_hwnd = None

        if hwnd is not None and int(hwnd) != 0:
            sdl_hwnd = int(hwnd)
            try:
                if not user32.IsWindow(sdl_hwnd):
                    sdl_hwnd = None
            except Exception:
                sdl_hwnd = None

        if sdl_hwnd is None:
            def enum_proc(hwnd, lparam):
                nonlocal sdl_hwnd
                if hwnd in embedded:
                    sdl_hwnd = hwnd
                    return False
                if not user32.IsWindowVisible(hwnd):
                    return True
                if user32.GetParent(hwnd):
                    return True
                buf = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, buf, 256)
                cls = buf.value or ""
                if cls.startswith("SDL") or cls.lower().startswith("pjsua") or "video" in cls.lower():
                    sdl_hwnd = hwnd
                    return False
                return True

            try:
                user32.EnumWindows(WNDENUMPROC(enum_proc), 0)
            except Exception:
                log.swallowed()

        if not sdl_hwnd:
            return False

        try:
            parent_hwnd = int(frame.winfo_id())
        except Exception:
            return False

        GWL_STYLE = -16
        WS_CHILD = 0x40000000
        WS_VISIBLE = 0x10000000

        try:
            # Исходный размер клиентской области SDL‑окна — по нему подгоним и наше окно.
            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", wintypes.LONG),
                    ("top", wintypes.LONG),
                    ("right", wintypes.LONG),
                    ("bottom", wintypes.LONG),
                ]

            rect = RECT()
            src_w = src_h = 0
            if force_size:
                src_w, src_h = force_size[0], force_size[1]
            if src_w <= 0 or src_h <= 0:
                try:
                    if user32.GetClientRect(sdl_hwnd, ctypes.byref(rect)):
                        src_w = rect.right - rect.left
                        src_h = rect.bottom - rect.top
                except Exception:
                    log.swallowed()
            if src_w <= 0 or src_h <= 0:
                src_w, src_h = 640, 480

            # Сделать SDL‑окно дочерним нашего фрейма
            user32.SetParent(sdl_hwnd, parent_hwnd)
            # Убрать рамку/заголовок, оставить только клиентскую область
            style = user32.GetWindowLongW(sdl_hwnd, GWL_STYLE)
            # Маска примерно убирает WS_CAPTION/THICKFRAME и т.д.
            style = (style & ~0x00CF0000) | WS_CHILD | WS_VISIBLE
            user32.SetWindowLongW(sdl_hwnd, GWL_STYLE, style)

            # Подстроим наше Toplevel‑окно под исходный размер видео.
            try:
                top = frame.winfo_toplevel()
                top.geometry(f"{src_w}x{src_h}")
            except Exception:
                log.swallowed()

            # Задаём SDL‑окну тот же размер, что был изначально — без доп. масштабирования.
            SWP_NOZORDER = 0x0004
            SWP_SHOWWINDOW = 0x0040
            user32.SetWindowPos(
                sdl_hwnd,
                0,
                0,
                0,
                src_w,
                src_h,
                SWP_NOZORDER | SWP_SHOWWINDOW,
            )

            # Спрятать placeholder для этого фрейма.
            try:
                for data in getattr(self, '_video_windows', {}).values():
                    if data.get('frame') is frame:
                        lbl = data.get('placeholder_label')
                        if lbl is not None:
                            try:
                                lbl.destroy()
                            except Exception:
                                log.swallowed()
                        data['placeholder_label'] = None
                        data['placeholder_img'] = None
                        break
            except Exception:
                log.swallowed()
            embedded.add(sdl_hwnd)
            self._embedded_sdl_hwnds = embedded
            return True
        except Exception:
            return False

    def _schedule_embed_sdl_window_into_frame(self, frame, hwnd=None, get_hwnd=None, force_size=None, attempt=0, max_attempts=8):
        """Несколько попыток встроить SDL‑окно. hwnd или get_hwnd() — конкретное окно, force_size — (w,h) опционально."""
        if attempt >= max_attempts:
            return
        use_hwnd = hwnd
        if use_hwnd is None and callable(get_hwnd):
            try:
                use_hwnd = get_hwnd()
            except Exception:
                log.swallowed()
        ok = self._embed_sdl_window_into_frame(frame, hwnd=use_hwnd, force_size=force_size)
        if ok:
            return
        delay = min(50 * (2 ** attempt), 800)
        try:
            self.after(delay, lambda f=frame, h=hwnd, gh=get_hwnd, s=force_size, a=attempt + 1: self._schedule_embed_sdl_window_into_frame(f, hwnd=h, get_hwnd=gh, force_size=s, attempt=a, max_attempts=max_attempts))
        except Exception:
            log.swallowed()

    def _disableVideoForCall(self, pj_call):
        """
        Отключить видео для указанного звонка: закрыть окно входящего видео,
        отправить re-INVITE с audio-only (videoCount=0), если это допустимо.
        """
        if not pj_call:
            return
        try:
            # Локально считаем, что видео больше не нужно для этого звонка.
            setattr(pj_call, 'enable_video', False)
            self._detachCallVideoWindow(pj_call, destroy=True)
        except Exception:
            log.swallowed()
        # Если re-INVITE в текущем состоянии невозможен — просто выходим.
        if not call_allows_reinvite(pj_call):
            return
        try:
            call_prm = pj.CallOpParam(True)
            call_prm.opt.audioCount = 1
            call_prm.opt.videoCount = 0
            pj_call.reinvite(call_prm)
            # Локально считаем, что видео больше нет.
            try:
                pj_call.videoWindow = None
            except Exception:
                log.swallowed()
        except Exception as e:
            log.debug_print('disableVideoForCall error: %s' % e)

    def _onVideoToggle(self):
        """Камера: без звонка — вызов с видео; в звонке без видео — включить видео (reinvite); в звонке с видео — показать/скрыть окно."""
        call_data = self._changeAccLine(getActiveCall=True)
        if not call_data:
            # Нет активного звонка — инициировать вызов с видео по номеру в поле
            if not self._hasVideoDevice():
                msgbox.showinfo(self.title(), 'Video device not found')
                return
            number = (self.c.get() or '').strip()
            if not number:
                msgbox.showinfo(self.title(), 'Enter number for video call')
                return
            sip_number, dtmf = parse_number_and_dtmf(number)
            if not sip_number:
                msgbox.showinfo(self.title(), 'Enter number for video call')
                return
            acc = self._getSelectedAccount()
            if not acc:
                msgbox.showinfo(self.title(), 'Select an account first')
                return
            self._applyVideoCaptureDevice(acc)
            self.c.set("")
            acc.onOutgoingCall(sip_number, dtmf_after_connect=dtmf, with_video=True)
            return
        pj_call = call_data['call']
        if getattr(pj_call, 'videoWindow', None):
            # В звонке уже есть видео — считаем, что повторный клик по камере
            # должен отключать видео (как в MicroSIP), а не просто прятать окно.
            self._disableVideoForCall(pj_call)
            return
        # Звонок есть, видео нет — добавить видео (reinvite)
        if not call_allows_reinvite(pj_call):
            msgbox.showinfo(self.title(), 'Cannot add video in current call state')
            return
        try:
            if not self._hasVideoDevice():
                msgbox.showinfo(self.title(), 'Video device not found')
                return
            self._applyVideoCaptureDevice(pj_call.acc)
            call_prm = pj.CallOpParam(True)
            call_prm.opt.audioCount = 1
            call_prm.opt.videoCount = 1
            pj_call.reinvite(call_prm)
            # Разрешаем видео для этого звонка (после успешного re-INVITE).
            try:
                setattr(pj_call, 'enable_video', True)
            except Exception:
                log.swallowed()
        except Exception as e:
            msgbox.showerror('Video', str(e))
