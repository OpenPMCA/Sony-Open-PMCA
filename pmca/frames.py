"""BoothLab frames: checking PNGs, copying them to a camera's card, sending them to the camera over Wi-Fi,
and writing blank templates. The sizes and holes match BoothLab's Layout.java."""
import glob
import math
import os
import re
import string
import struct
import urllib.request
import zlib

FOLDER = os.path.join('BOOTHLAB', 'FRAMES')
MAX_BYTES = 4 << 20
PORT = 8080

# name: (width, height, holes as left, top, right, bottom)
LAYOUTS = {
 'single': (1500, 1000, [(150, 60, 1350, 860)]),
 'polaroid': (1050, 1250, [(60, 60, 990, 990)]),
 'duo': (1000, 1500, [(70, 70, 930, 643), (70, 673, 930, 1246)]),
 'strip': (500, 1500, [(40, 40, 460, 320), (40, 342, 460, 622), (40, 644, 460, 924), (40, 946, 460, 1226)]),
 'trio': (600, 1500, [(40, 40, 560, 387), (40, 409, 560, 756), (40, 778, 560, 1125)]),
 'grid': (1500, 1000, [(130, 40, 730, 440), (770, 40, 1370, 440), (130, 460, 730, 860), (770, 460, 1370, 860)]),
 'six': (1500, 900, [(70, 40, 503, 329), (533, 40, 966, 329), (996, 40, 1429, 329),
                     (70, 359, 503, 648), (533, 359, 966, 648), (996, 359, 1429, 648)]),
}
NAMES = {'single': 'Single', 'polaroid': 'Polaroid', 'duo': 'Duo', 'strip': 'Strip', 'trio': 'Trio', 'grid': 'Grid', 'six': 'Six'}


def png_size(path):
 """Width and height from a PNG's header, or None when the file is not a PNG."""
 try:
  with open(path, 'rb') as f:
   head = f.read(24)
 except OSError:
  return None
 if len(head) < 24 or head[:8] != b'\x89PNG\r\n\x1a\n' or head[12:16] != b'IHDR':
  return None
 return struct.unpack('>II', head[16:24])


def layouts_for(width, height):
 """The layouts a frame of this size fits: each layout has a shape of its own, except that 3:2 fits Single and Grid."""
 if width <= 0 or height <= 0:
  return []
 return [name for name, (w, h, _) in LAYOUTS.items() if abs(math.log(width / height / (w / h))) < 0.05]


def check(path):
 """(fits, note) for one file, the note saying which layouts or what is wrong."""
 size = png_size(path)
 if size is None:
  return False, 'Not a PNG'
 if os.path.getsize(path) > MAX_BYTES:
  return False, 'Larger than 4 MB'
 fits = layouts_for(*size)
 if not fits:
  return False, '%d × %d fits no layout' % size
 return True, '%d × %d · %s' % (size[0], size[1], ', '.join(NAMES[n] for n in fits))


def safe_name(name):
 """The name the camera would give the file: letters, digits, dash and underscore, ending .png."""
 base = os.path.basename(name.replace('\\', '/'))
 if base.lower().endswith('.png'):
  base = base[:-4]
 base = re.sub(r'[^A-Za-z0-9_-]', '-', base)[:40]
 return (base or 'frame') + '.png'


def find_cards():
 """Mounted volumes that look like a camera's card: they have a DCIM folder."""
 roots = []
 if os.name == 'nt':
  roots = ['%s:\\' % letter for letter in string.ascii_uppercase[3:]]
 else:
  roots = glob.glob('/Volumes/*') + glob.glob('/media/*/*') + glob.glob('/run/media/*/*')
 return [r for r in roots if os.path.isdir(os.path.join(r, 'DCIM'))]


def copy_to_card(paths, card):
 """Copies frames to the card's BOOTHLAB/FRAMES, never over an existing file; returns the names written."""
 folder = os.path.join(card, FOLDER)
 os.makedirs(folder, exist_ok=True)
 written = []
 for path in paths:
  name = safe_name(os.path.basename(path))
  target, n = os.path.join(folder, name), 2
  while os.path.exists(target):
   target = os.path.join(folder, '%s-%d.png' % (name[:-4], n))
   n += 1
  with open(path, 'rb') as src, open(target, 'wb') as dst:
   dst.write(src.read())
  written.append(os.path.basename(target))
 return written


def upload_url(address):
 """The camera's upload address from what BoothLab shows, e.g. 192.168.1.23:8080."""
 address = re.sub(r'^https?://', '', address.strip()).strip('/')
 if not address:
  raise ValueError('Enter the address BoothLab shows')
 if ':' not in address:
  address = '%s:%d' % (address, PORT)
 return 'http://%s/upload' % address


def send_wifi(paths, address, timeout=15):
 """Sends each frame to BoothLab's Wi-Fi inbox; returns the camera's answer for each."""
 url = upload_url(address)
 answers = []
 for path in paths:
  with open(path, 'rb') as f:
   data = f.read()
  request = urllib.request.Request(url, data=data, method='POST',
                                   headers={'Content-Type': 'image/png', 'X-Name': safe_name(os.path.basename(path))})
  with urllib.request.urlopen(request, timeout=timeout) as response:
   page = response.read().decode('utf-8', 'replace')
  found = re.search(r'class=note>(.*?)<br>', page)
  answers.append(found.group(1) if found else 'Sent')
 return answers


def template_png(name):
 """A blank frame: white paper, see-through holes outlined in pink, as PNG bytes."""
 width, height, holes = LAYOUTS[name]
 white, clear, pink = b'\xff\xff\xff\xff', b'\x00\x00\x00\x00', b'\xff\x5c\x8a\x99'
 edge = 3
 rows = []
 for y in range(height):
  row = bytearray(white * width)
  for l, t, r, b in holes:
   if t - edge <= y < b + edge:
    inside = t <= y < b
    row[(l - edge) * 4:(r + edge) * 4] = pink * (r - l + 2 * edge)
    if inside:
     row[l * 4:r * 4] = clear * (r - l)
  rows.append(b'\x00' + bytes(row))
 raw = zlib.compress(b''.join(rows), 9)

 def chunk(kind, body):
  return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)

 return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
         + chunk(b'IDAT', raw) + chunk(b'IEND', b''))


def write_templates(folder):
 """Writes a boothlab-<layout>.png for each layout; returns their paths."""
 os.makedirs(folder, exist_ok=True)
 out = []
 for name in LAYOUTS:
  path = os.path.join(folder, 'boothlab-%s.png' % name)
  with open(path, 'wb') as f:
   f.write(template_png(name))
  out.append(path)
 return out
