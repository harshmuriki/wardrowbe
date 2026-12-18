// Shrinks photos in the browser before upload. Phone originals are often 5-12MB at
// 12-48MP, but the backend never stores more than its largest variant (2400px JPEG,
// see VARIANTS in backend/app/services/image_service.py), so sending more only makes
// uploads slower and more likely to hit a proxy's body-size limit.
const MAX_EDGE_PX = 2400;
const JPEG_QUALITY = 0.9;

function jpegName(name: string): string {
  const base = name.replace(/\.[^./]+$/, '');
  return `${base || 'photo'}.jpg`;
}

function canvasToJpeg(canvas: HTMLCanvasElement): Promise<Blob | null> {
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY));
}

/**
 * Returns a JPEG no larger than MAX_EDGE_PX on its long edge, or the original file when
 * the browser can't decode it (HEIC outside Safari, say), when it is already a JPEG that
 * fits, or when re-encoding wouldn't make it smaller. The backend accepts every input
 * format, so falling back to the original is always safe.
 */
export async function compressImage(file: File): Promise<File> {
  if (typeof document === 'undefined' || typeof createImageBitmap !== 'function') {
    return file;
  }

  let bitmap: ImageBitmap;
  try {
    // from-image applies the EXIF rotation before the canvas drops the EXIF block.
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
  } catch {
    return file;
  }

  try {
    const longEdge = Math.max(bitmap.width, bitmap.height);
    if (file.type === 'image/jpeg' && longEdge <= MAX_EDGE_PX) {
      return file;
    }

    const scale = Math.min(1, MAX_EDGE_PX / longEdge);
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const ctx = canvas.getContext('2d');
    if (!ctx) return file;

    // JPEG has no alpha channel; without a fill, transparent pixels turn black.
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);

    const blob = await canvasToJpeg(canvas);
    if (!blob || blob.size >= file.size) return file;

    return new File([blob], jpegName(file.name), {
      type: 'image/jpeg',
      lastModified: file.lastModified,
    });
  } catch {
    return file;
  } finally {
    bitmap.close();
  }
}

/** Compresses one file at a time, so a large batch never holds many decoded photos at once. */
export async function compressImages(files: File[]): Promise<File[]> {
  const out: File[] = [];
  for (const file of files) {
    out.push(await compressImage(file));
  }
  return out;
}
