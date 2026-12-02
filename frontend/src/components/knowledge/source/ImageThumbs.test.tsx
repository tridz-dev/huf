// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ImageThumbs, imageRefOf, imageUrl } from './ImageThumbs';

const meta = { modality: 'image', image_caption: 'refund diagram', image_ref: { input: 'KI 1', file: 'd.png', page: 2 } };

describe('ImageThumbs', () => {
  it('builds a proxy url, never a raw file url', () => {
    const url = imageUrl(meta.image_ref);
    expect(url).toContain('/api/method/huf.ai.knowledge.api.images.get_image?knowledge_input=KI%201&page=2');
    expect(url).not.toContain('/private');
  });
  it('renders a thumbnail with the caption as alt text', () => {
    render(<ImageThumbs metadata={meta} />);
    expect(screen.getByAltText('refund diagram')).toBeTruthy();
  });
  it('renders nothing for text chunks', () => {
    const { container } = render(<ImageThumbs metadata={{ page: 1 }} />);
    expect(container.innerHTML).toBe('');
    expect(imageRefOf(null)).toBeNull();
  });
});
