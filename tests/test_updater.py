import hashlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pmca_app import updater


DOWNLOADS = 'https://github.com/OpenPMCA/Sony-Open-PMCA/releases/download/'


def release(tag, *names):
 return {'tag_name': tag, 'assets': [{'name': n, 'browser_download_url': '%s%s/%s' % (DOWNLOADS, tag, n)} for n in names]}


class Response(io.BytesIO):
 headers = {}


UPDATE = updater.Update('2.0.0', 'app.bin', 'https://example.com/app.bin', 'https://example.com/SHA256SUMS')


def serve(payload, digest):
 sums = ('%s  app.bin\n' % digest).encode()
 return lambda url: Response(sums if url.endswith('SHA256SUMS') else payload)


class FindUpdateTest(unittest.TestCase):
 def test_versions_compare_as_numbers(self):
  newer = release('v1.3.10', 'Sony-Open-PMCA-1.3.10-windows-x64.exe', 'SHA256SUMS')
  self.assertEqual(updater.find_update('1.3.9', newer, 'win32').name, 'Sony-Open-PMCA-1.3.10-windows-x64.exe')
  self.assertIsNone(updater.find_update('1.3.10', newer, 'win32'))
  self.assertIsNone(updater.find_update('1.4.0', newer, 'win32'))

 def test_each_system_gets_its_own_file(self):
  names = ['Sony-Open-PMCA-2.0.0-' + s for s in updater.SUFFIXES.values()]
  for system, suffix in updater.SUFFIXES.items():
   found = updater.find_update('1.0.0', release('v2.0.0', 'SHA256SUMS', *names), system)
   self.assertTrue(found.name.endswith(suffix))

 def test_release_without_checksums_or_file_or_version_is_ignored(self):
  self.assertIsNone(updater.find_update('1.0.0', release('v2.0.0', 'Sony-Open-PMCA-2.0.0-windows-x64.exe'), 'win32'))
  self.assertIsNone(updater.find_update('1.0.0', release('v2.0.0', 'SHA256SUMS'), 'win32'))
  self.assertIsNone(updater.find_update('1.0.0', release('nightly', 'SHA256SUMS'), 'win32'))


 def test_files_hosted_anywhere_else_are_ignored(self):
  bad = release('v2.0.0', 'Sony-Open-PMCA-2.0.0-windows-x64.exe', 'SHA256SUMS')
  bad['assets'][0]['browser_download_url'] = 'https://example.com/Sony-Open-PMCA-2.0.0-windows-x64.exe'
  self.assertIsNone(updater.find_update('1.0.0', bad, 'win32'))


class InstallPlanTest(unittest.TestCase):
 def test_source_checkout_is_never_replaced(self):
  self.assertEqual(updater.install_plan(frozen=False).kind, 'manual')

 def test_appimage_is_replaced_and_plain_linux_directory_is_not(self):
  with tempfile.TemporaryDirectory() as directory:
   image = os.path.join(directory, 'app.AppImage')
   plan = updater.install_plan('linux', True, '/usr/bin/x', {'APPIMAGE': image})
   self.assertEqual(plan, updater.Plan('auto', Path(image)))
  self.assertEqual(updater.install_plan('linux', True, '/usr/bin/x', {}).kind, 'manual')

 def test_translocated_and_homebrew_bundles_are_not_replaced(self):
  moved = '/private/var/AppTranslocation/x/d/Sony Open PMCA.app/Contents/MacOS/Sony Open PMCA'
  self.assertEqual(updater.install_plan('darwin', True, moved, {}).kind, 'manual')
  installed = '/Applications/Sony Open PMCA.app/Contents/MacOS/Sony Open PMCA'
  with patch.object(updater.os.path, 'isdir', return_value=True):
   self.assertEqual(updater.install_plan('darwin', True, installed, {}).kind, 'brew')

 def test_read_only_directory_is_manual(self):
  with patch.object(updater.tempfile, 'TemporaryFile', side_effect=PermissionError):
   self.assertEqual(updater.install_plan('win32', True, '/x/app.exe', {}).kind, 'manual')


class InstallTest(unittest.TestCase):
 def setUp(self):
  directory = tempfile.TemporaryDirectory()
  self.addCleanup(directory.cleanup)
  self.target = Path(directory.name) / 'app.bin'
  self.target.write_bytes(b'old')
  self.plan = updater.Plan('auto', self.target)

 def test_verified_download_replaces_the_app_and_cleanup_removes_the_old_copy(self):
  with patch.object(updater, '_open', serve(b'new', hashlib.sha256(b'new').hexdigest())):
   updater.install(UPDATE, self.plan, system='win32')
  self.assertEqual(self.target.read_bytes(), b'new')
  updater.cleanup(self.plan)
  self.assertEqual(os.listdir(str(self.target.parent)), ['app.bin'])

 def test_checksum_mismatch_leaves_the_app_untouched(self):
  with patch.object(updater, '_open', serve(b'tampered', hashlib.sha256(b'new').hexdigest())):
   with self.assertRaises(ValueError):
    updater.install(UPDATE, self.plan, system='win32')
  self.assertEqual(self.target.read_bytes(), b'old')
  self.assertEqual(os.listdir(str(self.target.parent)), ['app.bin'])

 def test_failed_swap_restores_the_app(self):
  real = os.rename
  def rename(source, destination):
   if destination == str(self.target) and not source.endswith('.old'):
    raise OSError('locked')
   real(source, destination)
  with patch.object(updater, '_open', serve(b'new', hashlib.sha256(b'new').hexdigest())), \
       patch.object(updater.os, 'rename', rename):
   with self.assertRaises(OSError):
    updater.install(UPDATE, self.plan, system='win32')
  self.assertEqual(self.target.read_bytes(), b'old')

 def test_plain_http_is_refused(self):
  with self.assertRaises(ValueError):
   updater._open('http://example.com/app.bin')


class RelaunchTest(unittest.TestCase):
 def test_new_instance_gets_a_clean_pyinstaller_environment(self):
  env = updater.relaunch_env({'LD_LIBRARY_PATH': '/tmp/_MEI', 'LD_LIBRARY_PATH_ORIG': '/opt/lib'})
  self.assertEqual(env, {'PYINSTALLER_RESET_ENVIRONMENT': '1', 'LD_LIBRARY_PATH': '/opt/lib'})
