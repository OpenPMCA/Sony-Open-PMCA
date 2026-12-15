"""BoothLab frames: checks, card copy, Wi-Fi upload and templates."""
import http.server
import os
import struct
import tempfile
import threading
import unittest
import zlib

from pmca import frames


def png(path, width, height):
 with open(path, 'wb') as f:
  f.write(b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13) + b'IHDR' + struct.pack('>II', width, height) + b'\x08\x06\x00\x00\x00')
 return path


class FramesTest(unittest.TestCase):
 def setUp(self):
  self.dir = tempfile.mkdtemp()

 def test_sizes_and_layouts(self):
  self.assertEqual(frames.png_size(png(os.path.join(self.dir, 'a.png'), 1500, 1000)), (1500, 1000))
  self.assertEqual(frames.layouts_for(3000, 2000), ['single', 'grid'])
  self.assertEqual(frames.layouts_for(500, 1500), ['strip'])
  self.assertEqual(frames.layouts_for(1050, 1250), ['polaroid'])
  self.assertEqual(frames.layouts_for(600, 1500), ['trio'])
  for name, (w, h, _) in frames.LAYOUTS.items():
   self.assertIn(name, frames.layouts_for(w, h))
  self.assertEqual(frames.layouts_for(800, 800), [])
  self.assertEqual(frames.layouts_for(0, 0), [])

 def test_check(self):
  ok, note = frames.check(png(os.path.join(self.dir, 'a.png'), 1500, 1000))
  self.assertTrue(ok)
  self.assertIn('Single, Grid', note)
  self.assertEqual(frames.check(png(os.path.join(self.dir, 'b.png'), 900, 900)), (False, '900 × 900 fits no layout'))
  other = os.path.join(self.dir, 'c.png')
  with open(other, 'wb') as f:
   f.write(b'GIF89a')
  self.assertEqual(frames.check(other), (False, 'Not a PNG'))
  big = png(os.path.join(self.dir, 'd.png'), 1500, 1000)
  with open(big, 'ab') as f:
   f.write(b'\0' * (frames.MAX_BYTES + 1))
  self.assertEqual(frames.check(big), (False, 'Larger than 4 MB'))

 def test_names_match_the_camera(self):
  self.assertEqual(frames.safe_name('../my frame.PNG'), 'my-frame.png')
  self.assertEqual(frames.safe_name('C:\\\\x\\\\Hearts.png'), 'Hearts.png')
  self.assertEqual(frames.safe_name('.png'), 'frame.png')

 def test_copy_never_overwrites(self):
  card = os.path.join(self.dir, 'card')
  source = png(os.path.join(self.dir, 'hearts.png'), 1500, 1000)
  self.assertEqual(frames.copy_to_card([source], card), ['hearts.png'])
  self.assertEqual(frames.copy_to_card([source], card), ['hearts-2.png'])
  self.assertEqual(sorted(os.listdir(os.path.join(card, 'BOOTHLAB', 'FRAMES'))), ['hearts-2.png', 'hearts.png'])

 def test_upload_url(self):
  self.assertEqual(frames.upload_url('192.168.1.23'), 'http://192.168.1.23:8080/upload')
  self.assertEqual(frames.upload_url(' http://10.0.0.2:9000/ '), 'http://10.0.0.2:9000/upload')
  with self.assertRaises(ValueError):
   frames.upload_url('  ')

 def test_send_wifi_posts_raw_png(self):
  got = []

  class Handler(http.server.BaseHTTPRequestHandler):
   def do_POST(self):
    body = self.rfile.read(int(self.headers['Content-Length']))
    got.append((self.path, self.headers['Content-Type'], self.headers['X-Name'], body))
    page = ('<div class=note>%s: added.<br></div>' % self.headers['X-Name']).encode()
    self.send_response(200)
    self.send_header('Content-Length', str(len(page)))
    self.end_headers()
    self.wfile.write(page)

   def log_message(self, *args):
    pass

  server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
  threading.Thread(target=server.serve_forever, daemon=True).start()
  try:
   source = png(os.path.join(self.dir, 'my stars.png'), 500, 1500)
   answers = frames.send_wifi([source], '127.0.0.1:%d' % server.server_port, timeout=5)
  finally:
   server.shutdown()
  self.assertEqual(answers, ['my-stars.png: added.'])
  self.assertEqual(got[0][:3], ('/upload', 'image/png', 'my-stars.png'))
  self.assertEqual(frames.png_size(source), struct.unpack('>II', got[0][3][16:24]))

 def test_templates_have_see_through_holes(self):
  for path in frames.write_templates(self.dir):
   name = os.path.basename(path)[len('boothlab-'):-4]
   width, height, holes = frames.LAYOUTS[name]
   self.assertEqual(frames.png_size(path), (width, height))
   with open(path, 'rb') as f:
    data = f.read()
   start = data.index(b'IDAT') + 4
   length = struct.unpack('>I', data[start - 8:start - 4])[0]
   raw = zlib.decompress(data[start:start + length])
   stride = width * 4 + 1

   def alpha(x, y):
    return raw[y * stride + 1 + x * 4 + 3]

   for l, t, r, b in holes:
    self.assertEqual(alpha((l + r) // 2, (t + b) // 2), 0, name)
   self.assertEqual(alpha(5, height - 5), 255, name)


if __name__ == '__main__':
 unittest.main()
