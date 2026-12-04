# -*- coding: utf-8 -*-
import sys
import os
import json

from accountconfig import AccountConfig
from buddyconfig import BuddyConfig
from paths import WINDOW_OPTIONS_FILE, VIDEO_OPTIONS_FILE, CONFIG_FILE, ensure_db_dir
from api_config import ApiConfig, API_CONFIG_FILE
import log


def _load_window_options():
	"""Load always-on-top and other window options from JSON. Returns dict."""
	try:
		if os.path.exists(WINDOW_OPTIONS_FILE):
			with open(WINDOW_OPTIONS_FILE, 'r', encoding='utf-8') as f:
				return json.load(f)
	except Exception:
		log.swallowed()
	return {}


def _save_window_options(opts):
	try:
		with open(WINDOW_OPTIONS_FILE, 'w', encoding='utf-8') as f:
			json.dump(opts, f, indent=2, ensure_ascii=False)
	except Exception:
		log.swallowed()


def _load_video_options():
	"""Load video options (e.g. H264 bitrate) from JSON. Returns dict."""
	try:
		if os.path.exists(VIDEO_OPTIONS_FILE):
			with open(VIDEO_OPTIONS_FILE, 'r', encoding='utf-8') as f:
				return json.load(f)
	except Exception:
		log.swallowed()
	return {}


def _save_video_options(opts):
	try:
		with open(VIDEO_OPTIONS_FILE, 'w', encoding='utf-8') as f:
			json.dump(opts, f, indent=2, ensure_ascii=False)
	except Exception:
		log.swallowed()


import tkinter as tk
from tkinter import ttk
from tkinter import messagebox as msgbox
from tkinter import filedialog as fd

import pjsua2 as pj

class AudioDeviceConfig:
	def __init__(self,name, idDev,nameDev):
		#pj.PersistentObject.__init__(self)
		self.name = name
		self.id = idDev
		self.nameDev = nameDev
	def readObject(self, node):
		child_node = node.readContainer("AD")
		self.name = child_node.readString("name")
		self.id = child_node.readInt("id")
		self.nameDev = child_node.readString("nameDev")
	def writeObject(self, node):
		child_node = node.writeNewContainer("AD")
		child_node.writeString("name", self.name)
		child_node.writeInt("id", self.id)
		child_node.writeString("nameDev", self.nameDev)

# Transport setting
class SipTransportConfig:
	def __init__(self, type, enabled):
		#pj.PersistentObject.__init__(self)
		self.type = type
		self.enabled = enabled
		self.config = pj.TransportConfig()
	def readObject(self, node):
		child_node = node.readContainer("SipTransport")
		self.type = child_node.readInt("type")
		self.enabled = child_node.readBool("enabled")
		self.config.readObject(child_node)
	def writeObject(self, node):
		child_node = node.writeNewContainer("SipTransport")
		child_node.writeInt("type", self.type)
		child_node.writeBool("enabled", self.enabled)
		self.config.writeObject(child_node)

# Account setting with buddy list
class AccConfig:
	def __init__(self):
		self.enabled = True
		self.config = AccountConfig()
		self.buddyConfigs = []
	def readObject(self, node):
		acc_node = node.readContainer("Account")
		self.enabled = acc_node.readBool("enabled")
		self.config.name = acc_node.readString("name")
		self.config.regServer = acc_node.readString("regServer")
		self.config.proxyServer = acc_node.readString("proxyServer")
		self.config.regPort = acc_node.readInt("regPort")
		self.config.transport = acc_node.readString("transport")
		self.config.pickupPref = acc_node.readString("pickupPref")
		self.config.ringtone = acc_node.readString("ringtone")
		try:
			self.config.recordingPath = acc_node.readString("recordingPath")
		except Exception:
			self.config.recordingPath = ""
		try:
			self.config.autoRecord = acc_node.readBool("autoRecord")
		except Exception:
			self.config.autoRecord = False
		try:
			self.config.dtmfMethod = acc_node.readString("dtmfMethod") or "auto"
		except Exception:
			self.config.dtmfMethod = getattr(self.config, "dtmfMethod", "auto")
		self.config.dnd = acc_node.readBool("dnd")
		self.config.autoAnswer = acc_node.readBool("autoAnswer")
		self.config.autoTransfer = acc_node.readString("autoTransfer")
		self.config.readObject(acc_node)
		buddy_node = acc_node.readArray("buddies")
		while buddy_node.hasUnread():
			buddy_cfg = BuddyConfig()
			buddy_cfg.readObject(buddy_node)
			cfgs=buddy_cfg.uri.split('^')
			if len(cfgs)==4:
				buddy_cfg.uri=cfgs[0]
				buddy_cfg.name = cfgs[1]
				buddy_cfg.number = cfgs[2]
				buddy_cfg.type = cfgs[3]
			self.buddyConfigs.append(buddy_cfg)
	def writeObject(self, node):
		acc_node = node.writeNewContainer("Account")
		acc_node.writeBool("enabled", self.enabled)
		acc_node.writeString("name",self.config.name)
		acc_node.writeString("regServer", self.config.regServer)
		acc_node.writeString("proxyServer", self.config.proxyServer)
		acc_node.writeInt("regPort", self.config.regPort)
		acc_node.writeString("transport", self.config.transport)
		acc_node.writeString("pickupPref", self.config.pickupPref)
		acc_node.writeString("ringtone", self.config.ringtone)
		acc_node.writeString("recordingPath", getattr(self.config, "recordingPath", "") or "")
		acc_node.writeBool("autoRecord", getattr(self.config, "autoRecord", False))
		acc_node.writeString("dtmfMethod", getattr(self.config, "dtmfMethod", "auto") or "auto")
		acc_node.writeBool("dnd", self.config.dnd)
		acc_node.writeBool("autoAnswer", self.config.autoAnswer)
		acc_node.writeString("autoTransfer", self.config.autoTransfer)
		self.config.writeObject(acc_node)
		buddy_node = acc_node.writeNewArray("buddies")
		for buddy in self.buddyConfigs:
			if not "^" in buddy.uri:
				buddy.uri=buddy.uri+"^"+buddy.name+"^"+buddy.number+"^"+buddy.type
			buddy_node.writeObject(buddy)

	
# Master settings
class AppConfig:
	def __init__(self):
		self.epConfig = pj.EpConfig()
		self.udp = SipTransportConfig(pj.PJSIP_TRANSPORT_UDP, True)
		self.tcp = SipTransportConfig(pj.PJSIP_TRANSPORT_TCP, True)
		self.tls = SipTransportConfig(pj.PJSIP_TRANSPORT_TLS, True)
		self.dring = AudioDeviceConfig('dring',-2,'Default')
		self.dplayback = AudioDeviceConfig('dplayback',-2,'Default')
		self.dmic = AudioDeviceConfig('dmic',-2,'Default')
		self.dcamera = AudioDeviceConfig('dcamera',-2,'Default')
		self.accounts = []
		
	def _loadRestFromRoot(self, root):
		"""Чтение adevs, transports, accounts из уже открытого root (после EpConfig)."""
		try:
			ad_node = root.readArray("adevs")
			self.dring.readObject(ad_node)
			self.dplayback.readObject(ad_node)
			self.dmic.readObject(ad_node)
			if ad_node.hasUnread():
				self.dcamera.readObject(ad_node)
		except Exception:
			log.swallowed()
		tp_node = root.readArray("transports")
		self.udp.readObject(tp_node)
		self.tcp.readObject(tp_node)
		if tp_node.hasUnread():
			self.tls.readObject(tp_node)
		acc_node = root.readArray("accounts")
		while acc_node.hasUnread():
			acfg = AccConfig()
			acfg.readObject(acc_node)
			self.accounts.append(acfg)

	def loadFile(self, file):
		self.epConfig = pj.EpConfig()
		# Сначала пробуем оригинальный путь — полная совместимость со старыми либами (одна загрузка через pj)
		try:
			doc = pj.JsonDocument()
			doc.loadFile(file)
			root = doc.getRootContainer()
			self.epConfig.readObject(root)
			self._loadRestFromRoot(root)
			return
		except Exception:
			log.swallowed()
		# Запасной путь: pjsua2 2.16+ изменил порядок полей EpConfig (confThreads/hasIoqueue), readObject падает
		import tempfile
		try:
			with open(file, 'r', encoding='utf-8') as f:
				raw = json.load(f)
			partial = {k: raw[k] for k in ('adevs', 'transports', 'accounts') if k in raw}
			fd, tmp_path = tempfile.mkstemp(suffix='.json', prefix='microsip_cfg')
			try:
				os.close(fd)
				with open(tmp_path, 'w', encoding='utf-8') as f:
					json.dump(partial, f, indent=2, ensure_ascii=False)
				doc = pj.JsonDocument()
				doc.loadFile(tmp_path)
				root = doc.getRootContainer()
				self._loadRestFromRoot(root)
			finally:
				try:
					os.unlink(tmp_path)
				except Exception:
					log.swallowed()
		except Exception:
			log.swallowed()
			
	def saveFile(self, file):
		json = pj.JsonDocument()
		
		# Write endpoint config
		json.writeObject(self.epConfig)

		ad_node = json.writeNewArray("adevs")
		self.dring.writeObject(ad_node)
		self.dplayback.writeObject(ad_node)
		self.dmic.writeObject(ad_node)
		self.dcamera.writeObject(ad_node)
		# Write transport config
		tp_node = json.writeNewArray("transports")
		self.udp.writeObject(tp_node)
		self.tcp.writeObject(tp_node)
		self.tls.writeObject(tp_node)
		
		# Write account configs
		node = json.writeNewArray("accounts")
		for acc in self.accounts:
			acc.writeObject(node)
				
		json.saveFile(file)
		

# Settings dialog
class Dialog(tk.Toplevel):
	"""
	This implements account settings dialog to manipulate account settings.
	"""
	def __init__(self, parent, cfg):
		tk.Toplevel.__init__(self, parent)
		self.transient(parent)
		self.parent = parent
		self.title('Settings')
		
		self.frm = ttk.Frame(self)
		self.frm.pack(expand='yes', fill='both')
		
		self.isOk = False
		self.cfg = cfg
		self.devs= {}
		for id in range(self.parent.audio.getDevCount()):
			type=''
			if self.parent.audio.getDevInfo(id).inputCount and self.parent.audio.getDevInfo(id).outputCount:
				type='any'
			elif self.parent.audio.getDevInfo(id).inputCount:
				type = 'rec'
			elif self.parent.audio.getDevInfo(id).outputCount:
				type = 'play'
			self.devs[id]={'name':self.parent.audio.getDevInfo(id).name.encode("utf-8", "ignore").decode("utf-8", "surrogatepass"),'type':type}
		# Video (camera) devices
		self.vid_devs = {}
		self.vid_devs_error = None
		self._enumVideoDevices()
		self.createWidgets()

	def _enumVideoDevices(self):
		"""Enumerate video capture (camera) devices only; exclude render devices. Fills self.vid_devs."""
		self.vid_devs = {}
		self.vid_devs_error = None
		try:
			vid_mgr = self.parent.ep.vidDevManager()
			vid_list = vid_mgr.enumDev2()
			n = vid_list.size() if hasattr(vid_list, 'size') else len(vid_list)
			for i in range(n):
				vi = vid_list[i]
				# Only list capture (camera) devices; skip render-only devices
				dir_val = getattr(vi, 'dir', None)
				if dir_val is not None and not (dir_val & pj.PJMEDIA_DIR_CAPTURE):
					continue
				name = vi.name
				if isinstance(name, bytes):
					name = name.decode("utf-8", "ignore")
				self.vid_devs[vi.id] = name
		except Exception as e:
			self.vid_devs_error = str(e)
			log.debug_print("Video devices enum: %s" % e)

	def _updateCameraHint(self):
		"""Update the hint label under Camera when no devices found."""
		if not getattr(self, '_camera_hint', None):
			return
		if self.vid_devs:
			self._camera_hint.config(text='')
		else:
			msg = 'No video devices found.'
			if self.vid_devs_error:
				msg += ' (%s)' % self.vid_devs_error
			elif sys.platform == 'win32':
				msg += ' On Windows, pj must be built with DirectShow.'
			self._camera_hint.config(text=msg)

	def _refreshVideoDevices(self):
		"""Re-enumerate cameras and update the Camera dropdown."""
		self._enumVideoDevices()
		CameraDevs = ['Default']
		for vid in self.vid_devs:
			CameraDevs.append('%s. %s' % (vid, self.vid_devs[vid]))
		cur = self.cfgDevCamera.get()
		if cur not in CameraDevs:
			self.cfgDevCamera.set('Default')
		self.optcamera.destroy()
		self.optcamera = tk.OptionMenu(self._camera_frame, self.cfgDevCamera, *CameraDevs)
		self.optcamera.grid(row=self._camera_row, column=1, sticky=tk.W, padx=6)
		self._updateCameraHint()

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
		self.wTab.grid(column=0, row=0, columnspan=2, padx=10, pady=10, ipadx=20, ipady=20, sticky=tk.N+tk.S+tk.W+tk.E)
		
		# Main buttons
		btnOk = ttk.Button(self.frm, text='Ok', command=self.onOk)
		btnOk.grid(column=0, row=1, sticky=tk.E, padx=20, pady=10)
		btnCancel = ttk.Button(self.frm, text='Cancel', command=self.onCancel)
		btnCancel.grid(column=1, row=1, sticky=tk.W, padx=20, pady=10)
		
		# Tabs
		self.createBasicTab()
		self.createNetworkTab()
		self.createMediaTab()
		self.createCodecsTab()
		self.createVideoCodecsTab()
		self.createWindowTab()
		self.createApiTab()


	def createBasicTab(self):
		# Prepare the variables to set/receive values from GUI
		self.cfgLogFile = tk.StringVar(value=self.cfg.epConfig.logConfig.filename)
		self.cfgLogAppend = tk.BooleanVar(value=True if (self.cfg.epConfig.logConfig.fileFlags & pj.PJ_O_APPEND) else False)
		# Лог в консоль: по умолчанию включён, если consoleLevel > 0
		self.cfgLogConsole = tk.BooleanVar(value=True if self.cfg.epConfig.logConfig.consoleLevel > 0 else False)
		# Build the tab page
		frm = ttk.Frame(self.frm)
		frm.columnconfigure(0, weight=1)
		frm.columnconfigure(1, weight=2)
		row = 0
		ttk.Label(frm, text='User Agent:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		ttk.Label(frm, text=self.cfg.epConfig.uaConfig.userAgent).grid(row=row, column=1, sticky=tk.W, pady=2, padx=6)
		row += 1
		ttk.Label(frm, text='Max calls:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		ttk.Label(frm, text=str(self.cfg.epConfig.uaConfig.maxCalls)).grid(row=row, column=1, sticky=tk.W, pady=2, padx=6)
		row += 1
		ttk.Label(frm, text='Device ring:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		PlayBackDevs = [
			"Default"
		]
		MicDevs = [
			"Default"
		]
		for dev in self.devs:
			if self.devs[dev]['type']=='any' or self.devs[dev]['type']=='play':
				PlayBackDevs.append("%s. %s" %(dev,self.devs[dev]['name']))
		for dev in self.devs:
			if self.devs[dev]['type'] == 'any' or self.devs[dev]['type'] == 'rec':
				MicDevs.append("%s. %s" %(dev,self.devs[dev]['name']))
		self.cfgDevRing = tk.StringVar(value=self.cfg.dring.nameDev)
		self.cfgDevPlayback = tk.StringVar(value=self.cfg.dplayback.nameDev)
		self.cfgDevMic = tk.StringVar(value=self.cfg.dmic.nameDev)
		CameraDevs = ["Default"]
		for vid in self.vid_devs:
			CameraDevs.append("%s. %s" % (vid, self.vid_devs[vid]))
		self.cfgDevCamera = tk.StringVar(value=getattr(self.cfg, 'dcamera', None) and self.cfg.dcamera.nameDev or 'Default')

		self.optring = tk.OptionMenu(frm, self.cfgDevRing, *PlayBackDevs)
		self.optring.grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='Playback:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.optplayback = tk.OptionMenu(frm, self.cfgDevPlayback, *PlayBackDevs)
		self.optplayback.grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='Microphone:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.optmic = tk.OptionMenu(frm, self.cfgDevMic, *MicDevs)
		self.optmic.grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='Camera:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self._camera_frame = frm
		self._camera_row = row
		self.optcamera = tk.OptionMenu(frm, self.cfgDevCamera, *CameraDevs)
		self.optcamera.grid(row=row, column=1, sticky=tk.W, padx=6)
		ttk.Button(frm, text='Refresh', command=self._refreshVideoDevices).grid(row=row, column=2, sticky=tk.W, padx=4)
		row += 1
		self._camera_hint = ttk.Label(frm, text='', foreground='gray')
		self._camera_hint.grid(row=row, column=0, columnspan=3, sticky=tk.W, padx=8)
		self._updateCameraHint()
		row += 1
		ttk.Label(frm, text='Log file:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.logfile = ttk.Entry(frm, textvariable=self.cfgLogFile, width=32)
		self.logfile.grid(row=row, column=1, sticky=tk.W, padx=6)
		self.parent._initCPCmenu(self.logfile)
		ttk.Button(frm, command=lambda: self.select_file([('logs files', ['*.log'])], 'Select Log file', self.cfgLogFile), text="Browse").grid(row=row, column=2,  sticky=tk.W, padx=1,  pady=1)
		row += 1
		ttk.Checkbutton(frm, text='Append log file', variable=self.cfgLogAppend).grid(row=row, column=1, sticky=tk.W, padx=6, pady=2)
		row += 1
		ttk.Checkbutton(frm, text='Log to console', variable=self.cfgLogConsole).grid(row=row, column=1, sticky=tk.W, padx=6, pady=2)

		self.wTab.add(frm, text='Basic')
		
	def createNetworkTab(self):
		self.cfgNameserver = tk.StringVar()
		if len(self.cfg.epConfig.uaConfig.nameserver):
			self.cfgNameserver.set(self.cfg.epConfig.uaConfig.nameserver[0])
		self.cfgStunServer = tk.StringVar()
		if len(self.cfg.epConfig.uaConfig.stunServer):
			self.cfgStunServer.set(self.cfg.epConfig.uaConfig.stunServer[0])
		self.cfgStunIgnoreError = tk.BooleanVar(value=self.cfg.epConfig.uaConfig.stunIgnoreFailure)
		
		self.cfgUdpEnabled = tk.BooleanVar(value=self.cfg.udp.enabled)
		self.cfgUdpPort = tk.IntVar(value=self.cfg.udp.config.port)
		self.cfgTcpEnabled = tk.BooleanVar(value=self.cfg.tcp.enabled)
		self.cfgTcpPort = tk.IntVar(value=self.cfg.tcp.config.port)
		self.cfgTlsEnabled = tk.BooleanVar(value=self.cfg.tls.enabled)
		self.cfgTlsPort = tk.IntVar(value=self.cfg.tls.config.port)
		
		self.cfgTlsCaFile = tk.StringVar(value=self.cfg.tls.config.tlsConfig.CaListFile)
		self.cfgTlsCertFile = tk.StringVar(value=self.cfg.tls.config.tlsConfig.certFile)
		self.cfgTlsVerifyClient = tk.BooleanVar(value=self.cfg.tls.config.tlsConfig.verifyClient)
		self.cfgTlsVerifyServer = tk.BooleanVar(value=self.cfg.tls.config.tlsConfig.verifyServer)
		
		# Build the tab page
		frm = ttk.Frame(self.frm)
		frm.columnconfigure(0, weight=1)
		frm.columnconfigure(1, weight=2)
		row = 0
		'''
		#ttk.Label(frm, text='UDP transport:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		ttk.Checkbutton(frm, text='Enable UDP transport', variable=self.cfgUdpEnabled).grid(row=row, column=0, sticky=tk.W, padx=6, pady=2)
		row += 1
		ttk.Label(frm, text='UDP port:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=0, to=65535, textvariable=self.cfgUdpPort, width=5).grid(row=row, column=1, sticky=tk.W, padx=6)
		ttk.Label(frm, text='(0 for any)').grid(row=row, column=1, sticky=tk.E, pady=6, padx=6)
		row += 1
		#ttk.Label(frm, text='TCP transport:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		ttk.Checkbutton(frm, text='Enable TCP transport', variable=self.cfgTcpEnabled).grid(row=row, column=0, sticky=tk.W, padx=6, pady=2)
		row += 1
		ttk.Label(frm, text='TCP port:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=0, to=65535, textvariable=self.cfgTcpPort, width=5).grid(row=row, column=1, sticky=tk.W, padx=6)
		ttk.Label(frm, text='(0 for any)').grid(row=row, column=1, sticky=tk.E, pady=6, padx=6)
		row += 1
		#ttk.Label(frm, text='TLS transport:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		ttk.Checkbutton(frm, text='Enable TLS transport', variable=self.cfgTlsEnabled).grid(row=row, column=0, sticky=tk.W, padx=6, pady=2)
		row += 1
		ttk.Label(frm, text='TLS port:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=0, to=65535, textvariable=self.cfgTlsPort, width=5).grid(row=row, column=1, sticky=tk.W, padx=6)
		ttk.Label(frm, text='(0 for any)').grid(row=row, column=1, sticky=tk.E, pady=6, padx=6)'''
		row += 1
		ttk.Label(frm, text='TLS CA file:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.tlsCAinput = ttk.Entry(frm, textvariable=self.cfgTlsCaFile, width=32)
		self.tlsCAinput.grid(row=row, column=1, sticky=tk.W, padx=6)
		self.parent._initCPCmenu(self.tlsCAinput)
		ttk.Button(frm, command=lambda: self.select_file([('cert files', ['*.cer','*.crt'])],'Select CA cert file',self.cfgTlsCaFile), text="Browse").grid(row=row, column=2, sticky=tk.W, padx=1, pady=1)
		row += 1
		ttk.Label(frm, text='TLS cert file:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.tlsCertinput = ttk.Entry(frm, textvariable=self.cfgTlsCertFile, width=32)
		self.tlsCertinput.grid(row=row, column=1, sticky=tk.W, padx=6)
		self.parent._initCPCmenu(self.tlsCertinput)
		ttk.Button(frm, command=lambda: self.select_file([('cert files', ['*.cer','*.crt'])],'Select TLS cert file',self.cfgTlsCertFile), text="Browse").grid(row=row, column=2, sticky=tk.W, padx=1, pady=1)
		row += 1
		ttk.Checkbutton(frm, text='TLS verify server', variable=self.cfgTlsVerifyServer).grid(row=row, column=1, sticky=tk.W, padx=6, pady=2)
		row += 1
		ttk.Checkbutton(frm, text='TLS verify client', variable=self.cfgTlsVerifyClient).grid(row=row, column=1, sticky=tk.W, padx=6, pady=2)
		row += 1
		ttk.Label(frm, text='DNS and STUN:').grid(row=row, column=0, sticky=tk.W, pady=2, padx=8)
		row += 1
		ttk.Label(frm, text='Nameserver:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.dns = ttk.Entry(frm, textvariable=self.cfgNameserver, width=32)
		self.dns.grid(row=row, column=1, sticky=tk.W, padx=6)
		self.parent._initCPCmenu(self.dns)
		row += 1
		ttk.Label(frm, text='STUN Server:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.stun = ttk.Entry(frm, textvariable=self.cfgStunServer, width=32)
		self.stun.grid(row=row, column=1, sticky=tk.W, padx=6)
		self.parent._initCPCmenu(self.stun)
		row += 1
		ttk.Checkbutton(frm, text='Ignore STUN failure at startup', variable=self.cfgStunIgnoreError).grid(row=row, column=1, sticky=tk.W, padx=6, pady=2)
		
		self.wTab.add(frm, text='Network')

	def select_file(self, filetypes, title, el):
		filename = fd.askopenfilename(
			title=title,
			initialdir='/',
			filetypes=filetypes)
		if filename and el.get() != filename:
			el.set(filename)

	def createMediaTab(self):
		self.cfgClockrate = tk.IntVar(value=self.cfg.epConfig.medConfig.clockRate)
		self.cfgSndClockrate = tk.IntVar(value=self.cfg.epConfig.medConfig.sndClockRate)
		self.cfgAudioPtime = tk.IntVar(value=self.cfg.epConfig.medConfig.audioFramePtime)
		self.cfgMediaQuality = tk.IntVar(value=self.cfg.epConfig.medConfig.quality)
		self.cfgCodecPtime = tk.IntVar(value=self.cfg.epConfig.medConfig.ptime)
		#self.vad=False
		# pjsua2 2.16+ убрал srtp_secure_signaling из MediaConfig — совместимость со старыми либами
		_srtp_secure = getattr(self.cfg.epConfig.medConfig, 'srtp_secure_signaling', False)
		self.cfgVad = tk.BooleanVar(value=not _srtp_secure)
		self.cfgEcTailLen = tk.IntVar(value=self.cfg.epConfig.medConfig.ecTailLen)
		
		# Build the tab page
		frm = ttk.Frame(self.frm)
		frm.columnconfigure(0, weight=1)
		frm.columnconfigure(1, weight=2)
		row = 0
		ttk.Label(frm, text='Max media ports:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		ttk.Label(frm, text=str(self.cfg.epConfig.medConfig.maxMediaPorts)).grid(row=row, column=1, sticky=tk.W, pady=2, padx=6)
		row += 1
		ttk.Label(frm, text='Core clock rate:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=8000, to=48000, increment=8000, textvariable=self.cfgClockrate, width=5).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='Snd device clock rate:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=0, to=48000, increment=8000, textvariable=self.cfgSndClockrate, width=5).grid(row=row, column=1, sticky=tk.W, padx=6)
		ttk.Label(frm, text='(0: follow core)').grid(row=row, column=1, sticky=tk.E, pady=6, padx=6)
		row += 1
		ttk.Label(frm, text='Core ptime:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=10, to=400, increment=10, textvariable=self.cfgAudioPtime, width=3).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='RTP ptime:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=20, to=400, increment=10, textvariable=self.cfgCodecPtime, width=3).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='Media quality (1-10):').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=1, to=10, textvariable=self.cfgMediaQuality, width=5).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='VAD:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		ttk.Checkbutton(frm, text='Enable', variable=self.cfgVad).grid(row=row, column=1, sticky=tk.W, padx=6, pady=2)
		row += 1
		ttk.Label(frm, text='Echo canceller tail length:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		tk.Spinbox(frm, from_=0, to=400, increment=10, textvariable=self.cfgEcTailLen, width=3).grid(row=row, column=1, sticky=tk.W, padx=6)
		ttk.Label(frm, text='(ms, 0 to disable)').grid(row=row, column=1, sticky=tk.E, pady=6, padx=6)
		
		self.wTab.add(frm, text='Media')

	def createCodecsTab(self):
		frm = ttk.Frame(self.frm)
		frm.columnconfigure(0, weight=1)
		frm.columnconfigure(1, weight=0)
		frm.rowconfigure(0, weight=1)
		
		ttk.Label(frm, text='Drag to reorder. Higher = more priority.').grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=5, padx=8)
		
		# Listbox with codecs
		self.codecListbox = tk.Listbox(frm, height=12, width=35, selectmode=tk.SINGLE)
		self.codecListbox.grid(row=1, column=0, sticky=tk.NSEW, padx=8, pady=5)
		
		# Scrollbar
		scrollbar = ttk.Scrollbar(frm, orient=tk.VERTICAL, command=self.codecListbox.yview)
		scrollbar.grid(row=1, column=1, sticky=tk.NS)
		self.codecListbox.config(yscrollcommand=scrollbar.set)
		
		# Buttons frame
		btnFrame = ttk.Frame(frm)
		btnFrame.grid(row=1, column=2, sticky=tk.N, padx=5)
		ttk.Button(btnFrame, text='▲ Up', command=self._codecMoveUp, width=8).pack(pady=2)
		ttk.Button(btnFrame, text='▼ Down', command=self._codecMoveDown, width=8).pack(pady=2)
		ttk.Button(btnFrame, text='Enable', command=self._codecEnable, width=8).pack(pady=10)
		ttk.Button(btnFrame, text='Disable', command=self._codecDisable, width=8).pack(pady=2)
		
		# Load codecs from endpoint
		self.codecPriorities = {}
		try:
			for codec in self.parent.ep.codecEnum2():
				priority = codec.priority
				codecId = codec.codecId
				self.codecPriorities[codecId] = priority
			# Sort by priority (descending)
			sorted_codecs = sorted(self.codecPriorities.items(), key=lambda x: x[1], reverse=True)
			for codecId, priority in sorted_codecs:
				status = '✓' if priority > 0 else '✗'
				self.codecListbox.insert(tk.END, f'{status} {codecId} (priority: {priority})')
		except Exception as e:
			self.codecListbox.insert(tk.END, f'Error loading codecs: {e}')
		
		self.wTab.add(frm, text='Audio codecs')
	
	def createVideoCodecsTab(self):
		frm = ttk.Frame(self.frm)
		frm.columnconfigure(0, weight=1)
		frm.columnconfigure(1, weight=0)
		frm.rowconfigure(0, weight=1)
		row = 0
		# H264 bitrate (optional)
		video_opts = _load_video_options()
		self.cfgH264BitrateKbps = tk.StringVar(value=str(video_opts.get('h264_bitrate_kbps', '') or ''))
		ttk.Label(frm, text='H264 bitrate (kbps, empty = default):').grid(row=row, column=0, sticky=tk.W, pady=5, padx=8)
		ttk.Entry(frm, textvariable=self.cfgH264BitrateKbps, width=10).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='Video codecs: drag to reorder. Higher = more priority.').grid(row=row, column=0, columnspan=2, sticky=tk.W, pady=5, padx=8)
		row += 1
		self.videoCodecListbox = tk.Listbox(frm, height=12, width=35, selectmode=tk.SINGLE)
		self.videoCodecListbox.grid(row=row, column=0, sticky=tk.NSEW, padx=8, pady=5)
		scrollbar2 = ttk.Scrollbar(frm, orient=tk.VERTICAL, command=self.videoCodecListbox.yview)
		scrollbar2.grid(row=row, column=1, sticky=tk.NS)
		self.videoCodecListbox.config(yscrollcommand=scrollbar2.set)
		btnFrame2 = ttk.Frame(frm)
		btnFrame2.grid(row=row, column=2, sticky=tk.N, padx=5)
		row += 1
		ttk.Button(btnFrame2, text='▲ Up', command=self._videoCodecMoveUp, width=8).pack(pady=2)
		ttk.Button(btnFrame2, text='▼ Down', command=self._videoCodecMoveDown, width=8).pack(pady=2)
		ttk.Button(btnFrame2, text='Enable', command=self._videoCodecEnable, width=8).pack(pady=10)
		ttk.Button(btnFrame2, text='Disable', command=self._videoCodecDisable, width=8).pack(pady=2)
		self.videoCodecPriorities = {}
		saved_codecs = video_opts.get('video_codecs') or []  # [{"id": "H264", "enabled": true}, ...]
		try:
			enum_list = list(self.parent.ep.videoCodecEnum2())
			enum_by_id = {getattr(c, 'codecId', None): c for c in enum_list if getattr(c, 'codecId', None)}
			# Собираем порядок: сначала из сохранённого, потом остальные из enum
			order_list = []  # [(codecId, enabled), ...]
			for entry in saved_codecs:
				if not isinstance(entry, dict) or not entry.get('id'):
					continue
				cid = entry['id']
				if cid in enum_by_id:
					order_list.append((cid, entry.get('enabled', True)))
					del enum_by_id[cid]
			for cid, c in enum_by_id.items():
				order_list.append((cid, getattr(c, 'priority', 0) > 0))
			total = len(order_list)
			for i, (codec_id, enabled) in enumerate(order_list):
				priority = (total - i) * 10 if enabled else 0
				self.videoCodecPriorities[codec_id] = priority
				status = '✓' if enabled else '✗'
				self.videoCodecListbox.insert(tk.END, f'{status} {codec_id} (priority: {priority})')
			if not order_list:
				self.videoCodecListbox.insert(tk.END, 'Error loading video codecs: no codecs')
		except Exception as e:
			self.videoCodecListbox.insert(tk.END, f'Error loading video codecs: {e}')
		self.wTab.add(frm, text='Video codecs')

	def createWindowTab(self):
		"""Окно: Always on Top для главного окна и окна входящего вызова."""
		opts = _load_window_options()
		frm = ttk.Frame(self.frm)
		frm.columnconfigure(0, weight=0)
		frm.columnconfigure(1, weight=1)
		row = 0
		self.cfgAlwaysOnTopMain = tk.BooleanVar(value=opts.get('always_on_top_main', False))
		ttk.Checkbutton(frm, text='Main window always on top', variable=self.cfgAlwaysOnTopMain).grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8, pady=6)
		row += 1
		self.cfgAlwaysOnTopIncoming = tk.BooleanVar(value=opts.get('always_on_top_incoming', False))
		ttk.Checkbutton(frm, text='Incoming call window always on top', variable=self.cfgAlwaysOnTopIncoming).grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8, pady=2)
		row += 1
		ttk.Label(frm, text='(Applied immediately for main window; incoming uses option when call appears.)', font=('', 8), foreground='gray').grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8, pady=4)
		self.wTab.add(frm, text='Window')

	def createApiTab(self):
		"""REST API: passive (listen) and active (TR-069 style poll) modes."""
		self.apiConfig = ApiConfig()
		self.apiConfig.load(API_CONFIG_FILE)
		frm = ttk.Frame(self.frm)
		frm.columnconfigure(0, weight=0)
		frm.columnconfigure(1, weight=1)
		row = 0
		ttk.Label(frm, text='Passive mode: softphone listens for HTTP commands.', font=('', 9, 'bold')).grid(row=row, column=0, columnspan=2, sticky=tk.W, pady=(8, 2), padx=8)
		row += 1
		self.cfgApiPassiveEnabled = tk.BooleanVar(value=self.apiConfig.passive_enabled)
		ttk.Checkbutton(frm, text='Enable passive API (listen on port)', variable=self.cfgApiPassiveEnabled).grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8, pady=2)
		row += 1
		ttk.Label(frm, text='Host:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.cfgApiPassiveHost = tk.StringVar(value=self.apiConfig.passive_host or '127.0.0.1')
		ttk.Entry(frm, textvariable=self.cfgApiPassiveHost, width=24).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='Port:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.cfgApiPassivePort = tk.StringVar(value=str(self.apiConfig.passive_port))
		ttk.Entry(frm, textvariable=self.cfgApiPassivePort, width=8).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Separator(frm, orient=tk.HORIZONTAL).grid(row=row, column=0, columnspan=2, sticky=tk.EW, pady=10)
		row += 1
		ttk.Label(frm, text='Active mode (TR-069): softphone polls URL for commands.', font=('', 9, 'bold')).grid(row=row, column=0, columnspan=2, sticky=tk.W, pady=(4, 2), padx=8)
		row += 1
		self.cfgApiActiveEnabled = tk.BooleanVar(value=self.apiConfig.active_enabled)
		ttk.Checkbutton(frm, text='Enable active API (poll server)', variable=self.cfgApiActiveEnabled).grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8, pady=2)
		row += 1
		ttk.Label(frm, text='Server URL:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.cfgApiActiveUrl = tk.StringVar(value=self.apiConfig.active_url or '')
		ttk.Entry(frm, textvariable=self.cfgApiActiveUrl, width=36).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		ttk.Label(frm, text='Poll interval (sec):').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.cfgApiActiveInterval = tk.StringVar(value=str(self.apiConfig.active_interval_sec))
		ttk.Entry(frm, textvariable=self.cfgApiActiveInterval, width=8).grid(row=row, column=1, sticky=tk.W, padx=6)
		row += 1
		self.cfgApiActiveSslVerify = tk.BooleanVar(value=getattr(self.apiConfig, 'active_ssl_verify', True))
		ttk.Checkbutton(frm, text='Verify SSL for HTTPS (Active URL)', variable=self.cfgApiActiveSslVerify).grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8, pady=2)
		row += 1
		ttk.Label(frm, text='(снять галочку — для самоподписанного сертификата)', font=('', 8), foreground='gray').grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8)
		row += 1
		ttk.Separator(frm, orient=tk.HORIZONTAL).grid(row=row, column=0, columnspan=2, sticky=tk.EW, pady=10)
		row += 1
		ttk.Label(frm, text='Token:').grid(row=row, column=0, sticky=tk.E, pady=2, padx=8)
		self.cfgApiToken = tk.StringVar(value=self.apiConfig.token or '')
		tokenFrm = ttk.Frame(frm)
		tokenFrm.grid(row=row, column=1, sticky=tk.W, padx=6)
		ttk.Entry(tokenFrm, textvariable=self.cfgApiToken, width=24, show='*').pack(side=tk.LEFT)
		ttk.Button(tokenFrm, text='New', width=5, command=self._onApiNewToken).pack(side=tk.LEFT, padx=(4, 0))
		ttk.Button(tokenFrm, text='Copy', width=5, command=self._onApiCopyToken).pack(side=tk.LEFT, padx=(4, 0))
		row += 1
		ttk.Label(frm, text='Required. Send as X-API-Token header, Authorization: Bearer, or ?token=...', font=('', 8), foreground='gray').grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8)
		row += 1
		self.cfgApiCorsAny = tk.BooleanVar(value=getattr(self.apiConfig, 'cors_allow_any', False))
		ttk.Checkbutton(frm, text='Allow calls from any web page (CORS *)', variable=self.cfgApiCorsAny, command=self._onApiCorsToggle).grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8, pady=(6, 2))
		row += 1
		ttk.Label(frm, text='Only if the API is called from JavaScript in a browser page.', font=('', 8), foreground='gray').grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8)
		row += 1
		ttk.Label(frm, text='API changes apply after app restart.', font=('', 8), foreground='gray').grid(row=row, column=0, columnspan=2, sticky=tk.W, padx=8, pady=8)
		self.wTab.add(frm, text='REST API')

	def _onApiNewToken(self):
		if self.cfgApiToken.get().strip() and not msgbox.askyesno('REST API', 'Replace the current token? Integrations using the old token will stop working.', parent=self):
			return
		self.cfgApiToken.set(ApiConfig.generate_token())

	def _onApiCopyToken(self):
		token = self.cfgApiToken.get().strip()
		if not token:
			token = ApiConfig.generate_token()
			self.cfgApiToken.set(token)
		self.clipboard_clear()
		self.clipboard_append(token)

	def _onApiCorsToggle(self):
		"""CORS * включается только осознанно: после предупреждения и подтверждения."""
		if not self.cfgApiCorsAny.get():
			return
		ok = msgbox.askyesno(
			'Allow calls from any web page?',
			'With this option any web site opened in your browser can send requests to the '
			'softphone API and read the answers (call history, contacts, status).\n\n'
			'Requests still need the API token, so keep it secret.\n\n'
			'Enable it only if your own web page calls the API from JavaScript.\n\nEnable?',
			icon='warning', parent=self)
		if not ok:
			self.cfgApiCorsAny.set(False)
	
	def _videoCodecMoveUp(self):
		selection = self.videoCodecListbox.curselection()
		if not selection or selection[0] == 0:
			return
		idx = selection[0]
		item = self.videoCodecListbox.get(idx)
		self.videoCodecListbox.delete(idx)
		self.videoCodecListbox.insert(idx - 1, item)
		self.videoCodecListbox.selection_set(idx - 1)
	def _videoCodecMoveDown(self):
		selection = self.videoCodecListbox.curselection()
		if not selection or selection[0] == self.videoCodecListbox.size() - 1:
			return
		idx = selection[0]
		item = self.videoCodecListbox.get(idx)
		self.videoCodecListbox.delete(idx)
		self.videoCodecListbox.insert(idx + 1, item)
		self.videoCodecListbox.selection_set(idx + 1)
	def _videoCodecEnable(self):
		selection = self.videoCodecListbox.curselection()
		if not selection:
			return
		idx = selection[0]
		item = self.videoCodecListbox.get(idx)
		if item.startswith('✗'):
			new_item = '✓' + item[1:]
			self.videoCodecListbox.delete(idx)
			self.videoCodecListbox.insert(idx, new_item)
			self.videoCodecListbox.selection_set(idx)
	def _videoCodecDisable(self):
		selection = self.videoCodecListbox.curselection()
		if not selection:
			return
		idx = selection[0]
		item = self.videoCodecListbox.get(idx)
		if item.startswith('✓'):
			new_item = '✗' + item[1:]
			self.videoCodecListbox.delete(idx)
			self.videoCodecListbox.insert(idx, new_item)
			self.videoCodecListbox.selection_set(idx)
	
	def _codecMoveUp(self):
		selection = self.codecListbox.curselection()
		if not selection or selection[0] == 0:
			return
		idx = selection[0]
		item = self.codecListbox.get(idx)
		self.codecListbox.delete(idx)
		self.codecListbox.insert(idx - 1, item)
		self.codecListbox.selection_set(idx - 1)
	
	def _codecMoveDown(self):
		selection = self.codecListbox.curselection()
		if not selection or selection[0] == self.codecListbox.size() - 1:
			return
		idx = selection[0]
		item = self.codecListbox.get(idx)
		self.codecListbox.delete(idx)
		self.codecListbox.insert(idx + 1, item)
		self.codecListbox.selection_set(idx + 1)
	
	def _codecEnable(self):
		selection = self.codecListbox.curselection()
		if not selection:
			return
		idx = selection[0]
		item = self.codecListbox.get(idx)
		if item.startswith('✗'):
			new_item = '✓' + item[1:]
			self.codecListbox.delete(idx)
			self.codecListbox.insert(idx, new_item)
			self.codecListbox.selection_set(idx)
	
	def _codecDisable(self):
		selection = self.codecListbox.curselection()
		if not selection:
			return
		idx = selection[0]
		item = self.codecListbox.get(idx)
		if item.startswith('✓'):
			new_item = '✗' + item[1:]
			self.codecListbox.delete(idx)
			self.codecListbox.insert(idx, new_item)
			self.codecListbox.selection_set(idx)

	def onOk(self):
		# Check basic settings
		errors = ""
		if errors:
			msgbox.showerror("Error detected:", errors)
			return
		
		# Basic settings
		self.cfg.epConfig.logConfig.filename = self.cfgLogFile.get()
		# В pjsua2 для append нужен флаг PJ_O_APPEND, а не True/False.
		flags = pj.PJ_O_APPEND if self.cfgLogAppend.get() else 0
		self.cfg.epConfig.logConfig.fileFlags = flags
		# Вывод в консоль: если галка снята — выключаем consoleLevel,
		# если включена — ставим тот же уровень, что и общий level (по умолчанию 5).
		try:
			level = int(getattr(self.cfg.epConfig.logConfig, 'level', 5) or 5)
		except Exception:
			level = 5
		enabled_console = self.cfgLogConsole.get()
		self.cfg.epConfig.logConfig.consoleLevel = level if enabled_console else 0
		# И сразу обновляем реальный Logger, чтобы pjsua2 не писал в stdout.
		try:
			log.set_console_output(enabled_console)
		except Exception:
			log.swallowed()
		
		# Network settings
		self.cfg.epConfig.uaConfig.nameserver.clear()
		if len(self.cfgNameserver.get()): 
			self.cfg.epConfig.uaConfig.nameserver.append(self.cfgNameserver.get())
		self.cfg.epConfig.uaConfig.stunServer.clear()
		if len(self.cfgStunServer.get()):
			self.cfg.epConfig.uaConfig.stunServer.append(self.cfgStunServer.get())
			
		self.cfg.epConfig.uaConfig.stunIgnoreFailure = self.cfgStunIgnoreError.get()
		
		self.cfg.udp.enabled 	= self.cfgUdpEnabled.get()
		self.cfg.udp.config.port = self.cfgUdpPort.get()
		self.cfg.tcp.enabled 	= self.cfgTcpEnabled.get()
		self.cfg.tcp.config.port = self.cfgTcpPort.get()
		self.cfg.tls.enabled 	= self.cfgTlsEnabled.get()
		self.cfg.tls.config.port = self.cfgTlsPort.get()

		if self.cfgDevRing.get() != 'Default':
			self.cfg.dring.id = int(self.cfgDevRing.get().split(".")[0])
			self.cfg.dring.nameDev = self.cfgDevRing.get()
		else:
			self.cfg.dring.id = -2
			self.cfg.dring.nameDev = self.cfgDevRing.get()
		if self.cfgDevPlayback.get() != 'Default':
			self.cfg.dplayback.id = int(self.cfgDevPlayback.get().split(".")[0])
			self.cfg.dplayback.nameDev = self.cfgDevPlayback.get()
		else:
			self.cfg.dplayback.id = -2
			self.cfg.dplayback.nameDev = self.cfgDevPlayback.get()
		if self.cfgDevMic.get() != 'Default':
			self.cfg.dmic.id = int(self.cfgDevMic.get().split(".")[0])
			self.cfg.dmic.nameDev = self.cfgDevMic.get()
		else:
			self.cfg.dmic.id = -2
			self.cfg.dmic.nameDev = self.cfgDevMic.get()
		if self.cfgDevCamera.get() != 'Default':
			self.cfg.dcamera.id = int(self.cfgDevCamera.get().split(".")[0])
			self.cfg.dcamera.nameDev = self.cfgDevCamera.get()
		else:
			self.cfg.dcamera.id = -2
			self.cfg.dcamera.nameDev = self.cfgDevCamera.get()

		self.cfg.tls.config.tlsConfig.CaListFile = self.cfgTlsCaFile.get()
		self.cfg.tls.config.tlsConfig.certFile   = self.cfgTlsCertFile.get()
		self.cfg.tls.config.tlsConfig.verifyClient = self.cfgTlsVerifyClient.get()
		self.cfg.tls.config.tlsConfig.verifyServer = self.cfgTlsVerifyServer.get()

		# Media
		self.cfg.epConfig.medConfig.clockRate	= self.cfgClockrate.get()
		self.cfg.epConfig.medConfig.sndClockRate = self.cfgSndClockrate.get()
		self.cfg.epConfig.medConfig.audioFramePtime = self.cfgAudioPtime.get()
		self.cfg.epConfig.medConfig.quality	= self.cfgMediaQuality.get()
		self.cfg.epConfig.medConfig.ptime	= self.cfgCodecPtime.get()
		if hasattr(self.cfg.epConfig.medConfig, 'srtp_secure_signaling'):
			self.cfg.epConfig.medConfig.srtp_secure_signaling = not self.cfgVad.get()
		self.cfg.epConfig.medConfig.ecTailLen	= self.cfgEcTailLen.get()
		
		# Apply audio codec priorities
		try:
			total = self.codecListbox.size()
			for i in range(total):
				item = self.codecListbox.get(i)
				enabled = item.startswith('✓')
				codecId = item.split(' ', 1)[1].split(' (priority:')[0].strip()
				priority = (total - i) * 10 if enabled else 0
				self.parent.ep.codecSetPriority(codecId, priority)
		except Exception as e:
			log.debug_print(f"Error setting codec priorities: {e}")
		
		# Apply video codec priorities and save to video_options.json
		try:
			total = self.videoCodecListbox.size()
			video_codecs_save = []
			for i in range(total):
				item = self.videoCodecListbox.get(i)
				enabled = item.startswith('✓')
				codecId = item.split(' ', 1)[1].split(' (priority:')[0].strip()
				priority = (total - i) * 10 if enabled else 0
				self.parent.ep.videoCodecSetPriority(codecId, priority)
				video_codecs_save.append({'id': codecId, 'enabled': enabled})
			opts = _load_video_options()
			opts['video_codecs'] = video_codecs_save
			_save_video_options(opts)
		except Exception as e:
			log.debug_print(f"Error setting video codec priorities: {e}")

		# Video options (H264 bitrate -> video_options.json)
		if hasattr(self, 'cfgH264BitrateKbps'):
			s = (self.cfgH264BitrateKbps.get() or '').strip()
			opts = _load_video_options()
			if s:
				try:
					opts['h264_bitrate_kbps'] = int(s)
				except ValueError:
					opts.pop('h264_bitrate_kbps', None)
			else:
				opts.pop('h264_bitrate_kbps', None)
			_save_video_options(opts)
			if getattr(self.parent, 'apply_h264_bitrate', None):
				self.parent.apply_h264_bitrate()
		
		# Window options (saved to window_options.json)
		if hasattr(self, 'cfgAlwaysOnTopMain'):
			_save_window_options({
				'always_on_top_main': self.cfgAlwaysOnTopMain.get(),
				'always_on_top_incoming': self.cfgAlwaysOnTopIncoming.get(),
			})
			if getattr(self.parent, 'apply_window_options', None):
				self.parent.apply_window_options()

		# REST API config (saved to api_config.json)
		if hasattr(self, 'apiConfig'):
			self.apiConfig.passive_enabled = self.cfgApiPassiveEnabled.get()
			try:
				self.apiConfig.passive_port = int(self.cfgApiPassivePort.get())
			except ValueError:
				pass
			self.apiConfig.passive_host = (self.cfgApiPassiveHost.get() or '127.0.0.1').strip()
			self.apiConfig.active_enabled = self.cfgApiActiveEnabled.get()
			self.apiConfig.active_url = (self.cfgApiActiveUrl.get() or '').strip()
			try:
				self.apiConfig.active_interval_sec = max(1, int(self.cfgApiActiveInterval.get()))
			except ValueError:
				pass
			self.apiConfig.active_ssl_verify = self.cfgApiActiveSslVerify.get()
			self.apiConfig.token = (self.cfgApiToken.get() or '').strip()
			if self.apiConfig.passive_enabled:
				self.apiConfig.ensure_token()  # passive API без токена не работает
			self.apiConfig.cors_allow_any = bool(self.cfgApiCorsAny.get())
			self.apiConfig.save(API_CONFIG_FILE)
		
		self.parent.saveConfig()
		# Сразу применить выбранную камеру ко всем аккаунтам (без перезапуска).
		if getattr(self.parent, 'apply_video_capture_to_accounts', None):
			try:
				self.parent.apply_video_capture_to_accounts()
			except Exception:
				log.swallowed()
		self.isOk = True
		self.destroy()
		
	def onCancel(self):
		self.destroy()


if __name__ == '__main__':
	ensure_db_dir()
	acfg = AppConfig()
	acfg.loadFile(CONFIG_FILE)

	dlg = Dialog(None, acfg)
	if dlg.doModal():
		acfg.saveFile(CONFIG_FILE)