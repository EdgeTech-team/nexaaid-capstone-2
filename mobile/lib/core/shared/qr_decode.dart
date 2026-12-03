// Reading a QR code from a picture in pure Dart (zxing2).
//
// mobile_scanner reads a picture only on Android/iOS/macOS: on the web its
// analyzeImage() throws UnsupportedError, so "Scan from a photo" never
// worked there (a rep on a laptop could not read a saved family or donation
// QR). ScannerPage falls back to this when the plugin cannot read the picture.
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:image/image.dart' as img;
import 'package:zxing2/qrcode.dart';

/// Pictures larger than this (longest side, pixels) are shrunk first, so a
/// 12 MP phone photo decodes in a moment.
const _maxSide = 1600;

/// The text of the first QR code in [bytes] (PNG, JPG, GIF, BMP or WebP),
/// or null when the picture cannot be read or holds no QR code.
String? decodeQrFromImage(Uint8List bytes) {
  final img.Image? picture;
  try {
    picture = img.decodeImage(bytes);
  } catch (_) {
    return null;
  }
  if (picture == null) return null;
  final base = _shrink(_onWhite(picture), _maxSide);
  // A QR saved as a card has a clean, flat background; a photo of a screen
  // or a crumpled print does not. Try the sharp binarizer first, then the
  // forgiving one, then a smaller copy (the finder patterns stand out more).
  for (final image in [base, if (math.max(base.width, base.height) > 800) _shrink(base, 800)]) {
    final source = _luminance(image);
    for (final binarizer in [HybridBinarizer(source), GlobalHistogramBinarizer(source)]) {
      final text = _read(BinaryBitmap(binarizer));
      if (text != null) return text;
    }
  }
  return null;
}

String? _read(BinaryBitmap bitmap) {
  try {
    final hints = DecodeHints()..put(DecodeHintType.tryHarder);
    final text = QRCodeReader().decode(bitmap, hints: hints).text;
    return text.isEmpty ? null : text;
  } catch (_) {
    return null; // NotFound / Checksum / Format: no readable QR here
  }
}

/// Transparent pixels read as black, which hides a QR drawn on a clear PNG:
/// put the picture on white first.
img.Image _onWhite(img.Image picture) {
  if (!picture.hasAlpha) return picture;
  final white = img.Image(width: picture.width, height: picture.height)
    ..clear(img.ColorRgb8(255, 255, 255));
  return img.compositeImage(white, picture);
}

img.Image _shrink(img.Image image, int maxSide) {
  if (math.max(image.width, image.height) <= maxSide) return image;
  return image.width >= image.height
      ? img.copyResize(image, width: maxSide)
      : img.copyResize(image, height: maxSide);
}

LuminanceSource _luminance(img.Image image) => RGBLuminanceSource(
  image.width,
  image.height,
  image
      .convert(numChannels: 4)
      .getBytes(order: img.ChannelOrder.abgr)
      .buffer
      .asInt32List(),
);
