import logging
import os
from functools import partial
from queue import Empty, Queue
from threading import Event, Lock, Thread
from time import monotonic

import numpy as np
from PyQt5.QtCore import QCoreApplication


from .VInst import VInst

logger = logging.getLogger(__name__)


def localPath(filename):
	return os.path.join(os.path.dirname(os.path.abspath(__file__)),filename)



class Powerm_VI(VInst):

	use_power_worker = False
	attenuator_read_only = False
	controls_poll_interval = 2.0

	def __init__(self, refname, instrument, adapter):

		
		super().__init__(localPath('Powermeter.ui'),refname, instrument, adapter)
		#this also makes the first connection so make sure when to actually call it

		self.ydata = []
		self.collecting = False
		self.dataQ = Queue()
		self._data_lock = Lock()
		self._series_version = 0
		self._latest_power = None
		self._settings = None
		self._displayed_settings = None
		self._displayed_series = None
		self._closing = False
		self.scaleCombo.addItems(getattr(instrument, "scale_options", ("Auto",)))
		self.scaleCombo.setPlaceholderText("Unknown")
		self.scaleCombo.setCurrentIndex(-1)

		if not self.use_power_worker:
			self.pwrWlEdit.setText("{:.1f}".format(self.instrum.wl))
			self._refresh_controls()
				
		#external stuff
		self.dsbl += [self.pwrWlButt, self.startButt, self.resetButt,
					  self.scaleCombo, self.zeroButt]
		if self.attenuator_read_only:
			self.attnChk.setEnabled(False)
			self.attnChk.setToolTip("Change the attenuator on the meter. This button shows its state.")
		else:
			self.dsbl.append(self.attnChk)

		#connects
		self.pwrWlButt.clicked.connect(lambda: self.setPwrWL(self.pwrWlEdit.text()))
		self.startButt.clicked.connect(lambda: self.setCollect(not self.collecting))
		self.resetButt.clicked.connect(self.resetSeries)
		self.attnChk.clicked.connect(self.attnChange)
		self.scaleCombo.textActivated.connect(self.setScale)
		self.zeroButt.clicked.connect(self.setZero)

		if self.use_power_worker:
			self._worker_name = f"{refname} acquisition"
			self._stop_worker = Event()
			QCoreApplication.instance().aboutToQuit.connect(self._stop_worker.set)
			self._start_worker()

	def _start_worker(self):
		self._closing = False
		self._commands = Queue()
		self._stop_worker.clear()
		with self._data_lock:
			self._latest_power = None
			self._settings = None
		self._worker = Thread(target=self._run_worker, name=self._worker_name)
		self._worker.start()

	def connectInstr(self, refname, instrument, adapter):
		if self.use_power_worker:
			self._connection = (instrument, self.getZMQAdapter(refname) or adapter)
		else:
			super().connectInstr(refname, instrument, adapter)

	def _read_settings(self):
		meter = self.instrum
		settings = None
		try:
			if meter.connected:
				settings = (meter.wl, *self._read_controls())
		except Exception:
			logger.exception("Power meter settings read failed")
		with self._data_lock:
			self._settings = settings

	def _read_controls(self):
		meter = self.instrum
		if not meter.connected:
			return None, None, None
		if hasattr(meter, "read_controls"):
			return meter.read_controls()
		return meter.attenuator, meter.scale, meter.zero

	def _poll_attenuator(self):
		meter = self.instrum
		try:
			attenuator = meter.attenuator if meter.connected else None
		except Exception:
			logger.exception("Power meter attenuator read failed")
			attenuator = None
		with self._data_lock:
			if not meter.connected:
				self._settings = None
			elif self._settings is not None:
				wavelength, _, scale, zero = self._settings
				self._settings = (wavelength, attenuator, scale, zero)

	def _run_worker(self):
		try:
			instrument, adapter = self._connection
			self.instrum = instrument(adapter)
			self._read_settings()
			next_check = monotonic() + self.controls_poll_interval
			while not self._stop_worker.is_set():
				try:
					command = self._commands.get_nowait()
				except Empty:
					if self.attenuator_read_only and monotonic() >= next_check:
						self._poll_attenuator()
						next_check = monotonic() + self.controls_poll_interval
					self._acquire()
				else:
					try:
						command()
						self._read_settings()
					except Exception:
						logger.exception("Power meter command failed")
		except Exception:
			logger.exception("Power meter worker stopped unexpectedly")
		finally:
			if self.instrum is not None and self.instrum.connected:
				self.instrum.disconnect()

	def _acquire(self):
		with self._data_lock:
			if not self._commands.empty() or self._stop_worker.is_set():
				return
			version = self._series_version
		try:
			value = self.instrum.power if self.instrum.connected else None
		except Exception:
			logger.exception("Power meter read failed")
			value = None
		with self._data_lock:
			self._latest_power = value * 1e6 if type(value) is float else None
			if (self._latest_power is not None and self.collecting
					and version == self._series_version and not self._stop_worker.is_set()):
				self.ydata.append(self._latest_power)
		if type(value) is not float:
			self._stop_worker.wait(0.05)

	def _queue_command(self, command):
		if not self._closing:
			self._commands.put(command)

	def _set_meter_attribute(self, name, value):
		setattr(self.instrum, name, value)

	def _set_meter_connection(self, connect):
		with self._data_lock:
			self._latest_power = None
			self._settings = None
		if connect:
			self.instrum.connect()
		else:
			self.instrum.disconnect()

	def onReconnect(self):
		if self.use_power_worker:
			self._queue_command(partial(self._set_meter_connection, self.connButt.isChecked()))
		else:
			super().onReconnect()
			self._refresh_controls()

	def onTimer(self):
		if self.use_power_worker:
			if self._closing:
				if not self._worker.is_alive():
					self.close()
				return
			if self.instrum is not None:
				super().onTimer()
			with self._data_lock:
				power, settings = self._latest_power, self._settings
				series = (self._series_version, len(self.ydata))
				samples = self.ydata.copy() if series != self._displayed_series else None
			self.pwrLabel.setText("{:.2f} uW".format(power) if power is not None else "—")
			if settings is not self._displayed_settings:
				previous = self._displayed_settings
				self._displayed_settings = settings
				wavelength, attenuator, scale, zero = settings or (None, None, None, None)
				self._display_controls(attenuator, scale, zero)
				if wavelength is not None and (previous is None or wavelength != previous[0]):
					self.pwrWlEdit.setText("{:.1f}".format(wavelength))
			if samples is not None:
				self._display_statistics(samples)
				self._displayed_series = series
			return

		super().onTimer()
		if monotonic() >= self._next_controls_check:
			self._refresh_controls()
		value = self.instrum.power
		if type(value) is float:
			valuW = value*1e6 #measure in uW
			self.pwrLabel.setText("{:.2f} uW".format(valuW))
			if self.collecting:
				self.ydata.append(valuW)
				self._display_statistics(self.ydata)

	def _display_statistics(self, samples):
		self.NLabel.setText(str(len(samples)))
		self.meanLabel.setText(str(np.mean(samples)) if samples else "0")
		self.stdevLabel.setText(str(float('%.2g' % np.std(samples))) if samples else "0")

	def setPwrWL(self, value):
		#try to convert to float
		try:
			newWL = float(value)
		except ValueError:
			print("not floatable")
			return 
		if self.use_power_worker:
			self._queue_command(partial(self._set_meter_attribute, 'wl', newWL))
		else:
			self.instrum.wl = newWL
			self.pwrWlEdit.setText("{:.1f}".format(self.instrum.wl))

		
	def attnChange(self):
		if self.attenuator_read_only or self.instrum is None:
			return
		value = self.attnChk.isChecked()
		if self.use_power_worker:
			self._queue_command(partial(self._set_meter_attribute, 'attenuator', value))
		else:
			if self.instrum.connected:
				self.instrum.attenuator = value
			self._refresh_controls()

		
	def _display_scale(self, scale):
		if scale is None:
			self.scaleCombo.setCurrentIndex(-1)
		else:
			self.scaleCombo.setCurrentIndex(self.scaleCombo.findText("Auto" if scale[1] else scale[0]))

	def _display_controls(self, attenuator, scale, zero):
		self.attnChk.setChecked(attenuator is True)
		self.attnChk.setText(f"Attn: {self._state_label(attenuator)}")
		self._display_scale(scale)
		self._display_zero(zero)

	def _refresh_controls(self):
		self._display_controls(*self._read_controls())
		self._next_controls_check = monotonic() + self.controls_poll_interval

	def setScale(self, value):
		if self.instrum is None or not self.instrum.connected:
			self._display_scale(None)
			return
		if self.use_power_worker:
			self._queue_command(partial(self._set_meter_attribute, 'scale', value))
		else:
			self.instrum.scale = value
			self._refresh_controls()

	def aScaleChange(self):
		self.setScale("Auto")

	def _display_zero(self, enabled):
		self.zeroButt.setChecked(enabled is True)
		self.zeroButt.setText(f"Zero: {self._state_label(enabled)}")

	@staticmethod
	def _state_label(enabled):
		if enabled is None:
			return "Unknown"
		return "On" if enabled else "Off"

	def setZero(self, enabled):
		if self.instrum is None or not self.instrum.connected:
			self._display_zero(None)
		elif self.use_power_worker:
			self._queue_command(partial(self._set_meter_attribute, 'zero', enabled))
		else:
			self.instrum.zero = enabled
			self._refresh_controls()

		
	def setCollect(self, state, clearOnStart = False):
		with self._data_lock:
			if self.collecting != state or (state and clearOnStart):
				self._series_version += 1
			if state and clearOnStart:
				self.ydata = []
			self.collecting = state
		self.startButt.setText("Pause" if state else "Cont")


	def resetSeries(self):
		if not self.collecting:
			self.startButt.setText("Start")
		with self._data_lock:
			self._series_version += 1
			self.ydata = []
	
	def getData(self,meanDevOnly = True):
		with self._data_lock:
			samples = self.ydata.copy()
		if meanDevOnly:
			self.dataQ.put((np.mean(samples), np.var(samples)) if samples else (np.nan, np.nan))
		else:
			self.dataQ.put(samples.copy())
		return samples

		
	def setExternal(self, state):
		#stop collecting (thread remains working)  
		self.setCollect(False)
		self.resetSeries()
		super().setExternal(state)

	def closeEvent(self, event):
		if self.use_power_worker:
			self._closing = True
			self._stop_worker.set()
			if self._worker.is_alive():
				event.ignore()
				return
			self.timer.stop()
		super().closeEvent(event)

	def showEvent(self, event):
		if self.use_power_worker and self._closing and not self.timer.isActive():
			self._start_worker()
			self.timer.start()
		super().showEvent(event)

	def getStatus(self):
		#returns the status of the instrument, if it has one
		super().getStatus()
		if self.use_power_worker:
			with self._data_lock:
				power, settings, samples = self._latest_power, self._settings, self.ydata.copy()
			wavelength, attenuator, scale, zero = settings or (None, None, None, None)
			self.statusDict['Powermeter'] = {
				'Current reading': "{:.2f} uW".format(power) if power is not None else 'Unavailable',
				'Wavelength': "{:.1f}".format(wavelength) if wavelength is not None else 'Unavailable',
				'Attenuator': attenuator if attenuator is not None else 'Unavailable',
				'Zero': self._state_label(zero),
				'Scale': "{},{}".format(scale[0], 'Auto' if scale[1] else 'Fixed')
					if isinstance(scale, tuple) else 'Unavailable',
				'Number of readings': len(samples),
				'Mean': "{:.2f}".format(np.mean(samples)) if samples else '0',
				'Stdev': "{:.2f}".format(np.std(samples)) if samples else '0',
			}
			return self.statusDict
		power = self.instrum.power
		attenuator, scale, zero = self._read_controls()
		self.statusDict['Powermeter']= {'Current reading':"{:.2f} uW".format(power*1e6),
								  'Wavelength': "{:.1f}".format(self.instrum.wl),
								  'Attenuator': attenuator if attenuator is not None else 'Unavailable',
								  'Zero': self._state_label(zero),
								  'Scale': "{},{}".format(scale[0], 'Auto' if scale[1] else 'Fixed')
									if scale is not None else 'Unavailable',
								  'Number of readings': len(self.ydata),
								  'Mean': "{:.2f}".format(np.mean(self.ydata)) if len(self.ydata) else '0',	
								  'Stdev': "{:.2f}".format(np.var(self.ydata)) if len(self.ydata) else '0'}
		return self.statusDict
