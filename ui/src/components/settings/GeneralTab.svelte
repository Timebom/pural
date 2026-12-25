<script lang="ts">
	import { assistantStore } from '../../lib/store.svelte';

	interface Props {
		configPath: string;
		onOpenModels: () => void;
		onReplayWelcome?: () => void;
	}

	let { configPath, onOpenModels, onReplayWelcome }: Props = $props();
</script>

<div class="space-y-5">
	<div class="border-retro-border border-b-2 pb-2.5">
		<h2 class="text-base font-bold tracking-wide">General Settings</h2>
		<p class="text-[11px] text-text-muted">
			Live session controls and interface appearance — changes apply immediately
		</p>
	</div>

	<div class="space-y-3">
		<!-- Wake Word Live Toggle -->
		<div class="border-retro-border bg-secondary/50 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-3.5">
			<div class="min-w-0 flex-1">
				<span class="block text-xs font-bold uppercase text-text-main">
					Always-Listening Wake Word
				</span>
				<span class="text-xs text-text-muted">
					{#if assistantStore.wakeAvailable}
						Listen continuously for "{assistantStore.wakePhrase}"
					{:else}
						Wake-word capture unavailable in this session
					{/if}
				</span>
			</div>
			<button
				type="button"
				class={`retro-btn-sm shrink-0 px-3.5 py-1.5 ${assistantStore.wakeEnabled ? 'bg-retro-green/45' : ''}`}
				disabled={!assistantStore.wakeAvailable}
				onclick={() => assistantStore.toggleWake()}
			>
				{assistantStore.wakeEnabled ? 'WAKE: ON' : 'WAKE: OFF'}
			</button>
		</div>

		<!-- Voice Speech Output Toggle -->
		<div class="border-retro-border bg-secondary/50 space-y-2.5 rounded-xl border-2 p-3.5">
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="min-w-0 flex-1">
					<span class="block text-xs font-bold uppercase text-text-main">
						Voice Speech Output (TTS)
					</span>
					<span class="text-xs text-text-muted">
						{#if !assistantStore.hasSpeaker && assistantStore.ttsProblem}
							Unavailable — configure or download models
						{:else if assistantStore.muted}
							Replies are text-only while muted
						{:else}
							Spoken replies enabled
						{/if}
					</span>
				</div>
				<button
					type="button"
					class={`retro-btn-sm shrink-0 px-3.5 py-1.5 ${!assistantStore.muted ? 'bg-retro-green/45' : ''}`}
					onclick={() => assistantStore.toggleMute()}
				>
					{assistantStore.muted ? 'SOUND: OFF' : 'SOUND: ON'}
				</button>
			</div>

			{#if !assistantStore.hasSpeaker && assistantStore.ttsProblem}
				<div class="border-retro-border/60 bg-retro-yellow/25 flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs">
					<span class="text-text-main min-w-0 flex-1 break-all">{assistantStore.ttsProblem}</span>
					<button
						type="button"
						class="retro-btn-sm bg-retro-purple/40 shrink-0 text-[11px]"
						onclick={onOpenModels}
					>
						OPEN MODELS
					</button>
				</div>
			{/if}
		</div>

		<!-- Theme Appearance Toggle -->
		<div class="border-retro-border bg-secondary/50 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-3.5">
			<div class="min-w-0 flex-1">
				<span class="block text-xs font-bold uppercase text-text-main">
					Color Theme
				</span>
				<span class="text-xs text-text-muted">
					Switch between Retro Light and Retro Dark palettes
				</span>
			</div>
			<div class="flex shrink-0 gap-1.5">
				<button
					type="button"
					class={`retro-btn-sm px-3.5 py-1.5 ${assistantStore.theme === 'light' ? 'bg-retro-purple/45' : ''}`}
					onclick={() => {
						if (assistantStore.theme !== 'light') assistantStore.toggleTheme();
					}}
				>
					LIGHT
				</button>
				<button
					type="button"
					class={`retro-btn-sm px-3.5 py-1.5 ${assistantStore.theme === 'dark' ? 'bg-retro-purple/45' : ''}`}
					onclick={() => {
						if (assistantStore.theme !== 'dark') assistantStore.toggleTheme();
					}}
				>
					DARK
				</button>
			</div>
		</div>
	</div>

	{#if onReplayWelcome}
		<div class="border-retro-border bg-secondary/40 flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 p-3.5">
			<div class="min-w-0 flex-1">
				<span class="block text-xs font-bold uppercase text-text-main">
					First-Run Welcome Guide
				</span>
				<span class="text-xs text-text-muted">
					Reopen the 5-step setup wizard, voice tester, and tool guide anytime
				</span>
			</div>
			<button
				type="button"
				class="retro-btn-sm bg-retro-purple/40 shrink-0 px-3 py-1.5 text-xs"
				onclick={onReplayWelcome}
			>
				REPLAY GUIDE
			</button>
		</div>
	{/if}

	{#if configPath}
		<div class="border-retro-border/60 bg-secondary/25 rounded-lg border px-3 py-2.5 text-xs">
			<span class="block text-[10px] font-bold uppercase text-text-sub">Active Config File</span>
			<span class="mt-0.5 block break-all text-text-muted">{configPath}</span>
		</div>
	{/if}
</div>
