// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PromptInput, usePromptInputAttachments } from './prompt-input';

function AttachmentControls() {
  const { add, files, remove } = usePromptInputAttachments();
  return (
    <>
      <button type="button" onClick={() => add([
        new File(['first'], 'first.png', { type: 'image/png' }),
        new File(['second'], 'second.png', { type: 'image/png' }),
      ])}>Attach images</button>
      {files.map((file) => (
        <button key={file.id} type="button" onClick={() => remove(file.id)}>
          Remove {file.filename}
        </button>
      ))}
    </>
  );
}

it('releases removed local previews and keeps retained previews until unmount', () => {
  const create = vi.fn()
    .mockReturnValueOnce('blob:preview-first')
    .mockReturnValueOnce('blob:preview-second');
  const revoke = vi.fn();
  const original = URL;
  vi.stubGlobal('URL', class extends original {
    static createObjectURL = create;
    static revokeObjectURL = revoke;
  });
  try {
    const { unmount } = render(
      <PromptInput onSubmit={vi.fn()}><AttachmentControls /></PromptInput>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Attach images' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove first.png' }));
    expect(screen.getByRole('button', { name: 'Remove second.png' })).toBeVisible();
    expect(revoke).toHaveBeenCalledWith('blob:preview-first');
    expect(revoke).not.toHaveBeenCalledWith('blob:preview-second');

    unmount();
    expect(revoke).toHaveBeenCalledWith('blob:preview-second');
  } finally {
    vi.unstubAllGlobals();
  }
});
