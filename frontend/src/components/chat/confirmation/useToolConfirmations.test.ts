// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import { useToolConfirmations } from './useToolConfirmations';
import { getConversationMessages } from '@/services/chatApi';

vi.mock('@/services/chatApi', () => ({ getConversationMessages: vi.fn() }));
vi.mock('@/services/toolConfirmation/toolConfirmationApi', async (orig) => ({
	...(await orig<object>()),
	getPendingConfirmations: vi.fn().mockResolvedValue([]),
}));

beforeEach(() => vi.clearAllMocks());

describe('approval-resolved refresh', () => {
	it('reloads the conversation so the follow-up assistant message appears', async () => {
		const followUp = [{ name: 'M2', content: 'Done.' }];
		vi.mocked(getConversationMessages).mockResolvedValue({ data: followUp } as never);
		const append = vi.fn();
		const { result } = renderHook(() => useToolConfirmations('C1', append, []));
		act(() => result.current.handleApproval({ type: 'approval-resolved', conversation_id: 'C1' } as never));
		await waitFor(() => expect(append).toHaveBeenCalledWith(followUp));
	});

	it('ignores another conversation and approval-requested events', async () => {
		const append = vi.fn();
		const { result } = renderHook(() => useToolConfirmations('C1', append, []));
		act(() => result.current.handleApproval({ type: 'approval-resolved', conversation_id: 'OTHER' } as never));
		act(() => result.current.handleApproval({ type: 'approval-requested', conversation_id: 'C1' } as never));
		await new Promise((r) => setTimeout(r, 20));
		expect(getConversationMessages).not.toHaveBeenCalled();
	});
});
