// Shrinks photos in the browser before upload. Phone originals are often 5-12MB at
// 12-48MP, but the backend never stores more than its largest variant (2400px JPEG,
// see VARIANTS in backend/app/services/image_service.py), so sending more only makes
// uploads slower and more likely to hit a proxy's body-size limit.
const MAX_EDGE_PX = 2400;
const JPEG_QUALITY = 0.9;
// Long edge of the thumbnail scanned for transparent pixels.
const ALPHA_PROBE_PX = 128;
const DECODE_TIMEOUT_MS = 30_000;

// Formats that can carry an alpha channel. JPEG has none, so re-encoding one with
// transparency would flatten a background-removed cut-out onto white.
const ALPHA_CAPABLE_TYPES = new Set(['image/png', 'image/webp']);
// Re-encoding would keep only the first frame of an animation.
const NEVER_REENCODE_TYPES = new Set(['image/gif', 'image/apng', 'image/svg+xml']);

function jpegName(name: string): string {
  const base = name.replace(/\.[^./]+$/, '');
  return `${base || 'photo'}.jpg`;
}

function canvasToJpeg(canvas: HTMLCanvasElement): Promise<Blob | null> {
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY));
}

function canDecode(): boolean {
  return (
    typeof document !== 'undefined' &&
    typeof URL.createObjectURL === 'function' &&
    typeof HTMLImageElement !== 'undefined' &&
    typeof HTMLImageElement.prototype.decode === 'function'
  );
}

// Decoded through an <img> rather than createImageBitmap: every current browser
// applies the EXIF orientation to an <img> and to drawImage of it (CSS
// image-orientation defaults to from-image), while createImageBitmap's
// imageOrientation option isn't honoured everywhere (older Safari), which would
// upload a portrait photo sideways once the canvas has dropped the EXIF block.
async function decodeImage(file: File): Promise<{ image: HTMLImageElement; release: () => void }> {
  const url = URL.createObjectURL(file);
  const release = () => URL.revokeObjectURL(url);
  const image = new Image();
  image.decoding = 'async';
  image.src = url;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    await Promise.race([
      image.decode(),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('decode timed out')), DECODE_TIMEOUT_MS);
      }),
    ]);
  } catch (error) {
    release();
    throw error;
  } finally {
    clearTimeout(timer);
  }
  return { image, release };
}

/** True when a scaled-down copy of the image has any pixel that isn't fully opaque. */
export function hasTransparency(image: CanvasImageSource, width: number, height: number): boolean {
  const scale = Math.min(1, ALPHA_PROBE_PX / Math.max(width, height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  // Unknown: assume transparency so a cut-out is never flattened.
  if (!ctx) return true;
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
  const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
  for (let i = 3; i < data.length; i += 4) {
    if (data[i] < 255) return true;
  }
  return false;
}

/**
 * Returns a JPEG no larger than MAX_EDGE_PX on its long edge, or the original file when
 * the browser can't decode it (HEIC outside Safari, say), when it is already a JPEG that
 * fits, when it is a GIF (animation) or a PNG/WebP with transparency (a cut-out), or when
 * re-encoding wouldn't make it smaller. The backend accepts every input format, so
 * falling back to the original is always safe.
 */
export async function compressImage(file: File): Promise<File> {
  if (NEVER_REENCODE_TYPES.has(file.type) || !canDecode()) {
    return file;
  }

  let decoded: { image: HTMLImageElement; release: () => void };
  try {
    decoded = await decodeImage(file);
  } catch {
    return file;
  }

  const { image, release } = decoded;
  try {
    const width = image.naturalWidth;
    const height = image.naturalHeight;
    if (!width || !height) return file;
    const longEdge = Math.max(width, height);
    if (file.type === 'image/jpeg' && longEdge <= MAX_EDGE_PX) {
      return file;
    }
    if (ALPHA_CAPABLE_TYPES.has(file.type) && hasTransparency(image, width, height)) {
      return file;
    }

    const scale = Math.min(1, MAX_EDGE_PX / longEdge);
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    const ctx = canvas.getContext('2d');
    if (!ctx) return file;

    // JPEG has no alpha channel; without a fill, transparent pixels turn black.
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(image, 0, 0, canvas.width, canvas.height);

    const blob = await canvasToJpeg(canvas);
    if (!blob || blob.size >= file.size) return file;

    return new File([blob], jpegName(file.name), {
      type: 'image/jpeg',
      lastModified: file.lastModified,
    });
  } catch {
    return file;
  } finally {
    release();
  }
}
