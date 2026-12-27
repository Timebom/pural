export type AssistantState = 'idle' | 'listening' | 'transcribing' | 'thinking' | 'speaking';

export type CheckStatus = 'ok' | 'warn' | 'fail' | 'off';

export type LLMBackendKind = 'ollama' | 'lmstudio';

export type TTSEngineKind = 'piper' | 'phonon' | 'supertonic' | 'kokoro';

export type STTEngineKind = 'whisper' | 'moonshine';

export type MoonshineModelKind =
	| 'tiny'
	| 'base'
	| 'tiny_streaming'
	| 'base_streaming'
	| 'small_streaming'
	| 'medium_streaming';

export type WeatherScene =
	| 'clear_day'
	| 'clear_night'
	| 'partly_cloudy_day'
	| 'partly_cloudy_night'
	| 'cloudy'
	| 'fog'
	| 'rain'
	| 'snow'
	| 'thunderstorm';

export interface WeatherCardData {
	kind: 'weather';
	day: 'today' | 'tomorrow';
	location: string;
	temperature: number | null;
	feels_like: number | null;
	high: number | null;
	low: number | null;
	condition: string;
	scene: WeatherScene;
	is_day: boolean;
	humidity: number | null;
	wind_speed: number | null;
	code: number;
}

export interface DictionaryDefinition {
	definition: string;
	example: string | null;
}

export interface DictionaryMeaning {
	part_of_speech: string;
	definitions: DictionaryDefinition[];
	synonyms: string[];
	antonyms: string[];
}

export interface DictionaryCardData {
	kind: 'dictionary';
	word: string;
	phonetic: string;
	audio: string;
	meanings: DictionaryMeaning[];
}

export interface MusicCardData {
	kind: 'music';
	title: string;
	artist: string;
	status: 'playing' | 'paused';
}

export interface SystemStatusCardData {
	kind: 'system_status';
	focus: 'battery' | 'cpu' | 'memory' | 'disk' | null;
	cpu_percent: number;
	memory_percent: number;
	memory_free_gb: number;
	disk_percent: number;
	disk_free_gb: number;
	battery_percent: number | null;
	plugged_in: boolean | null;
}

export interface TimerCardEntry {
	label: string;
	total_seconds: number;
	remaining_seconds: number;
	ends_at: number;
}

export interface TimerCardData {
	kind: 'timer';
	mode: 'single' | 'list';
	timers: TimerCardEntry[];
}

export interface CalendarCardEvent {
	title: string;
	date_label: string;
	time_label: string;
	all_day: boolean;
	location: string;
}

export interface CalendarCardData {
	kind: 'calendar';
	mode: 'day' | 'range' | 'next';
	label: string;
	events: CalendarCardEvent[];
}

export interface RemindersCardItem {
	id: string;
	kind: 'reminder' | 'alarm';
	title: string;
	time_label: string;
	repeat: string;
}

export interface RemindersCardData {
	kind: 'reminders';
	mode: 'reminders' | 'alarms';
	items: RemindersCardItem[];
}

export interface NotesCardEntry {
	id: string;
	title: string;
	body: string;
	created_label: string;
}

export interface NotesCardData {
	kind: 'notes';
	mode: 'single' | 'list';
	notes: NotesCardEntry[];
}

export interface FilesCardEntry {
	name: string;
	path: string;
	display_path: string;
	is_dir: boolean;
	ext: string;
	size_label: string;
	modified_label: string;
}

export interface FilesCardData {
	kind: 'files';
	query: string;
	results: FilesCardEntry[];
}

export type ClipboardContentKind = 'empty' | 'url' | 'path' | 'code' | 'text';

export interface ClipboardCardData {
	kind: 'clipboard';
	mode: 'read' | 'copied' | 'cleared' | 'transform';
	content_kind: ClipboardContentKind;
	text: string;
	truncated: boolean;
	char_count: number;
	word_count: number;
	line_count: number;
	backend: string;
	action_label: string;
	result: string;
}

export type RichCard =
	| WeatherCardData
	| DictionaryCardData
	| MusicCardData
	| SystemStatusCardData
	| TimerCardData
	| CalendarCardData
	| RemindersCardData
	| NotesCardData
	| FilesCardData
	| ClipboardCardData;

export interface HistoryItem {
	type: 'user' | 'assistant' | 'announcement';
	text: string;
	timestamp: number;
	awaiting_answer?: boolean;
	card?: RichCard;
}

export interface SnapshotFrame {
	type: 'snapshot';
	state: AssistantState;
	muted: boolean;
	has_speaker?: boolean;
	tts_problem?: string | null;
	llm_problem: string | null;
	voice_available: boolean;
	wake_available: boolean;
	wake_enabled: boolean;
	wake_phrase: string;
	onboarding_completed?: boolean;
	download_progress?: DownloadProgressState | null;
	history: HistoryItem[];
}

export interface StateFrame {
	type: 'state';
	state: AssistantState;
	timestamp: number;
}

export interface TextFrame {
	type: 'user' | 'assistant' | 'assistant_delta' | 'announcement' | 'error';
	text: string;
	timestamp: number;
	awaiting_answer?: boolean;
	card?: RichCard;
}

export interface MuteFrame {
	type: 'mute';
	muted: boolean;
}

export interface WakeFrame {
	type: 'wake';
	enabled: boolean;
	phrase: string;
}

export interface ConfigUpdatedFrame {
	type: 'config_updated';
	state: AssistantState;
	muted: boolean;
	has_speaker?: boolean;
	tts_problem?: string | null;
	llm_problem: string | null;
	wake_enabled?: boolean;
	wake_phrase?: string;
	onboarding_completed?: boolean;
}

export interface DownloadProgressState {
	active: boolean;
	target: string;
	targets: string[];
	target_index: number;
	total_targets: number;
	phase: 'downloading' | 'verifying' | 'done' | 'error';
	asset: string;
	downloaded_bytes: number;
	total_bytes: number | null;
	percent: number | null;
	overall_percent: number | null;
	detail: string;
}

export interface DownloadProgressFrame extends DownloadProgressState {
	type: 'download_progress';
}

export interface PongFrame {
	type: 'pong';
}

export type ServerFrame =
	| SnapshotFrame
	| StateFrame
	| TextFrame
	| MuteFrame
	| WakeFrame
	| ConfigUpdatedFrame
	| DownloadProgressFrame
	| PongFrame;

export interface CheckItem {
	group: string;
	name: string;
	status: CheckStatus;
	detail: string;
}

export interface StatusResponse {
	checks: CheckItem[];
	summary: Record<CheckStatus, number>;
}

export interface AudioDevice {
	index: number;
	name: string;
	inputs: number;
	outputs: number;
	default_rate: number;
	is_default_input: boolean;
	is_default_output: boolean;
}

export interface AudioDevicesResponse {
	devices: AudioDevice[];
	error: string | null;
}

export interface ModelsResponse {
	backend: LLMBackendKind;
	host: string;
	models: string[];
	error: string | null;
}

export interface AssistantSettings {
	onboarding_completed: boolean;
	models_dir: string;
	audio: {
		input_device: number | null;
	};
	vad: {
		path: string;
		threshold: number;
		command_silence: number;
		answer_silence: number;
		wait_seconds: number;
		max_seconds: number;
		preroll_frames: number;
	};
	wake: {
		phrase: string;
		threshold: number;
		cooldown_seconds: number;
	};
	stt: {
		engine: STTEngineKind;
		moonshine: {
			model: MoonshineModelKind;
			download_root: string;
		};
		model: string;
		download_root: string;
		device: string;
		compute_type: string;
	};
	tts: {
		engine: TTSEngineKind;
		path: string;
		phonon: {
			model: string;
			voice: string;
			quant: string;
		};
		supertonic: {
			model_dir: string;
			voice: string;
			speed: number;
			steps: number;
			lang: string;
		};
		kokoro: {
			model: string;
			voices: string;
			voice: string;
			speed: number;
			lang: string;
		};
	};
	intent_cnn: {
		enabled: boolean;
		path: string | null;
		threshold: number;
		feedback_enabled: boolean;
		feedback_max_entries: number;
	};
	llm: {
		enabled: boolean;
		backend: LLMBackendKind;
		model: string;
		host: string;
		temperature: number;
		max_tokens: number;
		keep_alive: string;
		timeout: number;
		history_turns: number;
	};
	tools: {
		online: boolean;
		weather: {
			default_location: string;
			timeout: number;
		};
		search: {
			region: string;
			backend: string;
			max_results: number;
			timeout: number;
		};
		reminders: {
			path: string;
		};
		calendar: {
			path: string;
		};
		notes: {
			path: string;
		};
		files: {
			roots: string[];
			max_depth: number;
			max_results: number;
		};
		power: {
			enabled: boolean;
			dry_run: boolean;
		};
	};
	notifications: {
		enabled: boolean;
	};
	shortcuts: {
		toggle_window: string;
	};
}

export interface ConfigResponse {
	config: AssistantSettings;
	path: string;
	default_models_dir?: string;
	llm_problem: string | null;
	tts_problem?: string | null;
	has_speaker?: boolean;
}

export interface ModelTargetStatus {
	name: string;
	present: boolean;
	detail: string;
	size_mb?: number;
}

export interface ModelStatusResponse {
	models_dir: string;
	default_models_dir: string;
	exists: boolean;
	targets: ModelTargetStatus[];
}

export interface ModelDownloadResponse {
	ok: boolean;
	targets: string[];
	models_dir: string;
	messages: string[];
	muted: boolean;
	has_speaker: boolean;
	tts_problem: string | null;
}

export interface DirectoryPickResponse {
	path: string | null;
	cancelled: boolean;
	supported: boolean;
	error: string | null;
}

export type FeedbackReason = 'unknown' | 'low_confidence' | 'borderline';

export interface CNNFeedbackEntry {
	timestamp: number;
	text: string;
	predicted: string;
	confidence: number;
	accepted: boolean;
	reason: FeedbackReason;
	top_k: [string, number][];
}

export interface CNNFeedbackResponse {
	enabled: boolean;
	max_entries: number;
	count: number;
	entries: CNNFeedbackEntry[];
}
