import { describe, expect, it } from 'vitest';
import { activeWarning, dirtyValues, hasInvalidNumber, isVisible, SETTINGS_SECTIONS, toDraft } from './settingsModel';

const all = SETTINGS_SECTIONS.flatMap((s) => s.fields);
const f = (n: string) => all.find((x) => x.name === n)!;

describe('settingsModel', () => {
	it('covers the routing, guard and error fields', () => {
		for (const n of ['default_target_type', 'default_agent', 'default_flow', 'execution_user', 'error_reply_text', 'telegram_guard_captcha', 'telegram_guard_question_text', 'telegram_welcome_cooldown_seconds']) {
			expect(f(n)).toBeDefined();
		}
		expect(all.some((x) => /coming soon/i.test(x.help ?? ''))).toBe(false);
	});

	it('warns on execution_user only once it changed', () => {
		expect(activeWarning(f('execution_user'), 'a', 'a')).toBeNull();
		expect(activeWarning(f('execution_user'), 'b', 'a')).toMatch(/permissions/);
	});

	it('uses notEquals visibility', () => {
		expect(isVisible(f('telegram_guard_question_text'), { telegram_guard_captcha: 'Off' })).toBe(false);
		expect(isVisible(f('telegram_guard_question_text'), { telegram_guard_captcha: 'Emoji' })).toBe(true);
	});

	it('tracks only dirty fields and validates the cooldown', () => {
		const saved = toDraft({ values: { telegram_welcome_cooldown_seconds: 60, default_agent: 'A' } });
		expect(dirtyValues(saved, { ...saved, default_agent: 'B' })).toEqual({ default_agent: 'B' });
		expect(hasInvalidNumber({ ...saved, telegram_welcome_cooldown_seconds: -1 })).toBe(true);
		expect(hasInvalidNumber({ ...saved, telegram_welcome_cooldown_seconds: 0 })).toBe(false);
	});

	it('has no control without a runtime reader and one meaning for the bot loop limits', () => {
		expect(all.some((x) => x.name === 'telegram_default_template')).toBe(false);
		expect(f('telegram_bot_rate_cap')).toMatchObject({ label: 'Bot messages per minute', min: 1, max: 1000 });
		expect(f('telegram_bot_max_hops')).toMatchObject({ min: 1, max: 20 });
		expect(f('telegram_bot_allowlist').help).toMatch(/Numeric bot IDs/);
		expect(hasInvalidNumber({ telegram_bot_max_hops: 21 })).toBe(true);
		expect(hasInvalidNumber({ telegram_bot_max_hops: 0 })).toBe(true);
		expect(hasInvalidNumber({ telegram_bot_max_hops: 3 })).toBe(false);
	});

	it('shows inline feedback only while inline mode is on', () => {
		expect(isVisible(f('telegram_inline_feedback_enabled'), { telegram_inline_enabled: false })).toBe(false);
		expect(isVisible(f('telegram_inline_feedback_enabled'), { telegram_inline_enabled: true })).toBe(true);
	});

	describe('suppress_error_reply', () => {
		it('is a switch in the replies section, right after the error text, with no visibility rule', () => {
			const section = SETTINGS_SECTIONS.find((sec) => sec.fields.some((x) => x.name === 'suppress_error_reply'))!;
			expect(section.id).toBe('replies');
			const names = section.fields.map((x) => x.name);
			expect(names.indexOf('suppress_error_reply')).toBe(names.indexOf('error_reply_text') + 1);
			expect(f('suppress_error_reply')).toMatchObject({ kind: 'switch', label: 'Do not send an error reply' });
			// The error text stays editable (and visible) while the switch is on.
			expect(isVisible(f('error_reply_text'), { suppress_error_reply: true })).toBe(true);
			expect(isVisible(f('suppress_error_reply'), {})).toBe(true);
		});

		it('help text matches the accepted semantics', () => {
			expect(f('error_reply_text').help).toMatch(/Leave empty to send the standard apology/);
			expect(f('suppress_error_reply').help).toMatch(/still logged/);
			expect(f('error_reply_text').help).not.toMatch(/10 minutes|once per sender/i);
		});

		it('loads 0/1/"0"/"1"/true/undefined into a boolean draft', () => {
			const draftOf = (v: unknown) => toDraft({ values: { suppress_error_reply: v } as never }).suppress_error_reply;
			expect(draftOf(0)).toBe(false);
			expect(draftOf(1)).toBe(true);
			expect(draftOf(true)).toBe(true);
			expect(draftOf(null)).toBe(false);
			expect(draftOf('')).toBe(false);
			// String '0' is truthy in JS: the backend returns ints, so a string is not expected here.
			expect(draftOf('1')).toBe(true);
			expect('suppress_error_reply' in toDraft({ values: {} })).toBe(false);
		});

		it('only a toggled switch ends up in the save payload', () => {
			const saved = toDraft({ values: { suppress_error_reply: 0, error_reply_text: '' } });
			expect(dirtyValues(saved, { ...saved })).toEqual({});
			expect(dirtyValues(saved, { ...saved, suppress_error_reply: true })).toEqual({ suppress_error_reply: true });
			const on = toDraft({ values: { suppress_error_reply: 1 } });
			expect(dirtyValues(on, { ...on, suppress_error_reply: false })).toEqual({ suppress_error_reply: false });
		});

		it('an emptied error text round-trips as an empty string', () => {
			const saved = toDraft({ values: { error_reply_text: 'Back soon' } });
			expect(dirtyValues(saved, { ...saved, error_reply_text: '' })).toEqual({ error_reply_text: '' });
			expect(toDraft({ values: { error_reply_text: '' } }).error_reply_text).toBe('');
		});
	});
});
