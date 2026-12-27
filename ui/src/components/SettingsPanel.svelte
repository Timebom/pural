<script lang="ts" module>
	export type SettingsSection = 'general' | 'ai' | 'voice' | 'models' | 'tools' | 'keys';
</script>

<script lang="ts">
	import { onMount } from 'svelte';
	import {
		fetchAudioDevices,
		fetchConfig,
		fetchModels,
		fetchModelStatus,
		patchConfig,
		postDownloadModels,
		postPickDirectory,
	} from '../lib/api';
	import { updateDesktopToggleShortcut } from '../lib/runtime';
	import { assistantStore } from '../lib/store.svelte';
	import type {
		AssistantSettings,
		AudioDevice,
		LLMBackendKind,
		ModelTargetStatus,
	} from '../lib/types';
	import AiIntentTab from './settings/AiIntentTab.svelte';
	import GeneralTab from './settings/GeneralTab.svelte';
	import ModelsTab from './settings/ModelsTab.svelte';
	import ShortcutsTab from './settings/ShortcutsTab.svelte';
	import ToolsTab from './settings/ToolsTab.svelte';
	import VoiceAudioTab from './settings/VoiceAudioTab.svelte';

	interface Props {
		section: SettingsSection;
		missingActiveModels?: number;
		onSelectSection?: (next: SettingsSection) => void;
		onReplayWelcome?: () => void;
	}

	let {
		section,
		missingActiveModels = $bindable<number>(0),
		onSelectSection,
		onReplayWelcome,
	}: Props = $props();

	const DEFAULT_TOGGLE_SHORTCUT = 'Control+Shift+Space';

	let loading = $state(true);
	let saving = $state(false);
	let loadError = $state<string | null>(null);
	let saveMessage = $state<string | null>(null);
	let saveError = $state<string | null>(null);
	let recordingShortcut = $state(false);

	let configPath = $state('');
	let defaultModelsDir = $state('');
	let cfg = $state<AssistantSettings | null>(null);

	let models = $state<string[]>([]);
	let modelsLoading = $state(false);
	let modelsError = $state<string | null>(null);

	let modelTargets = $state<ModelTargetStatus[]>([]);
	let modelStatusLoading = $state(false);
	let modelStatusError = $state<string | null>(null);
	let pickingModelsDir = $state(false);
	let downloadingModels = $state(false);
	let downloadNotice = $state<string | null>(null);

	let audioDevices = $state<AudioDevice[]>([]);
	let audioError = $state<string | null>(null);

	$effect(() => {
		if (!cfg) {
			missingActiveModels = 0;
			return;
		}
		const active = new Set<string>(['vad', cfg.tts.engine, cfg.stt.engine]);
		missingActiveModels = modelTargets.filter((t) => active.has(t.name) && !t.present).length;
	});

	$effect(() => {
		section;
		recordingShortcut = false;
	});

	async function refreshModels(backend?: LLMBackendKind, host?: string): Promise<void> {
		modelsLoading = true;
		modelsError = null;
		try {
			const res = await fetchModels(backend, host);
			models = res.models;
			modelsError = res.error;
		} catch (e) {
			models = [];
			modelsError = e instanceof Error ? e.message : String(e);
		} finally {
			modelsLoading = false;
		}
	}

	async function refreshModelStatus(dir?: string): Promise<void> {
		modelStatusLoading = true;
		modelStatusError = null;
		try {
			const res = await fetchModelStatus(dir);
			modelTargets = res.targets;
			if (res.default_models_dir) {
				defaultModelsDir = res.default_models_dir;
			}
		} catch (e) {
			modelStatusError = e instanceof Error ? e.message : String(e);
		} finally {
			modelStatusLoading = false;
		}
	}

	async function browseModelsDir(): Promise<void> {
		if (!cfg || pickingModelsDir) return;
		pickingModelsDir = true;
		modelStatusError = null;
		downloadNotice = null;
		try {
			const res = await postPickDirectory(cfg.models_dir);
			if (res.path) {
				cfg.models_dir = res.path;
				await refreshModelStatus(res.path);
			} else if (res.error && !res.cancelled) {
				modelStatusError = res.error;
			}
		} catch (e) {
			modelStatusError = e instanceof Error ? e.message : String(e);
		} finally {
			pickingModelsDir = false;
		}
	}

	async function downloadTargets(targets: string[], force = false): Promise<void> {
		if (!cfg || downloadingModels) return;
		downloadingModels = true;
		modelStatusError = null;
		downloadNotice = null;
		try {
			const res = await postDownloadModels(targets, cfg.models_dir.trim(), force);
			cfg.models_dir = res.models_dir;
			const label = targets.length === 1 ? targets[0].toUpperCase() : 'Models';
			downloadNotice = res.has_speaker
				? `${label} ready in ${res.models_dir}`
				: res.tts_problem
					? `Downloaded ${label}, but TTS warning: ${res.tts_problem}`
					: `${label} ready in ${res.models_dir}`;
			await refreshModelStatus(res.models_dir);
		} catch (e) {
			modelStatusError = e instanceof Error ? e.message : String(e);
		} finally {
			downloadingModels = false;
		}
	}

	async function downloadActiveModels(): Promise<void> {
		if (!cfg) return;
		const targets = Array.from(new Set<string>(['vad', cfg.tts.engine, cfg.stt.engine]));
		await downloadTargets(targets, false);
	}

	async function loadAll(): Promise<void> {
		loading = true;
		loadError = null;
		try {
			const [configRes, devRes] = await Promise.all([fetchConfig(), fetchAudioDevices()]);
			cfg = configRes.config;
			configPath = configRes.path;
			defaultModelsDir = configRes.default_models_dir ?? configRes.config.models_dir;
			audioDevices = devRes.devices;
			audioError = devRes.error;
			await Promise.all([
				refreshModels(configRes.config.llm.backend, configRes.config.llm.host),
				refreshModelStatus(configRes.config.models_dir),
			]);
		} catch (e) {
			loadError = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}

	function selectBackend(backend: LLMBackendKind): void {
		if (!cfg || cfg.llm.backend === backend) return;
		cfg.llm.backend = backend;
		cfg.llm.host = backend === 'lmstudio' ? 'http://localhost:1234' : 'http://localhost:11434';
		cfg.llm.model = backend === 'lmstudio' ? '' : 'llama3.2';
		void refreshModels(cfg.llm.backend, cfg.llm.host);
	}

	function formatShortcutEvent(event: KeyboardEvent): string | null {
		const ignored = new Set([
			'Control', 'Shift', 'Alt', 'Meta', 'OS',
			'ControlLeft', 'ControlRight', 'ShiftLeft', 'ShiftRight',
			'AltLeft', 'AltRight', 'MetaLeft', 'MetaRight',
		]);
		if (ignored.has(event.key) || ignored.has(event.code)) return null;

		const mods: string[] = [];
		if (event.ctrlKey) mods.push('Control');
		if (event.altKey) mods.push('Alt');
		if (event.shiftKey) mods.push('Shift');
		if (event.metaKey) mods.push('Super');

		let keyPart = '';
		if (event.code === 'Space') {
			keyPart = 'Space';
		} else if (/^Key[A-Z]$/.test(event.code)) {
			keyPart = event.code.slice(3);
		} else if (/^Digit[0-9]$/.test(event.code)) {
			keyPart = event.code.slice(5);
		} else if (/^F([1-9]|1[0-2])$/.test(event.code)) {
			keyPart = event.code;
		} else if (event.code) {
			keyPart = event.code;
		}

		if (!keyPart) return null;
		if (mods.length === 0 && !/^F([1-9]|1[0-2])$/.test(keyPart)) return null;
		return [...mods, keyPart].join('+');
	}

	function handleShortcutRecordKeydown(event: KeyboardEvent): void {
		if (!recordingShortcut || !cfg) return;
		event.preventDefault();
		event.stopPropagation();
		if (event.key === 'Escape') {
			recordingShortcut = false;
			return;
		}
		const combo = formatShortcutEvent(event);
		if (combo) {
			cfg.shortcuts.toggle_window = combo;
			recordingShortcut = false;
		}
	}

	async function handleSave(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!cfg) return;
		saving = true;
		saveMessage = null;
		saveError = null;
		try {
			const res = await patchConfig({
				models_dir: cfg.models_dir.trim(),
				audio: cfg.audio,
				wake: cfg.wake,
				vad: {
					command_silence: Number(cfg.vad.command_silence),
					answer_silence: Number(cfg.vad.answer_silence),
					threshold: Number(cfg.vad.threshold),
				},
				stt: {
					engine: cfg.stt.engine,
					model: cfg.stt.model.trim(),
					download_root: cfg.stt.download_root.trim(),
					device: cfg.stt.device.trim(),
					compute_type: cfg.stt.compute_type.trim(),
					moonshine: {
						model: cfg.stt.moonshine.model,
						download_root: cfg.stt.moonshine.download_root.trim(),
					},
				},
				tts: {
					engine: cfg.tts.engine,
					path: cfg.tts.path.trim(),
					phonon: {
						model: cfg.tts.phonon.model.trim(),
						voice: cfg.tts.phonon.voice.trim(),
						quant: cfg.tts.phonon.quant.trim(),
					},
					supertonic: {
						model_dir: cfg.tts.supertonic.model_dir.trim(),
						voice: cfg.tts.supertonic.voice.trim(),
						speed: Number(cfg.tts.supertonic.speed),
						steps: Number(cfg.tts.supertonic.steps),
						lang: cfg.tts.supertonic.lang.trim(),
					},
					kokoro: {
						model: cfg.tts.kokoro.model.trim(),
						voices: cfg.tts.kokoro.voices.trim(),
						voice: cfg.tts.kokoro.voice.trim(),
						speed: Number(cfg.tts.kokoro.speed),
						lang: cfg.tts.kokoro.lang.trim(),
					},
				},
				intent_cnn: {
					enabled: cfg.intent_cnn.enabled,
					threshold: Number(cfg.intent_cnn.threshold),
					feedback_enabled: cfg.intent_cnn.feedback_enabled,
				},
				llm: {
					enabled: cfg.llm.enabled,
					backend: cfg.llm.backend,
					host: cfg.llm.host.trim(),
					model: cfg.llm.model.trim(),
					temperature: Number(cfg.llm.temperature),
					history_turns: Number(cfg.llm.history_turns),
				},
				tools: {
					online: cfg.tools.online,
					weather: {
						default_location: cfg.tools.weather.default_location.trim(),
					},
					search: {
						backend: cfg.tools.search.backend,
						region: cfg.tools.search.region.trim(),
					},
					calendar: {
						path: cfg.tools.calendar.path.trim(),
					},
					notes: {
						path: cfg.tools.notes.path.trim(),
					},
					files: {
						roots: cfg.tools.files.roots.map((r) => r.trim()).filter(Boolean),
					},
					power: {
						enabled: cfg.tools.power.enabled,
						dry_run: cfg.tools.power.dry_run,
					},
				},
				notifications: {
					enabled: cfg.notifications.enabled,
				},
				shortcuts: {
					toggle_window: cfg.shortcuts.toggle_window.trim(),
				},
			});
			cfg = res.config;
			configPath = res.path;
			if (res.default_models_dir) {
				defaultModelsDir = res.default_models_dir;
			}
			void refreshModelStatus(res.config.models_dir);
			const shortcutErr = await updateDesktopToggleShortcut(res.config.shortcuts.toggle_window);
			const warnings = [
				res.tts_problem ? `TTS: ${res.tts_problem}` : null,
				res.llm_problem ? `LLM: ${res.llm_problem}` : null,
			].filter(Boolean);
			if (shortcutErr) {
				saveError = `Saved config, but hotkey failed: ${shortcutErr}`;
			} else {
				saveMessage =
					warnings.length > 0 ? `Saved (${warnings.join(' · ')})` : 'Saved & reloaded';
			}
		} catch (e) {
			saveError = e instanceof Error ? e.message : String(e);
		} finally {
			saving = false;
		}
	}

	onMount(() => {
		void loadAll();
	});
</script>

<svelte:window onkeydown={handleShortcutRecordKeydown} />

{#if loading}
	<div class="flex flex-1 items-center justify-center py-10 text-sm text-text-muted">
		Loading settings...
	</div>
{:else if loadError || !cfg}
	<div class="p-5 sm:p-7">
		<div class="border-retro-border bg-retro-red/20 space-y-3 rounded-xl border-2 p-4">
			<p class="text-text-main text-sm font-bold">[ERROR] {loadError ?? 'Config unavailable'}</p>
			<button type="button" class="retro-btn-sm" onclick={loadAll}>RETRY</button>
		</div>
	</div>
{:else}
	<form class="flex min-h-0 flex-1 flex-col" onsubmit={handleSave}>
		<!-- Scrollable Active Tab Body -->
		<div class="min-h-0 flex-1 overflow-y-auto px-5 py-5 sm:px-7">
			{#if section === 'general'}
				<GeneralTab
					{configPath}
					notificationsEnabled={cfg.notifications.enabled}
					onNotificationsChanged={(val) => {
						if (cfg) cfg.notifications.enabled = val;
					}}
					onOpenModels={() => onSelectSection?.('models')}
					{onReplayWelcome}
				/>
			{:else if section === 'ai'}
				<AiIntentTab
					bind:cfg
					{models}
					{modelsLoading}
					{modelsError}
					onSelectBackend={selectBackend}
					onRefreshModels={refreshModels}
				/>
			{:else if section === 'voice'}
				<VoiceAudioTab bind:cfg {audioDevices} {audioError} />
			{:else if section === 'models'}
				<ModelsTab
					bind:cfg
					{defaultModelsDir}
					{modelTargets}
					{modelStatusLoading}
					{modelStatusError}
					{pickingModelsDir}
					{downloadingModels}
					downloadProgress={assistantStore.downloadProgress}
					{downloadNotice}
					onBrowse={browseModelsDir}
					onCheck={(dir) => void refreshModelStatus(dir)}
					onResetDefault={() => {
						if (!cfg || !defaultModelsDir) return;
						cfg.models_dir = defaultModelsDir;
						void refreshModelStatus(defaultModelsDir);
					}}
					onDownloadActive={downloadActiveModels}
					onDownloadTarget={(name, force) => void downloadTargets([name], force)}
				/>
			{:else if section === 'tools'}
				<ToolsTab bind:cfg />
			{:else}
				<ShortcutsTab
					bind:cfg
					{configPath}
					defaultToggleShortcut={DEFAULT_TOGGLE_SHORTCUT}
					{recordingShortcut}
					onToggleRecord={() => (recordingShortcut = !recordingShortcut)}
					onResetDefault={() => {
						if (!cfg) return;
						recordingShortcut = false;
						cfg.shortcuts.toggle_window = DEFAULT_TOGGLE_SHORTCUT;
					}}
				/>
			{/if}
		</div>

		<!-- Pinned Save Footer (shown on editable config tabs) -->
		{#if section !== 'general'}
			<div class="border-retro-border bg-secondary/45 flex shrink-0 flex-wrap items-center justify-between gap-3 border-t-2 px-4 py-2.5 sm:px-6">
				<div class="min-w-0 flex-1 text-xs">
					{#if saveError}
						<span class="font-bold text-text-main">[ERROR] {saveError}</span>
					{:else if saveMessage}
						<span class="font-bold text-text-main">[OK] {saveMessage}</span>
					{:else}
						<span class="text-text-muted block truncate">{configPath}</span>
					{/if}
				</div>

				<button
					type="submit"
					class="retro-btn bg-retro-green/40 hover:bg-retro-green/55 shrink-0 px-4 py-1.5 text-xs"
					disabled={saving}
				>
					{saving ? 'SAVING...' : 'SAVE & RELOAD'}
				</button>
			</div>
		{/if}
	</form>
{/if}
