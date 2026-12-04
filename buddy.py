import sys, time
if sys.version_info[0] >= 3: # Python 3
    import tkinter as tk
    from tkinter import ttk
    from tkinter import messagebox as msgbox
else:
    import Tkinter as tk
    import tkMessageBox as msgbox
    import ttk
import xml.etree.ElementTree as ET
import random
import pjsua2 as pj
import endpoint
import application
import log

# Buddy class
class Buddy(pj.Buddy):
    """
    High level Python Buddy object, derived from pjsua2's Buddy object.
    """
    def __init__(self, app):
        pj.Buddy.__init__(self)
        self.app = app
        self.randId = random.randint(1, 9999)
        self.cfg = None
        self.account = None
        self.name = ''
        self.number = ''
        self.type = ''
        self.button = None
        self.buttonBusy = False
        self.buttonRing = False

    def statusText(self):
        """Статус buddy; при невалидном id (PJ_EINVAL, напр. временный buddy из чата) — без getInfo()."""
        try:
            bi = self.getInfo()
        except Exception:
            return 'Offline'
        status = ''
        if bi.subState == pj.PJSIP_EVSUB_STATE_ACTIVE:
            if bi.presStatus.status == pj.PJSUA_BUDDY_STATUS_ONLINE:
                status = bi.presStatus.statusText
                if not status:
                    status = 'Online'
            elif bi.presStatus.status == pj.PJSUA_BUDDY_STATUS_OFFLINE:
                status = 'Offline'
            else:
                status = 'Unknown'
        return status or 'Unknown'

    def onBuddyState(self):
        self.app.updateBuddy(self)

    def buttonRinging(self,color):
        if self.buttonBusy:
            if color=='red':
                self.button['bg'] = 'green'
            else:
                self.button['bg'] = 'red'
            self.app.after(500, self.buttonRinging(self.button['bg']))


    def onBuddyEvSubState(self, prm):
        #print(pj.PJSIP_EVENT_RX_MSG)
        #print(prm.e.body.rxMsg.rdata.info)
        #print(prm.e.body.rxMsg.rdata.wholeMsg)
        #print(prm.e.body.tsxState.src.rdata.wholeMsg)
        if "xml" in prm.e.body.tsxState.src.rdata.wholeMsg:
            data="<?xml"+prm.e.body.tsxState.src.rdata.wholeMsg.split("<?xml")[1]
            #print(data)
            root = ET.fromstring(data)
            dtExten = {}
            acc = ""
            note = ""
            contact = ""
            status = ""
            busy = False
            for child in root.iter():
                log.debug_print(child.tag, child.attrib, child.text)
                if 'presence' in child.tag:
                    acc = child.attrib['entity']
                elif 'busy' in child.tag:
                    busy = True
                elif 'contact' in child.tag:
                    contact = child.text
                elif 'note' in child.tag:
                    note = child.text
                    if 'Talk' in note:
                        busy = True
                elif 'basic' in child.tag:
                    status = child.text
            if not acc in dtExten.keys():
                dtExten[acc] = {'uri': contact, 'note': note, 'status': status }
            self.buttonBusy = False
            self.buttonRing = False
            if note == 'Ready' or note == 'On the phone' or note == 'Available' or 'Talk' in note:
                if busy:
                    self.buttonBusy = True
                    self.button['bg'] = 'red'
                    self.button['fg'] = 'white'
                else:
                    self.button['bg'] = 'green'
                    self.button['fg'] = 'white'
            elif note == 'Ringing' or 'Ring' in note:
                self.buttonRing = True
                self.button['bg'] = 'orange'
                self.button['fg'] = 'white'
            elif 'Unreg' in note:
                self.button['bg'] = 'SystemButtonFace'
                self.button['fg'] = 'black'
            log.debug_print(dtExten)




class SettingDialog(tk.Toplevel):
    """
    This implements buddy settings dialog to manipulate buddy settings.
    """
    def __init__(self, parent, cfg, acc):
        tk.Toplevel.__init__(self, parent)
        self.transient(parent)
        self.parent = parent
        self.geometry("+100+100")
        self.title('Fast dial number settings')

        self.frm = ttk.Frame(self)
        self.frm.pack(expand='yes', fill='both')
        self.isOk = False
        self.cfg = cfg
        self.cfg.account = acc

        self.createWidgets()

    def doModal(self):
        if self.parent:
            self.parent.wait_window(self)
        else:
            self.wait_window(self)
        return self.isOk

    def createWidgets(self):
        # The notebook
        self.frm.rowconfigure(0, weight=1)
        self.frm.rowconfigure(1, weight=0)
        self.frm.columnconfigure(0, weight=1)
        self.frm.columnconfigure(1, weight=1)
        self.wTab = ttk.Notebook(self.frm)
        self.wTab.grid(column=0, row=0, columnspan=2, padx=5, pady=5, sticky=tk.N+tk.S+tk.W+tk.E)

        # Main buttons
        btnOk = ttk.Button(self.frm, text='Ok', command=self.onOk)
        btnOk.grid(column=0, row=1, sticky=tk.E, padx=20, pady=10)
        btnCancel = ttk.Button(self.frm, text='Cancel', command=self.onCancel)
        btnCancel.grid(column=1, row=1, sticky=tk.W, padx=20, pady=10)

        # Tabs
        self.createBasicTab()

    def createBasicTab(self):
        # Prepare the variables to set/receive values from GUI
        self.cfgName = tk.StringVar()
        self.cfgName.set(self.cfg.name)
        self.cfgNumber = tk.StringVar()
        self.cfgNumber.set(self.cfg.number)
        self.cfgType = tk.StringVar()
        self.cfgType.set(self.cfg.type)
        self.cfgUri = tk.StringVar()
        self.cfgUri.set( self.cfg.uri )
        self.cfgSubscribe = tk.IntVar()
        self.cfgSubscribe.set(self.cfg.subscribe)

        # Build the tab page
        frm = ttk.Frame(self.frm)
        frm.columnconfigure(0, weight=1)
        frm.columnconfigure(1, weight=2)
        row = 0
        ttk.Label(frm, text='For account: '+self.cfg.account.cfg.name ).grid(row=row, column=0, sticky=tk.E, pady=2)
        row += 1
        ttk.Label(frm, text='Name:').grid(row=row, column=0, sticky=tk.E, pady=2)
        name = ttk.Entry(frm, textvariable=self.cfgName, width=10)
        name.grid(row=row, column=1, sticky=tk.W+tk.E, padx=6)
        self.parent._initCPCmenu(name)
        row += 1
        ttk.Label(frm, text='Number:').grid(row=row, column=0, sticky=tk.E, pady=2)
        number = ttk.Entry(frm, textvariable=self.cfgNumber, width=11)
        number.grid(row=row, column=1, sticky=tk.W + tk.E, padx=6)
        self.parent._initCPCmenu(number)
        row += 1
        OptionList = [
            "Speed Dial",
            "Transfer",
            "BLF"
        ]
        if not self.cfgType.get():
            self.cfgType.set(OptionList[0])
        ttk.Label(frm, text='Type:').grid(row=row, column=0, sticky=tk.E, pady=2)
        opt = tk.OptionMenu(frm, self.cfgType, *OptionList)
        opt.grid(row=row, column=1, sticky=tk.W, padx=6)
        self.wTab.add(frm, text='Basic Settings')


    def onOk(self):
        # Check basic settings
        errors = ""
        addedtocall =""
        if self.cfg.account.cfg.transport == "TLS":
            addedtocall = ";transport=TLS"
        self.cfg.uri = "sip:"+self.cfgNumber.get()+"@"+self.cfg.account.cfg.regServer+":"+str(self.cfg.account.cfg.regPort)+addedtocall
        if self.cfg.uri:
            if not endpoint.validateSipUri(self.cfg.uri):
                errors += "Invalid Buddy URI: '%s'\n" % (self.cfg.uri)

        if errors:
            msgbox.showerror("Error detected:", errors)
            return

        # Basic settings
        subscr = False
        self.cfg.type = self.cfgType.get()
        if self.cfg.type=="BLF":
            subscr=True
        self.cfg.subscribe = subscr
        self.cfg.name = self.cfgName.get()
        self.cfg.number = self.cfgNumber.get()
        self.cfg.type = self.cfgType.get()
        self.isOk = True
        self.destroy()

    def onCancel(self):
        self.destroy()


if __name__ == '__main__':
    application.main()
