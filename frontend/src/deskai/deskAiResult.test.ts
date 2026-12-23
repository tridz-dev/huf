// @vitest-environment jsdom
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const js = import.meta.glob('../../../huf/public/js/deskai/result_card.js', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const hooks = readFileSync(resolve(process.cwd(), '../huf/hooks.py'), 'utf8');
const css = readFileSync(resolve(process.cwd(), '../huf/public/css/deskai_result.css'), 'utf8');
const api = () => (window as any).hufDeskaiResult;

beforeAll(() => { (0, eval)(Object.values(js)[0]); });
beforeEach(() => { document.body.innerHTML = '<div id="h"></div>'; delete (window as any).frappe; });
const host = () => document.getElementById('h') as HTMLElement;

const ARTEFACTS = [
  { kind: 'doctype', name: 'Patient', status: 'done' },
  { kind: 'report', name: 'Visits', status: 'done' },
  { kind: 'workspace', name: 'Clinic', status: 'done' },
  { kind: 'studio_page', name: 'Home', app_name: 'clinic-app', page_name: 'home', status: 'done' },
];

describe('routeFor', () => {
  it('maps built artefacts to desk and studio routes', () => {
    const r = (i: any) => api().routeFor(i)?.href;
    expect(r({ kind: 'doctype', name: 'Lab Test' })).toBe('/desk/lab-test');
    expect(r({ kind: 'report', name: 'Open Visits' })).toBe('/desk/query-report/Open%20Visits');
    expect(r({ kind: 'relative_report', name: 'Late Fees' })).toBe('/desk/huf_relative_report?report_id=Late%20Fees');
    expect(r({ kind: 'workspace', name: 'Clinic Care' })).toBe('/desk/clinic-care');
    expect(r({ kind: 'dashboard', name: 'Sales' })).toBe('/desk/dashboard-view/Sales');
    expect(r({ kind: 'studio_page', app_name: 'a b', page_name: 'home' })).toBe('/studio/app/a%20b/home');
    expect(r({ kind: 'studio_app', name: 'clinic' })).toBe('/studio/app/clinic');
    expect(r({ kind: 'web_page', name: 'About', route: '/about/us' })).toBe('/about/us');
    expect(r({ kind: 'web_page', name: 'About' })).toBe('/desk/web-page/About');
    expect(r({ kind: 'builder_page', name: 'Books', page_name: 'page-1a2b' })).toBe('/builder/page/page-1a2b');
    expect(r({ kind: 'builder_page', name: 'Books', page_name: 'page-1a2b', route: '/site-editor/page/page-1a2b' })).toBe('/site-editor/page/page-1a2b');
    expect(r({ kind: 'builder_page', name: 'Books', page_name: 'page-1a2b', route: '//evil.test/x' })).toBe('/builder/page/page-1a2b');
    expect(r({ kind: 'form', doctype: 'Patient', docname: 'P-1' })).toBe('/desk/patient/P-1');
  });
  it('refuses unsafe or unknown items', () => {
    expect(api().routeFor(null)).toBeNull();
    expect(api().routeFor({ kind: 'mystery', name: 'x' })).toBeNull();
    expect(api().routeFor({ kind: 'studio_page', app_name: '..', page_name: 'x' })).toBeNull();
    expect(api().routeFor({ kind: 'doctype', name: '' })).toBeNull();
  });
});

describe('renderCard', () => {
  it('success: status line, primary prefers Studio page, per-row links', () => {
    api().renderCard(host(), { status: 'Completed', title: 'Clinic', done: 4, total: 4, artefacts: ARTEFACTS });
    expect(host().querySelector('.huf-dr-status')!.textContent).toBe('Built 4 of 4 steps');
    expect(host().querySelector('.is-success')).toBeTruthy();
    const primary = host().querySelector('.huf-dr-primary') as HTMLAnchorElement;
    expect(primary.textContent).toBe('Open Home');
    expect(primary.getAttribute('href')).toBe('/studio/app/clinic-app/home');
    expect(host().querySelectorAll('.huf-dr-row')).toHaveLength(4);
    expect(host().querySelector('[role=alert]')).toBeNull();
  });
  it('opens in new tab safely, same tab otherwise', () => {
    api().renderCard(host(), { status: 'Completed', title: 'Clinic', done: 4, total: 4, artefacts: ARTEFACTS });
    const row = host().querySelector('.huf-dr-row')!;
    const [same, tab] = Array.from(row.querySelectorAll('a')) as HTMLAnchorElement[];
    expect(same.textContent).toBe('Open');
    expect(same.target).toBe('');
    expect(tab.textContent).toBe('Open in new tab');
    expect(tab.target).toBe('_blank');
    expect(tab.rel).toBe('noopener noreferrer');
    expect(tab.getAttribute('aria-label')).toBe('Open Patient in new tab');
  });
  it('same-tab desk links use frappe.set_route', () => {
    const set_route = vi.fn();
    (window as any).frappe = { set_route };
    api().renderCard(host(), { status: 'Completed', title: 'C', done: 1, total: 1, artefacts: [{ kind: 'doctype', name: 'Lab Test' }] });
    (host().querySelector('.huf-dr-primary') as HTMLAnchorElement).click();
    expect(set_route).toHaveBeenCalledWith('lab-test');
  });
  it('shows a human title, not the slug, and never repeats the primary Open in its own row', () => {
    api().renderCard(host(), { status: 'Completed', title: 'Roster', done: 1, total: 1, artefacts: [{ kind: 'studio_page', app_name: 'roster-app', page_name: 'roster-40696', name: 'roster-40696' }] });
    expect(host().querySelector('.huf-dr-primary')!.textContent).toBe('Open Roster');
    expect(host().querySelector('.huf-dr-item')!.textContent).toBe('Roster');
    const links = Array.from(host().querySelectorAll('.huf-dr-row a')).map((a) => a.textContent);
    expect(links).toEqual(['Open in new tab']);
    api().renderCard(host(), { status: 'Completed', title: 'x', done: 1, total: 1, artefacts: [{ kind: 'studio_page', app_name: 'a', page_name: 'p', name: 'p', title: 'Student roster' }] });
    expect(host().querySelector('.huf-dr-primary')!.textContent).toBe('Open Student roster');
  });
  it('partial: unfinished artefact has no links and a note', () => {
    api().renderCard(host(), { status: 'Completed', title: 'Clinic', done: 3, total: 4, artefacts: [{ kind: 'doctype', name: 'Patient', status: 'done' }, { kind: 'report', name: 'Visits', status: 'failed' }] });
    expect(host().querySelector('.is-partial')).toBeTruthy();
    expect(host().querySelector('[role=alert]')!.textContent).toMatch(/not finished/);
    const rows = host().querySelectorAll('.huf-dr-row');
    expect(rows[1].querySelectorAll('a')).toHaveLength(0);
    expect(rows[1].textContent).toContain('not finished');
  });
  it('failed: plain-language next step and resume', () => {
    const onRetry = vi.fn();
    api().renderCard(host(), { status: 'Failed', title: 'Clinic', done: 1, total: 4, error: 'Failed at report:X (KeyError)', artefacts: [{ kind: 'doctype', name: 'Patient', status: 'done' }], onRetry });
    expect(host().querySelector('.huf-dr-status')!.textContent).toBe('Stopped after 1 of 4 steps');
    expect(host().querySelector('[role=alert]')!.textContent).toMatch(/Nothing already created is lost/);
    expect(host().textContent).not.toContain('KeyError');
    (host().querySelector('.huf-dr-btn') as HTMLButtonElement).click();
    expect(onRetry).toHaveBeenCalled();
  });
  it('undo only when item offers it and a handler exists', () => {
    const onUndo = vi.fn();
    api().renderCard(host(), { status: 'Completed', title: 'T', done: 1, total: 1, artefacts: [{ kind: 'studio_page', app_name: 'a', page_name: 'p', name: 'p', undo: true }], onUndo });
    (host().querySelector('.huf-dr-undo') as HTMLButtonElement).click();
    expect(onUndo).toHaveBeenCalledOnce();
    api().renderCard(host(), { status: 'Completed', title: 'T', done: 1, total: 1, artefacts: [{ kind: 'doctype', name: 'P' }] });
    expect(host().querySelector('.huf-dr-undo')).toBeNull();
  });
  it('is registered and styled', () => {
    expect(hooks).toContain('/assets/huf/js/deskai/result_card.js');
    expect(hooks).toContain('/assets/huf/css/deskai_result.css');
    expect(css).toContain('.huf-dr-card');
  });
});
