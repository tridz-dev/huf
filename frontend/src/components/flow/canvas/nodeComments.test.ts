// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import {
  NODE_COMMENT_MAX_LENGTH,
  groupNodeComments,
  liveCommentCount,
  nodesWithComments,
  validateNodeCommentText,
  type NodeComment,
} from './nodeComments';

const c = (name: string, node_id: string, orphaned = false): NodeComment => ({
  name,
  node_id,
  content: name,
  owner: 'a@example.com',
  creation: '2026-01-01T10:00:00Z',
  orphaned,
});

describe('node comment grouping', () => {
  const comments = [c('c1', 'n1'), c('c2', 'n2'), c('c3', 'n1'), c('c4', 'gone', true)];

  it('groups by node id keeping order', () => {
    const grouped = groupNodeComments(comments);
    expect(grouped.get('n1')?.map((x) => x.name)).toEqual(['c1', 'c3']);
    expect(grouped.get('gone')?.map((x) => x.name)).toEqual(['c4']);
  });

  it('counts only live comments for the badge', () => {
    expect(liveCommentCount(groupNodeComments(comments).get('n1'))).toBe(2);
    expect(liveCommentCount(groupNodeComments(comments).get('gone'))).toBe(0);
    expect(liveCommentCount(undefined)).toBe(0);
  });

  it('lists only nodes with live comments', () => {
    expect([...nodesWithComments(comments)].sort()).toEqual(['n1', 'n2']);
  });
});

describe('validateNodeCommentText', () => {
  it('refuses blank text', () => {
    expect(validateNodeCommentText('   ')).toBe('Write a comment first.');
  });

  it('accepts text up to the backend limit, inclusive', () => {
    expect(validateNodeCommentText('x'.repeat(NODE_COMMENT_MAX_LENGTH))).toBeNull();
    expect(validateNodeCommentText('x'.repeat(NODE_COMMENT_MAX_LENGTH + 1))).not.toBeNull();
  });
});
