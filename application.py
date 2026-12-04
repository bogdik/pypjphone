# -*- coding: utf-8 -*-
"""SIP softphone GUI (MicroSIP-style). Requires pjsua2, Pillow, TinyDB. See README.md.

Точка входа: ``python application.py``.

Главное окно PhoneMain собирается из миксинов пакета ``phone``:
видео, звонки, кнопки управления, история, контакты, дерево аккаунтов и REST API.
Здесь остаются построение интерфейса, жизненный цикл (start/закрытие/трей) и конфиг.
"""
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox as msgbox

from PIL import Image
import pjsua2 as pj

import endpoint
import log
import paths
import settings
from version import __version__, VERSION_LABEL
from phone.compat import pystray, item
from phone.utils import get_local_ip_for_sip_server
from phone.accounts import AccountsMixin
from phone.api_accounts import ApiAccountsMixin
from phone.api_calls import ApiCallsMixin
from phone.api_data import ApiDataMixin
from phone.calls import CallsMixin
from phone.contacts import ContactsMixin
from phone.controls import ControlsMixin
from phone.history import CallHistoryMixin
from phone.video import VideoMixin

__all__ = ['PhoneMain', 'main', '__version__']

# Клавиши главного окна -> символ для press()
KEY_BINDINGS = (
    ('0', '0'), ('1', '1'), ('2', '2'), ('3', '3'), ('4', '4'),
    ('5', '5'), ('6', '6'), ('7', '7'), ('8', '8'), ('9', '9'),
    ('+', '+'), ('*', '*'), ('/', '#'), ('<BackSpace>', 'RDEL'),
)

# Кнопки номеронабирателя: (атрибут, текст, строка, колонка)
DIALPAD_BUTTONS = (
    ('one', '1', 3, 0), ('two', '2', 3, 1), ('three', '3', 3, 2),
    ('four', '4', 5, 0), ('five', '5', 5, 1), ('six', '6', 5, 2),
    ('seven', '7', 7, 0), ('eight', '8', 7, 1), ('nine', '9', 7, 2),
    ('ast', '*', 9, 0), ('zero', '0', 9, 1), ('diez', '#', 9, 2),
)


class PhoneMain(
    VideoMixin,
    CallsMixin,
    ControlsMixin,
    CallHistoryMixin,
    ContactsMixin,
    AccountsMixin,
    ApiCallsMixin,
    ApiAccountsMixin,
    ApiDataMixin,
    tk.Tk,
):
    def __init__(self):
        super().__init__()
        self._set_window_icon()
        self.geometry('290x350')
        self.minsize(290, 350)
        self.nameApp = "PyPjPhone"
        self.version = VERSION_LABEL
        self.minimized = False
        self.title(self.nameApp)
        self.quitting = False
        self._api_queue = None  # set by rest_api when enabled (queue for main-thread commands)
        self._uiQueue = queue.SimpleQueue()  # вызовы из чужих потоков (трей), выполняются в _onTimer
        self.logger = log.Logger()
        self.ep = endpoint.Endpoint()
        self.ep.libCreate()
        self.audio = self.ep.audDevManager()
        self.codecs = {}
        self.rdButt = True
        # Последний выбранный аккаунт (для возврата фокуса после завершения звонка)
        self._lastSelectedAccountName = ""
        # Конференция: аккаунты, для которых включён режим автодобавления новых звонков в локальную конференцию
        self._conf_accounts = set()
        self.activeNow = ""
        self.activeCalls = {}
        # Окна с видео по звонкам: key -> {'toplevel', 'frame', 'call'}
        self._video_windows = {}
        self.incomingNeed = []
        self.accList = []
        self._calls_db_lock = threading.Lock()  # доступ к calls.json из разных потоков
        self.menubar = tk.Menu()
        self.top = self.winfo_toplevel()
        self.top.configure(menu=self.menubar)

        self.appConfig = settings.AppConfig()
        self.appConfig.epConfig.uaConfig.threadCnt = 0
        self.appConfig.epConfig.uaConfig.mainThreadOnly = True
        self.appConfig.epConfig.logConfig.writer = self.logger
        self.appConfig.epConfig.logConfig.filename = "pygui.log"
        self.appConfig.epConfig.logConfig.fileFlags = pj.PJ_O_APPEND
        self.appConfig.epConfig.logConfig.level = 0
        self.appConfig.epConfig.logConfig.consoleLevel = 0

        self._build_menu()
        self.protocol("WM_DELETE_WINDOW", self.withdraWindow)
        self.always_on_top_main = False
        self.always_on_top_incoming = False
        self._apply_window_options_from_file()
        self._build_layout()
        self._build_contacts_tab()
        self._build_dialpad_tab()
        self._build_calls_tab()
        self._build_side_panels()

        self.in_C_focus = False
        self._applyMinSize(290)
        # Слежение за звонками — по таймеру в главном потоке (Tk и pjsua2 не потокобезопасны)
        self.startCallWatcher()

    # ------------------------------------------------------------------
    # Построение интерфейса
    # ------------------------------------------------------------------
    def _set_window_icon(self):
        ico = paths.img_path("pypjphone.ico")
        try:
            self.iconbitmap(ico)
        except tk.TclError:
            # Linux/macOS: iconbitmap не понимает .ico — загружаем его через Pillow
            try:
                from PIL import ImageTk
                self._iconPhoto = ImageTk.PhotoImage(Image.open(ico))
                self.iconphoto(True, self._iconPhoto)
            except Exception as e:
                log.debug_print("Window icon not set: %s" % e)

    def _build_menu(self):
        file_menu = tk.Menu(self.menubar, tearoff=False)
        self.menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Add account..", command=self._onMenuAddAccount)
        file_menu.add_separator()
        file_menu.add_command(label="Settings...", command=self._onMenuSettings)
        file_menu.add_separator()
        file_menu.add_command(label="Quit", command=self._onMenuQuit)

    def _build_layout(self):
        """Колонки окна: [◀] [аккаунты] [вкладки] [быстрый набор] [▶], вкладки Dialpad/Calls/Contacts."""
        self.left_frame = tk.Frame(self)
        self.center_frame = tk.Frame(self)
        self.center_frame.grid(row=0, column=2, sticky='nsew')
        self.right_frame = tk.Frame(self)

        self.rowconfigure(0, weight=1)
        # Only center column (2) should expand
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=0)
        self.columnconfigure(2, weight=1)
        self.columnconfigure(3, weight=0)
        self.columnconfigure(4, weight=0)

        self.tab_control = ttk.Notebook(self.center_frame)
        self.tab_control.grid(row=0, column=0, sticky='nse')
        self.tab_control.bind("<<NotebookTabChanged>>", self.tabchange)
        self.tab1 = ttk.Frame(self.tab_control)
        for key, value in KEY_BINDINGS:
            self.bind(key, lambda event, v=value: self.press(v))

        self.tab2 = ttk.Frame(self.tab_control)
        self.tab3 = ttk.Frame(self.tab_control)
        self.tab_control.add(self.tab1, text='Dialpad')
        self.tab_control.add(self.tab2, text='Calls')
        self.tab_control.add(self.tab3, text='Contacts')

    def _build_contacts_tab(self):
        self.tvcontacts = ttk.Treeview(self.tab3, columns=('Name', 'Number'), show="headings", selectmode="browse", height=10)
        self.tvcontacts.heading("Name", text="Name")
        self.tvcontacts.heading("Number", text="Number")
        self.tvcontacts.column("Name", minwidth=100, width=120)
        self.tvcontacts.column("Number", minwidth=100, width=140)
        self.tvcontacts.bind("<Double-1>", self._onContactCall)
        self.tvcontacts.bind('<3>', self._onContactRightClick)
        self.ysb_contacts = ttk.Scrollbar(self.tab3, orient=tk.VERTICAL, command=self.tvcontacts.yview)
        self.tvcontacts.configure(yscroll=self.ysb_contacts.set)
        self.tvcontacts.grid(column=0, row=0, columnspan=3, sticky='nsew')
        self.ysb_contacts.grid(column=3, row=0, sticky='ns')

        # Search contacts
        self.findcontacts = tk.StringVar(value='')
        self.findcontactsinp = ttk.Entry(self.tab3, textvariable=self.findcontacts, width=20)
        self.findcontactsinp.grid(column=0, row=1, sticky='w', padx=2, pady=2)
        self.findcontactsinp.bind('<KeyRelease>', self._updateContactsList)

        # Buttons for contacts
        self.btnAddContact = ttk.Button(self.tab3, text="Add", command=self._onAddContact, width=6)
        self.btnAddContact.grid(column=0, row=2, sticky='w', padx=2, pady=2)
        self.btnEditContact = ttk.Button(self.tab3, text="Edit", command=self._onEditContact, width=6)
        self.btnEditContact.grid(column=1, row=2, sticky='w', padx=2, pady=2)
        self.btnDelContact = ttk.Button(self.tab3, text="Delete", command=self._onDeleteContact, width=6)
        self.btnDelContact.grid(column=2, row=2, sticky='w', padx=2, pady=2)

        # Import/Export buttons
        self.btnImportContacts = ttk.Button(self.tab3, text="Import", command=self._onImportContacts, width=6)
        self.btnImportContacts.grid(column=0, row=3, sticky='w', padx=2, pady=2)
        self.btnExportContacts = ttk.Button(self.tab3, text="Export", command=self._onExportContacts, width=6)
        self.btnExportContacts.grid(column=1, row=3, sticky='w', padx=2, pady=2)

        self._createContactsContextMenu()

    def _build_dialpad_tab(self):
        self.c = ttk.Combobox(self.tab1, textvariable='', postcommand=self._onChangeDial, values=(self.cb_refresh(onlyVals=True)))
        self.c.bind('<<ComboboxSelected>>', self._onChangeDial)
        self.bind('<Return>', self.makeCall)
        self.bind('<Escape>', self.hangupCall)
        self.bind('<F1>', self._onAnswerIncoming)
        self.bind('<F2>', self._onToggleMic)
        self.c.bind('<KeyRelease>', self._onChangeDial)
        self.c.bind('<FocusIn>', lambda event: self.cb_refresh(event))
        self.c.bind('<FocusOut>', self.cb_unfocus)
        self.c.grid(column=0, row=1, columnspan=3)

        self.stscall = tk.Label(self.tab1, text="")
        self.stscall.grid(column=0, row=2, columnspan=3)
        self.lastReasonTime = 0
        for attr, text, row, col in DIALPAD_BUTTONS:
            btn = ttk.Button(self.tab1, text=text)
            btn.configure(command=lambda b=btn: self.press(b['text']))
            btn.grid(row=row, column=col, padx=2, pady=2, sticky="nw")
            setattr(self, attr, btn)
        self.redial = tk.PhotoImage(file=paths.img_path("redial.png"))
        self.back = tk.PhotoImage(file=paths.img_path("back.png"))
        self.rdel = ttk.Button(self.tab1, image=self.redial, text="", command=lambda: self.press("R"), width=50)
        self.rdel.grid(row=11, column=0, padx=2, pady=2, sticky="nw")
        self.plus = ttk.Button(self.tab1, command=lambda: self.press(self.plus['text']), text="+")
        self.plus.grid(row=11, column=1, padx=2, pady=2, sticky="nw")

        self.cleanImg = tk.PhotoImage(file=paths.img_path("trash.png"))
        self.transfer = tk.PhotoImage(file=paths.img_path("transfer.png"))
        self.holdImg = tk.PhotoImage(file=paths.img_path("pause.png"))
        self.unholdImg = tk.PhotoImage(file=paths.img_path("unpause.png"))
        self.clean = ttk.Button(self.tab1, image=self.cleanImg, text="", command=lambda: self.press("C"), width=50)
        self.clean.grid(row=11, column=2, padx=2, pady=2, sticky="nse")

        # Video / Chat / Dial row: Chat above Add to Contacts in menus, so Chat button first (left of Dial)
        self._videoImg = self._loadIcon("video.png")
        self._chatImg = self._loadIcon("chat.png")
        if self._videoImg:
            self.cam = ttk.Button(self.tab1, image=self._videoImg, text="", width=28, command=self._onVideoToggle)
        else:
            self.cam = ttk.Button(self.tab1, text="Video", width=5, command=self._onVideoToggle)
        self.cam.grid(row=14, column=0, padx=2, pady=2, sticky="w")
        self.dialStyle = ttk.Style()
        self.dialStyle.configure("green", foreground="white", background="green")
        self.dialStyle.configure("red", foreground="white", background="red")
        self.dial = tk.Button(self.tab1, text="Dial", fg='white', bg='green', command=lambda: self.press(self.dial['text'], self.dial), width=20)
        # Исходная раскладка: Dial на 3 колонки
        self.dial.grid(row=14, column=0, padx=2, pady=2, columnspan=3)
        self.dial.grid_rowconfigure(1, weight=1)
        self.dial.grid_columnconfigure(1, weight=1)
        if self._chatImg:
            self.chat = ttk.Button(self.tab1, image=self._chatImg, text="", width=28, command=self._onChat)
        else:
            self.chat = ttk.Button(self.tab1, text="Chat", width=5, command=self._onChat)
        self.chat.grid(row=14, column=2, padx=2, pady=2, sticky="nse")
        self.playOnImg = tk.PhotoImage(file=paths.img_path("spickerOn.png"))
        self.playOffImg = tk.PhotoImage(file=paths.img_path("spickerOff.png"))
        self.play = ttk.Button(self.tab1, image=self.playOnImg, text="", command=self.changePlayMute, width=5)
        self.play.grid(row=15, column=0, padx=2, pady=2, sticky="w")
        self.sliderPlay = ttk.Scale(self.tab1, from_=0, to=100, length=130, orient='horizontal')
        self.sliderPlay.bind("<ButtonRelease>", self.changeVolumePlay)
        self.sliderPlay.set(100)
        self.sliderPlay.grid(row=15, column=0, padx=2, pady=2, columnspan=3)
        self.sliderPlay.grid_rowconfigure(1, weight=1)
        self.sliderPlay.grid_columnconfigure(1, weight=1)
        self.pbPlay = ttk.Progressbar(self.tab1, orient=tk.HORIZONTAL, length=50, mode='determinate')
        self.pbPlay.grid(row=15, column=2, padx=2, pady=2, sticky="nse")
        self.captureOnImg = tk.PhotoImage(file=paths.img_path("micOn.png"))
        self.captureOffImg = tk.PhotoImage(file=paths.img_path("micOff.png"))
        self.capture = ttk.Button(self.tab1, image=self.captureOnImg, command=self.changeCaptureMute, width=5)
        self.capture.grid(row=16, column=0, padx=2, pady=2, sticky="w")
        self.sliderCapture = ttk.Scale(self.tab1, from_=0, to=100, length=130, orient='horizontal')
        self.sliderCapture.bind("<ButtonRelease>", self.changeVolumeCapture)
        self.sliderCapture.set(100)
        self.sliderCapture.grid(row=16, column=0, padx=2, pady=2, columnspan=3)
        self.sliderCapture.grid_rowconfigure(1, weight=1)
        self.sliderCapture.grid_columnconfigure(1, weight=1)
        self.pbCapture = ttk.Progressbar(self.tab1, orient=tk.HORIZONTAL, length=50, mode='determinate')
        self.pbCapture.grid(row=16, column=2, padx=2, pady=2, sticky="nse")

        self.dndOffImg = tk.PhotoImage(file=paths.img_path("dndOff.png"))
        self.dndOnImg = tk.PhotoImage(file=paths.img_path("dndOn.png"))
        # Иконки конференции (чёрные/жёлтые человечки). Если файлов нет — используем DND иконки.
        self.confOffImg = self._loadIcon("conf.png") or self.dndOffImg
        self.confOnImg = self._loadIcon("conf_on.png") or self.confOffImg
        # В обычном режиме это DND, во время активного звонка — Conf (см. _onDndOrConf)
        self.dndBtn = ttk.Button(self.tab1, image=self.dndOffImg, text="", command=self._onDndOrConf, width=50)
        self.dndBtn.grid(row=17, column=0, padx=2, pady=2, sticky="w")
        self.aanswOffImg = tk.PhotoImage(file=paths.img_path("aanswOff.png"))
        self.aanswOnImg = tk.PhotoImage(file=paths.img_path("aanswOn.png"))
        self.aanswBtn = ttk.Button(self.tab1, image=self.aanswOffImg, text="", command=lambda: self.aansw(), width=50)
        # Исходная раскладка: DND, AutoAnswer, REC внизу
        self.aanswBtn.grid(row=17, column=1, padx=2, pady=2, sticky="s")

        # Record button: icon red when active, grey when inactive
        self._recOffImg = self._loadIcon("recOff.png")
        self._recOnImg = self._loadIcon("recOn.png")
        if self._recOffImg and self._recOnImg:
            self.recordBtn = ttk.Button(self.tab1, image=self._recOffImg, text="", width=28, command=self.toggleRecording)
        else:
            self.recordBtn = tk.Button(self.tab1, text="REC", fg='black', bg='SystemButtonFace', command=self.toggleRecording, width=4)
        self.recordBtn.grid(row=17, column=2, padx=2, pady=2, sticky="e")
        # Record button disabled until there is an active call
        if hasattr(self.recordBtn, 'state'):
            self.recordBtn.state(["disabled"])
        else:
            self.recordBtn.config(state='disabled')

    def _build_calls_tab(self):
        self.tvcalls = ttk.Treeview(self.tab2, columns=('Vector', 'Number', 'Time', 'Status'), show="headings", selectmode="browse", height=12)
        self.tvcalls.heading("Vector", text="↑↓")
        self.tvcalls.heading("Number", text="Number")
        self.tvcalls.heading("Time", text="Time")
        self.tvcalls.heading("Status", text="Status")
        self.tvcalls.column("#0", minwidth=0, width=0, stretch=tk.NO)
        self.tvcalls.column("Vector", minwidth=28, width=28)
        self.tvcalls.column("Number", minwidth=80, width=80)
        self.tvcalls.column("Time", minwidth=50, width=50)
        self.tvcalls.column("Status", minwidth=120, width=65, stretch=True)
        self.tvcalls.bind("<Double-1>", lambda e: self._onAccContextMenuCall("Call"))
        self.ysb = ttk.Scrollbar(self.tab2, orient=tk.VERTICAL, command=self.tvcalls.yview)
        self.xsb = ttk.Scrollbar(self.tab2, orient=tk.HORIZONTAL, command=self.tvcalls.xview)
        self.tvcalls.configure(xscroll=self.xsb)
        self.tvcalls.configure(yscroll=self.ysb)
        self.tvcalls.grid(column=0, row=0)
        self.ysb.grid(column=1, row=0, sticky='ns')
        self.xsb.grid(column=0, row=1, sticky='ew')
        self.findcals = tk.StringVar(value='')
        self.findcalsinp = ttk.Entry(self.tab2, textvariable=self.findcals, width=32)
        self.findcalsinp.grid(column=0, row=2, sticky='ns')
        self.findcalsinp.bind('<KeyRelease>', self.updatetvcalls)

    def _build_side_panels(self):
        """Левая панель — дерево аккаунтов/линий, правая — быстрый набор; кнопки ◀/▶ их раскрывают."""
        self.tv = ttk.Treeview(self.left_frame, height=17, columns=('Name', 'Status'), selectmode="browse", show='')
        self.tv.column("Name", minwidth=0, width=70)
        self.tv.column("Status", minwidth=0, width=80)
        self.tv.bind('<3>', self._onTvRightClick)
        self.tv.bind('<ButtonRelease-1>', self._onTvLeftClick)
        self.tv.bind('<<TreeviewSelect>>', self._changeAccLine)
        self.tv.grid(row=0, column=0, sticky='nse')
        self._createContextMenu()
        self.addBd = tk.Button(self.right_frame, text="Add fast", width=8, command=self.addBuddy)
        self.addBd.grid(row=0, column=0, sticky='nswe')
        self.frame_left_status = False
        self.frame_right_status = False
        self.al_btn = tk.Button(self, text="◀", width=1, command=self.toggle_left_frame)
        self.al_btn.grid(row=0, column=0, sticky='ns')
        self.ar_btn = tk.Button(self, text="▶", width=1, command=self.toggle_right_frame)
        self.ar_btn.grid(row=0, column=4, sticky='nse')

    # ------------------------------------------------------------------
    # Окно, трей, конфиг, жизненный цикл
    # ------------------------------------------------------------------
    def _loadIcon(self, filename):
        """Load PhotoImage for icon from img/ (preferred) or current dir; return None if file missing."""
        candidates = [
            paths.img_path(filename),
            os.path.join("img", filename),
            filename,
        ]
        for path in candidates:
            try:
                if os.path.exists(path):
                    return tk.PhotoImage(file=path)
            except Exception:
                continue
        return None

    def updateWindowMenu(self):
        """Called by chat when window list changes (no-op for now)."""
        pass

    def dbug(self):
        log.debug_print("")

    def _applyMinSize(self, width, height=350):
        """Минимальный размер окна: не меньше заданного и не меньше, чем нужно содержимому.

        Размеры подобраны под шрифты Windows; на Linux виджеты шире, и без этого окно обрезается.
        """
        self.update_idletasks()
        self.minsize(max(width, self.winfo_reqwidth()), max(height, self.winfo_reqheight()))

    def toggle_right_frame(self):
        if self.frame_right_status:
            self.right_frame.grid_forget()
            self.frame_right_status = False
            self.ar_btn.config(text="▶")
            if not self.frame_left_status:
                self._applyMinSize(290)
            else:
                self._applyMinSize(430)
        else:
            self.frame_right_status = True
            self.right_frame.grid(row=0, column=3, sticky='new')
            self.ar_btn.config(text="◀")
            if not self.frame_left_status:
                self._applyMinSize(350)
            else:
                self._applyMinSize(510)

    def toggle_left_frame(self):
        if self.frame_left_status:
            self.left_frame.grid_forget()
            self.frame_left_status = False
            self.al_btn.config(text="◀")
            if not self.frame_right_status:
                self._applyMinSize(290)
            else:
                self._applyMinSize(350)
        else:
            self.frame_left_status = True
            self.left_frame.grid(row=0, column=1, sticky='nsew')
            self.al_btn.config(text="▶")
            if not self.frame_right_status:
                log.debug_print("Right not Opened")
                self._applyMinSize(430)
            else:
                self._applyMinSize(510)

    def saveConfig(self, filename=None):
        if filename is None:
            filename = paths.CONFIG_FILE
        # Save disabled accounts since they are not listed in self.accList
        disabled_accs = [ac for ac in self.appConfig.accounts if not ac.enabled]
        self.appConfig.accounts = []

        # Get account configs from active accounts
        for acc in self.accList:
            acfg = settings.AccConfig()
            acfg.enabled = True
            acfg.config = acc.cfg
            for bud in acc.buddyList:
                acfg.buddyConfigs.append(bud.cfg)
            self.appConfig.accounts.append(acfg)

        # Put back disabled accounts
        self.appConfig.accounts.extend(disabled_accs)
        # Save
        self.appConfig.saveFile(filename)

    def _apply_window_options_from_file(self):
        """Load window_options.json and apply main window always-on-top."""
        try:
            opts = settings._load_window_options()
            self.always_on_top_main = opts.get('always_on_top_main', False)
            self.always_on_top_incoming = opts.get('always_on_top_incoming', False)
            self.attributes('-topmost', self.always_on_top_main)
        except Exception:
            log.swallowed()

    def apply_window_options(self):
        """Re-apply window options (called from Settings dialog after save)."""
        self._apply_window_options_from_file()

    def _onMenuSettings(self):
        dlg = settings.Dialog(self, self.appConfig)
        if dlg.doModal():
            msgbox.showinfo(self.title(), 'You need to restart for new settings to take effect')

    def showWindow(self):
        self.minimized = False
        self.icon.stop()
        self.after(0, self.deiconify)

    def _notify_tray(self, title, message):
        """Show tray balloon when minimized (incoming/missed call)."""
        try:
            if getattr(self, 'minimized', False) and getattr(self, 'icon', None):
                self.icon.notify(title, message)
        except Exception:
            log.swallowed()

    def withdraWindow(self):
        if pystray:
            self.withdraw()
            image = Image.open(paths.img_path("pypjphone.ico"))
            # Колбэки меню pystray приходят из потока трея — передаём их в главный поток
            menu = (item('Show', lambda: self.call_in_ui(self.showWindow), default=True),
                    item('Quit', lambda: self.call_in_ui(self._onMenuQuit)))
            self.minimized = True
            self.icon = pystray.Icon("name", image, self.nameApp, menu)
            self.threadMinimized = threading.Thread(target=self.icon.run)
            self.threadMinimized.start()
        else:
            self._onMenuQuit()

    def _onMenuQuit(self):
        if msgbox.askokcancel("Quit", "Do you want to quit?"):
            self._onClose()

    def _onClose(self):
        self.saveConfig()
        self.quitting = True
        self.ep.libDestroy()
        self.ep = None
        self.update()
        self.quit()

    def call_in_ui(self, fn, *args):
        """Выполнить fn(*args) в главном потоке. Можно вызывать из любого потока."""
        self._uiQueue.put((fn, args))

    def _processUiQueue(self):
        while True:
            try:
                fn, args = self._uiQueue.get_nowait()
            except queue.Empty:
                return
            try:
                fn(*args)
            except Exception:
                log.exception('UI call %r failed' % (fn,))

    def report_callback_exception(self, exc, val, tb):
        """Необработанное исключение в Tk-колбэке (кнопка, after и т.п.): в лог, а не в потерянный stderr."""
        log.logger.error('Unhandled exception in Tk callback', exc_info=(exc, val, tb))
        log.debug_print('Unhandled exception in Tk callback: %s: %s' % (exc.__name__, val))

    def _onTimer(self):
        if not self.quitting:
            self.ep.libHandleEvents(10)
            if not self.quitting:
                self._processApiQueue()
                self._processUiQueue()
                self.watchLevel()
                self.after(50, self._onTimer)

    def _initCPCmenu(self,input):
        menu = tk.Menu(input, tearoff=False)
        menu.add_command(label="Cut", command=lambda: self._onCut(input))
        menu.add_command(label="Copy", command=lambda: self._onCopy(input))
        menu.add_command(label="Paste", command=lambda: self._onPaste(input))
        menu.add_separator()
        menu.add_command(label="Select all", command=lambda: self._onSelectAll(input))
        input.bind("<3>", lambda eff: self._displayPopupCPC(eff, menu))

    def _displayPopupCPC(self,event,menu):
        menu.post(event.x_root, event.y_root)
    def _onCut(self,element):
        element.event_generate("<<Cut>>")
    def _onCopy(self,element):
        element.event_generate("<<Copy>>")
    def _onPaste(self, element):
        element.event_generate("<<Paste>>")
    def _onSelectAll(self, element):
        element.event_generate("<<SelectAll>>")

    def start(self, cfg_file=None):
        if cfg_file is None:
            cfg_file = paths.CONFIG_FILE
        paths.ensure_db_dir()
        # Load config
        if cfg_file and os.path.exists(cfg_file):
            self.appConfig.loadFile(cfg_file)
        self.appConfig.epConfig.uaConfig.threadCnt = 0
        self.appConfig.epConfig.uaConfig.mainThreadOnly = True
        # Логгер: используем наш writer, а уровни/consoleLevel берём из конфига
        # (меняются через Settings → Basic). Если в конфиге ничего нет,
        # остаются значения по умолчанию из AppConfig/epConfig.
        self.appConfig.epConfig.logConfig.writer = self.logger
        # Синхронизируем флаг вывода в консоль с реальным consoleLevel.
        try:
            from log import set_console_output
            set_console_output(self.appConfig.epConfig.logConfig.consoleLevel > 0)
        except Exception:
            log.swallowed()
        # Initialize library
        self.appConfig.epConfig.uaConfig.userAgent = "PyPjPhone-"+self.version+" (lib " + self.ep.libVersion().full+")"
        # Ensure SDP has real client IP (so server sends RTP to us, not 127.0.0.1) — fixes video when MicroSIP works on same account
        for ac in getattr(self.appConfig, 'accounts', []) or []:
            if not getattr(ac, 'enabled', True):
                continue
            cfg = getattr(ac, 'config', None)
            reg = getattr(cfg, 'regServer', '') if cfg else ''
            if reg:
                local_ip = get_local_ip_for_sip_server(reg, 5060)
                if local_ip:
                    if self.appConfig.udp.enabled:
                        self.appConfig.udp.config.publicAddress = local_ip
                    if self.appConfig.tcp.enabled:
                        self.appConfig.tcp.config.publicAddress = local_ip
                break
        self.ep.libInit(self.appConfig.epConfig)
        # Create transports
        if self.appConfig.udp.enabled:
            self.ep.transportCreate(self.appConfig.udp.type, self.appConfig.udp.config)
        if self.appConfig.tcp.enabled:
            self.ep.transportCreate(self.appConfig.tcp.type, self.appConfig.tcp.config)
        if self.appConfig.tls.enabled:
            self.ep.transportCreate(self.appConfig.tls.type, self.appConfig.tls.config)
        if self.appConfig.dplayback.id != -2:
            self.audio.setPlaybackDev(self.appConfig.dplayback.id)
        if self.appConfig.dmic.id != -2:
            self.audio.setCaptureDev(self.appConfig.dmic.id)
        # Камеры для аккаунтов (videoConfig.defaultCaptureDevice) берём из сохранённого
        # конфига, а также можем переопределить их через Settings.
        # Add accounts
        i = 0
        ib = 0
        for cfg in self.appConfig.accounts:
            if cfg.enabled:
                self._createAcc(cfg.config)
                acc = self.accList[-1]
                if i == 0:
                    if cfg.config.dnd:
                        self.dndBtn.config(image=self.dndOnImg)
                        try:
                            if cfg.presConfig.publishEnabled:
                                self._onAccContextMenu("Busy")
                        except Exception:
                            log.swallowed()
                    if cfg.config.autoAnswer:
                        self.aanswBtn.config(image=self.aanswOnImg)
                i = i + 1
                for buddy_cfg in cfg.buddyConfigs:
                    log.debug_print(buddy_cfg)
                    ib = ib+1
                    self._createBuddy(acc, buddy_cfg, ib)

        # Start library
        self.ep.libStart()
        log.debug_print("DEVICE COUNT " +str(self.audio.getDevCount()))
        # Для Windows: выбрать render‑устройство SDL (если доступно) и проставить
        # его как defaultRenderDevice во всех аккаунтах.
        try:
            self._apply_default_video_render_device()
        except Exception as e:
            log.debug_print("---------------------------------------> start() _apply_default_video_render_device: %s" % e)
        # Применить выбранную камеру (Basic → Camera) ко всем аккаунтам для исходящего видео.
        try:
            self.apply_video_capture_to_accounts()
        except Exception as e:
            log.debug_print("---------------------------------------> start() apply_video_capture_to_accounts: %s" % e)
        # H264 bitrate from video_options.json
        try:
            self.apply_h264_bitrate()
        except Exception as e:
            log.debug_print("---------------------------------------> start() apply_h264_bitrate: %s" % e)
        # Сохранённые приоритеты видеокодеков (video_options.json)
        try:
            opts = settings._load_video_options()
            codecs = opts.get('video_codecs') or []
            if codecs:
                total = len(codecs)
                for i, entry in enumerate(codecs):
                    if not isinstance(entry, dict) or not entry.get('id'):
                        continue
                    codec_id = entry['id']
                    enabled = entry.get('enabled', True)
                    priority = (total - i) * 10 if enabled else 0
                    self.ep.videoCodecSetPriority(codec_id, priority)
        except Exception as e:
            log.debug_print("---------------------------------------> start() video_codecs apply: %s" % e)
        # REST API (passive and/or active)
        try:
            from api_config import ApiConfig, API_CONFIG_FILE
            from rest_api import start_api
            api_cfg = ApiConfig()
            api_cfg.load(API_CONFIG_FILE)
            if api_cfg.passive_enabled or (api_cfg.active_enabled and api_cfg.active_url):
                start_api(self, api_cfg)
        except Exception as e:
            log.debug_print('REST API start failed: %s' % e)
        # Start polling
        self.codecs['video'] = []
        self.codecs['audio'] = []
        for codec in self.ep.videoCodecEnum2():
            #print(codec.codecId)
            self.codecs['video'].append(codec.codecId)
        for codec in self.ep.codecEnum2():
            #print(codec.codecId)
            self.codecs['audio'].append(codec.codecId)

        log.debug_print(self.codecs)
        self._onTimer()


def _log_uncaught(exc_type, exc, tb):
    log.logger.critical('Uncaught exception', exc_info=(exc_type, exc, tb))
    sys.__excepthook__(exc_type, exc, tb)


def main():
    log.setup_file_logging(paths.APP_LOG_FILE)
    log.logger.info('PyPjPhone %s starting', VERSION_LABEL)
    sys.excepthook = _log_uncaught
    app = PhoneMain()
    app.start()
    app.mainloop()


if __name__ == "__main__":
    main()
