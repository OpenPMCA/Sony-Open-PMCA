import unittest

from pmca.commands.usb import UsbDriverList
from pmca.usb.driver import BaseUsbContext, UsbDeviceHandle, USB_CLASS_PTP

CAMERA = UsbDeviceHandle(None, 0x054c, 0x0994)


class StubContext(BaseUsbContext):
 def __init__(self, name, devices):
  super(StubContext, self).__init__(name, USB_CLASS_PTP)
  self.devices = devices

 def listDevices(self, vendor):
  return self.devices

 def openDevice(self, device):
  return self.name


def openedBy(native, libusb):
 with UsbDriverList(StubContext('Windows-MTP', native), StubContext('libusb-MTP', libusb)) as drivers:
  return [drv for _, _, drv in drivers.listDevices(0x054c)]


class UsbDriverListTests(unittest.TestCase):
 def test_camera_seen_by_native_and_libusb_is_listed_once(self):
  self.assertEqual(openedBy([CAMERA], [CAMERA]), ['Windows-MTP'])

 def test_two_identical_cameras_are_still_listed_twice(self):
  self.assertEqual(openedBy([CAMERA] * 2, [CAMERA] * 2), ['Windows-MTP'] * 2)

 def test_camera_with_generic_driver_is_listed_by_libusb(self):
  self.assertEqual(openedBy([], [CAMERA]), ['libusb-MTP'])

 def test_second_camera_only_libusb_can_see_is_kept(self):
  self.assertEqual(openedBy([CAMERA], [CAMERA] * 2), ['Windows-MTP', 'libusb-MTP'])
