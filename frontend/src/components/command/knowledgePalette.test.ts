import { describe, expect, it } from 'vitest';
import { isKnowledgeTerm, matchSources, parseKnowledgeCommand } from './knowledgePalette';
import type { AttachableSource } from '@/components/agent/knowledge/useAttachableSources';

const src = (label: string, health: AttachableSource['health'], indexed = 12, total = 12): AttachableSource => ({
  name: label.toLowerCase().replace(/\s+/g, '-'), label, health, knowledgeType: 'sqlite_fts',
  counts: { total, indexed, pending: total - indexed, failed: 0, skipped: 0 },
});

describe('parseKnowledgeCommand', () => {
  it('parses /knowledge <query>', () => {
    expect(parseKnowledgeCommand('/knowledge support')).toEqual({ query: 'support' });
    expect(parseKnowledgeCommand('  /Knowledge   refund policy ')).toEqual({ query: 'refund policy' });
    expect(parseKnowledgeCommand('/knowledge')).toEqual({ query: '' });
  });
  it('ignores everything else', () => {
    expect(parseKnowledgeCommand('knowledge support')).toBeNull();
    expect(parseKnowledgeCommand('/knowledgebase')).toBeNull();
  });
});

describe('matchSources', () => {
  const all = [src('Legacy Support Wiki', 'broken'), src('Support Help Center', 'ready'), src('Product Docs', 'ready'), src('Support Ticket Archive', 'updating', 6, 10)];
  it('matches by name, prefix matches first, with health text', () => {
    const hits = matchSources(all, 'support');
    expect(hits.map((h) => h.label)).toEqual(['Support Help Center', 'Support Ticket Archive', 'Legacy Support Wiki']);
    expect(hits[0]).toMatchObject({ dot: 'ready', status: '12 docs ready' });
    expect(hits[1]).toMatchObject({ dot: 'attention', status: 'Indexing 60%' });
    expect(hits[2]).toMatchObject({ dot: 'error', status: 'Not working' });
  });
  it('needs two characters', () => expect(matchSources(all, 's')).toEqual([]));
});

describe('isKnowledgeTerm', () => {
  it('offers New source for a match or a knowledge word', () => {
    expect(isKnowledgeTerm('support', 2)).toBe(true);
    expect(isKnowledgeTerm('knowledge', 0)).toBe(true);
    expect(isKnowledgeTerm('agents', 0)).toBe(false);
  });
});
