import { methodUrl, toQueryParams } from '@/lib/api';

/** Thumbnails for image-indexed passages, served through the permission-checked proxy. */
const IMAGE_METHOD = 'huf.ai.knowledge.api.images.get_image';

export interface ImageRef {
  input: string;
  file?: string;
  page?: number;
}

export function imageRefOf(metadata: unknown): ImageRef | null {
  const m = metadata as { modality?: string; image_ref?: ImageRef } | null | undefined;
  if (!m || m.modality !== 'image' || !m.image_ref || typeof m.image_ref.input !== 'string') return null;
  return m.image_ref;
}

export function imageUrl(ref: ImageRef): string {
  return `${methodUrl(IMAGE_METHOD)}?${toQueryParams({ knowledge_input: ref.input, page: ref.page || undefined })}`;
}

export function ImageThumbs({ metadata }: { metadata: unknown }) {
  const ref = imageRefOf(metadata);
  if (!ref) return null;
  const caption = (metadata as { image_caption?: string }).image_caption ?? '';
  return (
    <a href={imageUrl(ref)} target="_blank" rel="noreferrer" data-testid="image-thumb" className="inline-block">
      <img src={imageUrl(ref)} alt={caption || ref.file || 'Indexed image'} className="h-20 rounded border object-cover" loading="lazy" />
    </a>
  );
}
