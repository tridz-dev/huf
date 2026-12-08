// @vitest-environment jsdom
// Regression harness: structural WCAG 2.1 A/AA checks (axe-core) on the decision
// components. Contrast and layout rules need a browser and stay in the live pass.
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { axeViolations } from '@/test/axe';
import { QuestionCard } from './QuestionCard';
import { AllowedModelsRoutingEditor } from './policy/AllowedModelsRoutingEditor';
import { ConfirmActionDialog } from './policy/ConfirmActionDialog';
import { StepPick } from './setup/StepPick';
import { CsvImportDialog } from './eval/CsvImportDialog';
import { SidebarProvider } from '@/components/ui/sidebar';
import { PlaygroundShell } from '@/components/playground/PlaygroundShell';

vi.mock('@/services/decision/decisionEvalApi', () => ({ importCases: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }));
vi.mock('@/contexts/PermissionsContext', () => ({
  usePermissions: () => ({ hasCapability: () => true }),
}));

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as { ResizeObserver?: unknown }).ResizeObserver ??= RO;
window.matchMedia ??= ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false })) as never;
Element.prototype.scrollIntoView ??= () => {};
Element.prototype.hasPointerCapture ??= () => false;

describe('decision components pass axe', () => {
  it('QuestionCard', async () => {
    const { container } = render(
      <QuestionCard
        question={{ id: 'route', kind: 'select', instructions: '', options: [{ id: 'a', description: '' }] } as never}
        onUpdate={() => {}}
        onRemove={() => {}}
      />,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('setup wizard model pick list', async () => {
    const entries = [
      { key: 'a', label: 'Model A', vendor: 'v', family: null, adapter_id: 'x', wire_protocol: 'openai', capabilities: {}, needs: [], source: 'catalog' },
    ];
    const { container } = render(
      <StepPick
        entries={entries as never}
        backends={[{ adapter_id: 'local', label: 'Local rules', source: 'builtin', local: true }]}
        selectedKey="a"
        onPickEntry={() => {}}
        onPickBackend={() => {}}
      />,
    );
    expect(await axeViolations(container)).toEqual([]);
  });

  it('model routing dialog: every control is named', async () => {
    render(
      <AllowedModelsRoutingEditor
        models={[]}
        providers={[{ name: 'P1', provider_name: 'P1' }] as never}
        availableModels={[]}
        onModelsChange={() => {}}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /add/i }));
    expect(await screen.findByRole('dialog')).toBeTruthy();
    expect(screen.getByRole('combobox', { name: 'Provider' })).toBeTruthy();
    expect(screen.getByRole('combobox', { name: 'Model' })).toBeTruthy();
    expect(screen.getByRole('checkbox', { name: /Enable Auto Routing/ })).toBeTruthy();
    expect(await axeViolations()).toEqual([]);
  });

  it('confirmation dialog is labelled and holds focus', async () => {
    render(
      <ConfirmActionDialog open onOpenChange={() => {}} title="Publish as v2" description="v1 stops serving." confirmLabel="Publish" onConfirm={() => {}} />,
    );
    const dialog = await screen.findByRole('alertdialog').catch(() => screen.findByRole('dialog'));
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(await axeViolations()).toEqual([]);
  });

  it('CSV import dialog', async () => {
    render(<CsvImportDialog open onOpenChange={() => {}} evalSet="E" questions={{ route: 'select' }} onImported={() => {}} />);
    const dialog = await screen.findByRole('dialog');
    expect(dialog.contains(document.activeElement)).toBe(true);
    expect(await axeViolations()).toEqual([]);
  });

  it('Playground tabs reference mounted panels', async () => {
    const { container } = render(
      <MemoryRouter>
        <SidebarProvider>
        <PlaygroundShell mode="playground" onModeChange={() => {}} onRun={() => {}} running={false} canSaveTemplate onLoadTemplate={() => {}} onSaveTemplate={() => {}}>
          <div />
        </PlaygroundShell>
        </SidebarProvider>
      </MemoryRouter>,
    );
    expect(await axeViolations(container)).toEqual([]);
    const dangling = Array.from(container.querySelectorAll('[aria-controls]'))
      .map((el) => el.getAttribute('aria-controls') as string)
      .filter((id) => !document.getElementById(id));
    expect(dangling).toEqual([]);
  });
});
