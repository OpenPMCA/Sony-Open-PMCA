import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QToolButton, QVBoxLayout, QWidget)

from pmca import frames

from .runtime import run_job
from .widgets import ElidedLabel, Hairline, muted, page_layout, primary, styled, title

CHOOSE = 'Choose folder…'


class FrameRow(QWidget):
 def __init__(self, path, page):
  QWidget.__init__(self)
  self.path = path
  self.ok, note = frames.check(path)
  outer = QVBoxLayout(self)
  outer.setContentsMargins(0, 0, 0, 0)
  outer.setSpacing(0)
  outer.addWidget(Hairline())
  row = QHBoxLayout()
  row.setContentsMargins(0, 9, 10, 9)
  row.setSpacing(12)
  thumb = QLabel()
  thumb.setFixedSize(66, 44)
  thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
  picture = QPixmap(path)
  if not picture.isNull():
   thumb.setPixmap(picture.scaled(66, 44, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
  row.addWidget(thumb)
  text = QVBoxLayout()
  text.setSpacing(1)
  text.addWidget(styled(QLabel(os.path.basename(path)), weight=QFont.Weight.DemiBold))
  self.note = ElidedLabel(note)
  if self.ok:
   self.note.setForegroundRole(self.note.palette().ColorRole.PlaceholderText)
  else:
   self.note.setStyleSheet('color: #D9534F;')
  text.addWidget(self.note)
  row.addLayout(text, 1)
  remove = QToolButton()
  remove.setText('✕')
  remove.setAccessibleName('Remove %s' % os.path.basename(path))
  remove.clicked.connect(lambda: page.remove(self))
  row.addWidget(remove)
  outer.addLayout(row)


class FramesPage(QWidget):
 """PNG frames for BoothLab: to the camera's card over USB, or to the camera over Wi-Fi."""

 def __init__(self, window):
  QWidget.__init__(self)
  self.window_ = window
  self.rows = []
  self.working = False
  layout = page_layout(self)

  top = QHBoxLayout()
  top.setSpacing(8)
  top.addWidget(title('Frames'), 1)
  self.templates_button = QPushButton('Save templates…')
  self.templates_button.clicked.connect(self.save_templates)
  top.addWidget(self.templates_button)
  self.add_button = QPushButton('Add frames…')
  self.add_button.clicked.connect(self.add_files)
  top.addWidget(self.add_button)
  layout.addLayout(top)
  layout.addSpacing(16)

  scroll = QScrollArea()
  scroll.setWidgetResizable(True)
  scroll.setFrameShape(QScrollArea.Shape.NoFrame)
  self.list = QWidget()
  self.list_layout = QVBoxLayout(self.list)
  self.list_layout.setContentsMargins(0, 0, 0, 0)
  self.list_layout.setSpacing(0)
  self.empty = muted('No frames added.')
  self.list_layout.addWidget(self.empty)
  self.list_layout.addStretch(1)
  scroll.setWidget(self.list)
  layout.addWidget(scroll, 1)

  layout.addWidget(Hairline())
  layout.addSpacing(12)
  card = QHBoxLayout()
  card.setSpacing(8)
  self.cards = QComboBox()
  self.cards.setMinimumWidth(240)
  card.addWidget(self.cards, 1)
  self.copy_button = primary(QPushButton('Copy to card'))
  self.copy_button.clicked.connect(self.copy)
  card.addWidget(self.copy_button)
  layout.addLayout(card)
  layout.addSpacing(8)
  wifi = QHBoxLayout()
  wifi.setSpacing(8)
  self.address = QLineEdit()
  self.address.setPlaceholderText('Camera address, e.g. 192.168.1.23:8080')
  self.address.textChanged.connect(self.refresh_controls)
  wifi.addWidget(self.address, 1)
  self.send_button = QPushButton('Send over Wi-Fi')
  self.send_button.clicked.connect(self.send)
  wifi.addWidget(self.send_button)
  layout.addLayout(wifi)
  layout.addSpacing(10)
  self.message = ElidedLabel('')
  layout.addWidget(self.message)
  self.find_cards()

 def showEvent(self, event):
  QWidget.showEvent(self, event)
  self.find_cards()

 # list
 def add(self, paths):
  known = {row.path for row in self.rows}
  for path in paths:
   if path in known:
    continue
   known.add(path)
   row = FrameRow(path, self)
   self.rows.append(row)
   self.list_layout.insertWidget(self.list_layout.count() - 1, row)
  self.refresh_controls()

 def remove(self, row):
  self.rows.remove(row)
  row.deleteLater()
  self.refresh_controls()

 def ready(self):
  return [row.path for row in self.rows if row.ok]

 def find_cards(self):
  chosen = self.cards.currentData()
  self.cards.blockSignals(True)
  self.cards.clear()
  for root in frames.find_cards():
   self.cards.addItem(root, root)
  if chosen and self.cards.findData(chosen) < 0:
   self.cards.addItem(chosen, chosen)
  self.cards.addItem(CHOOSE, None)
  if chosen:
   self.cards.setCurrentIndex(self.cards.findData(chosen))
  self.cards.blockSignals(False)

 def refresh_controls(self):
  self.empty.setVisible(not self.rows)
  some = bool(self.ready()) and not self.working
  self.copy_button.setEnabled(some)
  self.send_button.setEnabled(some and bool(self.address.text().strip()))
  self.add_button.setEnabled(not self.working)

 # actions
 def add_files(self):
  paths, _ = QFileDialog.getOpenFileNames(self.window_, 'Choose frames', os.path.expanduser('~'), 'PNG images (*.png)')
  if paths:
   self.add(paths)

 def save_templates(self):
  folder = QFileDialog.getExistingDirectory(self.window_, 'Save templates in', os.path.expanduser('~/Desktop'))
  if not folder:
   return
  self._run(lambda emit: frames.write_templates(folder),
            lambda paths: 'Saved %d templates in %s.' % (len(paths), folder), 'Saving templates')

 def card_root(self):
  root = self.cards.currentData()
  if root:
   return root
  root = QFileDialog.getExistingDirectory(self.window_, 'Choose the camera’s card', '/Volumes' if os.path.isdir('/Volumes') else os.path.expanduser('~'))
  if root:
   self.cards.insertItem(0, root, root)
   self.cards.setCurrentIndex(0)
  return root

 def copy(self):
  root, paths = self.card_root(), self.ready()
  if not root:
   return
  self._run(lambda emit: frames.copy_to_card(paths, root),
            lambda names: 'Copied %d to %s. Eject the card before unplugging.' % (len(names), os.path.join(root, frames.FOLDER)),
            'Copying')

 def send(self):
  address, paths = self.address.text(), self.ready()
  self._run(lambda emit: frames.send_wifi(paths, address),
            lambda answers: ' · '.join(answers), 'Sending to %s' % address)

 def _run(self, work, describe, first):
  self.working = True
  self.refresh_controls()
  self.message.setText('%s…' % first)

  def done(value):
   self.working = False
   self.message.setText(describe(value))
   self.refresh_controls()

  def failed(error):
   self.working = False
   self.message.setText('Failed: %s' % error)
   self.refresh_controls()

  run_job(work, done, failed)
