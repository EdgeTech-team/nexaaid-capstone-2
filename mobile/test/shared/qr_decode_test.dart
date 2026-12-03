// Reading a QR from a picture in pure Dart: the "Scan from a photo" path on
// the web, where mobile_scanner cannot read pictures.
//  - a plain QR (as the backend makes it), and the same QR on a saved card
//    with a margin and text, as "Save as image" makes it
//  - a QR on a transparent PNG
//  - a large photo is shrunk first and still reads
//  - a picture with no QR, or bytes that are not a picture: null
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:image/image.dart' as img;
import 'package:mobile/core/shared/qr_decode.dart';
import 'package:zxing2/qrcode.dart';

/// [text] as a QR picture: [scale] pixels per module, [quiet] modules of
/// white around it, drawn on a [width] x [height] canvas at ([dx], [dy]).
img.Image qrPicture(String text,
    {int scale = 10, int quiet = 4, int? width, int? height, int dx = 0, int dy = 0, bool clear = false}) {
  final matrix = Encoder.encode(text, ErrorCorrectionLevel.q).matrix!;
  final side = (matrix.width + quiet * 2) * scale;
  final image = img.Image(width: width ?? side, height: height ?? side, numChannels: clear ? 4 : 3);
  if (!clear) image.clear(img.ColorRgb8(255, 255, 255));
  for (var y = 0; y < matrix.height; y++) {
    for (var x = 0; x < matrix.width; x++) {
      if (matrix.get(x, y) != 1) continue;
      img.fillRect(image,
          x1: dx + (x + quiet) * scale,
          y1: dy + (y + quiet) * scale,
          x2: dx + (x + quiet + 1) * scale - 1,
          y2: dy + (y + quiet + 1) * scale - 1,
          color: clear ? img.ColorRgba8(0, 0, 0, 255) : img.ColorRgb8(0, 0, 0));
    }
  }
  return image;
}

Uint8List png(img.Image i) => img.encodePng(i);

void main() {
  test('a plain family QR', () {
    expect(decodeQrFromImage(png(qrPicture('BEN-2026-000002'))), 'BEN-2026-000002');
  });

  test('a donation QR too', () {
    expect(decodeQrFromImage(png(qrPicture('DON-1A2B3C4D'))), 'DON-1A2B3C4D');
  });

  test('a saved card: the QR off-centre on a bigger page with text under it', () {
    final card = qrPicture('BEN-2026-000002', width: 900, height: 1200, dx: 200, dy: 150);
    img.drawString(card, 'BEN-2026-000002', font: img.arial48, x: 200, y: 700,
        color: img.ColorRgb8(0, 0, 0));
    expect(decodeQrFromImage(png(card)), 'BEN-2026-000002');
  });

  test('a JPG of it', () {
    final jpg = img.encodeJpg(qrPicture('BEN-2026-000002'), quality: 70);
    expect(decodeQrFromImage(jpg), 'BEN-2026-000002');
  });

  test('a QR on a transparent PNG', () {
    expect(decodeQrFromImage(png(qrPicture('BEN-2026-000002', clear: true))), 'BEN-2026-000002');
  });

  test('a large photo is shrunk and still reads', () {
    final big = qrPicture('BEN-2026-000002', scale: 30, width: 3000, height: 2200, dx: 900, dy: 300);
    expect(decodeQrFromImage(png(big)), 'BEN-2026-000002');
  });

  test('no QR, or not a picture: null', () {
    final blank = img.Image(width: 300, height: 300)..clear(img.ColorRgb8(255, 255, 255));
    expect(decodeQrFromImage(png(blank)), isNull);
    expect(decodeQrFromImage(Uint8List.fromList([1, 2, 3, 4])), isNull);
  });
}
