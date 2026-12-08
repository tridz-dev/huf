// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { QuestionCard } from './QuestionCard';

afterEach(cleanup);

describe('QuestionCard labels', () => {
  it('ties each visible label to its control', () => {
    render(
      <QuestionCard
        question={{ id: 'route', kind: 'select', instructions: '', options: [{ id: 'a', description: '' }] } as never}
        onUpdate={() => {}}
        onRemove={() => {}}
      />,
    );
    expect((screen.getByLabelText('ID') as HTMLInputElement).value).toBe('route');
    expect(screen.getByLabelText('Instructions')).toBeTruthy();
    expect(screen.getByRole('combobox', { name: 'Type' })).toBeTruthy();
    expect(screen.getByLabelText('Option 1 ID')).toBeTruthy();
  });
});
