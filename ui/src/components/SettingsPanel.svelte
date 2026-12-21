<script lang="ts">
	import { onMount } from 'svelte';
	import { fetchAudioDevices, fetchConfig, fetchModels, patchConfig } from '../lib/api';
	import type { AssistantSettings, AudioDevice, LLMBackendKind } from '../lib/types';

	let loading = $state(true);
	let saving = $state(false);
	let loadError = $state<string | null>(null);
	let saveMessage = $state<string | null>(null);
	let saveError = $state<string | null>(null);

	let configPath = $state('');
	let cfg = $state<AssistantSettings | null>(null);

	let models = $state<string[]>([]);
	let modelsLoading = $state(false);
	let modelsError = $state<string | null>(null);

	let audioDevices = $state<AudioDevice[]>([]);
	let audioError = $state<string | null>(null);

	const inputDevices = $derived(audioDevices.filter((d) => d.inputs > 0));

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

	async function loadAll(): Promise<void> {
		loading = true;
		loadError = null;
		try {
			const [configRes, devRes] = await Promise.all([fetchConfig(), fetchAudioDevices()]);
			cfg = configRes.config;
			configPath = configRes.path;
			audioDevices = devRes.devices;
			audioError = devRes.error;
			await refreshModels(configRes.config.llm.backend, configRes.config.llm.host);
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

	async function handleSave(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!cfg) return;
		saving = true;
		saveMessage = null;
		saveError = null;
		try {
			const res = await patchConfig({
				audio: cfg.audio,
				wake: cfg.wake,
				vad: {
					command_silence: Number(cfg.vad.command_silence),
					answer_silence: Number(cfg.vad.answer_silence),
					threshold: Number(cfg.vad.threshold),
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
			});
			cfg = res.config;
			configPath = res.path;
			saveMessage = res.llm_problem
				? `Saved to ${res.path} (LLM warning: ${res.llm_problem})`
				: `Saved & reloaded (${res.path})`;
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

{#if loading}
	<div class="retro-panel text-center text-sm">LOADING CONFIG...</div>
{:else if loadError || !cfg}
	<div class="retro-panel border-retro-red bg-retro-red/20 space-y-3">
		<p class="text-text-main text-sm font-bold">[ERROR] {loadError ?? 'Config unavailable'}</p>
		<button type="button" class="retro-btn-sm" onclick={loadAll}>RETRY</button>
	</div>
{:else}
	<form class="space-y-2" onsubmit={handleSave}>
		<!-- LLM Backend & Model Selection -->
		<section class="retro-card">
			<div class="mb-4 flex flex-wrap items-center justify-between gap-2">
				<div>
					<h2 class="text-base uppercase tracking-wider">01 // LOCAL LLM ENGINE</h2>
					<p class="text-xs">Mode A runs deterministic rules only. Mode B hooks into Ollama or LM Studio.</p>
				</div>
				<label class="retro-btn-sm flex items-center gap-2">
					<input type="checkbox" bind:checked={cfg.llm.enabled} class="accent-retro-blue" />
					<span>{cfg.llm.enabled ? 'MODE B: ON' : 'MODE A: RULES ONLY'}</span>
				</label>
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
							OLLAMA (:11434)
						</button>
						<button
							type="button"
							class={`retro-btn-sm flex-1 py-2 ${cfg.llm.backend === 'lmstudio' ? 'bg-retro-purple/45' : ''}`}
							onclick={() => selectBackend('lmstudio')}
						>
							LM STUDIO (:1234)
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
						Detected Model ID ({cfg.llm.backend})
					</label>
					<div class="grid gap-2 sm:grid-cols-2">
						<select
							id="llm-model-select"
							class="retro-input"
							value={models.includes(cfg.llm.model) || cfg.llm.model === '' ? cfg.llm.model : '__custom__'}
							onchange={(e) => {
								const val = (e.currentTarget as HTMLSelectElement).value;
								if (cfg && val !== '__custom__') cfg.llm.model = val;
							}}
						>
							{#if cfg.llm.backend === 'lmstudio'}
								<option value="">Auto-detect loaded LM Studio model</option>
							{/if}
							{#each models as m}
								<option value={m}>{m}</option>
							{/each}
							{#if cfg.llm.model && !models.includes(cfg.llm.model)}
								<option value="__custom__">Custom: {cfg.llm.model}</option>
							{/if}
						</select>

						<input
							type="text"
							class="retro-input"
							bind:value={cfg.llm.model}
							placeholder={cfg.llm.backend === 'lmstudio' ? 'Leave blank for auto-detect' : 'e.g. llama3.2'}
						/>
					</div>
					{#if modelsError}
						<p class="mt-1.5 text-xs text-text-muted">
							[OFFLINE] {modelsError}
						</p>
					{:else if models.length > 0}
						<p class="mt-1.5 text-xs text-text-muted">
							Found {models.length} model(s) on {cfg.llm.host}.
						</p>
					{/if}
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="llm-temp">
						Temperature (0 = strict routing)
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
						Chat History Turns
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

		<!-- Audio & Wake Word -->
		<section class="retro-card">
			<h2 class="mb-1 text-base uppercase tracking-wider">02 // AUDIO & VOICE</h2>
			<p class="mb-4 text-xs">Select microphone input and tune VAD / wake word thresholds.</p>

			<div class="grid gap-4 sm:grid-cols-2">
				<div class="sm:col-span-2">
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="mic-select">
						Microphone Input Device
					</label>
					<select
						id="mic-select"
						class="retro-input"
						value={cfg.audio.input_device === null ? '' : String(cfg.audio.input_device)}
						onchange={(e) => {
							if (!cfg) return;
							const v = (e.currentTarget as HTMLSelectElement).value;
							cfg.audio.input_device = v === '' ? null : Number(v);
						}}
					>
						<option value="">System Default Microphone</option>
						{#each inputDevices as dev}
							<option value={String(dev.index)}>
								[{dev.index}] {dev.name}{dev.is_default_input ? ' (default)' : ''}
							</option>
						{/each}
					</select>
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
						Command Silence (sec)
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
						Answer Silence (sec)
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
			</div>
		</section>

		<!-- Tools & Privacy -->
		<section class="retro-card">
			<div class="mb-4 flex flex-wrap items-center justify-between gap-2">
				<div>
					<h2 class="text-base uppercase tracking-wider">03 // TOOLS & PRIVACY</h2>
					<p class="text-xs">Online tools (weather + web search) can be switched off completely.</p>
				</div>
				<label class="retro-btn-sm flex items-center gap-2">
					<input type="checkbox" bind:checked={cfg.tools.online} />
					<span>{cfg.tools.online ? 'ONLINE TOOLS: ON' : 'OFFLINE ONLY'}</span>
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
						placeholder="Empty = ask every time"
					/>
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="search-backend">
						Search Engine Backend
					</label>
					<select id="search-backend" class="retro-input" bind:value={cfg.tools.search.backend}>
						<option value="duckduckgo">duckduckgo (single engine — private)</option>
						<option value="auto">auto (multi-engine fallback)</option>
					</select>
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="search-region">
						Search Region
					</label>
					<input id="search-region" type="text" class="retro-input" bind:value={cfg.tools.search.region} />
				</div>

				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="cal-path">
						Calendar (.ics file or folder)
					</label>
					<input id="cal-path" type="text" class="retro-input" bind:value={cfg.tools.calendar.path} />
				</div>

				<div class="sm:col-span-2 flex flex-wrap gap-3 pt-1">
					<label class="retro-btn-sm flex items-center gap-2">
						<input type="checkbox" bind:checked={cfg.tools.power.enabled} />
						<span>POWER COMMANDS: {cfg.tools.power.enabled ? 'ON' : 'OFF'}</span>
					</label>
					<label class="retro-btn-sm flex items-center gap-2">
						<input type="checkbox" bind:checked={cfg.tools.power.dry_run} />
						<span>POWER DRY-RUN: {cfg.tools.power.dry_run ? 'ON (SAFE)' : 'OFF (REAL)'}</span>
					</label>
				</div>
			</div>
		</section>

		<!-- Save Footer -->
		<div class="retro-panel flex flex-wrap items-center justify-between gap-3">
			<div class="text-xs">
				{#if saveError}
					<span class="font-bold text-text-main">[ERROR] {saveError}</span>
				{:else if saveMessage}
					<span class="font-bold text-text-main">[OK] {saveMessage}</span>
				{:else}
					<span class="text-text-muted">File: {configPath}</span>
				{/if}
			</div>

			<button
				type="submit"
				class="retro-btn bg-retro-green/40 hover:bg-retro-green/55 px-6 py-2.5 text-sm"
				disabled={saving}
			>
				{saving ? 'SAVING...' : 'SAVE & RELOAD'}
			</button>
		</div>
	</form>
{/if}
