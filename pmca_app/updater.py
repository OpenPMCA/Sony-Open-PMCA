"""Self-update from GitHub releases: check, download, verify, swap the app in place. Qt-free."""
import hashlib
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
from collections import namedtuple
from urllib import request as urllib_request

import certifi

from pmca.appstore.github import GithubApi
from pmca.appstore.recipelab import HttpsRedirectHandler

REPO = ('OpenPMCA', 'Sony-Open-PMCA')
RELEASES_URL = 'https://github.com/%s/%s/releases/latest' % REPO
SUFFIXES = {'win32': 'windows-x64.exe', 'darwin': 'macos-arm64.zip', 'linux': 'linux-x86_64.AppImage'}
CASKROOMS = ('/opt/homebrew/Caskroom/sony-open-pmca', '/usr/local/Caskroom/sony-open-pmca')

Update = namedtuple('Update', 'version, name, url, sums_url')
# kind 'auto': target is replaced in place. 'brew' and 'manual': the user updates.
Plan = namedtuple('Plan', 'kind, target')


def parse_version(text):
 try:
  return tuple(int(part) for part in text.lstrip('v').split('.'))
 except (AttributeError, ValueError):
  return None


def find_update(current, release, system=sys.platform):
 """Return an Update if the release is newer than current and has a file for this system."""
 version = str(release.get('tag_name') or '').lstrip('v')
 latest, running = parse_version(version), parse_version(current)
 if not latest or not running or latest <= running or system not in SUFFIXES:
  return None
 assets = {a.get('name'): a.get('browser_download_url') for a in release.get('assets') or []}
 name = 'Sony-Open-PMCA-%s-%s' % (version, SUFFIXES[system])
 prefix = 'https://github.com/%s/%s/releases/download/v%s/' % (REPO + (version,))
 if not all(str(assets.get(n)).startswith(prefix) for n in (name, 'SHA256SUMS')):
  return None
 return Update(version, name, assets[name], assets['SHA256SUMS'])


def check(current):
 return find_update(current, GithubApi(*REPO).request('/releases/latest'))


def install_plan(system=sys.platform, frozen=None, executable=None, environ=None):
 """Decide whether this copy of the app can replace itself."""
 frozen = getattr(sys, 'frozen', False) if frozen is None else frozen
 executable = Path(executable or sys.executable)
 environ = os.environ if environ is None else environ
 manual = Plan('manual', None)
 if not frozen:
  return manual
 if system == 'win32':
  target = executable
 elif system == 'linux' and environ.get('APPIMAGE'):
  target = Path(environ['APPIMAGE'])
 elif system == 'darwin' and len(executable.parents) > 2 and executable.parents[2].suffix == '.app':
  target = executable.parents[2]
  # A translocated app runs from a read-only copy; the real bundle is unknown.
  if 'AppTranslocation' in str(target):
   return manual
  if target.parent == Path('/Applications') and any(os.path.isdir(p) for p in CASKROOMS):
   return Plan('brew', target)
 else:
  return manual
 # os.access ignores Windows ACLs (Program Files looks writable), so create a file to find out.
 try:
  with tempfile.TemporaryFile(dir=str(target.parent)):
   pass
 except OSError:
  return manual
 return Plan('auto', target)


def _open(url):
 if not url.startswith('https://'):
  raise ValueError('Refusing a non-HTTPS update URL: %s' % url)
 context = ssl.create_default_context(cafile=certifi.where())
 opener = urllib_request.build_opener(HttpsRedirectHandler(), urllib_request.HTTPSHandler(context=context))
 return opener.open(urllib_request.Request(url, headers={'User-Agent': 'Sony-Open-PMCA'}), timeout=30)


def expected_digest(sums, name):
 for line in sums.splitlines():
  parts = line.split()
  if len(parts) == 2 and parts[1].lstrip('*') == name:
   return parts[0].lower()
 raise ValueError('SHA256SUMS has no entry for %s' % name)


def download(update, directory, progress=None):
 """Download the release file into directory and verify it against SHA256SUMS."""
 with _open(update.sums_url) as response:
  digest = expected_digest(response.read().decode('utf-8'), update.name)
 path = Path(directory) / update.name
 actual = hashlib.sha256()
 done = 0
 with _open(update.url) as response, open(str(path), 'wb') as f:
  total = int(response.headers.get('Content-Length') or 0)
  while True:
   chunk = response.read(64 * 1024)
   if not chunk:
    break
   f.write(chunk)
   actual.update(chunk)
   done += len(chunk)
   if progress:
    progress(done, total)
 if actual.hexdigest() != digest:
  path.unlink()
  raise ValueError('The downloaded update does not match its checksum.')
 return path


def _swap(new, target):
 """Move new to target, keeping the old copy as target.old until the next start."""
 old = target.with_name(target.name + '.old')
 _remove(old)
 os.rename(str(target), str(old))  # a running Windows exe can be renamed, not deleted
 try:
  os.rename(str(new), str(target))
 except OSError:
  os.rename(str(old), str(target))
  raise


def _remove(path):
 try:
  if path.is_dir():
   shutil.rmtree(str(path))
  else:
   path.unlink()
 except OSError:
  pass


def cleanup(plan=None):
 """Delete what the previous update left behind."""
 plan = plan or install_plan()
 if plan.kind == 'auto':
  _remove(plan.target.with_name(plan.target.name + '.old'))


def install(update, plan, progress=None, system=sys.platform):
 """Download and swap in the new version. Raises and leaves the app unchanged on failure."""
 # Same directory as the target, so the final rename never crosses volumes.
 staging = Path(tempfile.mkdtemp(prefix='.pmca-update-', dir=str(plan.target.parent)))
 try:
  new = download(update, staging, progress)
  if system == 'darwin':
   subprocess.check_call(['ditto', '-x', '-k', str(new), str(staging)])
   new = staging / 'Sony Open PMCA.app'
   subprocess.check_call(['codesign', '--verify', '--deep', '--strict', str(new)])
  else:
   os.chmod(str(new), 0o755)
  _swap(new, plan.target)
 finally:
  shutil.rmtree(str(staging), ignore_errors=True)


def relaunch_env(environ=None):
 """Environment for starting a new instance of a PyInstaller app."""
 env = dict(os.environ if environ is None else environ)
 env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
 original = env.pop('LD_LIBRARY_PATH_ORIG', None)
 if original is not None:
  env['LD_LIBRARY_PATH'] = original
 elif getattr(sys, 'frozen', False):
  env.pop('LD_LIBRARY_PATH', None)
 return env


def relaunch(plan, system=sys.platform):
 command = ['open', '-n', str(plan.target)] if system == 'darwin' else [str(plan.target)]
 subprocess.Popen(command, env=relaunch_env())
