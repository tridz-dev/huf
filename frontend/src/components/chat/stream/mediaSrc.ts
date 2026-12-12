const frappeUrl = import.meta.env.VITE_FRAPPE_URL || window.location.origin;

export function resolveAudioSrc(src: string): string {
	if (src.startsWith('http://') || src.startsWith('https://')) return src;
	return `${frappeUrl}${src.startsWith('/') ? '' : '/'}${src}`;
}

export function resolveVideoSrc(src: string): string {
	if (src.startsWith('http://') || src.startsWith('https://') || src.startsWith('data:') || src.startsWith('blob:')) return src;
	return `${frappeUrl}${src.startsWith('/') ? '' : '/'}${src}`;
}
