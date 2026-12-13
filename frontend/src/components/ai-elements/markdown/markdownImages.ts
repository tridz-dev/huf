/**
 * Markdown image policy.
 *
 * Same-origin Frappe files (/files/*, /private/files/*) and data:image/ URIs
 * render inline. Every other image (external hosts, tracking pixels) is
 * replaced by a link marked `data-blocked-image` that the message renderer
 * turns into a click-to-load control, so nothing leaves the browser until the
 * reader opts in.
 */
import { defaultSchema } from 'rehype-sanitize';
import type { Options as SanitizeSchema } from 'rehype-sanitize';
import { markdownSanitizeSchema } from './markdownMath';

const FILE_PREFIXES = ['/files/', '/private/files/'];

export function isAllowedImageSrc(src: unknown, origin: string): boolean {
  if (typeof src !== 'string' || !src) return false;
  if (/^data:image\/[a-z0-9.+-]+[;,]/i.test(src)) return true;
  if (src.startsWith('//')) return false;
  if (src.startsWith('/')) return FILE_PREFIXES.some((p) => src.startsWith(p));
  try {
    const url = new URL(src);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return false;
    return url.origin === origin && FILE_PREFIXES.some((p) => url.pathname.startsWith(p));
  } catch {
    return false;
  }
}

/** Only plain http(s) URLs may be loaded after the reader clicks. */
export const isLoadableExternalImage = (src: unknown): src is string =>
  typeof src === 'string' && /^https?:\/\//i.test(src);

interface HastNode {
  type: string;
  tagName?: string;
  properties?: Record<string, unknown>;
  children?: HastNode[];
}

/** rehype plugin: swap disallowed <img> for a click-to-load marker link. */
export function rehypeImagePolicy(options?: { origin?: string }) {
  const origin =
    options?.origin ?? (typeof window !== 'undefined' ? window.location.origin : '');
  const walk = (node: HastNode) => {
    if (!node.children) return;
    node.children = node.children.map((child) => {
      if (child.type === 'element' && child.tagName === 'img') {
        const src = child.properties?.src;
        if (isAllowedImageSrc(src, origin)) return child;
        const alt = String(child.properties?.alt ?? '');
        return {
          type: 'element',
          tagName: 'a',
          properties: {
            href: isLoadableExternalImage(src) ? src : '',
            dataBlockedImage: 'true',
            dataAlt: alt,
          },
          children: [{ type: 'text', value: alt || 'image' } as HastNode],
        };
      }
      walk(child);
      return child;
    });
  };
  return (tree: HastNode) => walk(tree);
}

/** Sanitiser schema: math classes plus data: image sources and marker attrs. */
export const messageSanitizeSchema: SanitizeSchema = {
  ...markdownSanitizeSchema,
  protocols: {
    ...defaultSchema.protocols,
    src: [...(defaultSchema.protocols?.src ?? []), 'data'],
  },
};
