// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { retagNodeWrappers } from './NodeWrapperRoles';

describe('retagNodeWrappers', () => {
  it('turns step wrappers that hold buttons into groups and leaves other roles alone', () => {
    const root = document.createElement('div');
    root.innerHTML =
      '<div class="react-flow__node" role="button" tabindex="0"><button>Add a step here</button></div>' +
      '<div class="react-flow__node" role="group"></div><div role="button" class="other"></div>';
    expect(retagNodeWrappers(root)).toBe(1);
    expect(root.querySelector('.react-flow__node')?.getAttribute('role')).toBe('group');
    expect(root.querySelector('.react-flow__node')?.getAttribute('tabindex')).toBe('0');
    expect(root.querySelector('.other')?.getAttribute('role')).toBe('button');
  });
});
