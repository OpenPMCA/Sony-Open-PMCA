import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from .. import state as st
from .activity_page import ActivityPage
from .apps_page import AppsPage
from .camera_page import CameraPage
from .frames_page import FramesPage
from .runtime import CameraMonitor, run_job
from .tools_page import ToolsPage
from .widgets import BUTTON_STYLE, StatusDot, primary, styled

STYLE = BUTTON_STYLE + '''
QWidget#sidebar { border-right: 1px solid palette(mid); }
QListWidget#nav { border: none; background: transparent; outline: none; }
QListWidget#nav::item { padding: 7px 12px; border-radius: 6px; margin: 1px 0; }
QListWidget#nav::item:selected { background: palette(highlight); color: palette(highlighted-text); }
'''

PAGES = ('Camera', 'Apps', 'Frames', 'Activity', 'Tools')
CONTENT_WIDTH = 860


class MainWindow(QMainWindow):
 def __init__(self, backend, version='', logo=None):
  QMainWindow.__init__(self)
  self.backend = backend
  self.state = st.NO_CAMERA
  self.busy = False
  self._reading = False
  self.monitor = None
  self.version = version
  self.update_info = None
  self.setWindowTitle('Sony Open PMCA')
  self.resize(1000, 680)
  self.setMinimumSize(820, 560)
  self.setStyleSheet(STYLE)

  root = QWidget()
  self.setCentralWidget(root)
  row = QHBoxLayout(root)
  row.setContentsMargins(0, 0, 0, 0)
  row.setSpacing(0)

  side = QWidget()
  side.setObjectName('sidebar')
  side.setFixedWidth(196)
  column = QVBoxLayout(side)
  column.setContentsMargins(12, 18, 12, 14)
  column.setSpacing(0)
  brand = QHBoxLayout()
  brand.setContentsMargins(8, 0, 0, 0)
  brand.setSpacing(8)
  if logo and os.path.isfile(logo):
   mark = QLabel()
   mark.setPixmap(QPixmap(logo).scaled(22, 22, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
   brand.addWidget(mark)
  brand.addWidget(styled(QLabel('Open PMCA'), weight=QFont.Weight.DemiBold))
  brand.addStretch(1)
  column.addLayout(brand)
  column.addSpacing(18)
  self.nav = QListWidget()
  self.nav.setObjectName('nav')
  self.nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
  for name in PAGES:
   self.nav.addItem(QListWidgetItem(name))
  column.addWidget(self.nav, 1)

  self.update_button = primary(QPushButton())
  self.update_button.clicked.connect(self.start_update)
  self.update_button.hide()
  column.addWidget(self.update_button)
  column.addSpacing(10)

  status = QHBoxLayout()
  status.setContentsMargins(8, 0, 0, 0)
  status.setSpacing(8)
  self.dot = StatusDot()
  self.status_text = styled(QLabel('No camera'), size=-1)
  status.addWidget(self.dot)
  status.addWidget(self.status_text, 1)
  column.addLayout(status)
  if version:
   column.addSpacing(4)
   version_label = styled(QLabel('Version %s' % version), size=-2, muted=True)
   version_label.setContentsMargins(26, 0, 0, 0)
   column.addWidget(version_label)
  row.addWidget(side)

  self.stack = QStackedWidget()
  self.camera_page = CameraPage(self)
  self.apps_page = AppsPage(self)
  self.frames_page = FramesPage(self)
  self.activity_page = ActivityPage(self)
  self.tools_page = ToolsPage(self)
  for page in (self.camera_page, self.apps_page, self.frames_page, self.activity_page, self.tools_page):
   self.stack.addWidget(page)
  # The log uses all the width it gets; the other pages stay readable on wide screens.
  for page in (self.camera_page, self.apps_page, self.frames_page, self.tools_page):
   page.setMaximumWidth(CONTENT_WIDTH)
  row.addWidget(self.stack, 1)

  self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
  self.nav.setCurrentRow(0)
  for index in range(len(PAGES)):
   QShortcut(QKeySequence('Ctrl+%d' % (index + 1)), self, activated=lambda i=index: self.nav.setCurrentRow(i))

  self.apps_page.set_apps(self.backend.load_catalog())

 # lifecycle
 def start(self):
  self.monitor = CameraMonitor(self.backend.poll)
  self.monitor.status.connect(self.on_status)
  self.monitor.start()
  run_job(lambda emit: self.backend.sync_catalog(), lambda value: self.apps_page.set_apps(value[0]), None)

  def check(emit):
   self.backend.cleanup_update()
   return self.backend.check_update(self.version)

  run_job(check, self.offer_update,
          lambda error: print('Could not check for a new version: %s' % error))

 # self-update
 def offer_update(self, update):
  self.update_info = update
  if update:
   self.update_button.setText('Update to %s' % update.version)
   self.update_button.show()

 def start_update(self):
  update, plan = self.update_info, self.backend.install_plan()
  if plan.kind == 'brew':
   QMessageBox.information(self, 'Update with Homebrew', 'Run:  brew upgrade --cask sony-open-pmca')
   return
  if plan.kind == 'manual':
   QDesktopServices.openUrl(QUrl(self.backend.releases_url))
   return
  if QMessageBox.question(self, 'Update', 'Install version %s and restart?' % update.version) != QMessageBox.StandardButton.Yes:
   return
  if not self.begin_operation():
   return
  self.update_button.setText('Downloading…')

  def work(emit):
   self.backend.install_update(update, plan, lambda done, total: emit(100 * done / total if total else None, ''))

  def progress(percent, _):
   if percent is not None:
    self.update_button.setText('Downloading %d%%' % percent)

  def done(_):
   self.busy = False  # a busy window refuses to close
   try:
    self.backend.relaunch(plan)
   except OSError as error:
    QMessageBox.warning(self, 'Update installed', 'Restart the app to finish.\n\n%s' % error)
   self.close()
   QApplication.quit()

  def failed(error):
   self.end_operation()
   self.offer_update(update)
   print('Update failed: %s' % error)
   QMessageBox.warning(self, 'Update failed', str(error))
   QDesktopServices.openUrl(QUrl(self.backend.releases_url))  # so the user can still update by hand

  run_job(work, done, failed, progress)

 def closeEvent(self, event):
  if self.busy:
   QMessageBox.information(self, 'Operation running', 'Wait for the camera operation to finish before closing.')
   event.ignore()
   return
  if self.monitor:
   self.monitor.stop()
  event.accept()

 # camera state
 def on_status(self, info):
  state = st.from_status(info)
  previous, self.state = self.state, state
  if state == previous:
   return
  self.camera_page.set_state(state)
  self.apps_page.refresh_controls()
  self.tools_page.update_camera(state)
  self._update_status_line()
  if state.connected and state.kind == 'ready' and (not previous.connected or previous.identity != state.identity):
   self.refresh_details()

 def _update_status_line(self):
  state = self.state
  if self.busy:
   self.dot.set_kind('warn')
   self.status_text.setText('Working…')
  elif state.kind == 'ready':
   self.dot.set_kind('ok')
   self.status_text.setText('%s · %s' % (state.name, state.mode or 'USB'))
  elif state.kind == 'installer':
   self.dot.set_kind('warn')
   self.status_text.setText('%s · installing' % state.name)
  elif state.kind == 'unusable':
   self.dot.set_kind('warn')
   self.status_text.setText('%s · not ready' % state.name)
  else:
   self.dot.set_kind('off')
   self.status_text.setText('No camera')

 def reconnect(self):
  run_job(lambda emit: self.backend.poll(), self.on_status, None)

 def refresh_details(self):
  if self._reading or self.busy or self.state.kind != 'ready':
   return
  self._reading = True
  if self.monitor:
   self.monitor.pause(True)
  self.camera_page.set_loading(True)

  def done(props):
   self._finish_reading()
   self.camera_page.set_details(props)

  def failed(error):
   self._finish_reading()
   print('Could not read camera details: %s' % error)
   self.camera_page.set_details({})

  run_job(lambda emit: self.backend.read_details(), done, failed)

 def _finish_reading(self):
  self._reading = False
  if self.monitor and not self.busy:
   self.monitor.pause(False)

 # exclusive camera operations
 def begin_operation(self):
  if self.busy:
   return False
  self.busy = True
  if self.monitor:
   self.monitor.pause(True)
  self._sync_controls()
  return True

 def end_operation(self):
  self.busy = False
  if self.monitor:
   self.monitor.pause(False)
  self._sync_controls()
  self.reconnect()

 def _sync_controls(self):
  self.apps_page.refresh_controls()
  self.tools_page.refresh_controls()
  self.camera_page.render()
  self.update_button.setEnabled(not self.busy)
  self._update_status_line()
