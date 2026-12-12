import { getFileTypeInfo } from '@/utils/fileTypeUtils';

/** Most files one message can carry. */
export const MAX_ATTACHMENTS = 5;

const DOC_EXTS = ['.pdf', '.docx', '.xlsx', '.pptx', '.txt', '.md', '.csv', '.json', '.xml', '.html', '.htm'];
const AUDIO_EXTS = ['.webm', '.mp3', '.wav', '.m4a', '.ogg', '.flac'];
const VISION_EXTS = ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.pdf'];

/** What the agent's model can read, mirroring the server's upload gate (chat.py `_validate_web_file_upload`). */
export interface UploadCapabilities {
  /** Model has Vision: images and PDFs. */
  vision: boolean;
  /** Agent has OCR on and the model supports it: every document type. */
  ocr: boolean;
  /** Agent has a transcription model: audio files. */
  stt: boolean;
}

export const FULL_ACCEPT = ['image/*', ...DOC_EXTS, 'audio/*', ...AUDIO_EXTS].join(',');

export function capabilitiesFrom(
  modalities: string | null | undefined,
  agent: { enable_ocr?: number | boolean | null; stt_model?: string | null } | null | undefined,
): UploadCapabilities {
  const supported = new Set((modalities ?? '').split(',').map((m) => m.trim()).filter(Boolean));
  return {
    vision: supported.has('Vision'),
    ocr: !!agent?.enable_ocr && supported.has('OCR'),
    stt: !!agent?.stt_model,
  };
}

/** `accept` value for the file picker. Unknown capabilities keep the full list. */
export function acceptFor(caps: UploadCapabilities | null): string {
  if (!caps) return FULL_ACCEPT;
  if (caps.ocr) return caps.stt ? FULL_ACCEPT : ['image/*', ...DOC_EXTS].join(',');
  const parts: string[] = [];
  if (caps.vision) parts.push('image/*', '.pdf');
  if (caps.stt) parts.push('audio/*', ...AUDIO_EXTS);
  // Nothing readable: the server will refuse everything, so keep the full list and let it say why.
  return parts.length ? parts.join(',') : FULL_ACCEPT;
}

function extOf(name: string): string {
  const i = name.lastIndexOf('.');
  return i < 0 ? '' : name.slice(i).toLowerCase();
}

export function isAudioFile(file: { name: string; type?: string }): boolean {
  return !!file.type?.startsWith('audio/') || AUDIO_EXTS.includes(extOf(file.name));
}

function isVisionFile(file: { name: string; type?: string }): boolean {
  return !!file.type?.startsWith('image/') || VISION_EXTS.includes(extOf(file.name));
}

/** Why this file cannot be sent to this agent, or null when it can. */
export function rejectionFor(
  file: { name: string; type?: string },
  caps: UploadCapabilities | null,
  modelLabel?: string | null,
): string | null {
  if (!caps) return null;
  if (isAudioFile(file)) {
    return caps.stt ? null : 'This agent has no transcription model, so audio files cannot be sent.';
  }
  if (caps.ocr) return null;
  if (caps.vision && isVisionFile(file)) return null;
  const kind = getFileTypeInfo(file.name).label;
  const model = modelLabel ? ` (${modelLabel})` : '';
  if (caps.vision) return `${kind} files are not supported by this agent's model${model}. It can read images and PDFs.`;
  return `This agent's model${model} cannot read attached files.`;
}

export interface AddPlan {
  accepted: File[];
  rejected: { name: string; reason: string }[];
}

/** Split incoming files into those to upload and those refused, with a reason each. */
export const LIMIT_REASON_PREFIX = 'You can attach up to';

/** One toast line for the files dropped by the cap, or null when none were. */
export function limitToastText(rejected: { reason: string }[], max = MAX_ATTACHMENTS): { title: string; description: string } | null {
  const n = rejected.filter((r) => r.reason.startsWith(LIMIT_REASON_PREFIX)).length;
  if (!n) return null;
  return {
    title: `${LIMIT_REASON_PREFIX} ${max} files.`,
    description: `Kept the first ${max}; ${n} more ${n === 1 ? 'file was' : 'files were'} not added.`,
  };
}

export function planAdd(
  existing: { name: string; size?: number; file?: File }[],
  incoming: File[],
  opts: { caps: UploadCapabilities | null; maxMb: number; modelLabel?: string | null; max?: number },
): AddPlan {
  const max = opts.max ?? MAX_ATTACHMENTS;
  const accepted: File[] = [];
  const rejected: AddPlan['rejected'] = [];
  const hasAudio = existing.some((f) => isAudioFile(f.file ?? f));
  let count = existing.length;
  for (const file of incoming) {
    const audioConflict = isAudioFile(file) ? count > 0 : hasAudio || accepted.some(isAudioFile);
    const reason =
      file.size > opts.maxMb * 1024 * 1024
        ? `File exceeds the maximum size of ${opts.maxMb} MB.`
        : rejectionFor(file, opts.caps, opts.modelLabel) ??
          (audioConflict ? 'Audio files are sent on their own.' : count >= max ? `${LIMIT_REASON_PREFIX} ${max} files.` : null);
    if (reason) rejected.push({ name: file.name, reason });
    else {
      accepted.push(file);
      count += 1;
    }
  }
  return { accepted, rejected };
}

/** Files carried by a drop or paste event; pasted images without a name get one. */
export function filesFromTransfer(data: DataTransfer | null | undefined, now = Date.now()): File[] {
  if (!data) return [];
  const out: File[] = [];
  const items = data.items ? Array.from(data.items) : [];
  if (items.length) {
    for (const item of items) {
      if (item.kind !== 'file') continue;
      const f = item.getAsFile();
      if (f) out.push(f);
    }
  } else if (data.files) {
    out.push(...Array.from(data.files));
  }
  return out.map((f, i) => {
    if (f.name && f.name !== 'image.png') return f;
    const ext = (f.type.split('/')[1] || 'png').replace('jpeg', 'jpg');
    return new File([f], `pasted-image-${now}${out.length > 1 ? `-${i + 1}` : ''}.${ext}`, { type: f.type });
  });
}

/** True when the event carries files (so the composer should take it instead of the default). */
export function hasFiles(data: DataTransfer | null | undefined): boolean {
  if (!data) return false;
  if (data.types && Array.from(data.types).includes('Files')) return true;
  return !!data.files?.length;
}
