<script lang="ts">
	import { onMount } from 'svelte';
	import {
		fetchConfig,
		fetchModelStatus,
		patchConfig,
		postDownloadModels,
		postPickDirectory,
		postPreviewTts,
	} from '../lib/api';
	import { isTauriApp, quitDesktopApp, updateDesktopToggleShortcut } from '../lib/runtime';
	import { assistantStore } from '../lib/store.svelte';
	import type { ModelTargetStatus, STTEngineKind, TTSEngineKind } from '../lib/types';

	interface Props {
		onComplete: (initialCommand?: string) => void;
	}

	let { onComplete }: Props = $props();

	const inDesktopApp = isTauriApp();
	const DEFAULT_TOGGLE_SHORTCUT = 'Control+Shift+Space';

	const STEPS = [
		{ id: 0, short: 'WELCOME', title: 'Welcome to Pural' },
		{ id: 1, short: 'MODELS', title: 'Voice Models & Preview' },
		{ id: 2, short: 'TOOLS', title: 'Tools & Privacy' },
		{ id: 3, short: 'HOTKEYS', title: 'Hotkeys & Desktop' },
		{ id: 4, short: 'START', title: 'Ready to Launch' },
	] as const;

	interface TtsOption {
		id: TTSEngineKind;
		label: string;
		voiceNote: string;
		sizeMb: number;
		sizeLabel: string;
		blurb: string;
	}

	interface SttOption {
		id: STTEngineKind;
		label: string;
		modelNote: string;
		sizeMb: number;
		sizeLabel: string;
		blurb: string;
	}

	const TTS_OPTIONS: TtsOption[] = [
		{
			id: 'piper',
			label: 'PIPER',
			voiceNote: 'en_GB-alba-medium',
			sizeMb: 61,
			sizeLabel: '~61 MB',
			blurb: 'Ultra-fast & smallest footprint — great for low-RAM machines.',
		},
		{
			id: 'phonon',
			label: 'PHONON 31M',
			voiceNote: 'Zoey (q8)',
			sizeMb: 65,
			sizeLabel: '~65 MB',
			blurb: 'Expressive lightweight neural voice via Hugging Face Hub.',
		},
		{
			id: 'kokoro',
			label: 'KOKORO 82M',
			voiceNote: 'af_heart',
			sizeMb: 338,
			sizeLabel: '~338 MB',
			blurb: 'Natural 82M neural voice with rich US & UK speaker options.',
		},
		{
			id: 'supertonic',
			label: 'SUPERTONIC 3',
			voiceNote: 'F1',
			sizeMb: 383,
			sizeLabel: '~383 MB',
			blurb: 'Crisp studio-grade multi-speaker voice (F1–F5, M1–M5).',
		},
	];

	const STT_OPTIONS: SttOption[] = [
		{
			id: 'whisper',
			label: 'WHISPER',
			modelNote: 'base.en',
			sizeMb: 142,
			sizeLabel: '~142 MB',
			blurb: 'High-accuracy English speech recognition (faster-whisper).',
		},
		{
			id: 'moonshine',
			label: 'MOONSHINE',
			modelNote: 'base',
			sizeMb: 137,
			sizeLabel: '~137 MB',
			blurb: 'Fast, lightweight edge speech recognition (moonshine-voice).',
		},
	];

	const OFFLINE_TOOLS: { name: string; example: string; note?: string }[] = [
		{ name: 'Time & Date', example: 'what time is it' },
		{ name: 'Live Timers', example: 'set a timer for 5 minutes' },
		{ name: 'Reminders', example: 'remind me to stretch at 6pm' },
		{ name: 'Volume & Mute', example: 'set volume to 60%' },
		{ name: 'Music Control', example: "what's playing / pause music" },
		{ name: 'System Status', example: 'how is my battery and cpu' },
		{ name: 'Calendar (.ics)', example: "what's on my calendar today" },
		{ name: 'Open Apps', example: 'open firefox' },
		{ name: 'Power Control', example: 'put computer to sleep', note: 'confirmation required' },
	];

	const ONLINE_TOOLS: { name: string; example: string; provider: string }[] = [
		{ name: 'Weather Card', example: "what's the weather in Tokyo", provider: 'Open-Meteo (no key)' },
		{ name: 'Dictionary Card', example: 'define serendipity', provider: 'dictionaryapi.dev' },
		{ name: 'Web Search', example: 'search python 3.13 features', provider: 'DuckDuckGo (private)' },
	];

	const TRY_EXAMPLES: { label: string; command: string; online?: boolean }[] = [
		{ label: 'SYSTEM STATUS', command: 'system status' },
		{ label: 'LIVE TIMER', command: 'set a timer for 2 minutes' },
		{ label: 'TIME', command: 'what time is it' },
		{ label: 'WEATHER CARD', command: 'what is the weather in Tokyo', online: true },
		{ label: 'DICTIONARY', command: 'define serendipity', online: true },
		{ label: 'WEB SEARCH', command: 'search retro 1980s computers', online: true },
	];

	let step = $state(0);
	let loading = $state(true);
	let finishing = $state(false);
	let wizardError = $state<string | null>(null);

	// Editable wizard selections synced with backend config
	let modelsDir = $state('');
	let defaultModelsDir = $state('');
	let ttsEngine = $state<TTSEngineKind>('piper');
	let sttEngine = $state<STTEngineKind>('whisper');
	let onlineEnabled = $state(true);
	let toggleShortcut = $state(DEFAULT_TOGGLE_SHORTCUT);
	let recordingShortcut = $state(false);

	// Model status, preview audio & download state
	let modelTargets = $state<ModelTargetStatus[]>([]);
	let pickingDir = $state(false);
	let downloading = $state(false);
	let downloadStatus = $state<string | null>(null);
	let previewingEngine = $state<TTSEngineKind | null>(null);
	let previewError = $state<string | null>(null);

	const presentMap = $derived.by(() => {
		const map: Record<string, boolean> = {};
		for (const t of modelTargets) {
			map[t.name] = t.present;
		}
		return map;
	});

	const estimatedDownloadMb = $derived.by(() => {
		let total = 0;
		if (!presentMap['vad']) total += 2.3;
		const ttsMeta = TTS_OPTIONS.find((o) => o.id === ttsEngine);
		if (ttsMeta && !presentMap[ttsEngine]) total += ttsMeta.sizeMb;
		const sttMeta = STT_OPTIONS.find((o) => o.id === sttEngine);
		if (sttMeta && !presentMap[sttEngine]) total += sttMeta.sizeMb;
		return Math.round(total);
	});

	const allSelectedCached = $derived(
		Boolean(presentMap['vad'] && presentMap[ttsEngine] && presentMap[sttEngine]),
	);

	async function loadInitial(): Promise<void> {
		loading = true;
		wizardError = null;
		try {
			const res = await fetchConfig();
			modelsDir = res.config.models_dir;
			defaultModelsDir = res.default_models_dir ?? res.config.models_dir;
			ttsEngine = res.config.tts.engine;
			sttEngine = res.config.stt.engine;
			onlineEnabled = res.config.tools.online;
			toggleShortcut = res.config.shortcuts.toggle_window || DEFAULT_TOGGLE_SHORTCUT;
			await refreshModelStatus(modelsDir);
		} catch (e) {
			wizardError = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}

	async function refreshModelStatus(dir?: string): Promise<void> {
		try {
			const res = await fetchModelStatus(dir);
			modelTargets = res.targets;
			if (res.default_models_dir) {
				defaultModelsDir = res.default_models_dir;
			}
		} catch {
			// non-fatal during onboarding
		}
	}

	async function browseModelsDir(): Promise<void> {
		if (pickingDir) return;
		pickingDir = true;
		downloadStatus = null;
		wizardError = null;
		try {
			const res = await postPickDirectory(modelsDir);
			if (res.path) {
				modelsDir = res.path;
				await refreshModelStatus(res.path);
			} else if (res.error && !res.cancelled) {
				wizardError = res.error;
			}
		} catch (e) {
			wizardError = e instanceof Error ? e.message : String(e);
		} finally {
			pickingDir = false;
		}
	}

	async function playPreview(engine: TTSEngineKind, event: MouseEvent): Promise<void> {
		event.stopPropagation();
		if (previewingEngine !== null) return;
		previewingEngine = engine;
		previewError = null;
		try {
			await postPreviewTts(engine);
		} catch (e) {
			previewError = e instanceof Error ? e.message : String(e);
		} finally {
			previewingEngine = null;
		}
	}

	async function downloadSelected(): Promise<void> {
		if (downloading) return;
		downloading = true;
		downloadStatus = null;
		wizardError = null;
		try {
			await patchConfig({
				models_dir: modelsDir.trim(),
				tts: { engine: ttsEngine },
				stt: { engine: sttEngine },
			});
			const targets = Array.from(new Set<string>(['vad', ttsEngine, sttEngine]));
			const res = await postDownloadModels(targets, modelsDir.trim());
			modelsDir = res.models_dir;
			downloadStatus = res.has_speaker
				? `Downloaded to ${res.models_dir} — voice is ready!`
				: res.tts_problem
					? `Downloaded models, but TTS note: ${res.tts_problem}`
					: `Models ready in ${res.models_dir}`;
			await refreshModelStatus(res.models_dir);
		} catch (e) {
			wizardError = e instanceof Error ? e.message : String(e);
		} finally {
			downloading = false;
		}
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

	function handleKeydown(event: KeyboardEvent): void {
		if (!recordingShortcut) return;
		event.preventDefault();
		event.stopPropagation();
		if (event.key === 'Escape') {
			recordingShortcut = false;
			return;
		}
		const combo = formatShortcutEvent(event);
		if (combo) {
			toggleShortcut = combo;
			recordingShortcut = false;
		}
	}

	async function finishOnboarding(initialCommand?: string): Promise<void> {
		if (finishing) return;
		finishing = true;
		wizardError = null;
		try {
			await patchConfig({
				onboarding_completed: true,
				models_dir: modelsDir.trim(),
				tts: { engine: ttsEngine },
				stt: { engine: sttEngine },
				tools: { online: onlineEnabled },
				shortcuts: { toggle_window: toggleShortcut.trim() },
			});
			await updateDesktopToggleShortcut(toggleShortcut.trim());
			assistantStore.onboardingCompleted = true;
			onComplete(initialCommand);
		} catch (e) {
			wizardError = e instanceof Error ? e.message : String(e);
		} finally {
			finishing = false;
		}
	}

	onMount(() => {
		void loadInitial();
	});
</script>

<svelte:window onkeydown={handleKeydown} />

<section
	aria-label="Pural First-Run Welcome Guide"
	class="border-retro-border bg-card mx-auto flex min-h-0 w-full max-w-2xl flex-1 flex-col overflow-hidden rounded-xl border-2 shadow-[6px_6px_0_var(--shadow-color)]"
>
	<!-- Top Step Progress Bar -->
	<div class="border-retro-border bg-secondary flex shrink-0 items-center justify-between gap-2 border-b-2 px-3 py-2.5 sm:px-4">
		<div class="flex min-w-0 items-center gap-1.5 overflow-x-auto">
			{#each STEPS as s}
				<button
					type="button"
					class={`retro-btn-sm shrink-0 whitespace-nowrap px-2 py-1 text-[10px] ${
						step === s.id
							? 'bg-retro-purple/45'
							: step > s.id
								? 'bg-retro-green/25'
								: ''
					}`}
					onclick={() => {
						recordingShortcut = false;
						step = s.id;
					}}
				>
					{s.id + 1}. {s.short}
				</button>
			{/each}
		</div>

		<button
			type="button"
			class="retro-btn-sm shrink-0 text-[10px]"
			disabled={finishing}
			onclick={() => void finishOnboarding()}
			title="Skip setup and go straight to Pural"
		>
			SKIP
		</button>
	</div>

	<!-- Main Page Body -->
	<div class="min-h-0 flex-1 overflow-y-auto px-5 py-5 sm:px-7">
		{#if loading}
			<div class="py-12 text-center text-sm text-text-muted">Preparing setup guide...</div>
		{:else if step === 0}
			<!-- PAGE 1: WELCOME & GETTING STARTED -->
			<div class="space-y-5">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<div>
						<span class="retro-badge bg-retro-purple/35 text-[10px]">FIRST-TIME SETUP · 1 / 5</span>
						<h1 class="mt-2 text-2xl font-bold tracking-wider sm:text-3xl">Welcome to Pural</h1>
					</div>
					<div class="flex items-center gap-1.5">
						<button
							type="button"
							class={`retro-btn-sm text-[11px] ${assistantStore.theme === 'light' ? 'bg-retro-purple/45' : ''}`}
							onclick={() => {
								if (assistantStore.theme !== 'light') assistantStore.toggleTheme();
							}}
						>
							LIGHT
						</button>
						<button
							type="button"
							class={`retro-btn-sm text-[11px] ${assistantStore.theme === 'dark' ? 'bg-retro-purple/45' : ''}`}
							onclick={() => {
								if (assistantStore.theme !== 'dark') assistantStore.toggleTheme();
							}}
						>
							DARK
						</button>
					</div>
				</div>

				<p class="text-sm leading-relaxed text-text-main">
					Pural is a <strong>local-first, privacy-preserving desktop voice assistant</strong>. It runs
					offline on your machine by default — no cloud accounts, no API keys, and zero telemetry.
				</p>

				<!-- 3-Tier Architecture -->
				<div class="border-retro-border bg-secondary/45 space-y-2.5 rounded-xl border-2 p-4">
					<span class="block text-xs font-bold uppercase text-text-main">
						How Pural Understands Commands
					</span>
					<div class="grid gap-2.5 sm:grid-cols-3">
						<div class="border-retro-border/70 bg-card rounded-lg border p-2.5 text-xs">
							<span class="retro-badge bg-retro-green/35 text-[10px]">1. RULES</span>
							<p class="mt-1.5 font-bold text-text-main">Instant Match</p>
							<p class="mt-0.5 text-[11px] text-text-muted">
								Exact commands &amp; safety-critical power controls run in 0 ms.
							</p>
						</div>
						<div class="border-retro-border/70 bg-card rounded-lg border p-2.5 text-xs">
							<span class="retro-badge bg-retro-purple/35 text-[10px]">2. TINY CNN</span>
							<p class="mt-1.5 font-bold text-text-main">&lt;1 MB Offline</p>
							<p class="mt-0.5 text-[11px] text-text-muted">
								Pure-NumPy intent model catches natural phrasing in ~0.25 ms.
							</p>
						</div>
						<div class="border-retro-border/70 bg-card rounded-lg border p-2.5 text-xs">
							<span class="retro-badge bg-retro-blue/35 text-[10px]">3. LOCAL LLM</span>
							<p class="mt-1.5 font-bold text-text-main">Optional Fallback</p>
							<p class="mt-0.5 text-[11px] text-text-muted">
								Hook up Ollama or LM Studio on localhost when you want full chat.
							</p>
						</div>
					</div>
				</div>

				<p class="text-xs text-text-muted">
					This quick 5-step guide helps you audition and download a voice, choose your privacy level,
					and check your desktop hotkeys. Everything can be changed later in Settings.
				</p>
			</div>
		{:else if step === 1}
			<!-- PAGE 2: MODEL SELECTION, VOICE TESTER & DOWNLOAD -->
			<div class="space-y-4">
				<div class="border-retro-border border-b-2 pb-2">
					<span class="retro-badge bg-retro-purple/35 text-[10px]">MODELS &amp; VOICE · 2 / 5</span>
					<h2 class="mt-1.5 text-lg font-bold tracking-wide">Pick &amp; Test Your Voice Models</h2>
					<p class="text-xs text-text-muted">
						Click <strong>TEST</strong> to hear each voice before downloading. Models are saved in your chosen folder.
					</p>
				</div>

				<!-- Models Directory -->
				<div class="border-retro-border bg-secondary/45 space-y-2 rounded-xl border-2 p-3">
					<div class="flex items-center justify-between gap-2">
						<label class="text-xs font-bold uppercase text-text-main" for="welcome-models-dir">
							Models Directory
						</label>
						{#if defaultModelsDir && modelsDir.trim() !== defaultModelsDir}
							<button
								type="button"
								class="retro-btn-sm text-[10px]"
								onclick={() => {
									modelsDir = defaultModelsDir;
									void refreshModelStatus(defaultModelsDir);
								}}
							>
								DEFAULT
							</button>
						{/if}
					</div>
					<div class="flex flex-wrap gap-2">
						<input
							id="welcome-models-dir"
							type="text"
							class="retro-input min-w-0 flex-1 text-xs"
							bind:value={modelsDir}
							placeholder={defaultModelsDir || '~/.assistant/models'}
						/>
						<button
							type="button"
							class="retro-btn-sm shrink-0 text-[11px]"
							disabled={pickingDir}
							onclick={browseModelsDir}
						>
							{pickingDir ? '...' : 'BROWSE'}
						</button>
					</div>
				</div>

				<!-- Text-to-Speech Cards with Audio Tester -->
				<div class="space-y-2">
					<span class="block text-xs font-bold uppercase text-text-sub">
						Speech Output Engine (TTS)
					</span>
					<div class="grid gap-2.5 sm:grid-cols-2">
						{#each TTS_OPTIONS as opt}
							<div
								role="button"
								tabindex="0"
								class={`border-retro-border cursor-pointer rounded-xl border-2 p-3 text-left transition-colors ${
									ttsEngine === opt.id
										? 'bg-retro-purple/25 shadow-[3px_3px_0_var(--shadow-color)]'
										: 'bg-secondary/35 hover:bg-secondary/65'
								}`}
								onclick={() => (ttsEngine = opt.id)}
								onkeydown={(e) => {
									if (e.key === 'Enter' || e.key === ' ') {
										e.preventDefault();
										ttsEngine = opt.id;
									}
								}}
							>
								<div class="flex items-start justify-between gap-2">
									<div>
										<span class="text-xs font-bold text-text-main">{opt.label}</span>
										<span class="ml-1.5 text-[10px] text-text-muted">{opt.voiceNote}</span>
									</div>
									<span class="retro-badge bg-card shrink-0 text-[10px]">{opt.sizeLabel}</span>
								</div>
								<p class="mt-1 text-[11px] leading-snug text-text-muted">{opt.blurb}</p>
								<div class="mt-2.5 flex items-center justify-between gap-2">
									<span
										class={`retro-badge text-[10px] ${
											presentMap[opt.id] ? 'bg-retro-green/35' : 'bg-secondary'
										}`}
									>
										{presentMap[opt.id] ? 'READY' : 'NOT DOWNLOADED'}
									</span>
									<button
										type="button"
										class="retro-btn-sm bg-retro-blue/35 px-2.5 py-0.5 text-[10px]"
										disabled={previewingEngine !== null}
										onclick={(e) => void playPreview(opt.id, e)}
									>
										{previewingEngine === opt.id ? 'PLAYING...' : '▶ TEST'}
									</button>
								</div>
							</div>
						{/each}
					</div>
					{#if previewError}
						<p class="text-xs text-text-muted">[PREVIEW] {previewError}</p>
					{/if}
				</div>

				<!-- Speech-to-Text Cards -->
				<div class="space-y-2">
					<span class="block text-xs font-bold uppercase text-text-sub">
						Speech Recognition (STT) + Silero VAD (~2.3 MB)
					</span>
					<div class="grid gap-2.5 sm:grid-cols-2">
						{#each STT_OPTIONS as opt}
							<button
								type="button"
								class={`border-retro-border cursor-pointer rounded-xl border-2 p-3 text-left transition-colors ${
									sttEngine === opt.id
										? 'bg-retro-purple/25 shadow-[3px_3px_0_var(--shadow-color)]'
										: 'bg-secondary/35 hover:bg-secondary/65'
								}`}
								onclick={() => (sttEngine = opt.id)}
							>
								<div class="flex items-center justify-between gap-2">
									<div>
										<span class="text-xs font-bold text-text-main">{opt.label}</span>
										<span class="ml-1.5 text-[10px] text-text-muted">{opt.modelNote}</span>
									</div>
									<span class="retro-badge bg-card text-[10px]">{opt.sizeLabel}</span>
								</div>
								<p class="mt-1 text-[11px] text-text-muted">{opt.blurb}</p>
								<span
									class={`retro-badge mt-2 inline-block text-[10px] ${
										presentMap[opt.id] ? 'bg-retro-green/35' : 'bg-secondary'
									}`}
								>
									{presentMap[opt.id] ? 'READY' : 'NOT DOWNLOADED'}
								</span>
							</button>
						{/each}
					</div>
				</div>

				<!-- Download Action Bar -->
				<div class="border-retro-border bg-secondary/50 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-3">
					<div class="text-xs">
						{#if allSelectedCached}
							<span class="font-bold text-text-main">All selected models are already cached!</span>
						{:else}
							<span class="font-bold text-text-main">
								Estimated download: ~{estimatedDownloadMb} MB
							</span>
							<span class="block text-[11px] text-text-muted">
								Includes VAD + {ttsEngine} + {sttEngine} (or skip and download later in MODELS)
							</span>
						{/if}
					</div>
					<button
						type="button"
						class="retro-btn-sm bg-retro-green/45 hover:bg-retro-green/60 shrink-0 px-3.5 py-1.5 text-xs"
						disabled={downloading}
						onclick={() => void downloadSelected()}
					>
						{downloading
							? 'DOWNLOADING...'
							: allSelectedCached
								? 'VERIFY / RE-SYNC'
								: 'DOWNLOAD SELECTED'}
					</button>
				</div>

				{#if downloadStatus}
					<p class="text-xs font-bold text-text-main">[OK] {downloadStatus}</p>
				{/if}
			</div>
		{:else if step === 2}
			<!-- PAGE 3: TOOLS & PRIVACY -->
			<div class="space-y-4">
				<div class="border-retro-border flex flex-wrap items-center justify-between gap-2 border-b-2 pb-2.5">
					<div>
						<span class="retro-badge bg-retro-purple/35 text-[10px]">TOOLS &amp; PRIVACY · 3 / 5</span>
						<h2 class="mt-1.5 text-lg font-bold tracking-wide">Offline &amp; Online Tools</h2>
					</div>
					<label
						class={`retro-btn-sm flex items-center gap-2 ${onlineEnabled ? 'bg-retro-green/40' : 'bg-retro-yellow/40'}`}
					>
						<input type="checkbox" bind:checked={onlineEnabled} />
						<span>{onlineEnabled ? 'ONLINE TOOLS: ON' : 'OFFLINE ONLY'}</span>
					</label>
				</div>

				<!-- Local Offline Tools -->
				<div class="space-y-2">
					<div class="flex items-center gap-2">
						<span class="retro-badge bg-retro-green/35 text-[10px]">100% OFFLINE</span>
						<span class="text-xs font-bold uppercase text-text-main">
							Local Tools (Never Leave Your Device)
						</span>
					</div>
					<div class="grid gap-2 sm:grid-cols-2">
						{#each OFFLINE_TOOLS as tool}
							<div class="border-retro-border/70 bg-secondary/40 rounded-lg border px-3 py-2 text-xs">
								<div class="flex items-center justify-between gap-1">
									<span class="font-bold text-text-main">{tool.name}</span>
									{#if tool.note}
										<span class="text-[10px] text-text-muted">({tool.note})</span>
									{/if}
								</div>
								<p class="mt-0.5 text-[11px] text-text-muted">"{tool.example}"</p>
							</div>
						{/each}
					</div>
				</div>

				<!-- Optional Online Tools -->
				<div class={`space-y-2 ${onlineEnabled ? '' : 'opacity-60'}`}>
					<div class="flex flex-wrap items-center gap-2">
						<span class="retro-badge bg-retro-blue/35 text-[10px]">OPTIONAL ONLINE</span>
						<span class="text-xs font-bold uppercase text-text-main">
							Web-Backed Tools (Zero API Keys)
						</span>
						{#if !onlineEnabled}
							<span class="retro-badge bg-retro-yellow/35 text-[10px]">DISABLED</span>
						{/if}
					</div>
					<div class="grid gap-2 sm:grid-cols-3">
						{#each ONLINE_TOOLS as tool}
							<div class="border-retro-border/70 bg-secondary/40 rounded-lg border px-3 py-2 text-xs">
								<span class="block font-bold text-text-main">{tool.name}</span>
								<p class="mt-0.5 text-[11px] text-text-muted">"{tool.example}"</p>
								<span class="mt-1 block text-[10px] text-text-sub">{tool.provider}</span>
							</div>
						{/each}
					</div>
				</div>
			</div>
		{:else if step === 3}
			<!-- PAGE 4: HOTKEYS & KEYBINDINGS -->
			<div class="space-y-4">
				<div class="border-retro-border border-b-2 pb-2.5">
					<span class="retro-badge bg-retro-purple/35 text-[10px]">HOTKEYS &amp; DESKTOP · 4 / 5</span>
					<h2 class="mt-1.5 text-lg font-bold tracking-wide">Hotkeys &amp; Quitting Pural</h2>
					<p class="text-xs text-text-muted">
						Pural stays tucked in the background so you can summon it instantly from any app.
					</p>
				</div>

				<!-- Global Toggle Hotkey -->
				<div class="border-retro-border bg-secondary/50 space-y-2.5 rounded-xl border-2 p-3.5">
					<div>
						<label class="block text-xs font-bold uppercase text-text-main" for="welcome-hotkey">
							Global Show / Hide Hotkey
						</label>
						<span class="text-xs text-text-muted">
							Works across Linux, macOS &amp; Windows · Click RECORD to customize
						</span>
					</div>
					<div class="flex flex-wrap gap-2">
						<input
							id="welcome-hotkey"
							type="text"
							class="retro-input min-w-[180px] flex-1"
							bind:value={toggleShortcut}
							placeholder={DEFAULT_TOGGLE_SHORTCUT}
						/>
						<button
							type="button"
							class={`retro-btn-sm shrink-0 ${recordingShortcut ? 'bg-retro-red/45' : 'bg-retro-purple/40'}`}
							onclick={() => (recordingShortcut = !recordingShortcut)}
						>
							{recordingShortcut ? 'PRESS KEYS...' : 'RECORD'}
						</button>
						<button
							type="button"
							class="retro-btn-sm shrink-0"
							onclick={() => {
								recordingShortcut = false;
								toggleShortcut = DEFAULT_TOGGLE_SHORTCUT;
							}}
						>
							DEFAULT
						</button>
					</div>
				</div>

				<!-- Built-in Keyboard Shortcuts -->
				<div class="border-retro-border bg-secondary/35 space-y-2 rounded-xl border-2 p-3.5">
					<span class="block text-xs font-bold uppercase text-text-main">In-App Shortcuts</span>
					<div class="space-y-2 text-xs">
						<div class="flex items-center justify-between gap-2">
							<span class="text-text-sub">Focus the command bar from anywhere</span>
							<span class="retro-badge bg-card text-[11px]">/</span>
						</div>
						<div class="flex items-center justify-between gap-2">
							<span class="text-text-sub">Close drawer or interrupt speech</span>
							<span class="retro-badge bg-card text-[11px]">Esc</span>
						</div>
						<div class="flex items-center justify-between gap-2">
							<span class="text-text-sub">Quit Pural &amp; stop background server</span>
							<span class="retro-badge bg-card text-[11px]">Ctrl + Q</span>
						</div>
					</div>
				</div>

				<!-- Quitting Pural Card -->
				<div class="border-retro-border bg-secondary/40 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-3.5">
					<div class="min-w-0 flex-1 text-xs">
						<span class="block font-bold uppercase text-text-main">Closing vs. Quitting</span>
						<p class="mt-0.5 text-[11px] text-text-muted">
							Closing the window hides Pural in the background so your hotkey stays instant. To exit
							completely, press <strong>Ctrl+Q</strong>, use the tray menu, or click <strong>QUIT</strong> in the drawer bar.
						</p>
					</div>
					{#if inDesktopApp}
						<button
							type="button"
							class="retro-btn-sm bg-retro-red/40 hover:bg-retro-red/55 shrink-0 px-3 py-1.5 text-xs"
							onclick={() => quitDesktopApp()}
						>
							QUIT PURAL
						</button>
					{/if}
				</div>
			</div>
		{:else}
			<!-- PAGE 5: START APPLICATION & EXAMPLES -->
			<div class="space-y-4">
				<div class="border-retro-border border-b-2 pb-2.5">
					<span class="retro-badge bg-retro-green/35 text-[10px]">ALL SET · 5 / 5</span>
					<h2 class="mt-1.5 text-lg font-bold tracking-wide">Ready to Start Pural!</h2>
					<p class="text-xs text-text-muted">
						Click any example below to jump straight in and test it, or hit <strong>START PURAL</strong>.
					</p>
				</div>

				<!-- Summary Strip -->
				<div class="border-retro-border bg-secondary/45 grid gap-2 rounded-xl border-2 p-3 text-xs sm:grid-cols-4">
					<div>
						<span class="block text-[10px] font-bold uppercase text-text-muted">TTS Voice</span>
						<span class="font-bold uppercase text-text-main">{ttsEngine}</span>
					</div>
					<div>
						<span class="block text-[10px] font-bold uppercase text-text-muted">STT Engine</span>
						<span class="font-bold uppercase text-text-main">{sttEngine}</span>
					</div>
					<div>
						<span class="block text-[10px] font-bold uppercase text-text-muted">Privacy</span>
						<span class="font-bold text-text-main">{onlineEnabled ? 'Online ON' : 'Offline Only'}</span>
					</div>
					<div>
						<span class="block text-[10px] font-bold uppercase text-text-muted">Hotkey</span>
						<span class="font-bold text-text-main">{toggleShortcut || 'Disabled'}</span>
					</div>
				</div>

				<!-- Interactive Starter Examples -->
				<div class="space-y-2">
					<span class="block text-xs font-bold uppercase text-text-sub">
						Try a Command Right Away
					</span>
					<div class="grid gap-2 sm:grid-cols-2">
						{#each TRY_EXAMPLES as ex}
							<button
								type="button"
								disabled={finishing || Boolean(ex.online && !onlineEnabled)}
								class={`border-retro-border rounded-lg border-2 px-3 py-2 text-left text-xs transition-colors ${
									ex.online && !onlineEnabled
										? 'bg-secondary/20 cursor-not-allowed opacity-50'
										: 'bg-secondary/45 hover:bg-retro-purple/25 cursor-pointer'
								}`}
								onclick={() => void finishOnboarding(ex.command)}
							>
								<div class="flex items-center justify-between gap-2">
									<span class="retro-badge bg-card text-[9px]">{ex.label}</span>
									{#if ex.online && !onlineEnabled}
										<span class="text-[10px] text-text-muted">needs online</span>
									{:else}
										<span class="text-[10px] text-text-muted">RUN →</span>
									{/if}
								</div>
								<p class="mt-1 font-bold text-text-main">"{ex.command}"</p>
							</button>
						{/each}
					</div>
				</div>

				<!-- Pro Tips -->
				<div class="border-retro-border/70 bg-secondary/30 space-y-1 rounded-xl border px-3.5 py-2.5 text-[11px] text-text-muted">
					<p>
						<strong class="text-text-main">Want conversational AI?</strong> Connect local
						<strong>Ollama</strong> or <strong>LM Studio</strong> anytime under <em>AI &amp; INTENT</em>.
					</p>
					<p>
						<strong class="text-text-main">Need this guide again?</strong> Click
						<em>REPLAY WELCOME GUIDE</em> inside the <em>SETTINGS</em> tab.
					</p>
				</div>
			</div>
		{/if}

		{#if wizardError}
			<div class="border-retro-border bg-retro-red/20 mt-4 rounded-lg border-2 px-3 py-2 text-xs font-bold text-text-main">
				[ERROR] {wizardError}
			</div>
		{/if}
	</div>

	<!-- Pinned Bottom Navigation Footer -->
	<div class="border-retro-border bg-secondary/45 flex shrink-0 items-center justify-between gap-3 border-t-2 px-4 py-2.5 sm:px-6">
		<div>
			{#if step > 0}
				<button
					type="button"
					class="retro-btn-sm px-3.5 py-1.5 text-xs"
					onclick={() => {
						recordingShortcut = false;
						step -= 1;
					}}
				>
					← BACK
				</button>
			{:else}
				<span class="text-xs text-text-muted">Step 1 of {STEPS.length}</span>
			{/if}
		</div>

		<div class="flex items-center gap-2">
			{#if step < STEPS.length - 1}
				<button
					type="button"
					class="retro-btn bg-retro-purple/45 hover:bg-retro-purple/60 px-4 py-1.5 text-xs"
					onclick={() => {
						recordingShortcut = false;
						step += 1;
					}}
				>
					NEXT →
				</button>
			{:else}
				<button
					type="button"
					class="retro-btn bg-retro-green/45 hover:bg-retro-green/60 px-5 py-1.5 text-xs"
					disabled={finishing}
					onclick={() => void finishOnboarding()}
				>
					{finishing ? 'STARTING...' : 'START PURAL →'}
				</button>
			{/if}
		</div>
	</div>
</section>
