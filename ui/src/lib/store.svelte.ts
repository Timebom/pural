import { postCancel, postChat, postMute, postStop, postVoiceListen, postWake } from './api';
import { wsUrl } from './runtime';
import type { AssistantState, DownloadProgressState, HistoryItem, ServerFrame } from './types';

export type ConnectionState = 'connecting' | 'open' | 'closed';
export type ThemeMode = 'light' | 'dark';

const THEME_STORAGE_KEY = 'pural-theme';

function loadInitialTheme(): ThemeMode {
	if (typeof window === 'undefined') return 'light';
	const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
	if (saved === 'dark' || saved === 'light') return saved;
	return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function applyTheme(mode: ThemeMode): void {
	if (typeof document === 'undefined') return;
	document.documentElement.dataset.theme = mode;
	window.localStorage.setItem(THEME_STORAGE_KEY, mode);
}

export class AssistantStore {
	connection = $state<ConnectionState>('connecting');
	state = $state<AssistantState>('idle');
	muted = $state<boolean>(false);
	hasSpeaker = $state<boolean>(true);
	ttsProblem = $state<string | null>(null);
	llmProblem = $state<string | null>(null);
	voiceAvailable = $state<boolean>(false);
	wakeAvailable = $state<boolean>(false);
	wakeEnabled = $state<boolean>(false);
	wakePhrase = $state<string>('hey jarvis');
	onboardingCompleted = $state<boolean>(true);
	snapshotReceived = $state<boolean>(false);
	downloadProgress = $state<DownloadProgressState | null>(null);
	awaitingAnswer = $state<boolean>(false);
	history = $state<HistoryItem[]>([]);
	streamingText = $state<string>('');
	lastError = $state<string | null>(null);
	theme = $state<ThemeMode>(loadInitialTheme());

	private ws: WebSocket | null = null;
	private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
	private retryDelayMs = 1000;
	private disposed = false;

	constructor() {
		applyTheme(this.theme);
	}

	connect(): void {
		if (typeof window === 'undefined' || this.disposed) return;
		this.clearReconnect();
		this.connection = 'connecting';
		void this.openSocket();
	}

	private async openSocket(): Promise<void> {
		if (typeof window === 'undefined' || this.disposed) return;
		const url = await wsUrl();
		if (this.disposed) return;
		const socket = new WebSocket(url);
		this.ws = socket;

		socket.onopen = () => {
			if (this.disposed) return;
			this.connection = 'open';
			this.retryDelayMs = 1000;
			this.lastError = null;
		};

		socket.onmessage = (event) => {
			try {
				const frame = JSON.parse(String(event.data)) as ServerFrame;
				this.handleFrame(frame);
			} catch {
				// ignore malformed frame
			}
		};

		socket.onclose = () => {
			if (this.ws === socket) {
				this.ws = null;
			}
			if (this.disposed) return;
			this.connection = 'closed';
			this.scheduleReconnect();
		};

		socket.onerror = () => {
			socket.close();
		};
	}

	disconnect(): void {
		this.disposed = true;
		this.clearReconnect();
		this.ws?.close();
		this.ws = null;
	}

	toggleTheme(): void {
		this.theme = this.theme === 'dark' ? 'light' : 'dark';
		applyTheme(this.theme);
	}

	clearError(): void {
		this.lastError = null;
	}

	async sendChat(text: string, speak = true): Promise<void> {
		const trimmed = text.trim();
		if (!trimmed) return;
		this.lastError = null;
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify({ type: 'chat', text: trimmed, speak }));
			return;
		}
		try {
			const res = await postChat(trimmed, speak);
			const now = Date.now() / 1000;
			this.history = [
				...this.history,
				{ type: 'user', text: trimmed, timestamp: now },
				{
					type: 'assistant',
					text: res.text,
					awaiting_answer: res.awaiting_answer,
					card: res.card,
					timestamp: now,
				},
			];
			this.awaitingAnswer = res.awaiting_answer;
		} catch (e) {
			this.lastError = e instanceof Error ? e.message : String(e);
		}
	}

	async triggerListen(): Promise<void> {
		this.lastError = null;
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify({ type: 'listen', speak: !this.muted }));
			return;
		}
		try {
			await postVoiceListen(!this.muted);
		} catch (e) {
			this.lastError = e instanceof Error ? e.message : String(e);
		}
	}

	async toggleMute(): Promise<void> {
		const next = !this.muted;
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify({ type: 'mute', muted: next }));
			return;
		}
		try {
			const res = await postMute(next);
			this.muted = res.muted;
		} catch (e) {
			this.lastError = e instanceof Error ? e.message : String(e);
		}
	}

	async cancel(): Promise<void> {
		this.awaitingAnswer = false;
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify({ type: 'cancel' }));
			return;
		}
		try {
			await postCancel();
		} catch (e) {
			this.lastError = e instanceof Error ? e.message : String(e);
		}
	}

	async stopSpeaking(): Promise<void> {
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify({ type: 'stop' }));
			return;
		}
		try {
			await postStop();
		} catch (e) {
			this.lastError = e instanceof Error ? e.message : String(e);
		}
	}

	async toggleWake(): Promise<void> {
		const next = !this.wakeEnabled;
		this.lastError = null;
		if (this.ws && this.ws.readyState === WebSocket.OPEN) {
			this.ws.send(JSON.stringify({ type: 'wake', enabled: next }));
			return;
		}
		try {
			const res = await postWake(next);
			this.wakeEnabled = res.enabled;
			this.wakePhrase = res.phrase;
		} catch (e) {
			this.lastError = e instanceof Error ? e.message : String(e);
		}
	}

	private handleFrame(frame: ServerFrame): void {
		switch (frame.type) {
			case 'snapshot':
				this.state = frame.state;
				this.muted = frame.muted;
				this.hasSpeaker = frame.has_speaker ?? !frame.muted;
				this.ttsProblem = frame.tts_problem ?? null;
				this.llmProblem = frame.llm_problem;
				this.voiceAvailable = frame.voice_available;
				this.wakeAvailable = frame.wake_available;
				this.wakeEnabled = frame.wake_enabled;
				this.wakePhrase = frame.wake_phrase;
				this.onboardingCompleted = frame.onboarding_completed ?? true;
				this.downloadProgress = frame.download_progress ?? null;
				this.snapshotReceived = true;
				this.history = frame.history;
				this.streamingText = '';
				this.awaitingAnswer = Boolean(frame.history.at(-1)?.awaiting_answer);
				break;
			case 'state':
				this.state = frame.state;
				break;
			case 'user':
				this.streamingText = '';
				this.history = [...this.history, { type: 'user', text: frame.text, timestamp: frame.timestamp }];
				break;
			case 'assistant_delta':
				this.streamingText += frame.text;
				break;
			case 'assistant':
				this.streamingText = '';
				this.history = [
					...this.history,
					{
						type: 'assistant',
						text: frame.text,
						awaiting_answer: frame.awaiting_answer,
						card: frame.card,
						timestamp: frame.timestamp,
					},
				];
				this.awaitingAnswer = Boolean(frame.awaiting_answer);
				break;
			case 'announcement':
				this.history = [
					...this.history,
					{ type: 'announcement', text: frame.text, timestamp: frame.timestamp },
				];
				break;
			case 'mute':
				this.muted = frame.muted;
				break;
			case 'wake':
				this.wakeEnabled = frame.enabled;
				this.wakePhrase = frame.phrase;
				break;
			case 'config_updated':
				this.state = frame.state;
				this.muted = frame.muted;
				if (typeof frame.has_speaker === 'boolean') {
					this.hasSpeaker = frame.has_speaker;
				}
				if (frame.tts_problem !== undefined) {
					this.ttsProblem = frame.tts_problem;
				}
				this.llmProblem = frame.llm_problem;
				if (typeof frame.wake_enabled === 'boolean') {
					this.wakeEnabled = frame.wake_enabled;
				}
				if (typeof frame.wake_phrase === 'string') {
					this.wakePhrase = frame.wake_phrase;
				}
				if (typeof frame.onboarding_completed === 'boolean') {
					this.onboardingCompleted = frame.onboarding_completed;
				}
				break;
			case 'download_progress': {
				const { type: _t, ...progress } = frame;
				this.downloadProgress = progress.active ? progress : null;
				break;
			}
			case 'error':
				this.streamingText = '';
				this.lastError = frame.text;
				break;
			case 'pong':
				break;
		}
	}

	private scheduleReconnect(): void {
		this.clearReconnect();
		const delay = this.retryDelayMs;
		this.retryDelayMs = Math.min(this.retryDelayMs * 2, 5000);
		this.reconnectTimer = setTimeout(() => this.connect(), delay);
	}

	private clearReconnect(): void {
		if (this.reconnectTimer !== null) {
			clearTimeout(this.reconnectTimer);
			this.reconnectTimer = null;
		}
	}
}

export const assistantStore = new AssistantStore();
