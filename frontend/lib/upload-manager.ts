import type { QueryClient } from '@tanstack/react-query';
import { API_BASE_PATH, getAccessToken } from '@/lib/api';
import {
  getPendingUploads,
  markUploading,
  markDone,
  markRetryable,
  markTerminal,
  markPendingForRetry,
  getStoragePersisted,
  purgeAbandoned,
  dismiss as dismissRecord,
  type QueuedUpload,
} from '@/lib/upload-queue';
import {
  bulkUploadLimitFromBody,
  type BulkUploadErrorCode,
  type BulkUploadResponse,
  type BulkUploadResult,
} from '@/lib/hooks/use-items';
import { invalidateItemListCaches } from '@/lib/hooks/cache-invalidation';
import { fetchBulkUploadLimit } from '@/lib/hooks/use-features';

// A flat file-count chunk (previously 20) doesn't account for file size: 20
// modern phone photos routinely exceed nginx's default 50MB
// client_max_body_size, producing a 413 that isn't recognized as the known
// BULK_LIMIT_EXCEEDED case (which only the backend's own count-based 400
// carries), so the whole chunk lands in retry backoff. Chunking by a
// byte budget well under that cap avoids the 413 in the common case and
// shrinks the retry/close-window blast radius regardless.
const BULK_UPLOAD_CHUNK_SIZE = 8;
const BULK_UPLOAD_MAX_BYTES = 15 * 1024 * 1024;
const MAX_ATTEMPTS = 5;
const RETRY_BACKOFF_BASE_MS = 5000;

class BulkLimitExceededError extends Error {
  constructor(public readonly limit: number) {
    super(`Server bulk upload limit is ${limit}`);
  }
}

class PayloadTooLargeError extends Error {
  constructor() {
    super('Bulk upload request failed with status 413');
  }
}

// Codes for files the server will reject again however often they are resent,
// so offering a retry for them would only repeat the failure.
const PERMANENT_ERROR_CODES: ReadonlySet<BulkUploadErrorCode> = new Set<BulkUploadErrorCode>([
  'too_large',
  'unsupported_format',
  'duplicate',
  'invalid_image',
]);

function isRetryable(errorCode: BulkUploadErrorCode | null): boolean {
  return errorCode === null || !PERMANENT_ERROR_CODES.has(errorCode);
}

// The server's max_bulk_upload_count (admin-tunable, self-hosted) rejects the
// WHOLE request, not just the excess files, when a chunk exceeds it. Each
// drain pass caps chunks at the limit /health/features reports; when that is
// unavailable, the limit is learned from the 400 and cached here at module
// scope so later passes stop re-discovering it via a failed request.
let effectiveChunkSize = BULK_UPLOAD_CHUNK_SIZE;

export interface TerminalRecord {
  id: string;
  filename: string;
  size: number;
  lastError: string | null;
  errorCode: BulkUploadErrorCode | null;
  retryable: boolean;
}

export interface DrainState {
  draining: boolean;
  remaining: number;
  // Photos the server has accepted since the queue was last empty, so the
  // indicator can show live progress as "uploaded of total".
  uploaded: number;
  // Every photo in the current import, including those that failed for good:
  // the most uploaded + remaining has been since the queue was last empty, so
  // the count doesn't shrink when a photo fails.
  total: number;
  terminalRecords: TerminalRecord[];
  storagePersisted: boolean | null;
}

type Listener = (state: DrainState) => void;

let queryClient: QueryClient | null = null;
let isDraining = false;
const listeners = new Set<Listener>();
let beforeUnloadRegistered = false;
let uploadedSinceIdle = 0;
let batchTotal = 0;
// Photos of an import that the caller has announced but not yet compressed and
// written to the queue. Counting them lets the indicator show the whole import
// ("0 of 3") from the start instead of growing as each photo is staged.
let awaitingStage = 0;
// Set when startDrain is called while a drain is running, so records staged
// after that drain last looked at the queue still get picked up.
let drainRequested = false;

function onBeforeUnload(e: BeforeUnloadEvent) {
  // preventDefault() alone doesn't surface the confirmation dialog in every
  // browser - some still require the legacy returnValue assignment.
  e.preventDefault();
  e.returnValue = '';
}

async function computeState(): Promise<DrainState> {
  const records = await getPendingUploads();
  const remaining = records.filter((r) => r.status !== 'failed').length + awaitingStage;
  const terminalRecords: TerminalRecord[] = records
    .filter((r) => r.terminal)
    .map((r) => {
      const errorCode = r.errorCode ?? null;
      return {
        id: r.id,
        filename: r.filename,
        size: r.size,
        lastError: r.lastError,
        errorCode,
        retryable: isRetryable(errorCode),
      };
    });
  const storagePersisted = await getStoragePersisted();

  if (typeof window !== 'undefined') {
    if (remaining > 0 && !beforeUnloadRegistered) {
      window.addEventListener('beforeunload', onBeforeUnload);
      beforeUnloadRegistered = true;
    } else if (remaining === 0 && beforeUnloadRegistered) {
      window.removeEventListener('beforeunload', onBeforeUnload);
      beforeUnloadRegistered = false;
    }
  }

  // The count describes one import: once nothing is left to send, the next
  // import starts again from zero.
  if (remaining === 0) {
    uploadedSinceIdle = 0;
    batchTotal = 0;
  } else {
    batchTotal = Math.max(batchTotal, uploadedSinceIdle + remaining);
  }

  return {
    draining: isDraining,
    remaining,
    uploaded: uploadedSinceIdle,
    total: batchTotal,
    terminalRecords,
    storagePersisted,
  };
}

async function emit(): Promise<void> {
  const state = await computeState();
  listeners.forEach((listener) => listener(state));
}

// Called with the size of an import before its photos are staged one by one.
export function announceBatch(count: number): void {
  if (count <= 0) return;
  awaitingStage += count;
  void emit();
}

// Called once per announced photo when it has been written to the queue, or
// when it will not be (it failed to stage, or went to the direct-upload path).
export function settleAnnounced(count = 1): void {
  awaitingStage = Math.max(0, awaitingStage - count);
}

export function init(client: QueryClient): void {
  queryClient = client;
  effectiveChunkSize = BULK_UPLOAD_CHUNK_SIZE;
}

export function subscribe(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export async function getState(): Promise<DrainState> {
  return computeState();
}

async function uploadChunk(chunk: QueuedUpload[]): Promise<BulkUploadResponse> {
  const formData = new FormData();
  chunk.forEach((record) => formData.append('images', record.file, record.filename));
  formData.append('skip_ai', String(chunk[0]?.skipAi ?? false));
  chunk.forEach((record) => formData.append('upload_keys', record.id));

  const token = getAccessToken();
  const response = await fetch(`${API_BASE_PATH}/items/bulk`, {
    method: 'POST',
    body: formData,
    credentials: 'include',
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });

  if (!response.ok) {
    if (response.status === 413) {
      throw new PayloadTooLargeError();
    }
    if (response.status === 400) {
      const body = await response.json().catch(() => null);
      const limit = bulkUploadLimitFromBody(body);
      if (limit !== null) {
        throw new BulkLimitExceededError(limit);
      }
    }
    throw new Error(`Bulk upload request failed with status ${response.status}`);
  }
  return response.json();
}

// What happened to each file of a chunk: results[i] belongs to chunk[i]. A file
// without a result was not settled by the server (its request failed with
// `error`, or an earlier part of a split did and the rest were not sent), so
// only those are retried; files the server already settled keep their result.
interface ChunkOutcome {
  results: (BulkUploadResult | undefined)[];
  error: unknown;
}

function tooLargeResult(record: QueuedUpload, error: Error): BulkUploadResult {
  return { filename: record.filename, success: false, error: error.message, error_code: 'too_large' };
}

async function uploadParts(parts: QueuedUpload[][]): Promise<ChunkOutcome> {
  const results: (BulkUploadResult | undefined)[] = [];
  for (const part of parts) {
    const outcome = await uploadChunkWithinServerLimit(part);
    for (let i = 0; i < part.length; i++) results.push(outcome.results[i]);
    // A failed part usually means the next would fail the same way (network
    // down), so the rest wait for the retry rather than being sent now.
    if (outcome.error !== null) return { results, error: outcome.error };
  }
  return { results, error: null };
}

async function uploadChunkWithinServerLimit(chunk: QueuedUpload[]): Promise<ChunkOutcome> {
  try {
    const response = await uploadChunk(chunk);
    return { results: response.results, error: null };
  } catch (error) {
    if (error instanceof BulkLimitExceededError && error.limit > 0 && error.limit < chunk.length) {
      effectiveChunkSize = Math.min(effectiveChunkSize, error.limit);
      const parts: QueuedUpload[][] = [];
      for (let i = 0; i < chunk.length; i += error.limit) {
        parts.push(chunk.slice(i, i + error.limit));
      }
      return uploadParts(parts);
    }
    // A proxy in front of the API (nginx's client_max_body_size, Cloudflare's
    // 100MB cap) rejects the whole request when the batch is too big. Halve it
    // until each request fits; resending the same batch could never succeed.
    if (error instanceof PayloadTooLargeError) {
      if (chunk.length === 1) {
        // That file alone is over the proxy's limit, so it fails on its own
        // as too_large rather than dragging the rest of its batch into retries.
        return { results: [tooLargeResult(chunk[0], error)], error: null };
      }
      const mid = Math.ceil(chunk.length / 2);
      return uploadParts([chunk.slice(0, mid), chunk.slice(mid)]);
    }
    return { results: [], error };
  }
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Upload failed';
}

async function withFileInMemory(record: QueuedUpload): Promise<QueuedUpload> {
  const bytes = await record.file.arrayBuffer();
  return { ...record, file: new Blob([bytes], { type: record.file.type }) };
}

async function failChunk(chunk: QueuedUpload[], error: unknown): Promise<void> {
  const message = errorMessage(error);
  // A 413 for a chunk of one file means that file alone is over the proxy's
  // body limit, so resending it can never succeed.
  if (error instanceof PayloadTooLargeError && chunk.length === 1) {
    await markTerminal(chunk[0].id, message, 'too_large');
    return;
  }
  await Promise.all(
    chunk.map((record) =>
      record.attempts + 1 >= MAX_ATTEMPTS
        ? markTerminal(record.id, message)
        : markRetryable(record.id, message)
    )
  );
}

async function drainOnce(): Promise<boolean> {
  const records = await getPendingUploads();
  // A record left 'uploading' means a previous drain (this tab or another)
  // died mid-chunk. Safe to resend unconditionally - the upload_key unique
  // constraint on the backend makes a duplicate send a no-op, not a
  // duplicate item, so no cross-drain coordination is needed here.
  //
  // A retried 'pending' record (attempts > 0) is gated by a linear backoff
  // on updatedAt so a persistent failure doesn't burn through MAX_ATTEMPTS
  // in a single tight loop within one startDrain() call - each attempt
  // needs its own drain pass, not just its own loop iteration.
  const now = Date.now();
  const actionable = records.filter((r) => {
    if (r.status === 'uploading') return true;
    if (r.status !== 'pending') return false;
    if (r.attempts === 0) return true;
    return now - r.updatedAt >= r.attempts * RETRY_BACKOFF_BASE_MS;
  });
  if (actionable.length === 0) return false;

  // A chunk request carries one skip_ai value - keep chunks homogeneous
  // rather than threading a per-file flag through the endpoint.
  const skipAi = actionable[0].skipAi;
  const matching = actionable.filter((r) => r.skipAi === skipAi);
  const serverLimit = queryClient ? await fetchBulkUploadLimit(queryClient) : null;
  const maxFiles = Math.min(effectiveChunkSize, serverLimit ?? effectiveChunkSize);
  const chunk: QueuedUpload[] = [];
  let chunkBytes = 0;
  for (const record of matching) {
    if (chunk.length >= maxFiles) break;
    // Always take at least one file, even if it alone exceeds the budget -
    // a single oversized file must still make progress, not stall forever.
    if (chunk.length > 0 && chunkBytes + record.size > BULK_UPLOAD_MAX_BYTES) break;
    chunk.push(record);
    chunkBytes += record.size;
  }

  // Firefox stops reading a Blob from IndexedDB once its record is written again
  // (Mozilla bug 1541864) and Safari can send one as an empty body, so the bytes
  // are copied before markUploading rewrites the records.
  let sendable: QueuedUpload[];
  try {
    sendable = await Promise.all(chunk.map(withFileInMemory));
  } catch (error) {
    await failChunk(chunk, error);
    await emit();
    return true;
  }

  for (const record of chunk) {
    await markUploading(record.id);
  }
  await emit();

  const outcome = await uploadChunkWithinServerLimit(sendable);
  const unsettled: QueuedUpload[] = [];
  await Promise.all(
    chunk.map(async (record, idx) => {
      const result = outcome.results[idx];
      if (!result) {
        unsettled.push(record);
      } else if (result.success || result.duplicate) {
        await markDone(record.id);
        uploadedSinceIdle += 1;
      } else {
        await markTerminal(record.id, result.error ?? 'Upload failed', result.error_code ?? null);
      }
    })
  );
  if (unsettled.length > 0) {
    await failChunk(unsettled, outcome.error ?? new Error('Upload failed'));
  }

  if (queryClient) invalidateItemListCaches(queryClient);
  await emit();
  return true;
}

let rescheduleTimer: ReturnType<typeof setTimeout> | null = null;

function clearReschedule(): void {
  if (rescheduleTimer !== null) {
    clearTimeout(rescheduleTimer);
    rescheduleTimer = null;
  }
}

// When every pending record is inside its retry backoff window, drainOnce()
// has nothing actionable and returns false, so the loop below exits and
// isDraining flips back to false - correctly, so the UI doesn't show a
// spinner for the whole backoff wait. But without this, nothing ever calls
// startDrain() again except a page reload or new items being added, so a
// batch that all landed in backoff at once (e.g. every record in a chunk hit
// the same network failure) wedges permanently. This finds the soonest a
// record becomes actionable and arms a timer to resume then.
async function nextBackoffDelayMs(): Promise<number | null> {
  const records = await getPendingUploads();
  const now = Date.now();
  let minDelay: number | null = null;
  for (const record of records) {
    if (record.status !== 'pending' || record.attempts === 0) continue;
    const readyAt = record.updatedAt + record.attempts * RETRY_BACKOFF_BASE_MS;
    const delay = readyAt - now;
    if (delay > 0 && (minDelay === null || delay < minDelay)) {
      minDelay = delay;
    }
  }
  return minDelay;
}

export async function startDrain(): Promise<void> {
  if (isDraining) {
    drainRequested = true;
    return;
  }
  clearReschedule();
  isDraining = true;
  await emit();
  try {
    await purgeAbandoned();
    // eslint-disable-next-line no-constant-condition
    while (true) {
      drainRequested = false;
      const madeProgress = await drainOnce();
      if (!madeProgress && !drainRequested) break;
    }
  } finally {
    isDraining = false;
    await emit();
  }

  const delay = await nextBackoffDelayMs();
  if (delay !== null) {
    rescheduleTimer = setTimeout(() => {
      rescheduleTimer = null;
      void startDrain();
    }, delay);
  }
}

export async function retry(id: string): Promise<void> {
  await markPendingForRetry(id);
  void startDrain();
}

export async function retryAll(): Promise<void> {
  const { terminalRecords } = await computeState();
  await Promise.all(
    terminalRecords.filter((r) => r.retryable).map((r) => markPendingForRetry(r.id))
  );
  void startDrain();
}

export async function dismiss(id: string): Promise<void> {
  await dismissRecord(id);
  await emit();
}

export async function dismissAll(): Promise<void> {
  const { terminalRecords } = await computeState();
  await Promise.all(terminalRecords.map((r) => dismissRecord(r.id)));
  await emit();
}

export async function cancelAll(): Promise<void> {
  // Unlike dismissAll (terminal records only), this also clears records
  // stuck in 'pending'/'uploading' - the only recovery path for a record
  // whose durable write to IndexedDB never actually landed, so it never
  // becomes terminal on its own.
  clearReschedule();
  awaitingStage = 0;
  const records = await getPendingUploads();
  await Promise.all(records.map((r) => dismissRecord(r.id)));
  await emit();
}
