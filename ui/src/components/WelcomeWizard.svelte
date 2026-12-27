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
		{ id: 0, short: 'WELCOME' },
		{ id: 1, short: 'MODELS' },
		{ id: 2, short: 'TOOLS' },
		{ id: 3, short: 'HOTKEYS' },
		{ id: 4, short: 'START' },
	] as const;

	interface TtsOption {
		id: TTSEngineKind;
		label: string;
		sizeMb: number;
		sizeLabel: string;
		blurb: string;
		recommended?: boolean;
	}

	interface SttOption {
		id: STTEngineKind;
		label: string;
		sizeMb: number;
		sizeLabel: string;
		blurb: string;
		recommended?: boolean;
	}

	const TTS_OPTIONS: TtsOption[] = [
		{
			id: 'kokoro',
			label: 'KOKORO',
			sizeMb: 338,
			sizeLabel: '~338 MB',
			blurb: 'Natural neural voice',
			recommended: true,
		},
		{
			id: 'piper',
			label: 'PIPER',
			sizeMb: 61,
			sizeLabel: '~61 MB',
			blurb: 'Fastest & lightest',
		},
		{
			id: 'phonon',
			label: 'PHONON',
			sizeMb: 65,
			sizeLabel: '~65 MB',
			blurb: 'Compact expressive voice',
		},
		{
			id: 'supertonic',
			label: 'SUPERTONIC',
			sizeMb: 383,
			sizeLabel: '~383 MB',
			blurb: 'Studio multi-speaker',
		},
	];

	const STT_OPTIONS: SttOption[] = [
		{
			id: 'whisper',
			label: 'WHISPER',
			sizeMb: 142,
			sizeLabel: '~142 MB',
			blurb: 'High-accuracy English ASR',
			recommended: true,
		},
		{
			id: 'moonshine',
			label: 'MOONSHINE',
			sizeMb: 137,
			sizeLabel: '~137 MB',
			blurb: 'Fast lightweight edge ASR',
		},
	];

	const OFFLINE_TOOLS: { name: string; example: string }[] = [
		{ name: 'Time & Date', example: 'what time is it' },
		{ name: 'Timers', example: 'set a timer for 5 minutes' },
		{ name: 'Reminders', example: 'remind me to stretch at 6pm' },
		{ name: 'Quick Notes', example: 'take a note: buy milk' },
		{ name: 'Volume', example: 'set volume to 60%' },
		{ name: 'Music', example: "what's playing" },
		{ name: 'System', example: 'system status' },
		{ name: 'Calendar', example: "what's on my calendar today" },
		{ name: 'File Finder', example: 'find my resume pdf' },
		{ name: 'Clipboard', example: "what's on my clipboard" },
		{ name: 'Open Apps', example: 'open firefox' },
		{ name: 'Power', example: 'put computer to sleep' },
	];

	const ONLINE_TOOLS: { name: string; example: string }[] = [
		{ name: 'Weather', example: 'weather in Tokyo' },
		{ name: 'Dictionary', example: 'define serendipity' },
		{ name: 'Web Search', example: 'search python 3.13' },
	];

	const TRY_EXAMPLES: { label: string; command: string; online?: boolean }[] = [
		{ label: 'SYSTEM', command: 'system status' },
		{ label: 'TIMER', command: 'set a timer for 2 minutes' },
		{ label: 'WEATHER', command: 'weather in Tokyo', online: true },
		{ label: 'DICTIONARY', command: 'define serendipity', online: true },
		{ label: 'SEARCH', command: 'search retro 1980s computers', online: true },
		{ label: 'TIME', command: 'what time is it' },
	];

	let step = $state(0);
	let loading = $state(true);
	let finishing = $state(false);
	let wizardError = $state<string | null>(null);

	let modelsDir = $state('');
	let defaultModelsDir = $state('');
	let ttsEngine = $state<TTSEngineKind>('kokoro');
	let sttEngine = $state<STTEngineKind>('whisper');
	let onlineEnabled = $state(true);
	let toggleShortcut = $state(DEFAULT_TOGGLE_SHORTCUT);
	let recordingShortcut = $state(false);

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
				? 'Models ready — voice enabled!'
				: res.tts_problem
					? `Downloaded (TTS note: ${res.tts_problem})`
					: 'Models ready!';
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
	<!-- Top Step Bar -->
	<div class="border-retro-border bg-secondary flex shrink-0 items-center justify-between gap-2 border-b-2 px-4 py-3">
		<div class="flex min-w-0 items-center gap-2 overflow-x-auto">
			{#each STEPS as s}
				<button
					type="button"
					class={`retro-btn-sm shrink-0 whitespace-nowrap px-2.5 py-1 text-xs ${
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
			class="retro-btn-sm shrink-0 px-2.5 py-1 text-xs"
			disabled={finishing}
			onclick={() => void finishOnboarding()}
		>
			SKIP
		</button>
	</div>

	<!-- Page Body -->
	<div class="min-h-0 flex-1 overflow-y-auto px-6 py-6 sm:px-8 sm:py-7">
		{#if loading}
			<div class="py-14 text-center text-base text-text-muted">Loading...</div>
		{:else if step === 0}
			<!-- PAGE 1: WELCOME -->
			<div class="space-y-6">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<h1 class="text-3xl font-bold tracking-wider">Welcome to Pural</h1>
					<div class="flex items-center gap-2">
						<button
							type="button"
							class={`retro-btn-sm px-3 py-1 text-xs ${assistantStore.theme === 'light' ? 'bg-retro-purple/45' : ''}`}
							onclick={() => {
								if (assistantStore.theme !== 'light') assistantStore.toggleTheme();
							}}
						>
							LIGHT
						</button>
						<button
							type="button"
							class={`retro-btn-sm px-3 py-1 text-xs ${assistantStore.theme === 'dark' ? 'bg-retro-purple/45' : ''}`}
							onclick={() => {
								if (assistantStore.theme !== 'dark') assistantStore.toggleTheme();
							}}
						>
							DARK
						</button>
					</div>
				</div>

				<p class="text-base leading-relaxed text-text-main">
					Your local-first desktop voice assistant. Runs privately on your machine — no accounts,
					no API keys, no cloud lock-in.
				</p>

				<div class="grid gap-3.5 sm:grid-cols-3">
					<div class="border-retro-border bg-secondary/45 rounded-xl border-2 p-4">
						<span class="retro-badge bg-retro-green/35 text-xs">1. RULES</span>
						<p class="mt-2.5 text-sm font-bold text-text-main">Instant Commands</p>
						<p class="mt-1 text-xs text-text-muted">Zero-latency local matching</p>
					</div>
					<div class="border-retro-border bg-secondary/45 rounded-xl border-2 p-4">
						<span class="retro-badge bg-retro-purple/35 text-xs">2. TINY CNN</span>
						<p class="mt-2.5 text-sm font-bold text-text-main">Offline Intents</p>
						<p class="mt-1 text-xs text-text-muted">&lt;1 MB natural phrasing</p>
					</div>
					<div class="border-retro-border bg-secondary/45 rounded-xl border-2 p-4">
						<span class="retro-badge bg-retro-blue/35 text-xs">3. LOCAL LLM</span>
						<p class="mt-2.5 text-sm font-bold text-text-main">Optional AI</p>
						<p class="mt-1 text-xs text-text-muted">Ollama &amp; LM Studio</p>
					</div>
				</div>
			</div>
		{:else if step === 1}
			<!-- PAGE 2: MODELS & VOICE TESTER -->
			<div class="space-y-6">
				<div>
					<h2 class="text-xl font-bold tracking-wide">Choose Voice Models</h2>
					<p class="mt-1 text-sm text-text-muted">
						Preview each voice with <strong>TEST</strong>, then download your picks.
					</p>
				</div>

				<!-- Models Folder -->
				<div class="space-y-2">
					<div class="flex items-center justify-between gap-2">
						<label class="text-xs font-bold uppercase text-text-sub" for="welcome-models-dir">
							Models Folder
						</label>
						{#if defaultModelsDir && modelsDir.trim() !== defaultModelsDir}
							<button
								type="button"
								class="retro-btn-sm text-xs"
								onclick={() => {
									modelsDir = defaultModelsDir;
									void refreshModelStatus(defaultModelsDir);
								}}
							>
								DEFAULT
							</button>
						{/if}
					</div>
					<div class="flex gap-2">
						<input
							id="welcome-models-dir"
							type="text"
							class="retro-input min-w-0 flex-1 text-sm"
							bind:value={modelsDir}
							placeholder={defaultModelsDir || '~/.assistant/models'}
						/>
						<button
							type="button"
							class="retro-btn-sm shrink-0 px-3 text-xs"
							disabled={pickingDir}
							onclick={browseModelsDir}
						>
							{pickingDir ? '...' : 'BROWSE'}
						</button>
					</div>
				</div>

				<!-- TTS Voices -->
				<div class="space-y-2.5">
					<span class="block text-xs font-bold uppercase text-text-sub">
						Text-to-Speech (TTS)
					</span>
					<div class="grid gap-3.5 sm:grid-cols-2">
						{#each TTS_OPTIONS as opt}
							<div
								role="button"
								tabindex="0"
								class={`border-retro-border cursor-pointer rounded-xl border-2 p-4 text-left transition-colors ${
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
								<div class="flex items-center justify-between gap-2">
									<div class="flex flex-wrap items-center gap-1.5">
										<span class="text-sm font-bold text-text-main">{opt.label}</span>
										{#if opt.recommended}
											<span class="retro-badge bg-retro-green/40 text-[10px]">RECOMMENDED</span>
										{/if}
									</div>
									<span class="retro-badge bg-card shrink-0 text-xs">{opt.sizeLabel}</span>
								</div>
								<p class="mt-1.5 text-xs text-text-muted">{opt.blurb}</p>
								<div class="mt-3 flex items-center justify-between gap-2">
									<span
										class={`retro-badge text-[11px] ${
											presentMap[opt.id] ? 'bg-retro-green/35' : 'bg-secondary'
										}`}
									>
										{presentMap[opt.id] ? 'READY' : 'NOT CACHED'}
									</span>
									<button
										type="button"
										class="retro-btn-sm bg-retro-blue/35 px-3 py-1 text-xs"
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

				<!-- STT Engines -->
				<div class="space-y-2.5">
					<span class="block text-xs font-bold uppercase text-text-sub">
						Speech-to-Text (STT)
					</span>
					<div class="grid gap-3.5 sm:grid-cols-2">
						{#each STT_OPTIONS as opt}
							<button
								type="button"
								class={`border-retro-border cursor-pointer rounded-xl border-2 p-4 text-left transition-colors ${
									sttEngine === opt.id
										? 'bg-retro-purple/25 shadow-[3px_3px_0_var(--shadow-color)]'
										: 'bg-secondary/35 hover:bg-secondary/65'
								}`}
								onclick={() => (sttEngine = opt.id)}
							>
								<div class="flex items-center justify-between gap-2">
									<div class="flex flex-wrap items-center gap-1.5">
										<span class="text-sm font-bold text-text-main">{opt.label}</span>
										{#if opt.recommended}
											<span class="retro-badge bg-retro-green/40 text-[10px]">RECOMMENDED</span>
										{/if}
									</div>
									<span class="retro-badge bg-card shrink-0 text-xs">{opt.sizeLabel}</span>
								</div>
								<p class="mt-1.5 text-xs text-text-muted">{opt.blurb}</p>
								<span
									class={`retro-badge mt-3 inline-block text-[11px] ${
										presentMap[opt.id] ? 'bg-retro-green/35' : 'bg-secondary'
									}`}
								>
									{presentMap[opt.id] ? 'READY' : 'NOT CACHED'}
								</span>
							</button>
						{/each}
					</div>
				</div>

				<!-- Download Bar -->
				<div class="border-retro-border bg-secondary/50 space-y-3 rounded-xl border-2 p-4">
					<div class="flex flex-wrap items-center justify-between gap-3">
						<div class="text-sm">
							{#if allSelectedCached}
								<span class="font-bold text-text-main">Selected models ready</span>
							{:else}
								<span class="font-bold text-text-main">Download size: ~{estimatedDownloadMb} MB</span>
								<span class="block text-xs text-text-muted">VAD (~2.3 MB) + {ttsEngine} + {sttEngine}</span>
							{/if}
						</div>
						<button
							type="button"
							class="retro-btn-sm bg-retro-green/45 hover:bg-retro-green/60 shrink-0 px-4 py-2 text-xs"
							disabled={downloading}
							onclick={() => void downloadSelected()}
						>
							{downloading
								? assistantStore.downloadProgress?.percent !== null &&
									assistantStore.downloadProgress?.percent !== undefined
									? `DOWNLOADING ${Math.round(assistantStore.downloadProgress.percent)}%`
									: 'DOWNLOADING...'
								: allSelectedCached
									? 'RE-SYNC'
									: 'DOWNLOAD SELECTED'}
						</button>
					</div>

					{#if downloading && assistantStore.downloadProgress?.active}
						<div class="space-y-1.5">
							<div class="flex items-center justify-between gap-2 text-xs">
								<span class="truncate font-bold uppercase text-retro-purple">
									{assistantStore.downloadProgress.target} · {assistantStore.downloadProgress.asset}
								</span>
								<span class="shrink-0 font-bold text-text-main tabular-nums">
									{assistantStore.downloadProgress.percent !== null
										? `${Math.round(assistantStore.downloadProgress.percent)}%`
										: '...'}
								</span>
							</div>
							<div class="border-retro-border bg-card h-3 w-full overflow-hidden rounded-full border-2">
								<div
									class={`h-full transition-all duration-150 ${
										assistantStore.downloadProgress.percent === null
											? 'bg-retro-purple/75 animate-pulse'
											: 'bg-retro-purple/80'
									}`}
									style={`width: ${
										assistantStore.downloadProgress.percent === null
											? '42%'
											: `${Math.max(4, Math.min(100, assistantStore.downloadProgress.percent))}%`
									}`}
								></div>
							</div>
							<p class="text-[11px] text-text-muted tabular-nums">
								{assistantStore.downloadProgress.detail}
							</p>
						</div>
					{/if}
				</div>

				{#if downloadStatus}
					<p class="text-sm font-bold text-text-main">[OK] {downloadStatus}</p>
				{/if}
			</div>
		{:else if step === 2}
			<!-- PAGE 3: TOOLS & PRIVACY -->
			<div class="space-y-6">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<h2 class="text-xl font-bold tracking-wide">Tools &amp; Privacy</h2>
					<label
						class={`retro-btn-sm flex items-center gap-2 px-3 py-1.5 text-xs ${onlineEnabled ? 'bg-retro-green/40' : 'bg-retro-yellow/40'}`}
					>
						<input type="checkbox" bind:checked={onlineEnabled} />
						<span>{onlineEnabled ? 'ONLINE: ON' : 'OFFLINE ONLY'}</span>
					</label>
				</div>

				<!-- Offline -->
				<div class="space-y-3">
					<span class="retro-badge bg-retro-green/35 text-xs">100% OFFLINE</span>
					<div class="grid gap-3 sm:grid-cols-2">
						{#each OFFLINE_TOOLS as tool}
							<div class="border-retro-border/70 bg-secondary/40 rounded-xl border-2 px-3.5 py-2.5">
								<span class="block text-sm font-bold text-text-main">{tool.name}</span>
								<span class="mt-0.5 block text-xs text-text-muted">"{tool.example}"</span>
							</div>
						{/each}
					</div>
				</div>

				<!-- Online -->
				<div class={`space-y-3 ${onlineEnabled ? '' : 'opacity-55'}`}>
					<div class="flex items-center gap-2">
						<span class="retro-badge bg-retro-blue/35 text-xs">ONLINE (OPTIONAL)</span>
						{#if !onlineEnabled}
							<span class="retro-badge bg-retro-yellow/35 text-xs">OFF</span>
						{/if}
					</div>
					<div class="grid gap-3 sm:grid-cols-3">
						{#each ONLINE_TOOLS as tool}
							<div class="border-retro-border/70 bg-secondary/40 rounded-xl border-2 px-3.5 py-2.5">
								<span class="block text-sm font-bold text-text-main">{tool.name}</span>
								<span class="mt-0.5 block text-xs text-text-muted">"{tool.example}"</span>
							</div>
						{/each}
					</div>
				</div>
			</div>
		{:else if step === 3}
			<!-- PAGE 4: HOTKEYS & QUIT -->
			<div class="space-y-6">
				<h2 class="text-xl font-bold tracking-wide">Hotkeys &amp; Controls</h2>

				<!-- Global Toggle Hotkey -->
				<div class="border-retro-border bg-secondary/50 space-y-3 rounded-xl border-2 p-4">
					<label class="block text-sm font-bold uppercase text-text-main" for="welcome-hotkey">
						Show / Hide Pural
					</label>
					<div class="flex flex-wrap gap-2.5">
						<input
							id="welcome-hotkey"
							type="text"
							class="retro-input min-w-[180px] flex-1 text-sm"
							bind:value={toggleShortcut}
							placeholder={DEFAULT_TOGGLE_SHORTCUT}
						/>
						<button
							type="button"
							class={`retro-btn-sm shrink-0 px-3.5 py-1.5 text-xs ${recordingShortcut ? 'bg-retro-red/45' : 'bg-retro-purple/40'}`}
							onclick={() => (recordingShortcut = !recordingShortcut)}
						>
							{recordingShortcut ? 'PRESS KEYS...' : 'RECORD'}
						</button>
						<button
							type="button"
							class="retro-btn-sm shrink-0 px-3 py-1.5 text-xs"
							onclick={() => {
								recordingShortcut = false;
								toggleShortcut = DEFAULT_TOGGLE_SHORTCUT;
							}}
						>
							DEFAULT
						</button>
					</div>
				</div>

				<!-- Shortcuts -->
				<div class="border-retro-border bg-secondary/35 space-y-3 rounded-xl border-2 p-4 text-sm">
					<div class="flex items-center justify-between gap-2">
						<span class="text-text-main">Focus command bar</span>
						<span class="retro-badge bg-card text-xs">/</span>
					</div>
					<div class="flex items-center justify-between gap-2">
						<span class="text-text-main">Close drawer / stop speaking</span>
						<span class="retro-badge bg-card text-xs">Esc</span>
					</div>
					<div class="flex items-center justify-between gap-2">
						<span class="text-text-main">Quit Pural completely</span>
						<span class="retro-badge bg-card text-xs">Ctrl + Q</span>
					</div>
				</div>

				<!-- Quit Option -->
				<div class="border-retro-border bg-secondary/40 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-4">
					<p class="min-w-0 flex-1 text-sm text-text-muted">
						Closing the window hides Pural in the background. Use <strong>Ctrl+Q</strong> or
						<strong>QUIT</strong> to exit completely.
					</p>
					{#if inDesktopApp}
						<button
							type="button"
							class="retro-btn-sm bg-retro-red/40 hover:bg-retro-red/55 shrink-0 px-3.5 py-1.5 text-xs"
							onclick={() => quitDesktopApp()}
						>
							QUIT PURAL
						</button>
					{/if}
				</div>
			</div>
		{:else}
			<!-- PAGE 5: START -->
			<div class="space-y-6">
				<div>
					<h2 class="text-2xl font-bold tracking-wide">Ready to Start</h2>
					<p class="mt-1 text-sm text-text-muted">
						Pick an example to try right away, or click <strong>START PURAL</strong>.
					</p>
				</div>

				<!-- Summary -->
				<div class="border-retro-border bg-secondary/45 flex flex-wrap items-start justify-between gap-x-6 gap-y-3 rounded-xl border-2 px-4 py-3.5 text-sm">
					<div>
						<span class="block text-xs font-bold uppercase text-text-muted">TTS</span>
						<span class="font-bold uppercase text-text-main">{ttsEngine}</span>
					</div>
					<div>
						<span class="block text-xs font-bold uppercase text-text-muted">STT</span>
						<span class="font-bold uppercase text-text-main">{sttEngine}</span>
					</div>
					<div>
						<span class="block text-xs font-bold uppercase text-text-muted">Mode</span>
						<span class="font-bold text-text-main">{onlineEnabled ? 'Online' : 'Offline'}</span>
					</div>
					<div class="min-w-0">
						<span class="block text-xs font-bold uppercase text-text-muted">Hotkey</span>
						<span class="font-bold break-all text-text-main">{toggleShortcut || 'Off'}</span>
					</div>
				</div>

				<!-- Starter Examples -->
				<div class="grid gap-3 sm:grid-cols-2">
					{#each TRY_EXAMPLES as ex}
						<button
							type="button"
							disabled={finishing || Boolean(ex.online && !onlineEnabled)}
							class={`border-retro-border rounded-xl border-2 px-4 py-3 text-left transition-colors ${
								ex.online && !onlineEnabled
									? 'bg-secondary/20 cursor-not-allowed opacity-50'
									: 'bg-secondary/45 hover:bg-retro-purple/25 cursor-pointer'
							}`}
							onclick={() => void finishOnboarding(ex.command)}
						>
							<div class="flex items-center justify-between gap-2">
								<span class="retro-badge bg-card text-[11px]">{ex.label}</span>
								<span class="text-xs text-text-muted">
									{ex.online && !onlineEnabled ? 'offline' : 'RUN →'}
								</span>
							</div>
							<p class="mt-1.5 text-sm font-bold text-text-main">"{ex.command}"</p>
						</button>
					{/each}
				</div>
			</div>
		{/if}

		{#if wizardError}
			<div class="border-retro-border bg-retro-red/20 mt-4 rounded-lg border-2 px-3.5 py-2.5 text-sm font-bold text-text-main">
				[ERROR] {wizardError}
			</div>
		{/if}
	</div>

	<!-- Pinned Footer -->
	<div class="border-retro-border bg-secondary/45 flex shrink-0 items-center justify-between gap-3 border-t-2 px-5 py-3">
		<div>
			{#if step > 0}
				<button
					type="button"
					class="retro-btn-sm px-4 py-1.5 text-xs"
					onclick={() => {
						recordingShortcut = false;
						step -= 1;
					}}
				>
					← BACK
				</button>
			{:else}
				<span class="text-xs text-text-muted">1 / {STEPS.length}</span>
			{/if}
		</div>

		<div>
			{#if step < STEPS.length - 1}
				<button
					type="button"
					class="retro-btn bg-retro-purple/45 hover:bg-retro-purple/60 px-5 py-1.5 text-xs"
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
