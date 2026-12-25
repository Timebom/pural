const DEFAULT_TAURI_BACKEND = 'http://127.0.0.1:8765';

declare global {
	interface Window {
		__TAURI_INTERNALS__?: {
			invoke?: (cmd: string, args?: Record<string, unknown>) => Promise<unknown>;
		};
	}
}

let cachedOrigin: string | null = null;
let resolving: Promise<string> | null = null;

export function isTauriApp(): boolean {
	return typeof window !== 'undefined' && Boolean(window.__TAURI_INTERNALS__);
}

export function backendOrigin(): string {
	if (cachedOrigin !== null) return cachedOrigin;
	if (typeof window === 'undefined') return '';
	const envOrigin = (import.meta.env.VITE_PURAL_API_URL as string | undefined)?.trim();
	if (envOrigin) {
		cachedOrigin = envOrigin.replace(/\/+$/, '');
		return cachedOrigin;
	}
	if (isTauriApp()) {
		return DEFAULT_TAURI_BACKEND;
	}
	return '';
}

export async function resolveBackendOrigin(): Promise<string> {
	if (cachedOrigin !== null) return cachedOrigin;
	if (resolving !== null) return resolving;

	resolving = (async () => {
		if (isTauriApp() && typeof window.__TAURI_INTERNALS__?.invoke === 'function') {
			try {
				const url = await window.__TAURI_INTERNALS__.invoke('backend_url');
				if (typeof url === 'string' && url.trim()) {
					cachedOrigin = url.trim().replace(/\/+$/, '');
					return cachedOrigin;
				}
			} catch {
				// Fall back to default localhost backend
			}
		}
		return backendOrigin();
	})();

	try {
		return await resolving;
	} finally {
		resolving = null;
	}
}

export async function apiUrl(path: string): Promise<string> {
	const origin = await resolveBackendOrigin();
	return `${origin}${path}`;
}

export async function wsUrl(): Promise<string> {
	const origin = await resolveBackendOrigin();
	if (origin) {
		return `${origin.replace(/^http/, 'ws')}/ws`;
	}
	const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
	return `${proto}//${window.location.host}/ws`;
}

export async function updateDesktopToggleShortcut(shortcut: string): Promise<string | null> {
	if (!isTauriApp() || typeof window.__TAURI_INTERNALS__?.invoke !== 'function') {
		return null;
	}
	try {
		await window.__TAURI_INTERNALS__.invoke('update_toggle_shortcut', { shortcut });
		return null;
	} catch (e) {
		return e instanceof Error ? e.message : String(e);
	}
}

export async function quitDesktopApp(): Promise<void> {
	if (!isTauriApp() || typeof window.__TAURI_INTERNALS__?.invoke !== 'function') {
		return;
	}
	try {
		await window.__TAURI_INTERNALS__.invoke('quit_app');
	} catch {
		// ignore if app is already closing
	}
}
