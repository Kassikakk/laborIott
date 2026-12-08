from laborIott.instruments.instrument import Instrument
from ctypes import create_string_buffer
from math import isfinite
from time import monotonic, sleep


class Newport1830(Instrument):
	scale_options = ("Auto", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8")
	READ_DONE = 0x80
	POWER_POLL_INTERVAL = 0.010
	POWER_READY_TIMEOUT = 0.300


	def __init__(self, adapter, **kwargs):
		
		self.buflen = 128
		self.buf = create_string_buffer(self.buflen) #this length should be enough
		self.devID = None
		
		super().__init__(adapter, "Newport1830", **kwargs)
		
		

	def connect(self):
		if not super().connect():
			return False
		self.interact("newp_usb_init_system()")
		self.interact("newp_usb_init_product(0xCEC7)")	
		devinfo = self.interact("newp_usb_get_device_info(byref(c_char*%d))" % self.buflen, [0,[b""]])[1] #self.buf.value
		
		devinfo = b"".join(devinfo) #muudame listi bytestringiks

		
		if len(devinfo) > 0 and devinfo[0] != 0: #siis midagi on taga
			#kuigi len(devinfo) kipub igal juhul 128 olema
			#Leiame ID, millega edasisi toiminguid teha
			self.devID = int(devinfo[:devinfo.find(b',')])
			return True
		else:
			return False



			
		

	def __del__(self):
		self.interact("newp_usb_uninit_system()")
		
		
	def _send_ascii(self, command):
		wire = command + b"\n"
		sent = self.interact(
			f"newp_usb_send_ascii({self.devID}, c_char_p({wire!r}), c_ulong({len(wire)}))"
		)
		return bool(sent) and sent[0] >= 0

	def _query_ascii(self, command):
		if not self._send_ascii(command):
			return b""

		reply = self.interact(
			f"newp_usb_get_ascii({self.devID}, byref(c_char*{self.buflen}), "
			f"{self.buflen}, byref(c_ulong))"
		)
		if not reply or reply[0] < 0:
			return b""
		_, buffer, length = reply
		if not 0 < length <= self.buflen:
			return b""
		return b"".join(buffer[:length]).rstrip(b"\x00").strip()

	@property
	def power(self):
		if not self.connected or self.devID is None:
			return 0

		deadline = monotonic() + self.POWER_READY_TIMEOUT
		while monotonic() < deadline:
			try:
				status = int(self._query_ascii(b"Q?"))
			except ValueError:
				return 0
			if not 0 <= status <= 255:
				return 0

			remaining = deadline - monotonic()
			if remaining <= 0:
				break
			if status & self.READ_DONE:
				# D? returns the latest acquisition and clears Read Done.
				try:
					reading = float(self._query_ascii(b"D?"))
				except ValueError:
					return 0
				return reading if isfinite(reading) else 0

			sleep(min(self.POWER_POLL_INTERVAL, remaining))
		return 0
	
	@property
	def wl(self):
		if self.devID is not None:
			self.interact("newp_usb_send_ascii(%d, c_char_p(b'W?'), c_ulong(2))" % self.devID)
			wlr = self.interact("newp_usb_get_ascii(%d, byref(c_char*%d), %d, byref(c_ulong))" % (self.devID, self.buflen, self.buflen),[0,[b"0\n"]])[1]
			wlr = b"".join(wlr)
			try:
				return int(wlr[:wlr.find(b'\n')])
			except ValueError:
				return 0
		else:
			return 0
			
	@wl.setter
	def wl(self,value):
		if self.devID is not None and value > 200 and value < 1500:
			self.interact("newp_usb_send_ascii(%d, c_char_p(b'W%d'), c_ulong(5))" % (self.devID, value))
			
	@property
	def attenuator(self):
		if not self.connected or self.devID is None:
			return None
		return {b"0": False, b"1": True}.get(self._query_ascii(b"A?"))
	
	@attenuator.setter
	def attenuator(self, value):
		if self.devID is not None:
			ivalue = 1 if value else 0
			self.interact("newp_usb_send_ascii(%d, c_char_p(b'PM:ATT %d'), c_ulong(8))" % (self.devID, ivalue))
			
	@property
	def scale(self):
		if not self.connected or self.devID is None:
			return None
		auto = self._query_ascii(b"PM:AUTO?")
		try:
			range_number = int(self._query_ascii(b"R?"))
		except ValueError:
			return None
		if auto in (b"0", b"1") and 1 <= range_number <= 8:
			return (f"R{range_number}", auto == b"1")
		return None

	
	@scale.setter
	def scale(self, value):
		if self.connected and self.devID is not None and value in (*self.scale_options, "R0"):
			self._send_ascii(b"R0" if value == "Auto" else value.encode("ascii"))

	@property
	def zero(self):
		"""Return the meter's zero-correction state, or None if unavailable."""
		if not self.connected or self.devID is None:
			return None
		return {b"0": False, b"1": True}.get(self._query_ascii(b"Z?"))

	@zero.setter
	def zero(self, enabled):
		if self.connected and self.devID is not None:
			self._send_ascii(b"Z1" if enabled else b"Z0")

