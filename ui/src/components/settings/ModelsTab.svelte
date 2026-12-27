<script lang="ts">
	import type {
		AssistantSettings,
		DownloadProgressState,
		ModelTargetStatus,
	} from '../../lib/types';

	interface Props {
		cfg: AssistantSettings;
		defaultModelsDir: string;
		modelTargets: ModelTargetStatus[];
		modelStatusLoading: boolean;
		modelStatusError: string | null;
		pickingModelsDir: boolean;
		downloadingModels: boolean;
		downloadProgress: DownloadProgressState | null;
		downloadNotice: string | null;
		onBrowse: () => void;
		onCheck: (dir: string) => void;
		onResetDefault: () => void;
		onDownloadActive: () => void;
		onDownloadTarget: (name: string, force: boolean) => void;
	}

	let {
		cfg = $bindable(),
		defaultModelsDir,
		modelTargets,
		modelStatusLoading,
		modelStatusError,
		pickingModelsDir,
		downloadingModels,
		downloadProgress,
		downloadNotice,
		onBrowse,
		onCheck,
		onResetDefault,
		onDownloadActive,
		onDownloadTarget,
	}: Props = $props();

	const activeNames = $derived(new Set<string>(['vad', cfg.tts.engine, cfg.stt.engine]));
	const activeTargets = $derived(modelTargets.filter((t) => activeNames.has(t.name)));
	const otherTargets = $derived(modelTargets.filter((t) => !activeNames.has(t.name)));
	const missingActiveCount = $derived(activeTargets.filter((t) => !t.present).length);
	const isBusy = $derived(downloadingModels || Boolean(downloadProgress?.active));

	const ENGINE_ROLES: Record<string, string> = {
		vad: 'Voice Activity Detection',
		kokoro: 'TTS · Natural Neural',
		piper: 'TTS · Lightweight',
		phonon: 'TTS · Expressive 31M',
		supertonic: 'TTS · Studio Multi-Voice',
		whisper: 'STT · High-Accuracy ASR',
		moonshine: 'STT · Lightweight Edge ASR',
		wake: 'Wake Word Models',
	};

	function formatSize(sizeMb?: number): string {
		if (!sizeMb || sizeMb <= 0) return '';
		return sizeMb < 10 ? `~${sizeMb.toFixed(1)} MB` : `~${Math.round(sizeMb)} MB`;
	}

	function barWidth(pct: number | null | undefined): string {
		if (pct === null || pct === undefined) return '42%';
		return `${Math.max(4, Math.min(100, pct))}%`;
	}
</script>

<div class="space-y-5">
	<div class="border-retro-border flex flex-wrap items-center justify-between gap-2 border-b-2 pb-2.5">
		<div>
			<h2 class="text-base font-bold tracking-wide">Offline Models &amp; Cache</h2>
			<p class="text-[11px] text-text-muted">
				One-click downloads cached in {defaultModelsDir || '~/.assistant/models'}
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

		<!-- Live Overall Download Progress Bar -->
		{#if downloadProgress?.active}
			<div class="border-retro-border bg-card space-y-2 rounded-lg border-2 p-3">
				<div class="flex items-center justify-between gap-2 text-xs">
					<span class="min-w-0 truncate font-bold uppercase text-retro-purple">
						{downloadProgress.target} · {downloadProgress.asset}
					</span>
					<div class="flex shrink-0 items-center gap-2 tabular-nums">
						{#if downloadProgress.total_targets > 1}
							<span class="retro-badge bg-secondary text-[10px]">
								{downloadProgress.target_index + 1} / {downloadProgress.total_targets}
							</span>
						{/if}
						<span class="font-bold text-text-main">
							{downloadProgress.percent !== null ? `${Math.round(downloadProgress.percent)}%` : '...'}
						</span>
					</div>
				</div>

				<div class="border-retro-border bg-secondary/60 h-3 w-full overflow-hidden rounded-full border-2">
					<div
						class={`h-full transition-all duration-150 ${
							downloadProgress.percent === null
								? 'bg-retro-purple/75 animate-pulse'
								: downloadProgress.percent >= 100
									? 'bg-retro-green/80'
									: 'bg-retro-purple/80'
						}`}
						style={`width: ${barWidth(downloadProgress.percent)}`}
					></div>
				</div>

				<p class="text-[11px] text-text-muted tabular-nums">
					{downloadProgress.detail || 'Downloading...'}
				</p>
			</div>
		{/if}

		{#if downloadNotice}
			<p class="text-xs font-bold text-text-main">[OK] {downloadNotice}</p>
		{/if}
		{#if modelStatusError}
			<p class="text-xs font-bold text-text-main">[ERROR] {modelStatusError}</p>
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
					missingActiveCount > 0 ? 'bg-retro-purple/45 hover:bg-retro-purple/60' : ''
				}`}
				disabled={isBusy}
				onclick={onDownloadActive}
			>
				{isBusy
					? 'DOWNLOADING...'
					: missingActiveCount > 0
						? 'DOWNLOAD MISSING'
						: 'SYNC ACTIVE'}
			</button>
		</div>

		<div class="space-y-2">
			{#each activeTargets as target (target.name)}
				<div class="border-retro-border/60 bg-card space-y-2 rounded-lg border px-3 py-2.5 text-xs">
					<div class="flex items-center justify-between gap-2.5">
						<div class="min-w-0 flex-1">
							<div class="flex flex-wrap items-center gap-1.5">
								<span class="font-bold uppercase text-text-main">{target.name}</span>
								{#if formatSize(target.size_mb)}
									<span class="retro-badge bg-secondary text-[10px] tabular-nums">
										{formatSize(target.size_mb)}
									</span>
								{/if}
								<span
									class={`retro-badge text-[10px] uppercase ${
										target.present ? 'bg-retro-green/35' : 'bg-retro-red/30'
									}`}
								>
									{target.present ? 'READY' : 'MISSING'}
								</span>
							</div>
							<p class="mt-0.5 truncate text-[11px] text-text-muted" title={target.detail}>
								{ENGINE_ROLES[target.name] ?? target.detail}
							</p>
						</div>

						<button
							type="button"
							disabled={isBusy}
							onclick={() => onDownloadTarget(target.name, target.present)}
							class={`retro-btn-sm shrink-0 px-2.5 py-1 text-[10px] ${
								target.present ? '' : 'bg-retro-purple/40 hover:bg-retro-purple/55'
							}`}
							title={target.present ? `Re-download ${target.name}` : `Download ${target.name}`}
						>
							{#if downloadProgress?.active && downloadProgress.target === target.name}
								{downloadProgress.percent !== null ? `${Math.round(downloadProgress.percent)}%` : '...'}
							{:else}
								{target.present ? 'RE-SYNC' : 'DOWNLOAD'}
							{/if}
						</button>
					</div>

					{#if downloadProgress?.active && downloadProgress.target === target.name}
						<div class="space-y-1">
							<div class="border-retro-border/80 bg-secondary/60 h-2 w-full overflow-hidden rounded-full border">
								<div
									class={`h-full transition-all duration-150 ${
										downloadProgress.percent === null
											? 'bg-retro-purple/75 animate-pulse'
											: 'bg-retro-purple/80'
									}`}
									style={`width: ${barWidth(downloadProgress.percent)}`}
								></div>
							</div>
							<p class="text-[10px] text-text-muted tabular-nums">
								{downloadProgress.detail}
							</p>
						</div>
					{/if}
				</div>
			{/each}
		</div>
	</div>

	<!-- Other Optional Engines -->
	{#if otherTargets.length > 0}
		<div class="space-y-2.5">
			<span class="block text-xs font-bold uppercase text-text-sub">
				Other Available Engines
			</span>
			<div class="grid gap-2 sm:grid-cols-2">
				{#each otherTargets as target (target.name)}
					<div
						title={target.detail}
						class="border-retro-border/60 bg-secondary/35 space-y-2 rounded-lg border px-3 py-2.5 text-xs"
					>
						<div class="flex items-center justify-between gap-2">
							<div class="min-w-0 flex-1">
								<div class="flex flex-wrap items-center gap-1.5">
									<span class="font-bold uppercase text-text-main">{target.name}</span>
									{#if formatSize(target.size_mb)}
										<span class="text-[10px] text-text-muted tabular-nums">
											{formatSize(target.size_mb)}
										</span>
									{/if}
								</div>
								<span class="mt-0.5 block truncate text-[10px] text-text-muted">
									{ENGINE_ROLES[target.name] ?? ''}
								</span>
							</div>

							<div class="flex shrink-0 items-center gap-1.5">
								<span
									class={`retro-badge text-[10px] uppercase ${
										target.present ? 'bg-retro-green/35' : 'bg-secondary'
									}`}
								>
									{target.present ? 'READY' : 'OFF'}
								</span>
								<button
									type="button"
									disabled={isBusy}
									onclick={() => onDownloadTarget(target.name, target.present)}
									class={`retro-btn-sm px-2 py-0.5 text-[10px] ${
										target.present ? '' : 'bg-retro-blue/35 hover:bg-retro-blue/50'
									}`}
									title={target.present ? `Re-download ${target.name}` : `Download ${target.name}`}
								>
									{#if downloadProgress?.active && downloadProgress.target === target.name}
										{downloadProgress.percent !== null ? `${Math.round(downloadProgress.percent)}%` : '...'}
									{:else}
										{target.present ? 'SYNC' : 'GET'}
									{/if}
								</button>
							</div>
						</div>

						{#if downloadProgress?.active && downloadProgress.target === target.name}
							<div class="space-y-1">
								<div class="border-retro-border/80 bg-card h-2 w-full overflow-hidden rounded-full border">
									<div
										class={`h-full transition-all duration-150 ${
											downloadProgress.percent === null
												? 'bg-retro-purple/75 animate-pulse'
												: 'bg-retro-purple/80'
										}`}
										style={`width: ${barWidth(downloadProgress.percent)}`}
									></div>
								</div>
								<p class="truncate text-[10px] text-text-muted tabular-nums">
									{downloadProgress.detail}
								</p>
							</div>
						{/if}
					</div>
				{/each}
			</div>
		</div>
	{/if}
</div>
