/** Target index for a WAI-ARIA radio group key press, or null when the key is not a navigation key. */
export function nextRadioIndex(key: string, index: number, length: number): number | null {
	if (length <= 0) return null;
	switch (key) {
		case 'ArrowRight':
		case 'ArrowDown':
			return (index + 1) % length;
		case 'ArrowLeft':
		case 'ArrowUp':
			return (index - 1 + length) % length;
		case 'Home':
			return 0;
		case 'End':
			return length - 1;
		default:
			return null;
	}
}
