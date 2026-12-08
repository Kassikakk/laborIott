import re

from laborIott.instruments.instrument import Instrument



class Newport842(Instrument):
	'''
		Properties are: power (r/o), wl, attenuator, scale 
	'''
	pwr_scales = ["opt","1pW", "3pW", "10pW", "30pW", "100pW", "300pW", "1nW", "3nW", "10nW", "30nW", "100nW",
			    "300nW", "1uW", "3uW", "10uW", "30uW", "100uW", "300uW", "1mW", "3mW", "10mW", "30mW", "100mW", 
				"300mW", "1W", "3W", "10W", "30W", "100W", "300W"]
	scale_options = ("Auto", *pwr_scales[1:])

	def __init__(self, adapter):
		self.wlval = 800
		self.minwl = 400
		self.maxwl = 1100


		super().__init__(adapter, "Newport842")
		#get some initial data
		

	def connect(self):
		self._zero_enabled = None
		self._zero_offset_active = False
		if not super().connect():
			return False
		#get some initial data
		sta = self.interact(["*sta\n", 3], [""])
		

		try:
			self.wlval = float(self.parsestats(sta[0],("Active WaveLength", "nm")))
		except ValueError:
			self.wlval = 800
			
		try:	
			self.minwl = float(self.parsestats(sta[0],("Min Wavelength index", '\t')))
			self.maxwl = float(self.parsestats(sta[0],("Max Wavelength index", '\t')))
		except ValueError:
			self.minwl = 400
			self.maxwl = 1100
		return True

		
	def parsestats(self, stastr, srch):
		#stastr - result of  *sta command
		#srch - tuple (parameter string, endstring)
		if stastr.find(srch[0]) < 0:
			print ("Cannot find parameter {} in {}".format(srch[0], stastr))
			return -1
		s = stastr[stastr.find(srch[0])+len(srch[0])+2:]
		return s[:s.find(srch[1])]
		
		
		
	@property
	def power(self):
		#check if connected here
		pwr = self.interact(["*cvu\n", 1], [""])[0]

		try:
			f = float(self.parsestats(pwr,("Current Value", "\r")))
			#f = float(pwr[16:-2])  #Ta saadab b'Current value: ... \r\n'
			return f
		except ValueError: #ei saanud floati?
			#return pwr[16:-2] #diagnostiline, aga muidu võib errori visata
			return -1
			
	@property
	def wl(self):
		return self.wlval
	
	@wl.setter
	def wl(self,value):
		if (value < self.minwl) or (value > self.maxwl):
			return
		ret = self.interact(["*swa {}\n".format(value), 1],[])[0]
		self.wlval = value
		#if ret != "ACK\r\n": #seems like it doesn't always get ACK
			

			
	@property
	def attenuator(self):
		attenuator, _, _ = self.read_controls()
		return attenuator
	
	@attenuator.setter
	def attenuator(self, value):
		if self.connected:
			self.interact([f"*atu {int(bool(value))}\n", 1])
			
	@property
	def scale(self):
		_, scale, _ = self.read_controls()
		return scale

	def read_controls(self):
		"""Read attenuator, scale, and zero information in one status exchange."""
		if not self.connected:
			return None, None, None
		status = "\n".join(self.interact(["*sta\n", 3], []))
		attenuator = re.search(r"\bAttenuator:[ \t]*(On|Off)\b", status, re.IGNORECASE)
		index = re.search(r"\bCurrent Scale:[ \t]*(\d+)\b", status, re.IGNORECASE)
		auto = re.search(r"AutoScale:\s*(On|Off)\b", status, re.IGNORECASE)
		scale = None
		if index is not None and auto is not None and int(index[1]) < len(self.pwr_scales):
			scale = (self.pwr_scales[int(index[1])], auto[1].lower() == "on")

		offset = re.search(r"\bZero Offset:[ \t]*([^\s]+)", status, re.IGNORECASE)
		if offset is not None:
			try:
				value = float(offset[1])
			except ValueError:
				pass
			else:
				if value != 0:
					self._zero_enabled = True
				elif self._zero_offset_active:
					# A zero-valued offset alone does not identify the mode.
					self._zero_enabled = None
				self._zero_offset_active = value != 0
		attenuator_enabled = attenuator[1].lower() == "on" if attenuator is not None else None
		return attenuator_enabled, scale, self.zero
	
	@scale.setter
	def scale(self, value):
		if value in self.scale_options:
			# The label is a power value; SSA expects the identifier without W.
			identifier = value if value == "Auto" else value[:-1]
			self.interact([f"*ssa {identifier}\n", 1])

	@property
	def zero(self):
		"""Return the last acknowledged zero state on this connection, if known."""
		return self._zero_enabled if self.connected else None

	@zero.setter
	def zero(self, enabled):
		if self.connected:
			# STA reports an offset value, which cannot distinguish an enabled
			# zero-valued correction from a disabled correction.
			self._zero_enabled = None
			self._zero_offset_active = False
			replies = self.interact([f"*eoa {int(bool(enabled))}\n", 1], [])
			if any(reply.strip().upper() == "ACK" for reply in replies):
				self._zero_enabled = bool(enabled)

	@property
	def headtype(self):
		#returns the type of the head, e.g. '818P'
		sta = self.interact(["*sta\n", 3],[""])[0]
		interim = self.parsestats(sta,("Head Serial Number", "\r"))
		t1 = interim.find('\t')
		t2 = interim.find('\t', t1+1)
		#print("Headtype interim", interim, t1, t2)
		return interim[t1+1:t2] + "(S/N:" + interim[:t1] + ")" if t1 >= 0 and t2 >= 0 else "Unknown"
