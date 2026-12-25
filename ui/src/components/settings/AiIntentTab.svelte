<script lang="ts">
	import RetroSelect, { type SelectOption } from '../RetroSelect.svelte';
	import type { AssistantSettings, LLMBackendKind } from '../../lib/types';

	interface Props {
		cfg: AssistantSettings;
		models: string[];
		modelsLoading: boolean;
		modelsError: string | null;
		onSelectBackend: (backend: LLMBackendKind) => void;
		onRefreshModels: (backend?: LLMBackendKind, host?: string) => void;
	}

	let {
		cfg = $bindable(),
		models,
		modelsLoading,
		modelsError,
		onSelectBackend,
		onRefreshModels,
	}: Props = $props();

	const llmModelOptions = $derived.by<SelectOption[]>(() => {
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
</script>

<div class="space-y-5">
	<!-- Mode Header -->
	<div class="border-retro-border flex flex-wrap items-center justify-between gap-2 border-b-2 pb-2.5">
		<div>
			<h2 class="text-base font-bold tracking-wide">AI &amp; Intent Routing</h2>
			<p class="text-[11px] text-text-muted">
				Rules run first, then optional Offline CNN, then local LLM fallback
			</p>
		</div>
		<label
			class={`retro-btn-sm flex items-center gap-2 ${cfg.llm.enabled ? 'bg-retro-purple/45' : ''}`}
		>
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

	<!-- Local LLM Backend -->
	<div class={`grid gap-4 sm:grid-cols-2 ${cfg.llm.enabled ? '' : 'opacity-70'}`}>
		<div>
			<span class="mb-1.5 block text-xs font-bold uppercase text-text-sub">Platform</span>
			<div class="flex gap-2">
				<button
					type="button"
					class={`retro-btn-sm flex-1 py-2 ${cfg.llm.backend === 'ollama' ? 'bg-retro-blue/45' : ''}`}
					onclick={() => onSelectBackend('ollama')}
				>
					OLLAMA
				</button>
				<button
					type="button"
					class={`retro-btn-sm flex-1 py-2 ${cfg.llm.backend === 'lmstudio' ? 'bg-retro-purple/45' : ''}`}
					onclick={() => onSelectBackend('lmstudio')}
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
					onclick={() => onRefreshModels(cfg.llm.backend, cfg.llm.host)}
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
						if (val !== '__custom__') cfg.llm.model = val;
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
</div>
