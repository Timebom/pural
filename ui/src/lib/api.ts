import { apiUrl } from './runtime';
import type {
	AudioDevicesResponse,
	ClipboardCardData,
	CNNFeedbackResponse,
	ConfigResponse,
	DirectoryPickResponse,
	LLMBackendKind,
	ModelDownloadResponse,
	ModelsResponse,
	ModelStatusResponse,
	MusicCardData,
	RichCard,
	StatusResponse,
} from './types';

async function request<T>(url: string, init?: RequestInit): Promise<T> {
	const target = await apiUrl(url);
	const res = await fetch(target, {
		headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
		...init,
	});
	if (!res.ok) {
		let detail = `HTTP ${res.status}`;
		try {
			const body = await res.json();
			if (typeof body?.detail === 'string') {
				detail = body.detail;
			}
		} catch {
			// ignore non-JSON error body
		}
		throw new Error(detail);
	}
	return (await res.json()) as T;
}

export function fetchStatus(): Promise<StatusResponse> {
	return request<StatusResponse>('/api/status');
}

export function fetchCNNFeedback(): Promise<CNNFeedbackResponse> {
	return request<CNNFeedbackResponse>('/api/cnn/feedback');
}

export function clearCNNFeedback(): Promise<{ enabled: boolean; cleared: number }> {
	return request<{ enabled: boolean; cleared: number }>('/api/cnn/feedback', {
		method: 'DELETE',
	});
}

export function fetchConfig(): Promise<ConfigResponse> {
	return request<ConfigResponse>('/api/config');
}

export function patchConfig(patch: Record<string, unknown>): Promise<ConfigResponse> {
	return request<ConfigResponse>('/api/config', {
		method: 'PATCH',
		body: JSON.stringify(patch),
	});
}

export function fetchModels(backend?: LLMBackendKind, host?: string): Promise<ModelsResponse> {
	const params = new URLSearchParams();
	if (backend) params.set('backend', backend);
	if (host) params.set('host', host);
	const qs = params.toString();
	return request<ModelsResponse>(`/api/llm/models${qs ? `?${qs}` : ''}`);
}

export function fetchAudioDevices(): Promise<AudioDevicesResponse> {
	return request<AudioDevicesResponse>('/api/audio/devices');
}

export function fetchModelStatus(modelsDir?: string): Promise<ModelStatusResponse> {
	const params = new URLSearchParams();
	if (modelsDir !== undefined) params.set('models_dir', modelsDir);
	const qs = params.toString();
	return request<ModelStatusResponse>(`/api/models/status${qs ? `?${qs}` : ''}`);
}

export function postDownloadModels(
	targets: string[] = [],
	modelsDir?: string,
	force = false,
): Promise<ModelDownloadResponse> {
	return request<ModelDownloadResponse>('/api/models/download', {
		method: 'POST',
		body: JSON.stringify({
			targets,
			...(modelsDir !== undefined ? { models_dir: modelsDir } : {}),
			force,
		}),
	});
}

export function postPickDirectory(initialDir?: string): Promise<DirectoryPickResponse> {
	return request<DirectoryPickResponse>('/api/system/pick-directory', {
		method: 'POST',
		body: JSON.stringify(initialDir !== undefined ? { initial_dir: initialDir } : {}),
	});
}

export function postPreviewTts(
	engine: 'piper' | 'phonon' | 'supertonic' | 'kokoro',
): Promise<{ played: boolean; engine: string; duration: number }> {
	return request(`/api/tts/preview/${engine}`, { method: 'POST' });
}

export function postChat(
	text: string,
	speak = true,
): Promise<{ text: string; awaiting_answer: boolean; card?: RichCard }> {
	return request('/api/chat', {
		method: 'POST',
		body: JSON.stringify({ text, speak }),
	});
}

export function postMute(muted: boolean): Promise<{ muted: boolean }> {
	return request('/api/mute', {
		method: 'POST',
		body: JSON.stringify({ muted }),
	});
}

export function postCancel(): Promise<{ ok: boolean }> {
	return request('/api/cancel', { method: 'POST' });
}

export function postStop(): Promise<{ stopped: boolean; state: string }> {
	return request('/api/stop', { method: 'POST' });
}

export function postPronounce(
	word: string,
	audio = '',
): Promise<{ played: boolean; source: 'audio' | 'tts' }> {
	return request('/api/audio/pronounce', {
		method: 'POST',
		body: JSON.stringify({ word, audio }),
	});
}

export function postMusicAction(
	action: 'play' | 'pause' | 'next' | 'previous' | 'refresh',
): Promise<{ ok: boolean; message: string; card: MusicCardData | null }> {
	return request('/api/music/action', {
		method: 'POST',
		body: JSON.stringify({ action }),
	});
}

export function postCancelTimer(which = ''): Promise<{ ok: boolean; message: string }> {
	return request('/api/timer/cancel', {
		method: 'POST',
		body: JSON.stringify({ which }),
	});
}

export function postDeleteReminder(id: string): Promise<{ ok: boolean; message: string }> {
	return request('/api/reminders/delete', {
		method: 'POST',
		body: JSON.stringify({ id }),
	});
}

export function postDeleteNote(id: string): Promise<{ ok: boolean; message: string }> {
	return request('/api/notes/delete', {
		method: 'POST',
		body: JSON.stringify({ id }),
	});
}

export function postOpenFile(
	path: string,
	action: 'open' | 'reveal' = 'open',
): Promise<{ ok: boolean; message: string }> {
	return request('/api/files/open', {
		method: 'POST',
		body: JSON.stringify({ path, action }),
	});
}

export function fetchClipboard(): Promise<{
	available: boolean;
	backend: string;
	error: string | null;
	card: ClipboardCardData | null;
}> {
	return request('/api/clipboard');
}

export function postClipboardAction(
	action: 'copy' | 'clear' | 'save_note',
	text = '',
): Promise<{ ok: boolean; message: string; card: RichCard | null }> {
	return request('/api/clipboard', {
		method: 'POST',
		body: JSON.stringify({ action, text }),
	});
}

export function postTestNotification(): Promise<{ sent: boolean }> {
	return request('/api/notifications/test', { method: 'POST' });
}

export function postWake(enabled: boolean): Promise<{ enabled: boolean; phrase: string }> {
	return request('/api/wake', {
		method: 'POST',
		body: JSON.stringify({ enabled }),
	});
}

export function postVoiceListen(speak = true): Promise<{
	transcript: string;
	reply: string;
	awaiting_answer: boolean;
}> {
	return request(`/api/voice/listen?speak=${speak ? 'true' : 'false'}`, { method: 'POST' });
}
