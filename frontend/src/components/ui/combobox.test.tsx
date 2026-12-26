// @vitest-environment jsdom
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Combobox } from './combobox';

describe('Combobox search', () => {
  it('matches the label, not only the value', async () => {
    window.HTMLElement.prototype.scrollIntoView = vi.fn();
    globalThis.ResizeObserver ||= class { observe() {} unobserve() {} disconnect() {} } as never;
    render(<Combobox options={[{ value: 'PRV-0001', label: 'OpenAI' }, { value: 'PRV-0002', label: 'Anthropic' }]} />);
    await userEvent.click(screen.getByRole('combobox'));
    await userEvent.type(screen.getByPlaceholderText('Search...'), 'anthro');
    expect(screen.getByText('Anthropic')).toBeInTheDocument();
    expect(screen.queryByText('OpenAI')).not.toBeInTheDocument();
  });
});

describe('Combobox groups, meta and footer', () => {
  const setup = () => {
    window.HTMLElement.prototype.scrollIntoView = vi.fn();
    globalThis.ResizeObserver ||= class { observe() {} unobserve() {} disconnect() {} } as never;
  };

  it('renders group headings in insertion order with groupMeta from the first option', async () => {
    setup();
    render(
      <Combobox
        options={[
          { value: 'a', label: 'Alpha', group: 'First', groupMeta: <span>first-meta</span> },
          { value: 'b', label: 'Beta', group: 'Second' },
          { value: 'c', label: 'Gamma', group: 'First', groupMeta: <span>ignored-meta</span> },
        ]}
      />,
    );
    await userEvent.click(screen.getByRole('combobox'));
    const headings = Array.from(document.querySelectorAll('[cmdk-group-heading]')).map((h) => h.textContent);
    expect(headings).toEqual(['Firstfirst-meta', 'Second']);
    expect(screen.getByText('first-meta')).toBeInTheDocument();
    expect(screen.queryByText('ignored-meta')).not.toBeInTheDocument();
  });

  it('renders option meta and icon, and ungrouped options without heading', async () => {
    setup();
    render(<Combobox options={[{ value: 'a', label: 'Alpha', meta: 'Fastest', icon: <i data-testid="ico" /> }]} />);
    await userEvent.click(screen.getByRole('combobox'));
    expect(screen.getByText('Fastest')).toBeInTheDocument();
    expect(screen.getByTestId('ico')).toBeInTheDocument();
    expect(document.querySelector('[cmdk-group-heading]')).toBeNull();
  });

  it('renders the footer below the list', async () => {
    setup();
    render(<Combobox options={[{ value: 'a', label: 'Alpha' }]} footer={<button>Add key</button>} />);
    await userEvent.click(screen.getByRole('combobox'));
    expect(screen.getByRole('button', { name: 'Add key' })).toBeInTheDocument();
  });
});
