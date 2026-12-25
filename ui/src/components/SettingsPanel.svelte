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
	import RetroSelect, { type SelectOption } from './RetroSelect.svelte';
	import type {
		AssistantSettings,
		AudioDevice,
		LLMBackendKind,
		ModelTargetStatus,
		MoonshineModelKind,
		STTEngineKind,
		TTSEngineKind,
	} from '../lib/types';

	const TTS_ENGINES: { id: TTSEngineKind; label: string }[] = [
		{ id: 'piper', label: 'PIPER' },
		{ id: 'phonon', label: 'PHONON' },
		{ id: 'supertonic', label: 'SUPERTONIC' },
		{ id: 'kokoro', label: 'KOKORO' },
	];

	const STT_ENGINES: { id: STTEngineKind; label: string }[] = [
		{ id: 'whisper', label: 'WHISPER' },
		{ id: 'moonshine', label: 'MOONSHINE' },
	];

	const MOONSHINE_MODELS: MoonshineModelKind[] = [
		'tiny',
		'base',
		'tiny_streaming',
		'base_streaming',
		'small_streaming',
		'medium_streaming',
	];

	const MOONSHINE_OPTIONS: SelectOption[] = MOONSHINE_MODELS.map((m) => ({
		value: m,
		label: m,
	}));

	const SEARCH_BACKEND_OPTIONS: SelectOption[] = [
		{ value: 'duckduckgo', label: 'duckduckgo (private)' },
		{ value: 'auto', label: 'auto (multi-engine)' },
	];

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

	const activeModelTargets = $derived.by<ModelTargetStatus[]>(() => {
		if (!cfg) return [];
		const wanted = new Set<string>(['vad', cfg.tts.engine, cfg.stt.engine]);
		return modelTargets.filter((t) => wanted.has(t.name));
	});

	const missingActiveCount = $derived(
		activeModelTargets.filter((t) => !t.present).length,
	);

	const inputDevices = $derived(audioDevices.filter((d) => d.inputs > 0));

	const micOptions = $derived<SelectOption[]>([
		{ value: '', label: 'System Default Microphone' },
		...inputDevices.map((dev) => ({
			value: String(dev.index),
			label: `[${dev.index}] ${dev.name}${dev.is_default_input ? ' (default)' : ''}`,
		})),
	]);

	const llmModelOptions = $derived.by<SelectOption[]>(() => {
		if (!cfg) return [];
		const list: SelectOption[] = [];
		if (cfg.llm.backend === 'lmstudio') {
			list.push({ value: '', label: 'Auto-detect loaded model' });
		}
		for (const m of models) {
			list.push({ value: m, label: m });
		}
		if (cfg.llm.model && !models.includes(cfg.llm.model)) {
			list.push({ value: '__custom__', label: `Custom: ${cfg.llm.model}` });
		}
		return list;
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

	async function downloadActiveModels(): Promise<void> {
		if (!cfg || downloadingModels) return;
		downloadingModels = true;
		modelStatusError = null;
		downloadNotice = null;
		try {
			const targets = Array.from(new Set<string>(['vad', cfg.tts.engine, cfg.stt.engine]));
			const res = await postDownloadModels(targets, cfg.models_dir.trim());
			cfg.models_dir = res.models_dir;
			downloadNotice = res.has_speaker
				? `Models ready in ${res.models_dir} — voice enabled!`
				: res.tts_problem
					? `Downloaded models, but TTS warning: ${res.tts_problem}`
					: `Models ready in ${res.models_dir}`;
			await refreshModelStatus(res.models_dir);
		} catch (e) {
			modelStatusError = e instanceof Error ? e.message : String(e);
		} finally {
			downloadingModels = false;
		}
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
		// Require at least one modifier unless it is a function key (F1-F12)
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
					power: {
						enabled: cfg.tools.power.enabled,
						dry_run: cfg.tools.power.dry_run,
					},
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
	<div class="py-10 text-center text-sm text-text-muted">Loading settings...</div>
{:else if loadError || !cfg}
	<div class="border-retro-border bg-retro-red/20 space-y-3 rounded-xl border-2 p-4">
		<p class="text-text-main text-sm font-bold">[ERROR] {loadError ?? 'Config unavailable'}</p>
		<button type="button" class="retro-btn-sm" onclick={loadAll}>RETRY</button>
	</div>
{:else}
	<form class="space-y-7" onsubmit={handleSave}>
		<!-- 1. LLM Setting -->
		<section class="space-y-4">
			<div class="border-retro-border flex flex-wrap items-center justify-between gap-2 border-b-2 pb-2">
				<h2 class="text-lg tracking-wide">LLM &amp; Intent Setting</h2>
				<label class="retro-btn-sm flex items-center gap-2">
					<input type="checkbox" bind:checked={cfg.llm.enabled} />
					<span>
						{cfg.llm.enabled
							? 'MODE B: LLM ON'
							: cfg.intent_cnn.enabled
								? 'MODE A: RULES + CNN'
								: 'MODE A: RULES ONLY'}
					</span>
				</label>
			</div>

			<!-- Offline Tiny Intent CNN -->
			<div class="border-retro-border bg-secondary/50 space-y-3 rounded-xl border-2 p-3.5">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<div>
						<span class="block text-xs font-bold uppercase text-text-main">
							Offline Intent CNN (NumPy · &lt;1 MB)
						</span>
						<span class="text-xs text-text-muted">
							Handles natural paraphrases locally before LLM fallback
						</span>
					</div>
					<label
						class={`retro-btn-sm flex items-center gap-2 ${cfg.intent_cnn.enabled ? 'bg-retro-green/45' : ''}`}
					>
						<input type="checkbox" bind:checked={cfg.intent_cnn.enabled} />
						<span>{cfg.intent_cnn.enabled ? 'CNN: ON' : 'CNN: OFF'}</span>
					</label>
				</div>

				<div class={cfg.intent_cnn.enabled ? '' : 'opacity-50'}>
					<div class="mb-1 flex items-center justify-between gap-2">
						<label class="text-xs font-bold uppercase text-text-sub" for="cnn-threshold">
							Confidence Threshold
						</label>
						<span class="retro-badge bg-card text-text-main">
							{Number(cfg.intent_cnn.threshold).toFixed(2)}
						</span>
					</div>
					<input
						id="cnn-threshold"
						type="range"
						min="0.50"
						max="0.95"
						step="0.05"
						disabled={!cfg.intent_cnn.enabled}
						bind:value={cfg.intent_cnn.threshold}
						class="accent-retro-purple h-2 w-full cursor-pointer disabled:cursor-not-allowed"
					/>
					<div class="mt-1 flex justify-between text-[11px] text-text-muted">
						<span>0.50 (more flexible)</span>
						<span>0.75 (default)</span>
						<span>0.95 (stricter)</span>
					</div>
				</div>

				<div
					class={`border-retro-border/60 flex flex-wrap items-center justify-between gap-2 border-t pt-2.5 ${cfg.intent_cnn.enabled ? '' : 'opacity-50'}`}
				>
					<div>
						<span class="block text-xs font-bold uppercase text-text-sub">
							Dev Session Feedback Log
						</span>
						<span class="text-[11px] text-text-muted">
							RAM-only log of missed/borderline phrases; auto-cleared on exit
						</span>
					</div>
					<label
						class={`retro-btn-sm flex items-center gap-2 ${cfg.intent_cnn.feedback_enabled ? 'bg-retro-yellow/45' : ''}`}
					>
						<input
							type="checkbox"
							disabled={!cfg.intent_cnn.enabled}
							bind:checked={cfg.intent_cnn.feedback_enabled}
						/>
						<span>{cfg.intent_cnn.feedback_enabled ? 'FEEDBACK: ON' : 'FEEDBACK: OFF'}</span>
					</label>
				</div>
			</div>

			<div class="grid gap-4 sm:grid-cols-2">
				<div>
					<span class="mb-1.5 block text-xs font-bold uppercase text-text-sub">Platform</span>
					<div class="flex gap-2">
						<button
							type="button"
							class={`retro-btn-sm flex-1 py-2 ${cfg.llm.backend === 'ollama' ? 'bg-retro-blue/45' : ''}`}
							onclick={() => selectBackend('ollama')}
						>
							OLLAMA
						</button>
						<button
							type="button"
							class={`retro-btn-sm flex-1 py-2 ${cfg.llm.backend === 'lmstudio' ? 'bg-retro-purple/45' : ''}`}
							onclick={() => selectBackend('lmstudio')}
						>
							LM STUDIO
						</button>
					</div>
				</div>

				<div>
					<label class="mb-1.5 block text-xs font-bold uppercase text-text-sub" for="llm-host">
						Localhost URL
					</label>
					<div class="flex gap-2">
						<input id="llm-host" type="text" class="retro-input" bind:value={cfg.llm.host} />
						<button
							type="button"
							class="retro-btn-sm shrink-0"
							disabled={modelsLoading}
							onclick={() => cfg && refreshModels(cfg.llm.backend, cfg.llm.host)}
						>
							{modelsLoading ? '...' : 'SCAN'}
						</button>
					</div>
				</div>

				<div class="sm:col-span-2">
					<label class="mb-1.5 block text-xs font-bold uppercase text-text-sub" for="llm-model-select">
						Model ({cfg.llm.backend})
					</label>
					<div class="grid gap-2 sm:grid-cols-2">
						<RetroSelect
							id="llm-model-select"
							value={models.includes(cfg.llm.model) || cfg.llm.model === '' ? cfg.llm.model : '__custom__'}
							options={llmModelOptions}
							placeholder="Select a model..."
							onchange={(val) => {
								if (cfg && val !== '__custom__') cfg.llm.model = val;
							}}
						/>

						<input
							type="text"
							class="retro-input"
							bind:value={cfg.llm.model}
							placeholder={cfg.llm.backend === 'lmstudio' ? 'Blank = auto-detect' : 'e.g. llama3.2'}
						/>
					</div>
					{#if modelsError}
						<p class="mt-1 text-xs text-text-muted">[OFFLINE] {modelsError}</p>
					{:else if models.length > 0}
						<p class="mt-1 text-xs text-text-muted">Detected {models.length} model(s) on {cfg.llm.host}.</p>
					{/if}
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="llm-temp">
						Temperature
					</label>
					<input
						id="llm-temp"
						type="number"
						min="0"
						max="2"
						step="0.1"
						class="retro-input"
						bind:value={cfg.llm.temperature}
					/>
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="llm-hist">
						History Turns
					</label>
					<input
						id="llm-hist"
						type="number"
						min="0"
						max="20"
						step="1"
						class="retro-input"
						bind:value={cfg.llm.history_turns}
					/>
				</div>
			</div>
		</section>

		<!-- 2. Audio & Voice -->
		<section class="space-y-4">
			<h2 class="border-retro-border border-b-2 pb-2 text-lg tracking-wide">Audio &amp; Voice</h2>

			<!-- Models Directory -->
			<div class="border-retro-border bg-secondary/50 space-y-3 rounded-xl border-2 p-3.5">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<div>
						<label
							class="block text-xs font-bold uppercase text-text-main"
							for="models-dir"
						>
							Models Directory
						</label>
						<span class="text-[11px] text-text-muted">
							Relative model paths resolve here (default: {defaultModelsDir || '~/.assistant/models'})
						</span>
					</div>
					{#if defaultModelsDir && cfg.models_dir.trim() !== defaultModelsDir}
						<button
							type="button"
							class="retro-btn-sm text-[11px]"
							onclick={() => {
								if (!cfg) return;
								cfg.models_dir = defaultModelsDir;
								void refreshModelStatus(defaultModelsDir);
							}}
						>
							DEFAULT
						</button>
					{/if}
				</div>

				<div class="flex flex-wrap gap-2">
					<input
						id="models-dir"
						type="text"
						class="retro-input min-w-0 flex-1"
						bind:value={cfg.models_dir}
						placeholder={defaultModelsDir || '~/.assistant/models'}
					/>
					<button
						type="button"
						class="retro-btn-sm shrink-0"
						disabled={pickingModelsDir}
						onclick={browseModelsDir}
					>
						{pickingModelsDir ? '...' : 'BROWSE'}
					</button>
					<button
						type="button"
						class="retro-btn-sm shrink-0"
						disabled={modelStatusLoading}
						onclick={() => cfg && refreshModelStatus(cfg.models_dir.trim())}
					>
						{modelStatusLoading ? '...' : 'CHECK'}
					</button>
				</div>

				{#if activeModelTargets.length > 0}
					<div class="flex flex-wrap items-center justify-between gap-2 pt-0.5">
						<div class="flex flex-wrap items-center gap-1.5">
							{#each activeModelTargets as target}
								<span
									title={target.detail}
									class={`retro-badge text-[10px] uppercase ${
										target.present ? 'bg-retro-green/35' : 'bg-retro-red/30'
									}`}
								>
									{target.name}: {target.present ? 'OK' : 'MISSING'}
								</span>
							{/each}
						</div>
						<button
							type="button"
							class={`retro-btn-sm shrink-0 text-[11px] ${
								missingActiveCount > 0 ? 'bg-retro-purple/40' : ''
							}`}
							disabled={downloadingModels}
							onclick={downloadActiveModels}
						>
							{downloadingModels
								? 'DOWNLOADING...'
								: missingActiveCount > 0
									? 'DOWNLOAD MISSING'
									: 'RE-CHECK / SYNC'}
						</button>
					</div>
				{/if}

				{#if downloadNotice}
					<p class="text-xs font-bold text-text-main">{downloadNotice}</p>
				{/if}
				{#if modelStatusError}
					<p class="text-xs text-text-muted">[MODELS] {modelStatusError}</p>
				{/if}
			</div>

			<div class="grid gap-4 sm:grid-cols-2">
				<div class="sm:col-span-2">
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="mic-select">
						Microphone Input
					</label>
					<RetroSelect
						id="mic-select"
						value={cfg.audio.input_device === null ? '' : String(cfg.audio.input_device)}
						options={micOptions}
						onchange={(v) => {
							if (!cfg) return;
							cfg.audio.input_device = v === '' ? null : Number(v);
						}}
					/>
					{#if audioError}
						<p class="mt-1 text-xs text-text-muted">{audioError}</p>
					{/if}
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="wake-phrase">
						Wake Phrase
					</label>
					<input id="wake-phrase" type="text" class="retro-input" bind:value={cfg.wake.phrase} />
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="wake-thresh">
						Wake Threshold (0–1)
					</label>
					<input
						id="wake-thresh"
						type="number"
						min="0"
						max="1"
						step="0.05"
						class="retro-input"
						bind:value={cfg.wake.threshold}
					/>
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="cmd-silence">
						Command Silence (s)
					</label>
					<input
						id="cmd-silence"
						type="number"
						min="0.2"
						max="5"
						step="0.1"
						class="retro-input"
						bind:value={cfg.vad.command_silence}
					/>
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="ans-silence">
						Answer Silence (s)
					</label>
					<input
						id="ans-silence"
						type="number"
						min="0.2"
						max="5"
						step="0.1"
						class="retro-input"
						bind:value={cfg.vad.answer_silence}
					/>
				</div>

				<!-- Speech Recognition (STT) -->
				<div class="sm:col-span-2 pt-2">
					<span class="mb-1.5 block text-xs font-bold uppercase text-text-sub">
						Speech Recognition (STT)
					</span>
					<div class="grid grid-cols-2 gap-2">
						{#each STT_ENGINES as eng}
							<button
								type="button"
								class={`retro-btn-sm py-2 ${cfg.stt.engine === eng.id ? 'bg-retro-blue/45' : ''}`}
								onclick={() => {
									if (cfg) cfg.stt.engine = eng.id;
								}}
							>
								{eng.label}
							</button>
						{/each}
					</div>
				</div>

				{#if cfg.stt.engine === 'whisper'}
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="whisper-model">
							Whisper Model
						</label>
						<input id="whisper-model" type="text" class="retro-input" bind:value={cfg.stt.model} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="whisper-root">
							Whisper Cache Dir
						</label>
						<input id="whisper-root" type="text" class="retro-input" bind:value={cfg.stt.download_root} />
					</div>
				{:else}
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="moonshine-model">
							Moonshine Model
						</label>
						<RetroSelect
							id="moonshine-model"
							value={cfg.stt.moonshine.model}
							options={MOONSHINE_OPTIONS}
							onchange={(val) => {
								if (cfg) cfg.stt.moonshine.model = val as MoonshineModelKind;
							}}
						/>
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="moonshine-root">
							Moonshine Cache Dir
						</label>
						<input id="moonshine-root" type="text" class="retro-input" bind:value={cfg.stt.moonshine.download_root} />
					</div>
				{/if}

				<!-- Speech Engine (TTS) -->
				<div class="sm:col-span-2 pt-2">
					<span class="mb-1.5 block text-xs font-bold uppercase text-text-sub">
						Speech Engine (TTS)
					</span>
					<div class="grid grid-cols-2 gap-2 sm:grid-cols-4">
						{#each TTS_ENGINES as eng}
							<button
								type="button"
								class={`retro-btn-sm py-2 ${cfg.tts.engine === eng.id ? 'bg-retro-green/45' : ''}`}
								onclick={() => {
									if (cfg) cfg.tts.engine = eng.id;
								}}
							>
								{eng.label}
							</button>
						{/each}
					</div>
				</div>

				{#if cfg.tts.engine === 'piper'}
					<div class="sm:col-span-2">
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="piper-path">
							Piper Voice (.onnx)
						</label>
						<input id="piper-path" type="text" class="retro-input" bind:value={cfg.tts.path} />
					</div>
				{:else if cfg.tts.engine === 'phonon'}
					<div class="sm:col-span-2">
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="phonon-model">
							Phonon Model (blank = default HF Hub)
						</label>
						<input
							id="phonon-model"
							type="text"
							class="retro-input"
							bind:value={cfg.tts.phonon.model}
							placeholder="Blank = auto-download default Phonon 31M"
						/>
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="phonon-voice">
							Voice
						</label>
						<input id="phonon-voice" type="text" class="retro-input" bind:value={cfg.tts.phonon.voice} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="phonon-quant">
							Quantization
						</label>
						<input id="phonon-quant" type="text" class="retro-input" bind:value={cfg.tts.phonon.quant} />
					</div>
				{:else if cfg.tts.engine === 'supertonic'}
					<div class="sm:col-span-2">
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-dir">
							Supertonic Model Dir
						</label>
						<input id="st-dir" type="text" class="retro-input" bind:value={cfg.tts.supertonic.model_dir} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-voice">
							Voice (F1–F5 / M1–M5)
						</label>
						<input id="st-voice" type="text" class="retro-input" bind:value={cfg.tts.supertonic.voice} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-lang">
							Language
						</label>
						<input id="st-lang" type="text" class="retro-input" bind:value={cfg.tts.supertonic.lang} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-speed">
							Speed
						</label>
						<input
							id="st-speed"
							type="number"
							min="0.5"
							max="2"
							step="0.05"
							class="retro-input"
							bind:value={cfg.tts.supertonic.speed}
						/>
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-steps">
							Steps (higher = cleaner)
						</label>
						<input
							id="st-steps"
							type="number"
							min="1"
							max="50"
							step="1"
							class="retro-input"
							bind:value={cfg.tts.supertonic.steps}
						/>
					</div>
				{:else if cfg.tts.engine === 'kokoro'}
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-model">
							Kokoro Model (.onnx)
						</label>
						<input id="kokoro-model" type="text" class="retro-input" bind:value={cfg.tts.kokoro.model} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-voices">
							Kokoro Voices (.bin)
						</label>
						<input id="kokoro-voices" type="text" class="retro-input" bind:value={cfg.tts.kokoro.voices} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-voice">
							Voice (e.g. af_heart, bf_emma)
						</label>
						<input id="kokoro-voice" type="text" class="retro-input" bind:value={cfg.tts.kokoro.voice} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-lang">
							Language (en-us / en-gb)
						</label>
						<input id="kokoro-lang" type="text" class="retro-input" bind:value={cfg.tts.kokoro.lang} />
					</div>
					<div>
						<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-speed">
							Speed
						</label>
						<input
							id="kokoro-speed"
							type="number"
							min="0.5"
							max="2"
							step="0.05"
							class="retro-input"
							bind:value={cfg.tts.kokoro.speed}
						/>
					</div>
				{/if}
			</div>
		</section>

		<!-- 3. Tools & Privacy -->
		<section class="space-y-4">
			<div class="border-retro-border flex flex-wrap items-center justify-between gap-2 border-b-2 pb-2">
				<h2 class="text-lg tracking-wide">Tools &amp; Privacy</h2>
				<label class="retro-btn-sm flex items-center gap-2">
					<input type="checkbox" bind:checked={cfg.tools.online} />
					<span>{cfg.tools.online ? 'ONLINE: ON' : 'OFFLINE ONLY'}</span>
				</label>
			</div>

			<div class="grid gap-4 sm:grid-cols-2">
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="weather-city">
						Default Weather City
					</label>
					<input
						id="weather-city"
						type="text"
						class="retro-input"
						bind:value={cfg.tools.weather.default_location}
						placeholder="Blank = ask each time"
					/>
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="search-backend">
						Search Backend
					</label>
					<RetroSelect
						id="search-backend"
						bind:value={cfg.tools.search.backend}
						options={SEARCH_BACKEND_OPTIONS}
					/>
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="search-region">
						Search Region
					</label>
					<input id="search-region" type="text" class="retro-input" bind:value={cfg.tools.search.region} />
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="cal-path">
						Calendar Path (.ics)
					</label>
					<input id="cal-path" type="text" class="retro-input" bind:value={cfg.tools.calendar.path} />
				</div>

				<div class="sm:col-span-2 flex flex-wrap gap-3">
					<label class="retro-btn-sm flex items-center gap-2">
						<input type="checkbox" bind:checked={cfg.tools.power.enabled} />
						<span>POWER: {cfg.tools.power.enabled ? 'ON' : 'OFF'}</span>
					</label>
					<label class="retro-btn-sm flex items-center gap-2">
						<input type="checkbox" bind:checked={cfg.tools.power.dry_run} />
						<span>DRY-RUN: {cfg.tools.power.dry_run ? 'ON' : 'OFF'}</span>
					</label>
				</div>

				<!-- Desktop Keybindings -->
				<div class="border-retro-border bg-secondary/50 sm:col-span-2 space-y-2.5 rounded-xl border-2 p-3.5">
					<div>
						<label class="block text-xs font-bold uppercase text-text-main" for="shortcut-toggle">
							Desktop Toggle Hotkey (Show / Hide Pural)
						</label>
						<span class="text-xs text-text-muted">
							Same default on Linux, macOS &amp; Windows · Leave blank to disable
						</span>
					</div>
					<div class="flex flex-wrap gap-2">
						<input
							id="shortcut-toggle"
							type="text"
							class="retro-input min-w-[180px] flex-1"
							bind:value={cfg.shortcuts.toggle_window}
							placeholder={DEFAULT_TOGGLE_SHORTCUT}
						/>
						<button
							type="button"
							class={`retro-btn-sm shrink-0 ${recordingShortcut ? 'bg-retro-red/45' : 'bg-retro-blue/35'}`}
							onclick={() => (recordingShortcut = !recordingShortcut)}
						>
							{recordingShortcut ? 'PRESS KEYS...' : 'RECORD'}
						</button>
						<button
							type="button"
							class="retro-btn-sm shrink-0"
							onclick={() => {
								if (cfg) {
									recordingShortcut = false;
									cfg.shortcuts.toggle_window = DEFAULT_TOGGLE_SHORTCUT;
								}
							}}
						>
							DEFAULT
						</button>
					</div>
				</div>
			</div>
		</section>

		<!-- Save Row -->
		<div class="border-retro-border flex flex-wrap items-center justify-between gap-3 border-t-2 pt-4">
			<div class="min-w-0 flex-1 text-xs">
				{#if saveError}
					<span class="font-bold text-text-main">[ERROR] {saveError}</span>
				{:else if saveMessage}
					<span class="font-bold text-text-main">[OK] {saveMessage}</span>
				{:else}
					<span class="text-text-muted break-all">{configPath}</span>
				{/if}
			</div>

			<button
				type="submit"
				class="retro-btn bg-retro-green/40 hover:bg-retro-green/55 px-5 py-2 text-sm"
				disabled={saving}
			>
				{saving ? 'SAVING...' : 'SAVE & RELOAD'}
			</button>
		</div>
	</form>
{/if}
