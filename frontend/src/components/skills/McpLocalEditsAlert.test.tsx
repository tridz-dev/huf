// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { McpLocalEditsAlert } from './McpLocalEditsAlert';
import type { McpSkillRefreshResult } from '@/types/skill.types';

const BASE: McpSkillRefreshResult = {
  skill: 'figma-use',
  changed: true,
  applied: false,
  local_edits: true,
};

describe('McpLocalEditsAlert', () => {
  it('claims local edits when the import baseline is known', () => {
    render(<McpLocalEditsAlert check={BASE} />);
    expect(screen.getByText(/edited here after it was imported/)).toBeInTheDocument();
  });

  it('shows the server notice instead of the edited-here claim when the baseline is unknown', () => {
    const notice = 'This skill has no recorded import baseline, so local edits cannot be ruled out.';
    render(<McpLocalEditsAlert check={{ ...BASE, baseline_unknown: true, notice }} />);
    expect(screen.getByText(notice)).toBeInTheDocument();
    expect(screen.queryByText(/edited here after it was imported/)).not.toBeInTheDocument();
  });

  it('falls back to the edited-here claim when baseline_unknown has no notice', () => {
    render(<McpLocalEditsAlert check={{ ...BASE, baseline_unknown: true }} />);
    expect(screen.getByText(/edited here after it was imported/)).toBeInTheDocument();
  });
});
