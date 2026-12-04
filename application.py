# -*- coding: utf-8 -*-
"""SIP softphone GUI (MicroSIP-style). Requires pjsua2, Pillow, TinyDB. See README.md."""
__version__ = '0.0.1'

import csv
import datetime
from PIL import Image
try:
    from pystray import MenuItem as item
    import pystray
except Exception as e:
    pass
from tinydb import TinyDB, Query
import os
import re
import socket
import sys
import threading
import account
if sys.version_info[0] >= 3:
    import tkinter as tk
    from tkinter import ttk
    from tkinter import messagebox as msgbox
    from tkinter import filedialog as fd
else:
    import Tkinter as tk
    import tkMessageBox as msgbox
    import ttk
    import tkFileDialog as fd
import time
import accountsetting
from buddyconfig import BuddyConfig
import endpoint
import pjsua2 as pj
import accountconfig
import settings
import paths
import log
import buddy
import chat
import endpoint
try:
    import dtmf_inband
except ImportError:
    dtmf_inband = None
try:
    import rest_api
except ImportError:
    rest_api = None


def _get_local_ip_for_sip_server(host, port=5060):
    """Return the local IP that would be used to reach host:port (for SDP publicAddress)."""
    if not host or host.strip() in ('', '127.0.0.1', 'localhost'):
        return None
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect((host.strip(), port))
        ip = s.getsockname()[0]
        s.close()
        return ip if ip and ip != '127.0.0.1' else None
    except Exception:
        return None


def _call_allows_reinvite(pj_call):
    """re-INVITE/setHold допустимы только в состоянии CONFIRMED (иначе PJ_EINVALIDOP)."""
    try:
        if not getattr(pj_call, 'isActive', lambda: False)():
            return False
        ci = pj_call.getInfo()
        return getattr(ci, 'state', None) == pj.PJSIP_INV_STATE_CONFIRMED
    except Exception:
        return False


def parse_number_and_dtmf(number_str):
    """
    Разбор номера с опциональной DTMF-последовательностью после установления соединения.
    Формат: номер[,пауза_и_цифры][,пауза_и_цифры]...
    - Запятая = пауза 1 сек (1000 мс) перед следующей группой цифр.
    - (мс) перед группой = пауза в миллисекундах, например (900)9 = 900 мс, затем отправить "9".
    - Примеры: "79001234567,9,0" -> пауза 1с, 9, пауза 1с, 0.
               "7900,(900)9,8" -> пауза 900 мс, 9, пауза 1с, 8.
    Возвращает (sip_number, dtmf_sequence или None). dtmf_sequence = [(pause_ms, digits), ...].
    """
    s = (number_str or '').strip()
    if not s:
        return ('', None)
    parts = s.split(',')
    sip_number = parts[0].strip()
    if len(parts) == 1:
        return (sip_number, None)
    dtmf_sequence = []
    for segment in parts[1:]:
        segment = segment.strip()
        if not segment:
            dtmf_sequence.append((1000, ''))  # только пауза 1 сек
            continue
        m = re.match(r'^\((\d+)\)\s*(.*)$', segment)
        if m:
            pause_ms = int(m.group(1))
            digits = m.group(2).strip()
        else:
            pause_ms = 1000
            digits = segment
        # Оставляем только допустимые DTMF-символы: 0-9 * # A-D a-d
        digits = ''.join(c for c in digits if c in '0123456789*#ABCDabcd')
        dtmf_sequence.append((pause_ms, digits))
    return (sip_number, dtmf_sequence if dtmf_sequence else None)


class PhoneMain(tk.Tk):
    def __init__(self):
        super().__init__()
        self.iconbitmap(paths.img_path("pypjphone.ico"))
        self.geometry('290x350')
        self.minsize(290, 350)
        self.nameApp = "PyPjPhone"
        self.version = "0.0.1 Alpha"
        self.minimized = False
        self.title(self.nameApp)
        self.quitting = False
        self._api_queue = None  # set by rest_api when enabled (queue for main-thread commands)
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
        # audio.setVad(False,False)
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
        # File menu
        file_menu = tk.Menu(self.menubar, tearoff=False)
        self.menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Add account..", command=self._onMenuAddAccount)
        file_menu.add_separator()
        file_menu.add_command(label="Settings...", command=self._onMenuSettings)
        file_menu.add_separator()
        file_menu.add_command(label="Quit", command=self._onMenuQuit)
        self.protocol("WM_DELETE_WINDOW", self.withdraWindow)
        self.always_on_top_main = False
        self.always_on_top_incoming = False
        self._apply_window_options_from_file()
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
        self.bind('0', lambda event: self.press("0"))
        self.bind('1', lambda event: self.press("1"))
        self.bind('2', lambda event: self.press("2"))
        self.bind('3', lambda event: self.press("3"))
        self.bind('4', lambda event: self.press("4"))
        self.bind('5', lambda event: self.press("5"))
        self.bind('6', lambda event: self.press("6"))
        self.bind('7', lambda event: self.press("7"))
        self.bind('8', lambda event: self.press("8"))
        self.bind('9', lambda event: self.press("9"))
        self.bind('+', lambda event: self.press("+"))
        self.bind('*', lambda event: self.press("*"))
        self.bind('/', lambda event: self.press("#"))
        self.bind('<BackSpace>', lambda event: self.press("RDEL"))

        self.tab2 = ttk.Frame(self.tab_control)
        self.tab3 = ttk.Frame(self.tab_control)
        self.tab_control.add(self.tab1, text='Dialpad')
        self.tab_control.add(self.tab2, text='Calls')
        self.tab_control.add(self.tab3, text='Contacts')
        
        # === Contacts Tab (tab3) ===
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
        self.one = ttk.Button(self.tab1, command=lambda: self.press(self.one['text']), text="1")
        self.one.grid(row=3, column=0, padx=2, pady=2, sticky="nw")
        self.two = ttk.Button(self.tab1, command=lambda: self.press(self.two['text']), text="2")
        self.two.grid(row=3, column=1, padx=2, pady=2, sticky="nw")
        self.three = ttk.Button(self.tab1, command=lambda: self.press(self.three['text']), text="3")
        self.three.grid(row=3, column=2, padx=2, pady=2, sticky="nw")
        self.four = ttk.Button(self.tab1, command=lambda: self.press(self.four['text']), text="4")
        self.four.grid(row=5, column=0, padx=2, pady=2, sticky="nw")
        self.five = ttk.Button(self.tab1, command=lambda: self.press(self.five['text']), text="5")
        self.five.grid(row=5, column=1, padx=2, pady=2, sticky="nw")
        self.six = ttk.Button(self.tab1, command=lambda: self.press(self.six['text']), text="6")
        self.six.grid(row=5, column=2, padx=2, pady=2, sticky="nw")
        self.seven = ttk.Button(self.tab1, command=lambda: self.press(self.seven['text']), text="7")
        self.seven.grid(row=7, column=0, padx=2, pady=2, sticky="nw")
        self.eight = ttk.Button(self.tab1, command=lambda: self.press(self.eight['text']), text="8")
        self.eight.grid(row=7, column=1, padx=2, pady=2, sticky="nw")
        self.nine = ttk.Button(self.tab1, command=lambda: self.press(self.nine['text']), text="9")
        self.nine.grid(row=7, column=2, padx=2, pady=2, sticky="nw")
        self.ast = ttk.Button(self.tab1, command=lambda: self.press(self.ast['text']), text="*")
        self.ast.grid(row=9, column=0, padx=2, pady=2, sticky="nw")
        self.zero = ttk.Button(self.tab1, command=lambda: self.press(self.zero['text']), text="0")
        self.zero.grid(row=9, column=1, padx=2, pady=2, sticky="nw")
        self.diez = ttk.Button(self.tab1, command=lambda: self.press(self.diez['text']), text="#")
        self.diez.grid(row=9, column=2, padx=2, pady=2, sticky="nw")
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

        #self.dbg = ttk.Button(self.tab1, text="DBG",command=self.dbug, width=5)
        #self.dbg.grid(row=17, column=0, padx=2, pady=2, sticky="w")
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

        #self.tab_control.pack(expand=1, fill='both')
        #tk.Label(self.left_frame, text='Account List').grid(row=0, column=0, sticky='nsew')
        self.tv = ttk.Treeview(self.left_frame, height=17,columns=('Name', 'Status'), selectmode="browse", show='')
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
        self.in_C_focus = False
        self.threadWatchCall = threading.Thread(target=self.watcherAlliveCalls)
        self.threadWatchCall.start()

    def watcherAlliveCalls(self):
        while not self.quitting:
            if self.activeCalls:
                for keyAcc, accs in list(self.activeCalls.items()):
                    for key, call in list(accs.items()):
                        try:
                            is_active = call['call'].isActive()
                        except Exception:
                            is_active = False
                        if not is_active:
                            # Сразу планируем убрать строку в UI по (keyAcc, key) — пока они есть из цикла
                            reason = getattr(call['call'], 'lastReason', '') or ''
                            self.after(0, lambda kA=keyAcc, k=key, r=reason: self._removeCallLineUi(kA, k, r))
                            # Запись могла быть уже удалена в watchLevel — тогда только линия уйдёт выше
                            if keyAcc not in self.activeCalls or key not in self.activeCalls[keyAcc]:
                                continue
                            # Stop recording before removing call (callback may not run in time)
                            if getattr(call['call'], 'recording', False):
                                try:
                                    call['call'].stopRecording()
                                except Exception:
                                    pass
                            toDb = self.activeCalls[keyAcc][key]
                            if rest_api:
                                rest_api.send_event(self, "call_ended",
                                    number=toDb.get('number', ''),
                                    direction=toDb.get('type', ''),
                                    reason=getattr(call['call'], 'lastReason', ''),
                                    duration=toDb.get('calltime', 0),
                                    account=keyAcc)
                            with self._calls_db_lock:
                                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                                    dbcalls.insert({'type': toDb['type'], 'timestart': toDb['timestart'], 'calltime': toDb['calltime'],'Reason': call['call'].lastReason, 'number': toDb['number']})
                            try:
                                self.cb_refresh()
                            except Exception:
                                pass
                            # Убрать из incomingNeed, если звонок не дождались (завершился на той стороне)
                            if getattr(self, 'incomingNeed', None):
                                self.incomingNeed[:] = [inc for inc in self.incomingNeed if inc.get('call') != call['call']]
                            self.activeCalls.get(keyAcc, {}).pop(key, None)
                            if not self.activeCalls.get(keyAcc):
                                self.activeCalls.pop(keyAcc, None)
                            # Управление Conf-режимом:
                            remaining = self.activeCalls.get(keyAcc, {})
                            if not remaining:
                                # Совсем нет звонков — очищаем аккаунт и Conf-режим
                                self.activeCalls.pop(keyAcc, None)
                                if getattr(self, '_conf_accounts', None) and keyAcc in self._conf_accounts:
                                    self._conf_accounts.discard(keyAcc)
                                    self._updateConfButtonIcon()
                            elif getattr(self, '_conf_accounts', None) and keyAcc in self._conf_accounts and len(remaining) < 2:
                                # Остался только один звонок — считаем конференцию завершённой для аккаунта
                                self._conf_accounts.discard(keyAcc)
                                # Восстанавливаем типы и Vector (UI‑часть оставляем, разрыв аудио‑моста больше не трогаем из фонового потока)
                                for cid, info in list(remaining.items()):
                                    if info.get('type') == 'Conf' and info.get('orig_type'):
                                        info['type'] = info['orig_type']
                                        info.pop('orig_type', None)
                                        vec = 'In' if info['type'] == 'Incoming' else 'Out'
                                        for acc in self.tv.get_children():
                                            if self.tv.item(acc, 'text') == keyAcc:
                                                for line in self.tv.get_children(acc):
                                                    if self.tv.item(line, 'text') == f"{keyAcc}^{cid}":
                                                        vals = list(self.tv.item(line, 'values'))
                                                        if vals:
                                                            vals[0] = vec
                                                            self.tv.item(line, values=vals)
                                                        break
                                # Аудио‑мост между звонками при завершении одного из них pjsua сам корректно деинициализирует,
                                # поэтому явный _breakConferenceForAccount() из фонового потока больше не вызываем.
                                self._updateConfButtonIcon()
                        else:
                            self.activeCalls[keyAcc][key]['calltime'] = call['calltime']+0.1
                            if self.activeCalls[keyAcc][key]['state'] == 'Progress' and call['call'].active == True:
                                self.rdel.state(["!disabled"])
                                self.activeCalls[keyAcc][key]['state'] = 'Active'
                            elif self.activeCalls[keyAcc][key]['state'] == 'Progress' and not call['call'].active == True:
                                self.stscall["fg"] = "orange"
                                self.stscall["text"] = "Dialing: "+self.activeCalls[keyAcc][key]['number']
                                self.rdel.state(["disabled"])
                            else:
                                if not self.dial['bg'] == 'green':
                                    tm = int(self.activeCalls[keyAcc][key]['calltime'])
                                    conversion = datetime.timedelta(seconds=tm)
                                    taster = str(conversion)
                                    if tm < 36000:
                                        taster = "0"+str(conversion)
                                    self.stscall["fg"] = "green"
                                    codec = ""
                                    if call['call'].lastCodec:
                                        codec = "("+call['call'].lastCodec+") "
                                    self.stscall["text"] = codec+"Active call: "+self.activeCalls[keyAcc][key]['number']+" " +taster
                                else:
                                    self.stscall["text"] = ""
            time.sleep(0.1)
            #print(self.activeCalls)

    def dnd(self, ev=None):
        acc = self._getSelectedAccount()
        if acc:
            if acc.cfg.dnd:
                acc.cfg.dnd = False
                self.saveConfig()
                if acc.cfg.presConfig.publishEnabled:
                    self._onAccContextMenu("Online")

            else:
                acc.cfg.dnd = True
                if acc.cfg.autoAnswer:
                    self.aansw()
                else:
                    self.saveConfig()
                if acc.cfg.presConfig.publishEnabled:
                    self._onAccContextMenu("Busy")
            if rest_api:
                rest_api.send_event(self, 'dnd_changed', account=acc.cfg.name, enabled=acc.cfg.dnd)
            # Обновить иконку с учётом режима (DND или Conf)
            self._updateConfButtonIcon()

    def aansw(self, ev=None):
        acc = self._getSelectedAccount()
        if acc:
            if acc.cfg.autoAnswer:
                acc.cfg.autoAnswer = False
                self.aanswBtn.config(image=self.aanswOffImg)
                self.saveConfig()
            else:
                acc.cfg.autoAnswer = True
                self.aanswBtn.config(image=self.aanswOnImg)
                if acc.cfg.dnd:
                    self.dnd()
                else:
                    self.saveConfig()
            if rest_api:
                rest_api.send_event(self, 'autoanswer_changed', account=acc.cfg.name, enabled=acc.cfg.autoAnswer)

    def toggleRecording(self, ev=None, silent=False):
        """Toggle recording. silent=True: do not show popup with filename (e.g. when stopping via API)."""
        call = self._changeAccLine(getActiveCall=True)
        if not call:
            if not silent:
                msgbox.showinfo(self.title(), 'No active call to record')
            return
        if call['call'].recording:
            # Stop recording
            if call['call'].stopRecording():
                if rest_api:
                    rest_api.send_event(self, "recording_stopped",
                        number=call.get('number', ''),
                        file=getattr(call['call'], 'recordingFile', ''))
                if self._recOffImg:
                    self.recordBtn.config(image=self._recOffImg)
                else:
                    self.recordBtn.config(bg='SystemButtonFace', fg='black')
                if not silent:
                    msgbox.showinfo('Recording', f"Recording saved to:\n{call['call'].recordingFile}")
        else:
            # Start recording
            number = call.get('number', 'unknown')
            if call['call'].startRecording(number):
                if rest_api:
                    rest_api.send_event(self, "recording_started", number=number)
                if self._recOnImg:
                    self.recordBtn.config(image=self._recOnImg)
                else:
                    self.recordBtn.config(bg='red', fg='white')
            else:
                if not silent:
                    msgbox.showerror('Recording', 'Failed to start recording')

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

    def updateWindowMenu(self):
        """Called by chat when window list changes (no-op for now)."""
        pass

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
                pass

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
                pass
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
                    pass
            self._embedded_sdl_hwnds = embedded
        except Exception:
            pass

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
            pass
        try:
            if top is not None:
                if destroy:
                    try:
                        top.withdraw()
                    except Exception:
                        pass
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
                                pass
                            try:
                                t.destroy()
                            except Exception:
                                pass
                        except Exception:
                            pass
                    self.after(400, lambda t=top: _do_destroy(t))
                else:
                    top.withdraw()
        except Exception:
            pass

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
                pass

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
                    pass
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
                pass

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
                                pass
                        data['placeholder_label'] = None
                        data['placeholder_img'] = None
                        break
            except Exception:
                pass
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
                pass
        ok = self._embed_sdl_window_into_frame(frame, hwnd=use_hwnd, force_size=force_size)
        if ok:
            return
        delay = min(50 * (2 ** attempt), 800)
        try:
            self.after(delay, lambda f=frame, h=hwnd, gh=get_hwnd, s=force_size, a=attempt + 1: self._schedule_embed_sdl_window_into_frame(f, hwnd=h, get_hwnd=gh, force_size=s, attempt=a, max_attempts=max_attempts))
        except Exception:
            pass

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
            pass
        # Если re-INVITE в текущем состоянии невозможен — просто выходим.
        if not _call_allows_reinvite(pj_call):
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
                pass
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
        if not _call_allows_reinvite(pj_call):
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
                pass
        except Exception as e:
            msgbox.showerror('Video', str(e))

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
                pass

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
            pass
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

    def _onChangeDial(self, ev=None):
        if not self.c.get():
            if self.dial['bg'] != 'red':
                self.rdel.config(image=self.redial)
                self.rdButt = True
        else:
            self.rdel.config(image=self.back)
            self.rdButt = False

    def changePlayMute(self, ev=None):
        call=self._changeAccLine(getActiveCall=True)
        if call:
            if not call['txMute']:
                self.play.config(image=self.playOffImg)
                call['txMute'] = True
                call['call'].media.adjustTxLevel(0)
            else:
                self.play.config(image=self.playOnImg)
                call['txMute'] = False
                self.changeVolumePlay()

    def changeCaptureMute(self, ev=None):
        call=self._changeAccLine(getActiveCall=True)
        if call:
            if not call['rxMute']:
                self.capture.config(image=self.captureOffImg)
                call['rxMute'] = True
                call['call'].media.adjustRxLevel(0)
            else:
                self.capture.config(image=self.captureOnImg)
                call['rxMute'] = False
                self.changeVolumeCapture()

    def changeVolumePlay(self, ev=None):
        call = self._changeAccLine(getActiveCall=True)
        if call:
            if call['txMute'] and self.sliderPlay.get():
                self.play.config(image=self.playOnImg)
                call['txMute'] = False
            if self.sliderPlay.get() == 0:
                self.play.config(image=self.playOffImg)
                call['txMute'] = True
            try:
                call['call'].media.adjustTxLevel(round(self.sliderPlay.get()/100, 1))
                call['txVolume'] = self.sliderPlay.get()
            except Exception as e:
                call['call'].media.adjustTxLevel(100)
                self.sliderPlay.set(100)
                self.play.config(image=self.playOnImg)
                call['txMute'] = False

    def changeVolumeCapture(self, ev=None):
        call = self._changeAccLine(getActiveCall=True)
        if call:
            if call['rxMute'] and self.sliderCapture.get():
                self.capture.config(image=self.captureOnImg)
                call['rxMute'] = False
            if self.sliderCapture.get() == 0:
                self.capture.config(image=self.captureOffImg)
                call['rxMute'] = True
            try:
                call['call'].media.adjustRxLevel(round(self.sliderCapture.get()/100, 1))
                call['rxVolume'] = self.sliderCapture.get()
            except Exception as e:
                call['call'].media.adjustRxLevel(100)
                self.sliderCapture.set(100)
                self.capture.config(image=self.captureOnImg)
                call['rxMute'] = False

    def _onAnswerIncoming(self, ev=None):
        """F1: accept incoming call if dialog is shown."""
        if self.incomingNeed and len(self.incomingNeed) > 0:
            d = self.incomingNeed[0].get('dialog')
            if d and hasattr(d, 'onOk'):
                try:
                    d.onOk()
                except Exception:
                    pass

    def _onToggleMic(self, ev=None):
        """F2: toggle microphone (tx mute) for active call."""
        self.changePlayMute()

    def hangupCall(self, ev=None):
        if self.tab_control.index(self.tab_control.select()) == 0:
            if self.dial['bg'] == 'red':
                self.press(self.dial['text'], self.dial)

    def makeCall(self, ev=None, forced=False, with_video=False):
        if self.c.get() and (self.tab_control.index(self.tab_control.select()) == 0 or forced):
            raw = self.c.get()
            sip_number, dtmf_after_connect = parse_number_and_dtmf(raw)
            self.c.set("")
            if not sip_number:
                return
            acc = self._getSelectedAccount()
            if not acc:
                msgbox.showinfo(self.title(), 'Select an account first')
                return
            self._lastSelectedAccountName = (acc.cfg.name or '').strip()
            acc.onOutgoingCall(sip_number, dtmf_after_connect=dtmf_after_connect, with_video=with_video)
            self.rdel.config(image=self.transfer)
            self.clean.config(image=self.holdImg)

    def _selectAccount(self, acc_name):
        """Выбрать аккаунт в дереве по имени (после завершения звонка — вернуться на последний активный)."""
        name = (acc_name or '').strip()
        if name:
            acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == name), None)
            if acc_obj and self.tv.exists(str(acc_obj.randId)):
                self.tv.selection_set((str(acc_obj.randId),))
                self._changeAccLine(force=True)
                return
        roots = self.tv.get_children('')
        if roots:
            self.tv.selection_set(roots[0])
            self._changeAccLine(force=True)

    def selectCallLine(self, acc_name, call_id):
        """Сделать активной линию звонка в списке (аккаунт acc_name, call_id)."""
        try:
            acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == (acc_name or '').strip()), None)
            if not acc_obj:
                return
            acc_iid = str(acc_obj.randId)
            if not self.tv.exists(acc_iid):
                return
            self.tv.item(acc_iid, open=True)
            line_text = str(acc_name) + '^' + str(call_id)
            for line in self.tv.get_children(acc_iid):
                if self.tv.item(line, 'text') == line_text:
                    self.tv.selection_set((line,))
                    self.tv.see(line)
                    self.tv.focus_set()
                    self.activeNow = line_text
                    self._changeAccLine(force=True)
                    self.aanswBtn.state(["disabled"])
                    return
        except Exception:
            pass

    def _deleteCallLine(self, keyAcc, call_id=None, caller_id=None):
        """Удалить линию: по (keyAcc, call_id) если call_id валиден; при DISCONNECTED call_id=0 — по (keyAcc, caller_id), ищем линию где values = (In/Out, caller_id)."""
        def clear_selection_if_needed(deleted_iid):
            if self.activeNow == deleted_iid:
                self.activeNow = ""
                # Вернуть фокус на последний активный аккаунт, иначе keyAcc, иначе первый в дереве
                target_name = (getattr(self, '_lastSelectedAccountName', '') or '').strip()
                if not target_name:
                    target_name = (str(keyAcc) or '').strip()
                chosen = False
                if target_name:
                    acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == target_name), None)
                    if acc_obj and self.tv.exists(str(acc_obj.randId)):
                        self.tv.selection_set((str(acc_obj.randId),))
                        chosen = True
                if not chosen:
                    roots = self.tv.get_children('')
                    if roots:
                        self.tv.selection_set(roots[0])
                self._changeAccLine(force=True)

        try:
            key_acc = (str(keyAcc) or '').strip()
            if not key_acc:
                return False
            # 1) По call_id (iid = acc^call_id), если есть и не 0
            if call_id is not None and call_id != 0:
                line_iid = str(key_acc) + '^' + str(call_id)
                if self.tv.exists(line_iid):
                    self.tv.delete(line_iid)
                    clear_selection_if_needed(line_iid)
                    return True
                for acc_iid in self.tv.get_children(''):
                    if (self.tv.item(acc_iid, 'text') or '').strip() != key_acc:
                        continue
                    for line in list(self.tv.get_children(acc_iid)):
                        if str(line) == line_iid or (self.tv.item(line, 'text') or '') == line_iid:
                            self.tv.delete(line)
                            clear_selection_if_needed(line)
                            return True
                        parts = (str(line) if '^' in str(line) else (self.tv.item(line, 'text') or '')).split('^', 1)
                        if len(parts) == 2 and (parts[0] or '').strip() == key_acc:
                            rid = parts[1]
                            if rid == str(call_id) or (str(rid).isdigit() and str(call_id).isdigit() and int(rid) == int(call_id)):
                                self.tv.delete(line)
                                clear_selection_if_needed(line)
                                return True
                    break
            # 2) По caller_id (при call_id=0 в DISCONNECTED): ищем линию с номером caller_id под аккаунтом key_acc
            if caller_id is not None and caller_id is not False and str(caller_id).strip():
                caller_str = str(caller_id).strip()
                acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == key_acc), None)
                if acc_obj:
                    acc_iid = str(acc_obj.randId)
                    if self.tv.exists(acc_iid):
                        for line in list(self.tv.get_children(acc_iid)):
                            vals = self.tv.item(line, 'values')
                            if isinstance(vals, (list, tuple)) and len(vals) >= 2 and str(vals[1]).strip() == caller_str:
                                self.tv.delete(line)
                                clear_selection_if_needed(line)
                                return True
            return False
        except Exception:
            return False

    def _restoreAccountSelectionAfterCallEnd(self, keyAcc):
        """После завершения звонка: сбросить activeNow если он указывал на этот аккаунт, выбрать последний активный или первый."""
        key_a = (str(keyAcc) or '').strip()
        if not key_a:
            return
        if getattr(self, 'activeNow', '') and (self.activeNow == key_a or self.activeNow.startswith(key_a + '^')):
            self.activeNow = ""
        target_name = (getattr(self, '_lastSelectedAccountName', '') or '').strip() or key_a
        acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == target_name), None)
        if acc_obj and self.tv.exists(str(acc_obj.randId)):
            self.tv.selection_set((str(acc_obj.randId),))
        else:
            roots = self.tv.get_children('')
            if roots:
                self.tv.selection_set(roots[0])
        self._changeAccLine(force=True)

    def _removeCallLineUi(self, keyAcc, call_id, reason='', caller_id=None):
        """Удалить линию: по call_id (iid=acc^call_id) или при call_id=0 по caller_id (номер в values)."""
        self._deleteCallLine(keyAcc, call_id=call_id, caller_id=caller_id)
        self._restoreAccountSelectionAfterCallEnd(keyAcc)
        if reason and '200' not in reason:
            self.stscall["text"] = "Reason: " + reason
        else:
            self.stscall["text"] = ""

    def addRingingLine(self, acc_name, call_id, number):
        """Добавить линию входящего в список при игноре (крестик): по клику откроется окно приёма."""
        try:
            acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == (acc_name or '').strip()), None)
            if not acc_obj:
                return
            acc_iid = str(acc_obj.randId)
            if not self.tv.exists(acc_iid):
                return
            self.tv.item(acc_iid, open=True)
            line_text = (str(acc_name) or '').strip() + '^' + str(call_id)
            if self.tv.exists(line_text):
                log.debug_print("[ADD RINGING] line already exists iid=%r" % line_text)
                return
            self.tv.insert(acc_iid, 'end', iid=line_text, text=line_text, values=('In', number), open=True)
            log.debug_print("[ADD RINGING] ADDED LINE iid=%r under acc_iid=%r" % (line_text, acc_iid))
        except Exception as e:
            log.debug_print("[ADD RINGING] Exception: %r" % e)

    def addCallLineAndSelect(self, acc_name, call_id, number):
        """После ответа: если линия уже есть (добавлена при игноре) — только выделить; иначе добавить и выделить (без дубля)."""
        try:
            acc_obj = next((a for a in self.accList if (a.cfg.name or '').strip() == (acc_name or '').strip()), None)
            if not acc_obj:
                return
            acc_iid = str(acc_obj.randId)
            if not self.tv.exists(acc_iid):
                return
            self.tv.item(acc_iid, open=True)
            line_text = str(acc_name) + '^' + str(call_id)
            if self.tv.exists(line_text):
                self.tv.selection_set((line_text,))
                self.tv.see(line_text)
                self.tv.focus_set()
                self.activeNow = line_text
                self._changeAccLine(force=True)
                self.aanswBtn.state(["disabled"])
                return
            self.tv.insert(acc_iid, 'end', iid=line_text, text=line_text, values=('In', number), open=True)
            self.tv.selection_set((line_text,))
            self.tv.see(line_text)
            self.tv.focus_set()
            self.activeNow = line_text
            self._changeAccLine(force=True)
            self.aanswBtn.state(["disabled"])
        except Exception:
            pass

    def _changeAccLine(self, ev=None, getActiveCall=False, force=False):
        try:
            sel_iid = self.tv.selection()[0]
            selected = self.tv.item(sel_iid, 'text') or ''
        except Exception:
            return False
        # Если text пустой (при show='') — линия может быть дочерним узлом; попробовать по parent + incomingNeed
        if not selected and sel_iid:
            try:
                parent_iid = self.tv.parent(sel_iid)
                if parent_iid and getattr(self, 'incomingNeed', None):
                    acc_obj = next((a for a in self.accList if str(a.randId) == str(parent_iid)), None)
                    if acc_obj:
                        for inc in self.incomingNeed:
                            if inc.get('dialog') is None and getattr(inc.get('call'), 'acc', None) == acc_obj:
                                if inc.get('call') and acc_obj.cfg.name in self.activeCalls:
                                    for cid, ent in self.activeCalls[acc_obj.cfg.name].items():
                                        if ent.get('call') == inc.get('call') and ent.get('state') == 'Ringing':
                                            selected = str(acc_obj.cfg.name) + '^' + str(cid)
                                            break
                                break
            except Exception:
                pass
        nochange = False
        if self.activeNow != selected or force:
            if self.activeNow and "^" in self.activeNow:
                call_parts = self.activeNow.split("^")
                if len(call_parts) == 2 and call_parts[0] in self.activeCalls and int(call_parts[1]) in self.activeCalls[call_parts[0]]:
                    call = self.activeCalls[call_parts[0]][int(call_parts[1])]
                    # Сохраняем уровни и иконки (mute) уходящего звонка для последующего восстановления
                    call['txVolume'] = self.sliderPlay.get()
                    call['rxVolume'] = self.sliderCapture.get()
                    # txMute/rxMute уже обновляются в changePlayMute/changeCaptureMute и при движении слайдера — не перезаписываем
                    # Не ставить на HOLD только в режиме конференции (явно включён Conf и 2+ звонка на аккаунте)
                    acc_name_prev = call_parts[0]
                    in_conf_mode = bool(
                        getattr(self, '_conf_accounts', None) and acc_name_prev in self._conf_accounts
                        and len(self.activeCalls.get(acc_name_prev, {})) >= 2
                    )
                    if not in_conf_mode and _call_allows_reinvite(call['call']):
                        try:
                            call['call'].setHold(pj.CallOpParam(True))
                            call['state'] = 'OnHold'
                            if getattr(call['call'], 'onhold', None) is not None:
                                call['call'].onhold = True
                        except Exception:
                            # Сервер может не поддерживать HOLD — не помечаем звонок как on hold, не повторяем
                            nochange = True
            if "^" in selected:
                call_parts = selected.split("^")
                if len(call_parts) != 2 or call_parts[0] not in self.activeCalls:
                    return False
                acc_calls = self.activeCalls[call_parts[0]]
                key_raw = call_parts[1]
                call = acc_calls.get(int(key_raw)) if key_raw.isdigit() else acc_calls.get(key_raw)
                if not call and key_raw.isdigit():
                    call = acc_calls.get(key_raw)
                if not call:
                    return False
                # Входящий в состоянии Ringing: по клику — убрать линию (по которой кликнули) и открыть окно приёма
                if call.get('state') == 'Ringing' and getattr(self, 'incomingNeed', None):
                    for i, inc in enumerate(self.incomingNeed):
                        if inc.get('call') == call['call'] and inc.get('dialog') is None:
                            if i != 0:
                                self.incomingNeed[0], self.incomingNeed[i] = self.incomingNeed[i], self.incomingNeed[0]
                            key_acc, key_id = call_parts[0], call_parts[1]
                            try:
                                parent_iid = self.tv.parent(sel_iid)
                                if parent_iid:
                                    self.tv.delete(sel_iid)
                                    if self.activeNow == selected:
                                        self.activeNow = ""
                                    acc_obj = next((a for a in self.accList if str(a.randId) == str(parent_iid)), None)
                                    if acc_obj:
                                        self.tv.selection_set((str(acc_obj.randId),))
                                        self._changeAccLine(force=True)
                            except Exception:
                                self._deleteCallLine(key_acc, int(key_id) if key_id.isdigit() else key_id)
                            account.DialogInCall(call['call'].acc)
                            return True
                if call['state'] == 'OnHold' or getattr(call['call'], 'onhold', False):
                    # Unhold только при реальной смене линии (не при force=True refresh), и только если звонок в CONFIRMED
                    if selected != self.activeNow and _call_allows_reinvite(call['call']):
                        try:
                            call_prm = pj.CallOpParam(True)
                            call_prm.opt.flag = pj.PJSUA_CALL_UNHOLD
                            call['call'].reinvite(call_prm)
                            call['state'] = 'Active'
                            if getattr(call['call'], 'onhold', None) is not None:
                                call['call'].onhold = False
                        except Exception:
                            nochange = True
                # Восстанавливаем уровни и иконки динамика/микрофона для выбранного звонка
                tx = call.get('txVolume', 100)
                rx = call.get('rxVolume', 100)
                tx_mute = bool(call.get('txMute', False))
                rx_mute = bool(call.get('rxMute', False))
                self.sliderPlay.set(tx)
                self.play.config(image=self.playOffImg if tx_mute else self.playOnImg)
                self.sliderCapture.set(rx)
                self.capture.config(image=self.captureOffImg if rx_mute else self.captureOnImg)

                def _apply_restored_levels():
                    try:
                        c = call.get('call')
                        if not c or not getattr(c, 'media', None):
                            return
                        # как в changePlayMute/changeCaptureMute: 0 для mute
                        c.media.adjustTxLevel(0 if tx_mute else round(tx / 100.0, 1))
                        c.media.adjustRxLevel(0 if rx_mute else round(rx / 100.0, 1))
                    except Exception:
                        pass

                _apply_restored_levels()
                # после unhold медиа поднимается с задержкой — повторно применяем уровни
                self.after(250, _apply_restored_levels)
                self.dial['bg'] = 'red'
                acc_name = call_parts[0] if len(call_parts) == 2 else (call['call'].acc.cfg.name if call.get('call') and call['call'].acc else None)
                # "Hangup all" только в режиме конференции (явно включён Conf и 2+ звонка)
                in_conf_mode = bool(getattr(self, '_conf_accounts', None) and acc_name and acc_name in self._conf_accounts and len(self.activeCalls.get(acc_name, {})) >= 2)
                if in_conf_mode:
                    self.dial["text"] = "Hangup all"
                else:
                    self.dial["text"] = "Hangup"
                self.rdel.config(image=self.transfer)
                self.clean.config(image=self.holdImg)
                # Кнопка слева теперь Conf, её не блокируем; AutoAnswer по-прежнему недоступен во время звонка
                self.aanswBtn.state(["disabled"])
                if hasattr(self.recordBtn, 'state'):
                    self.recordBtn.state(["!disabled"])
                else:
                    self.recordBtn.config(state='normal')
                    if call['call'].acc:
                        # Во время активного звонка кнопка играет роль Conf, но иконку DND оставляем как индикатор режима DND аккаунта
                        if call['call'].acc.cfg.dnd:
                            self.dndBtn.config(image=self.dndOnImg)
                        else:
                            self.dndBtn.config(image=self.dndOffImg)
                    if call['call'].acc.cfg.autoAnswer:
                        self.aanswBtn.config(image=self.aanswOnImg)
                    else:
                        self.aanswBtn.config(image=self.aanswOffImg)
            else:
                self.dial['bg'] = 'green'
                self.dial["text"] = "Dial"
                self.pbPlay['value'] = 0
                self.pbCapture['value'] = 0
                self.sliderPlay.set(100)
                self.play.config(image=self.playOnImg)
                self.sliderCapture.set(100)
                self.capture.config(image=self.captureOnImg)
                self.clean.config(image=self.cleanImg)
                self.rdel.config(image=self.redial)
                self.rdel.state(["!disabled"])
                self.dndBtn.state(["!disabled"])
                self.aanswBtn.state(["!disabled"])
                if hasattr(self.recordBtn, 'state'):
                    self.recordBtn.state(["disabled"])
                else:
                    self.recordBtn.config(state='disabled')
                acc = self._getSelectedAccount()
                if acc:
                    if acc.cfg.dnd:
                        self.dndBtn.config(image=self.dndOnImg)
                    else:
                        self.dndBtn.config(image=self.dndOffImg)
                    if acc.cfg.autoAnswer:
                        self.aanswBtn.config(image=self.aanswOnImg)
                    else:
                        self.aanswBtn.config(image=self.aanswOffImg)
            # Всегда обновлять activeNow при смене линии, иначе при ошибке setHold/reinvite будем повторять операцию в цикле
            self.activeNow = selected
        elif self.activeNow != "" and getActiveCall:
            call = self.activeNow.split("^")
            try:
                call = self.activeCalls[call[0]][int(call[1])]
            except Exception as e:
                return False
            if call['call'].isActive:
                return call
            return False
        elif self.activeNow == "":
            self.dial['bg'] = 'green'
            self.dial["text"] = "Dial"
            self.sliderPlay.set(100)
            self.pbPlay['value'] = 0
            self.pbCapture['value'] = 0
            self.play.config(image=self.playOnImg)
            self.sliderCapture.set(100)
            self.capture.config(image=self.captureOnImg)
            self.clean.config(image=self.cleanImg)
            self.rdel.config(image=self.redial)
            self.rdel.state(["!disabled"])
            if hasattr(self.recordBtn, 'state'):
                self.recordBtn.state(["disabled"])
            else:
                self.recordBtn.config(state='disabled')
        # В конце всегда обновляем иконку DND/Conf в зависимости от режима
        self._updateConfButtonIcon()

    def dbug(self):
        log.debug_print("")

    def watchLevel(self):
        #print("WatchLVL")
        if self.incomingNeed:
            call = self.incomingNeed[0]
            if call['call'].incomingRing:
                player = pj.AudioMediaPlayer()
                if call['call'].acc.cfg.ringtone:
                    if os.path.exists(call['call'].acc.cfg.ringtone):
                        player.createPlayer(call['call'].acc.cfg.ringtone)
                    else:
                        player.createPlayer("ring.wav")
                else:
                    player.createPlayer("ring.wav")
                adev = pj.ExtraAudioDevice(0, 0)
                if self.appConfig.dring.id != -2:
                    adev = pj.ExtraAudioDevice(self.appConfig.dring.id, 0)
                adev.open()
                player.startTransmit(adev)
                call['call'].incomingRingExtra = adev
                call['call'].playerIncoming = player
                call['call'].incomingRing = False
                call['call'].incomingDialog = None
            else:
                if call['call']:
                    if not call['call'].isActive():
                        call = self.incomingNeed.pop(0)
                        # Сразу берём аккаунт и id из call — по ним убираем строку (activeCalls мог уже очистить watcher)
                        try:
                            c = call.get('call')
                            acc = getattr(c, 'acc', None)
                            key_acc = (getattr(getattr(acc, 'cfg', None), 'name', None) or '').strip() if acc else ''
                            key_id = c.getId() if c else None
                        except Exception:
                            key_acc, key_id = '', None
                        number = call.get('number') or (call.get('dialog') and getattr(call['dialog'], 'number', '')) or ''
                        timestart = call.get('timestart') or (call.get('dialog') and getattr(call['dialog'], 'timestart', 0)) or 0
                        if self.minimized:
                            self._notify_tray("Missed call", "From " + number)
                        if rest_api:
                            rest_api.send_event(self, "incoming_missed", number=number)
                        dlg = call.get('dialog')
                        if dlg:
                            try:
                                dlg.destroy()
                            except tk.TclError:
                                pass
                        with self._calls_db_lock:
                            with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                                dbcalls.insert(
                                    {'type': "Incoming", 'timestart': timestart, 'calltime': 0,
                                     'Reason': call['call'].lastReason, 'number': number})
                        try:
                            call['call'].incomingRingExtra = None
                            call['call'].playerIncoming = None
                        except Exception as e:
                            pass
                        if key_acc:
                            self.activeCalls.get(key_acc, {}).pop(key_id, None)
                            if not self.activeCalls.get(key_acc):
                                self.activeCalls.pop(key_acc, None)
                        if key_acc and key_id is not None:
                            reason = getattr(call['call'], 'lastReason', '') or ''
                            self._removeCallLineUi(key_acc, key_id, reason)

        call = self._changeAccLine(getActiveCall = True)
        # Only touch call media when call is really active (isActive()); avoids PJ_EINVAL after hangup
        if call and call['call'].active and not call['call'].onhold and call['call'].isActive():
            if getattr(call['call'], 'media', None):
                try:
                    self.pbPlay['value'] = call['call'].media.getTxLevel() * 2.5
                    self.pbCapture['value'] = call['call'].media.getRxLevel() * 2.5
                except Exception:
                    pass
            # Record button: enable (active call) and show red when recording or auto-record is on
            if hasattr(self.recordBtn, 'state'):
                self.recordBtn.state(["!disabled"])
            else:
                self.recordBtn.config(state='normal')
            rec_active = call['call'].recording or getattr(call['call'].acc.cfg, 'autoRecord', False)
            if getattr(self, '_recOnImg', None):
                if rec_active:
                    self.recordBtn.config(image=self._recOnImg)
                elif getattr(self, '_recOffImg', None):
                    self.recordBtn.config(image=self._recOffImg)
            else:
                # Text button fallback
                if rec_active:
                    self.recordBtn.config(bg='red', fg='white')
                else:
                    self.recordBtn.config(bg='SystemButtonFace', fg='black')
            #print(self.ep.srtpCryptoEnum())
        else:
            # No active call: disable record button and show inactive
            if getattr(self, '_recOffImg', None):
                self.recordBtn.config(image=self._recOffImg)
            else:
                self.recordBtn.config(bg='SystemButtonFace', fg='black')
            if hasattr(self.recordBtn, 'state'):
                self.recordBtn.state(["disabled"])
            else:
                self.recordBtn.config(state='disabled')
        if "Reason: " in self.stscall["text"]:
            if self.lastReasonTime < 50:
                self.stscall["fg"] = "red"
                self.lastReasonTime = self.lastReasonTime + 1
            else:
                self.stscall["fg"] = "black"
                self.stscall["text"] = ""
                self.lastReasonTime = 0

        self._schedule_pending_dtmf()

    def _schedule_pending_dtmf(self):
        """Для исходящих с pending_dtmf: отправить DTMF только после answer (абонент ответил, CONFIRMED)."""
        if not getattr(self, 'activeCalls', None):
            return
        for keyAcc, accs in list(self.activeCalls.items()):
            for key, call in list(accs.items()):
                seq = call.get('pending_dtmf')
                if not seq or not call.get('call'):
                    continue
                try:
                    if not call['call'].isActive():
                        continue
                    if not getattr(call['call'], 'connected', False):
                        continue
                except Exception:
                    continue
                # Абонент ответил (connected) — планируем отправку (пауза перед каждой группой, затем цифры)
                call['pending_dtmf'] = None
                acc = call['call'].acc
                delay = 0
                for pause_ms, digits in seq:
                    delay += pause_ms
                    d = (digits or '').strip()
                    if d:
                        self.after(delay, lambda c=call, dig=d, a=acc: self._sendDtmfForCall(c['call'], dig, a))
                break
            else:
                continue
            break

    def press(self, value, el=None):
        if self.tab_control.index(self.tab_control.select()) == 0:
            if (value == "R" or value == "RDEL") and self.dial['bg'] != 'red':
                self.c.set(self.c.get()[:-1])
                if not self.c.get():
                    self.rdel.config(image=self.redial)
                    if value == "RDEL":
                        return True
                    if self.rdButt:
                        self.c.current(0)
                        if self.c.get():
                            self.press("Dial", self.dial)
                    self.rdButt = True

            elif value == "C" and self.dial['bg'] != 'red':
                self.c.set("")
                self.rdel.config(image=self.redial)
                self.rdButt = True
            elif el and el['bg'] != 'red':
                if not self.c.get():
                    return
                self.makeCall()
                el['bg'] = 'red'
                self.dial["text"] = "Hangup"
                self.rdel.config(image=self.transfer)
                self.rdButt = False
                self.clean.config(image=self.holdImg)
            else:
                actacc = self.activeNow
                if actacc and self.dial['bg'] == 'red':
                    call = self.activeNow.split("^")
                    if len(call) == 2 and call[0] in self.activeCalls and int(call[1]) in self.activeCalls[call[0]]:
                        call = self.activeCalls[call[0]][int(call[1])]
                        if el and el['bg'] != 'green':
                            selected = self.tv.item(self.tv.selection()[0], 'text')
                            call_parts = selected.split("^")
                            if len(call_parts) == 2 and call_parts[0] in self.activeCalls and int(call_parts[1]) in self.activeCalls[call_parts[0]]:
                                call_info = self.activeCalls[call_parts[0]][int(call_parts[1])]
                                # Если несколько звонков и текст "Hangup all" — рвём все звонки аккаунта
                                if self.dial['text'] == "Hangup all":
                                    acc_name = call_parts[0]
                                    for cid, info in list(self.activeCalls.get(acc_name, {}).items()):
                                        try:
                                            pj_call = info.get('call')
                                            if pj_call and getattr(pj_call, 'isActive', lambda: False)():
                                                pj_call.hangup(pj.CallOpParam(True))
                                        except Exception:
                                            pass
                                else:
                                    # Обычный Hangup: только текущий вызов
                                    pj_call = call_info.get('call')
                                    was_ringing = call_info.get('state') == 'Ringing'
                                    try:
                                        if pj_call:
                                            try:
                                                if getattr(pj_call, 'isActive', lambda: False)():
                                                    pj_call.hangup(pj.CallOpParam(True))
                                            except Exception:
                                                pass
                                        if was_ringing:
                                            # Входящий (Ringing): сразу убрать из incomingNeed и UI
                                            if getattr(self, 'incomingNeed', None):
                                                for i, inc in enumerate(list(self.incomingNeed)):
                                                    if inc.get('call') == pj_call:
                                                        self.incomingNeed.pop(i)
                                                        break
                                            acc_name = call_parts[0]
                                            key = int(call_parts[1])
                                            self.activeCalls.get(acc_name, {}).pop(key, None)
                                            if not self.activeCalls.get(acc_name):
                                                self.activeCalls.pop(acc_name, None)
                                            for acc_item in self.tv.get_children():
                                                if self.tv.item(acc_item, 'text') == acc_name:
                                                    for line in list(self.tv.get_children(acc_item)):
                                                        if self.tv.item(line, 'text') == f"{acc_name}^{key}":
                                                            self.tv.delete(line)
                                                            break
                                                    break
                                            if self.activeNow == f"{acc_name}^{key}":
                                                self.activeNow = ""
                                                target = (getattr(self, '_lastSelectedAccountName', '') or '').strip() or acc_name
                                                if target:
                                                    self._selectAccount(target)
                                                sel = self.tv.selection()
                                                if not sel or self.tv.parent(sel[0]):
                                                    roots = self.tv.get_children('')
                                                    if roots:
                                                        self.tv.selection_set(roots[0])
                                                self._changeAccLine(force=True)
                                    except Exception:
                                        pass
                            el['bg'] = 'green'
                            self.dial["text"] = "Dial"
                            self._updateConfButtonIcon()
                            return True
                        if value != "+" and value != "C" and value != "R":
                            if call['call'].isActive and call['call'].connected:
                                self._sendDtmfForCall(call['call'], value, acc=getattr(call['call'], 'acc', None))
                        elif value == "C":
                            if _call_allows_reinvite(call['call']):
                                try:
                                    if not getattr(call['call'], 'onhold', False):
                                        call['call'].setHold(pj.CallOpParam(True))
                                        call['state'] = 'OnHold'
                                        call['call'].onhold = True
                                        self.clean.config(image=self.unholdImg)
                                    else:
                                        call_prm = pj.CallOpParam(True)
                                        call_prm.opt.flag = pj.PJSUA_CALL_UNHOLD
                                        call['call'].reinvite(call_prm)
                                        call['state'] = 'Active'
                                        call['call'].onhold = False
                                        self.clean.config(image=self.holdImg)
                                except Exception:
                                    pass
                        elif value == "R":
                            if call['call'].isActive and call['call'].connected:
                                log.debug_print("Call Dialog")
                                account.DialogTransfer(self, call['call'])
                    return True
                if not self.in_C_focus:
                    self.c.set(self.c.get()+value)
                if self.c.get():
                    self.rdel.config(image=self.back)
                    self.rdButt = False
                else:
                    self.rdel.config(image=self.redial)
                    self.rdButt = True

    def toggle_right_frame(self):
        if self.frame_right_status:
            self.right_frame.grid_forget()
            self.frame_right_status = False
            self.ar_btn.config(text="▶")
            if not self.frame_left_status:
                self.minsize(290, 350)
            else:
                self.minsize(430, 350)
        else:
            self.frame_right_status = True
            self.right_frame.grid(row=0, column=3, sticky='new')
            self.ar_btn.config(text="◀")
            if not self.frame_left_status:
                self.minsize(350, 350)
            else:
                self.minsize(510, 350)

    def toggle_left_frame(self):
        if self.frame_left_status:
            self.left_frame.grid_forget()
            self.frame_left_status = False
            self.al_btn.config(text="◀")
            if not self.frame_right_status:
                self.minsize(290, 350)
            else:
                self.minsize(350, 350)
        else:
            self.frame_left_status = True
            self.left_frame.grid(row=0, column=1, sticky='nsew')
            self.al_btn.config(text="▶")
            if not self.frame_right_status:
                log.debug_print("Right not Opened")
                self.minsize(430, 350)
            else:
                self.minsize(510, 350)

    def _sendDtmfForCall(self, pj_call, digits, acc=None):
        """Отправить DTMF в звонок: auto (RFC2833 затем SIP INFO), inband (своя генерация), rfc2833, sip_info."""
        digits = str(digits).strip()
        if not digits:
            return
        try:
            if not (getattr(pj_call, 'isActive', False) and getattr(pj_call, 'connected', False)):
                return
        except Exception:
            return
        acc = acc or getattr(pj_call, 'acc', None)
        if not acc:
            return
        m = getattr(acc.cfg, 'dtmfMethod', 'auto') or 'auto'
        ep = getattr(endpoint, 'Endpoint', None) and getattr(endpoint.Endpoint, 'instance', None)
        try:
            if m == 'inband' and dtmf_inband:
                dtmf_inband.send_inband_dtmf_async(self, pj_call, digits, endpoint=ep)
                if rest_api:
                    rest_api.send_event(self, "dtmf_sent", account=acc.cfg.name, digits=digits)
                return
            dtmf = pj.CallSendDtmfParam()
            dtmf.digits = digits
            if m == 'auto':
                try:
                    dtmf.method = pj.PJSUA_DTMF_METHOD_RFC2833
                    pj_call.sendDtmf(dtmf)
                except pj.Error:
                    dtmf.method = pj.PJSUA_DTMF_METHOD_SIP_INFO
                    pj_call.sendDtmf(dtmf)
            else:
                if m == 'sip_info':
                    dtmf.method = pj.PJSUA_DTMF_METHOD_SIP_INFO
                elif m == 'inband':
                    dtmf.method = getattr(pj, 'PJSUA_DTMF_METHOD_INBAND', 2)
                else:
                    dtmf.method = pj.PJSUA_DTMF_METHOD_RFC2833
                pj_call.sendDtmf(dtmf)
            if dtmf_inband and ep:
                dtmf_inband.play_local_dtmf_async(self, ep, digits)
            if rest_api:
                rest_api.send_event(self, "dtmf_sent", account=acc.cfg.name, digits=digits)
        except pj.Error:
            pass  # сессия уже завершена или звонок недоступен

    def _getActiveCall(self):
        """Return current active call dict (from activeNow) or None. Call from main thread."""
        if not getattr(self, 'activeNow', None) or not getattr(self, 'activeCalls', None):
            return None
        try:
            parts = self.activeNow.split("^")
            if len(parts) != 2:
                return None
            call = self.activeCalls[parts[0]][int(parts[1])]
            if call and call.get('call'):
                is_active = getattr(call['call'], 'isActive', None)
                if callable(is_active):
                    if is_active():
                        return call
                elif is_active:
                    return call
        except Exception:
            pass
        return None

    def _onDndOrConf(self):
        """Без активного звонка — обычный DND, при активном звонке — локальная конференция для аккаунта."""
        call = self._getActiveCall()
        if not call or not call.get('call'):
            # Нет активного звонка — ведём себя как исходный dnd()
            res = self.dnd()
            self._updateConfButtonIcon()
            return res
        # Есть активный звонок: включаем/выключаем конференцию для аккаунта
        acc_name = None
        try:
            parts = (self.activeNow or '').split('^')
            if len(parts) == 2:
                acc_name = parts[0]
        except Exception:
            acc_name = None
        if not acc_name:
            return
        # Кнопка Conf всегда «собирает» текущие звонки в конференцию (без ручного OFF).
        # Выход из конференции теперь только авто, когда звонков < 2 (см. watcherAlliveCalls).
        self._conf_accounts.add(acc_name)
        acc_calls = self.activeCalls.get(acc_name, {}) if getattr(self, 'activeCalls', None) else {}
        for cid, info in list(acc_calls.items()):
            if info.get('type') != 'Conf':
                if 'orig_type' not in info:
                    info['orig_type'] = info.get('type')
                info['type'] = 'Conf'
                for acc_item in self.tv.get_children():
                    if self.tv.item(acc_item, 'text') == acc_name:
                        for line in self.tv.get_children(acc_item):
                            if self.tv.item(line, 'text') == f"{acc_name}^{cid}":
                                vals = list(self.tv.item(line, 'values'))
                                if vals:
                                    vals[0] = 'Conf'
                                    self.tv.item(line, values=vals)
                                break
        try:
            self.apiConference(acc_name)
        except Exception:
            pass
        self._updateConfButtonIcon()

    def apiGetStatus(self):
        """Return status dict for REST API (call from main thread)."""
        accs = []
        for acc in self.accList:
            reg = 'unknown'
            try:
                if acc.isValid():
                    ai = acc.getInfo()
                    reg = 'registered' if getattr(ai, 'regIsActive', False) else 'unregistered'
            except Exception:
                pass
            accs.append({
                'name': acc.cfg.name,
                'uri': getattr(acc.cfg, 'idUri', ''),
                'dnd': getattr(acc.cfg, 'dnd', False),
                'auto_answer': getattr(acc.cfg, 'autoAnswer', False),
                'registration': reg
            })
        calls = []
        for keyAcc, accs_calls in list(getattr(self, 'activeCalls', {}).items()):
            for key, c in list(accs_calls.items()):
                try:
                    calls.append({
                        'account': keyAcc, 'call_id': key,
                        'number': c.get('number', ''), 'state': c.get('state', ''),
                        'recording': getattr(c.get('call'), 'recording', False)
                    })
                except Exception:
                    pass
        incoming = []
        if getattr(self, 'incomingNeed', None):
            for inc in self.incomingNeed:
                try:
                    n = inc.get('dialog') and getattr(inc['dialog'], 'number', '') or ''
                    incoming.append({'number': n})
                except Exception:
                    pass
        dial_state = 'idle'
        if getattr(self, 'dial', None) and self.dial['bg'] == 'red':
            dial_state = 'in_call'
        selected_acc = None
        try:
            cur = self._getSelectedAccount()
            if cur:
                selected_acc = cur.cfg.name
        except Exception:
            pass
        mute_mic = False
        mute_speaker = False
        call = self._getActiveCall()
        if call:
            mute_mic = bool(call.get('rxMute', False))   # mic = capture (rx)
            mute_speaker = bool(call.get('txMute', False))  # speaker = play (tx)
        return {
            'accounts': accs, 'calls': calls, 'incoming': incoming, 'dial_state': dial_state,
            'selected_account': selected_acc, 'mute': mute_mic, 'mute_mic': mute_mic, 'mute_speaker': mute_speaker
        }

    def apiMakeCall(self, account_name, number):
        """Select account and make call (call from main thread)."""
        try:
            for acc_item in self.tv.get_children(''):
                if self.tv.item(acc_item, 'text') == account_name:
                    self.tv.selection_set(acc_item)
                    self._changeAccLine(force=True)
                    break
            self.c.set(number)
            self.makeCall(forced=True)
            return True
        except Exception:
            return False

    def apiHangup(self):
        try:
            self.hangupCall()
            return True
        except Exception:
            return False

    def apiAnswer(self):
        try:
            if self.incomingNeed and len(self.incomingNeed) > 0:
                d = self.incomingNeed[0].get('dialog')
                if d and hasattr(d, 'onOk'):
                    d.onOk()
                    return True
            return False
        except Exception:
            return False

    def apiToggleMute(self):
        try:
            self.changeCaptureMute()  # mic = capture (rx)
            return True
        except Exception:
            return False

    def apiSetMute(self, muted):
        """Set microphone (rx/capture) mute state for current call. muted=True to mute, False to unmute. Call from main thread."""
        call = self._getActiveCall()
        if not call:
            return False
        try:
            muted = bool(muted)
            if muted and not call.get('rxMute'):
                call['rxMute'] = True
                call['call'].media.adjustRxLevel(0)
                if getattr(self, 'capture', None):
                    self.capture.config(image=self.captureOffImg)
            elif not muted and call.get('rxMute'):
                call['rxMute'] = False
                self.changeVolumeCapture()
                if getattr(self, 'capture', None):
                    self.capture.config(image=self.captureOnImg)
            return True
        except Exception:
            return False

    def apiSetSpeakerMute(self, muted):
        """Set speakers (tx/play) mute state for current call. muted=True to mute, False to unmute. Call from main thread."""
        call = self._getActiveCall()
        if not call:
            return False
        try:
            muted = bool(muted)
            if muted and not call.get('txMute'):
                call['txMute'] = True
                call['call'].media.adjustTxLevel(0)
                if getattr(self, 'play', None):
                    self.play.config(image=self.playOffImg)
            elif not muted and call.get('txMute'):
                call['txMute'] = False
                self.changeVolumePlay()
                if getattr(self, 'play', None):
                    self.play.config(image=self.playOnImg)
            return True
        except Exception:
            return False

    def apiGetSpeakerMute(self):
        """Return current speakers (tx/play) mute state. True when in call and speakers muted."""
        call = self._getActiveCall()
        if not call:
            return False
        return bool(call.get('txMute', False))

    def apiToggleRecord(self):
        try:
            self.toggleRecording(silent=True)
            return True
        except Exception:
            return False

    def apiReject(self):
        """Reject first incoming call (Decline). Call from main thread."""
        if not getattr(self, 'incomingNeed', None) or len(self.incomingNeed) == 0:
            return False
        d = self.incomingNeed[0].get('dialog')
        if d and hasattr(d, 'onCancel'):
            try:
                d.onCancel()
                return True
            except Exception:
                pass
        return False

    def apiHold(self, hold):
        """Set hold state for current call. hold=True to hold, False to unhold. Call from main thread."""
        call = self._getActiveCall()
        if not call or not _call_allows_reinvite(call['call']):
            return False
        try:
            if bool(hold):
                if not getattr(call['call'], 'onhold', False):
                    call['call'].setHold(pj.CallOpParam(True))
                    call['state'] = 'OnHold'
                    call['call'].onhold = True
                    if getattr(self, 'clean', None):
                        self.clean.config(image=self.unholdImg)
            else:
                if getattr(call['call'], 'onhold', False):
                    call_prm = pj.CallOpParam(True)
                    call_prm.opt.flag = pj.PJSUA_CALL_UNHOLD
                    call['call'].reinvite(call_prm)
                    call['state'] = 'Active'
                    call['call'].onhold = False
                    if getattr(self, 'clean', None):
                        self.clean.config(image=self.holdImg)
            return True
        except Exception:
            return False

    def _getCallAudioMedia(self, pj_call):
        """Получить AudioMedia звонка для конференции: через getInfo/getMedia (как в доке PJSIP)."""
        try:
            ci = pj_call.getInfo()
            for i in range(ci.media.size()):
                if ci.media[i].type == pj.PJMEDIA_TYPE_AUDIO and \
                        (ci.media[i].status == pj.PJSUA_CALL_MEDIA_ACTIVE or ci.media[i].status == pj.PJSUA_CALL_MEDIA_REMOTE_HOLD):
                    med = pj_call.getMedia(i)
                    if med:
                        return pj.AudioMedia.typecastFromMedia(med)
        except Exception:
            pass
        return getattr(pj_call, 'media', None)

    def _getActiveCallsForAccount(self, account_name=None):
        """Return list of pj.Call objects for active calls of given account (or current active account)."""
        if not getattr(self, 'activeCalls', None):
            return []
        acc_name = (account_name or '').strip()
        if not acc_name:
            active_now = getattr(self, 'activeNow', '') or ''
            if '^' in active_now:
                acc_name = active_now.split('^', 1)[0]
        if not acc_name:
            return []
        calls = []
        acc_calls = self.activeCalls.get(acc_name, {})
        for _cid, cinfo in list(acc_calls.items()):
            pj_call = cinfo.get('call')
            if not pj_call:
                continue
            try:
                if not pj_call.isActive():
                    continue
            except Exception:
                continue
            # Если звонок на HOLD — снимаем HOLD для конференции только когда звонок в CONFIRMED
            if _call_allows_reinvite(pj_call) and (getattr(pj_call, 'onhold', False) or cinfo.get('state') == 'OnHold'):
                try:
                    call_prm = pj.CallOpParam(True)
                    call_prm.opt.flag = pj.PJSUA_CALL_UNHOLD
                    pj_call.reinvite(call_prm)
                    cinfo['state'] = 'Active'
                    pj_call.onhold = False
                except Exception:
                    pass
            media = self._getCallAudioMedia(pj_call)
            if not media:
                continue
            calls.append(pj_call)
        return calls

    def apiConference(self, account_name=None):
        """Join all active calls of the account into a local audio conference. Call from main thread."""
        try:
            calls = self._getActiveCallsForAccount(account_name)
            if len(calls) < 2:
                return False

            # Соединяем аудио‑медиа каждого звонка со всеми остальными (двунаправленно)
            for i in range(len(calls)):
                m1 = self._getCallAudioMedia(calls[i])
                if not m1:
                    continue
                for j in range(i + 1, len(calls)):
                    m2 = self._getCallAudioMedia(calls[j])
                    if not m2 or m1 is m2:
                        continue
                    try:
                        m1.startTransmit(m2)
                    except Exception:
                        pass
                    try:
                        m2.startTransmit(m1)
                    except Exception:
                        pass
            return True
        except Exception:
            return False

    def _breakConferenceForAccount(self, account_name=None):
        """Отключить мост между звонками (используется при выходе из конференции)."""
        try:
            calls = self._getActiveCallsForAccount(account_name)
            if len(calls) < 2:
                return
            for i in range(len(calls)):
                m1 = self._getCallAudioMedia(calls[i])
                if not m1:
                    continue
                for j in range(i + 1, len(calls)):
                    m2 = self._getCallAudioMedia(calls[j])
                    if not m2 or m1 is m2:
                        continue
                    try:
                        m1.stopTransmit(m2)
                    except Exception:
                        pass
                    try:
                        m2.stopTransmit(m1)
                    except Exception:
                        pass
        except Exception:
            pass

    def _updateConfButtonIcon(self):
        """Обновить иконку левой нижней кнопки:
        - нет активного звонка → обычный DND (dndOff/dndOn)
        - есть активный звонок → всегда иконка конференции (conf.png / conf_on.png)
        """
        if not getattr(self, 'dndBtn', None):
            return
        acc = self._getSelectedAccount()
        call = self._getActiveCall()
        has_call = bool(call)
        acc_name = None
        if call and call.get('call') and getattr(call['call'], 'acc', None):
            try:
                acc_name = call['call'].acc.cfg.name
            except Exception:
                acc_name = None
        elif acc:
            acc_name = acc.cfg.name
        in_conf = bool(acc_name and getattr(self, '_conf_accounts', None) and acc_name in self._conf_accounts)

        if has_call:
            # Во время активного звонка левая кнопка всегда показывает Conf:
            # серые люди — режим ещё не включён, жёлтые — конференция активна.
            if in_conf:
                img = getattr(self, 'confOnImg', None) or getattr(self, 'confOffImg', None) or self.dndOffImg
            else:
                img = getattr(self, 'confOffImg', None) or self.dndOffImg
            self.dndBtn.config(image=img)
        else:
            # Нет активного звонка — обычный DND‑индикатор аккаунта
            if acc and getattr(acc.cfg, 'dnd', False):
                self.dndBtn.config(image=self.dndOnImg)
            else:
                self.dndBtn.config(image=self.dndOffImg)

    def _onConference(self):
        """UI handler: create local conference for current account's active calls."""
        self.apiConference(None)

    def apiSendDtmf(self, digits):
        """Send DTMF digits to current call. Call from main thread."""
        if not digits:
            return False
        call = self._getActiveCall()
        if not call:
            return False
        try:
            self._sendDtmfForCall(call['call'], digits, acc=getattr(call['call'], 'acc', None))
            return True
        except Exception:
            return False

    def apiTransfer(self, number):
        """Blind transfer current call to number. Call from main thread."""
        call = self._getActiveCall()
        if not call or not number:
            return False
        try:
            acc = call['call'].acc
            if not acc:
                return False
            added = ';transport=TLS' if getattr(acc.cfg, 'transport', '') == 'TLS' else ''
            uri = 'sip:%s@%s:%s%s' % (number.strip(), acc.cfg.regServer, acc.cfg.regPort, added)
            cparam = pj.CallOpParam(True)
            cparam.statusCode = pj.PJSIP_SC_DECLINE
            call['call'].xfer(uri, cparam)
            cparam.statusCode = pj.PJSIP_SC_OK
            call['call'].hangup(cparam)
            return True
        except Exception:
            return False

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
                    pass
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
                pass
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
            pass
        return True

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
            pass
        return True

    def apiGetDnd(self, account_name):
        acc = self._findAccountByName(account_name)
        return bool(acc and getattr(acc.cfg, 'dnd', False)) if acc else None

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
                    pass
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

    def apiGetMute(self):
        """Return current microphone (rx/capture) mute state. True when in call and mic muted."""
        call = self._getActiveCall()
        if not call:
            return False
        return bool(call.get('rxMute', False))

    def apiGetRecordStatus(self):
        """Return current recording status. Returns dict with 'recording' (bool) and optionally 'file' (str)."""
        call = self._getActiveCall()
        if not call:
            return {'recording': False}
        call_obj = call.get('call')
        if not call_obj:
            return {'recording': False}
        recording = bool(getattr(call_obj, 'recording', False))
        result = {'recording': recording}
        if recording:
            recording_file = getattr(call_obj, 'recordingFile', None)
            if recording_file:
                result['file'] = recording_file
        return result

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

    def apiRedial(self, account_name=None):
        """Redial last outgoing call number. Returns True if call was made."""
        try:
            with self._calls_db_lock:
                with TinyDB(paths.CALLS_DB_PATH) as dbcalls:
                    q = Query()
                    res = dbcalls.search(q.type == 'Outgoing')
                if not res:
                    return False
                # Get last outgoing call number
                last_call = list(reversed(res))[0]
                number = last_call.get('number', '')
                if not number:
                    return False
                # Use provided account or selected account
                if account_name:
                    acc = self._findAccountByName(account_name)
                else:
                    acc = self._getSelectedAccount()
                if not acc:
                    return False
                acc.onOutgoingCall(number)
                return True
        except Exception as e:
            log.debug_print('apiRedial error: %s' % e)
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

    def apiGetVolume(self):
        """Get current volume levels. Returns dict with 'playback' and 'capture' (0-100)."""
        call = self._getActiveCall()
        if not call:
            return {'playback': 100, 'capture': 100}
        return {
            'playback': call.get('txVolume', 100),
            'capture': call.get('rxVolume', 100)
        }

    def apiSetVolume(self, playback=None, capture=None):
        """Set volume levels. playback and capture: 0-100. Returns True on success."""
        call = self._getActiveCall()
        if not call:
            return False
        try:
            if playback is not None:
                playback = max(0, min(100, int(playback)))
                call['call'].media.adjustTxLevel(round(playback / 100, 1))
                call['txVolume'] = playback
                if playback == 0:
                    call['txMute'] = True
                else:
                    call['txMute'] = False
            if capture is not None:
                capture = max(0, min(100, int(capture)))
                call['call'].media.adjustRxLevel(round(capture / 100, 1))
                call['rxVolume'] = capture
                if capture == 0:
                    call['rxMute'] = True
                else:
                    call['rxMute'] = False
            return True
        except Exception as e:
            log.debug_print('apiSetVolume error: %s' % e)
            return False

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

    def apiSetVideo(self, enabled):
        """Enable/disable video for active call. Returns True on success."""
        call = self._getActiveCall()
        if not call:
            return False
        if enabled and not self._hasVideoDevice():
            msgbox.showinfo(self.title(), 'Video device not found')
            return False
        try:
            call_obj = call.get('call')
            if not call_obj or not getattr(call_obj, 'videoWindow', None):
                return False
            # При включении создаём/показываем наше окно и привязываем к нему pj.VideoWindow.
            # При выключении просто скрываем окно (вызов остаётся аудио).
            if enabled:
                self._attachCallVideoWindow(call_obj, show=True)
            else:
                self._detachCallVideoWindow(call_obj, destroy=False)
            return True
        except Exception as e:
            log.debug_print('apiSetVideo error: %s' % e)
            return False

    def apiGetVideo(self):
        """Get video status for active call. Returns dict with 'enabled' (bool)."""
        call = self._getActiveCall()
        if not call:
            return {'enabled': False}
        try:
            call_obj = call.get('call')
            if not call_obj or not getattr(call_obj, 'videoWindow', None):
                return {'enabled': False}
            vw = call_obj.videoWindow
            enabled = False
            if vw:
                try:
                    info = vw.getInfo()
                    enabled = bool(info.show)
                except Exception:
                    # Если getInfo() недоступен, считаем, что видео активно при наличии окна
                    enabled = True
            # Дополнительно учитываем состояние нашего Tk‑окна под видео
            if hasattr(self, '_video_windows'):
                key = self._getVideoWindowKey(call_obj)
                data = self._video_windows.get(key)
                top = data.get('toplevel') if data else None
                try:
                    if top and bool(top.winfo_exists()) and top.state() == 'withdrawn':
                        enabled = False
                except Exception:
                    pass
            return {'enabled': enabled}
        except Exception as e:
            log.debug_print('apiGetVideo error: %s' % e)
            return {'enabled': False}

    def apiGetCallInfo(self, account_name=None, call_id=None):
        """Get detailed call information. If account/call_id not provided, returns info for active call."""
        try:
            if account_name and call_id is not None:
                # Find call by account and call_id
                call = self.activeCalls.get(account_name, {}).get(int(call_id))
                if not call:
                    return None
                # Extract account from activeCalls key
                acc_name = account_name
                cid = int(call_id)
            else:
                # Get active call
                call = self._getActiveCall()
                if not call:
                    return None
                # Extract account and call_id from activeNow
                if getattr(self, 'activeNow', None):
                    parts = self.activeNow.split("^")
                    if len(parts) == 2:
                        acc_name = parts[0]
                        cid = int(parts[1])
                    else:
                        acc_name = ''
                        cid = 0
                else:
                    acc_name = ''
                    cid = 0
            call_obj = call.get('call')
            if not call_obj:
                return None
            info = {
                'account': acc_name,
                'call_id': cid,
                'number': call.get('number', ''),
                'state': call.get('state', ''),
                'codec': getattr(call_obj, 'lastCodec', ''),
                'codec_rate': getattr(call_obj, 'lastCodecRate', 0),
                'connected': getattr(call_obj, 'connected', False),
                'onhold': getattr(call_obj, 'onhold', False),
                'recording': getattr(call_obj, 'recording', False),
                'rxMute': call.get('rxMute', False),
                'txMute': call.get('txMute', False),
                'rxVolume': call.get('rxVolume', 100),
                'txVolume': call.get('txVolume', 100),
            }
            # Try to get call duration
            try:
                if call_obj.isActive():
                    ci = call_obj.getInfo()
                    if ci.connectDuration.sec > 0:
                        info['duration'] = ci.connectDuration.sec
            except Exception:
                pass
            return info
        except Exception as e:
            log.debug_print('apiGetCallInfo error: %s' % e)
            return None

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
                pass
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
                        pass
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

    def _processApiQueue(self):
        """Run commands from REST API queue (called from main thread)."""
        if not getattr(self, '_api_queue', None):
            return
        try:
            import queue
            while True:
                item = self._api_queue.get_nowait()
                fn, args, event, result_holder = item
                try:
                    result_holder['result'] = fn(*args)
                except Exception as e:
                    result_holder['error'] = str(e)
                event.set()
        except queue.Empty:
            pass
        except Exception:
            pass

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
            pass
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

    def _apply_window_options_from_file(self):
        """Load window_options.json and apply main window always-on-top."""
        try:
            opts = settings._load_window_options()
            self.always_on_top_main = opts.get('always_on_top_main', False)
            self.always_on_top_incoming = opts.get('always_on_top_incoming', False)
            self.attributes('-topmost', self.always_on_top_main)
        except Exception:
            pass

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
            pass

    def withdraWindow(self):
        if pystray:
            self.withdraw()
            image = Image.open(paths.img_path("pypjphone.ico"))
            menu = (item('Show', self.showWindow, default=True), item('Quit', self._onMenuQuit))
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

    def _onTimer(self):
        if not self.quitting:
            self.ep.libHandleEvents(10)
            if not self.quitting:
                self._processApiQueue()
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
            pass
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
                pass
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
                pass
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
            pass
        # Initialize library
        self.appConfig.epConfig.uaConfig.userAgent = "PyPjPhone-"+self.version+" (lib " + self.ep.libVersion().full+")"
        # Ensure SDP has real client IP (so server sends RTP to us, not 127.0.0.1) — fixes video when MicroSIP works on same account
        for ac in getattr(self.appConfig, 'accounts', []) or []:
            if not getattr(ac, 'enabled', True):
                continue
            cfg = getattr(ac, 'config', None)
            reg = getattr(cfg, 'regServer', '') if cfg else ''
            if reg:
                local_ip = _get_local_ip_for_sip_server(reg, 5060)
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
                        except:
                            pass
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
                print("[TV CLICK] no ^ in line_text, return")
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
            print("[TV CLICK] acc_name=%r key_str=%r call=%r state=%r" % (acc_name, key_str, bool(call), call.get('state') if call else None))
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
            pass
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


#
# main()
#
if __name__ == "__main__":
    app = PhoneMain()
    app.start()
    app.mainloop()
