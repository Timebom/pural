<script lang="ts">
	import type { AssistantSettings, ModelTargetStatus } from '../../lib/types';

	interface Props {
		cfg: AssistantSettings;
		defaultModelsDir: string;
		modelTargets: ModelTargetStatus[];
		modelStatusLoading: boolean;
		modelStatusError: string | null;
		pickingModelsDir: boolean;
		downloadingModels: boolean;
		downloadNotice: string | null;
		onBrowse: () => void;
		onCheck: (dir: string) => void;
		onResetDefault: () => void;
		onDownloadActive: () => void;
	}

	let {
		cfg = $bindable(),
		defaultModelsDir,
		modelTargets,
		modelStatusLoading,
		modelStatusError,
		pickingModelsDir,
		downloadingModels,
		downloadNotice,
		onBrowse,
		onCheck,
		onResetDefault,
		onDownloadActive,
	}: Props = $props();

	const activeNames = $derived(new Set<string>(['vad', cfg.tts.engine, cfg.stt.engine]));
	const activeTargets = $derived(modelTargets.filter((t) => activeNames.has(t.name)));
	const otherTargets = $derived(modelTargets.filter((t) => !activeNames.has(t.name)));
	const missingActiveCount = $derived(activeTargets.filter((t) => !t.present).length);
</script>

<div class="space-y-5">
	<div class="border-retro-border flex flex-wrap items-center justify-between gap-2 border-b-2 pb-2.5">
		<div>
			<h2 class="text-base font-bold tracking-wide">Offline Models &amp; Cache</h2>
			<p class="text-[11px] text-text-muted">
				Relative model paths resolve here (default: {defaultModelsDir || '~/.assistant/models'})
			</p>
		</div>
		{#if defaultModelsDir && cfg.models_dir.trim() !== defaultModelsDir}
			<button type="button" class="retro-btn-sm text-[11px]" onclick={onResetDefault}>
				DEFAULT
			</button>
		{/if}
	</div>

	<!-- Models Directory Picker -->
	<div class="border-retro-border bg-secondary/50 space-y-3 rounded-xl border-2 p-3.5">
		<label class="block text-xs font-bold uppercase text-text-main" for="models-dir">
			Models Directory
		</label>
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
				onclick={onBrowse}
			>
				{pickingModelsDir ? '...' : 'BROWSE'}
			</button>
			<button
				type="button"
				class="retro-btn-sm shrink-0"
				disabled={modelStatusLoading}
				onclick={() => onCheck(cfg.models_dir.trim())}
			>
				{modelStatusLoading ? '...' : 'CHECK'}
			</button>
		</div>

		{#if downloadNotice}
			<p class="text-xs font-bold text-text-main">{downloadNotice}</p>
		{/if}
		{#if modelStatusError}
			<p class="text-xs text-text-muted">[MODELS] {modelStatusError}</p>
		{/if}
	</div>

	<!-- Active Models Status -->
	<div class="border-retro-border bg-secondary/40 space-y-3 rounded-xl border-2 p-3.5">
		<div class="flex flex-wrap items-center justify-between gap-2">
			<div>
				<span class="block text-xs font-bold uppercase text-text-main">
					Active Voice Pipeline
				</span>
				<span class="text-[11px] text-text-muted">
					VAD · TTS ({cfg.tts.engine}) · STT ({cfg.stt.engine})
				</span>
			</div>
			<button
				type="button"
				class={`retro-btn-sm shrink-0 text-[11px] ${
					missingActiveCount > 0 ? 'bg-retro-purple/45' : ''
				}`}
				disabled={downloadingModels}
				onclick={onDownloadActive}
			>
				{downloadingModels
					? 'DOWNLOADING...'
					: missingActiveCount > 0
						? 'DOWNLOAD MISSING'
						: 'SYNC ACTIVE'}
			</button>
		</div>

		<div class="space-y-2">
			{#each activeTargets as target}
				<div class="border-retro-border/60 bg-card flex items-start justify-between gap-3 rounded-lg border px-3 py-2 text-xs">
					<div class="min-w-0 flex-1">
						<span class="font-bold uppercase text-text-main">{target.name}</span>
						<p class="mt-0.5 break-all text-[11px] text-text-muted">{target.detail}</p>
					</div>
					<span
						class={`retro-badge shrink-0 text-[10px] uppercase ${
							target.present ? 'bg-retro-green/35' : 'bg-retro-red/30'
						}`}
					>
						{target.present ? 'OK' : 'MISSING'}
					</span>
				</div>
			{/each}
		</div>
	</div>

	<!-- Other Optional Engines -->
	{#if otherTargets.length > 0}
		<div class="space-y-2">
			<span class="block text-xs font-bold uppercase text-text-sub">
				Other Available Engines
			</span>
			<div class="grid gap-2 sm:grid-cols-2">
				{#each otherTargets as target}
					<div
						title={target.detail}
						class="border-retro-border/60 bg-secondary/30 flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs"
					>
						<span class="font-bold uppercase text-text-sub">{target.name}</span>
						<span
							class={`retro-badge text-[10px] uppercase ${
								target.present ? 'bg-retro-green/30' : 'bg-secondary'
							}`}
						>
							{target.present ? 'CACHED' : 'NOT CACHED'}
						</span>
					</div>
				{/each}
			</div>
		</div>
	{/if}
</div>
