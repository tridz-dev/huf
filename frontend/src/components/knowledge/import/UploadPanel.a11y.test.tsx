// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { UploadPanel } from './UploadPanel';

describe('UploadPanel names', () => {
  it('puts the visible text inside the dropzone name and names the file input', () => {
    render(<UploadPanel staged={[]} allowedExtensions={['pdf']} onChange={() => {}} />);
    expect(screen.getByRole('button', { name: 'Drop files anywhere here, or choose files' })).toBeTruthy();
    expect(screen.getByTestId('upload-input').getAttribute('aria-label')).toBe('Choose files');
  });
});
