<script lang="ts">
	import { assistantStore } from '../lib/store.svelte';
	import type { AssistantState } from '../lib/types';

	interface Props {
		onOpenSettings: () => void;
	}

	let { onOpenSettings }: Props = $props();

	let input = $state('');
	let logContainer = $state<HTMLDivElement | null>(null);

	const QUICK_COMMANDS = [
		'What time is it?',
		'System status',
		"What's on my calendar?",
		"What's playing?",
		'Tell me a joke',
		'Set a timer for 1 minute',
	];

	const STATE_META: Record<AssistantState, { label: string; hint: string; barClass: string; badgeClass: string }> = {
		idle: {
			label: 'READY',
			hint: 'Awaiting command or push-to-talk',
			barClass: 'bg-retro-green',
			badgeClass: 'bg-retro-green/35',
		},
		listening: {
			label: 'LISTENING',
			hint: 'Microphone active — speak clearly',
			barClass: 'bg-retro-red',
			badgeClass: 'bg-retro-red/40',
		},
		transcribing: {
			label: 'TRANSCRIBING',
			hint: 'Converting speech locally with Whisper',
			barClass: 'bg-retro-blue',
			badgeClass: 'bg-retro-blue/40',
		},
		thinking: {
			label: 'THINKING',
			hint: 'Matching intent / querying local engine',
			barClass: 'bg-retro-yellow',
			badgeClass: 'bg-retro-yellow/45',
		},
		speaking: {
			label: 'SPEAKING',
			hint: 'Synthesizing offline Piper audio',
			barClass: 'bg-retro-purple',
			badgeClass: 'bg-retro-purple/40',
		},
	};

	const meta = $derived(STATE_META[assistantStore.state]);
	const isActive = $derived(assistantStore.state !== 'idle');

	$effect(() => {
		assistantStore.history.length;
		if (logContainer) {
			logContainer.scrollTop = logContainer.scrollHeight;
		}
	});

	function formatTime(ts: number): string {
		const date = new Date(ts * 1000);
		return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
	}

	async function handleSubmit(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		const text = input.trim();
		if (!text) return;
		input = '';
		await assistantStore.sendChat(text, !assistantStore.muted);
	}

	async function runQuick(cmd: string): Promise<void> {
		await assistantStore.sendChat(cmd, !assistantStore.muted);
	}
</script>

<div class="space-y-5">
	<!-- Retro Status Deck -->
	<section class="retro-panel flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
		<div class="flex items-center gap-4">
			<!-- Retro Equalizer Screen -->
			<div
				class="border-retro-border bg-secondary flex h-14 w-16 items-end justify-center gap-1 rounded-lg border-2 p-2 shadow-[inset_2px_2px_0_var(--shadow-color)]"
				aria-hidden="true"
			>
				{#each [0, 1, 2, 3, 4] as idx}
					<span
						class={`w-2 rounded-xs transition-all duration-200 ${meta.barClass} ${isActive ? 'retro-bar h-9' : 'h-2.5'}`}
						style={isActive ? `animation-delay: ${idx * 110}ms` : ''}
					></span>
				{/each}
			</div>

			<div>
				<div class="flex flex-wrap items-center gap-2">
					<span class={`retro-badge ${meta.badgeClass}`}>{meta.label}</span>
					{#if assistantStore.awaitingAnswer}
						<span class="retro-badge bg-retro-yellow/45">AWAITING ANSWER</span>
					{/if}
					{#if assistantStore.muted}
						<span class="retro-badge bg-tertiary text-text-muted">MUTED</span>
					{/if}
				</div>
				<p class="mt-1 text-xs">{meta.hint}</p>
			</div>
		</div>

		<div class="flex flex-wrap items-center gap-2">
			<button
				type="button"
				class="retro-btn bg-retro-blue/35 hover:bg-retro-blue/50 px-5 py-2.5 text-sm"
				disabled={!assistantStore.voiceAvailable || assistantStore.state === 'listening'}
				onclick={() => assistantStore.triggerListen()}
				title={assistantStore.voiceAvailable ? 'Push to talk (local VAD + Whisper)' : 'Voice capture unavailable'}
			>
				{assistantStore.state === 'listening' ? '[ REC... ]' : '[ TALK ]'}
			</button>

			<button
				type="button"
				class="retro-btn-sm py-2.5"
				onclick={() => assistantStore.toggleMute()}
			>
				{assistantStore.muted ? 'SOUND: OFF' : 'SOUND: ON'}
			</button>

			{#if assistantStore.awaitingAnswer}
				<button
					type="button"
					class="retro-btn-sm bg-retro-red/35 py-2.5"
					onclick={() => assistantStore.cancel()}
				>
					CANCEL
				</button>
			{/if}
		</div>
	</section>

	<!-- Warnings / Errors -->
	{#if assistantStore.llmProblem}
		<div class="border-retro-border bg-retro-yellow/25 flex flex-wrap items-center justify-between gap-2 rounded-xl border-2 px-4 py-3 text-xs">
			<div>
				<span class="font-bold uppercase">[MODE A FALLBACK]</span>
				<span class="ml-1 text-text-main">{assistantStore.llmProblem}</span>
			</div>
			<button type="button" class="retro-btn-sm" onclick={onOpenSettings}>OPEN CONFIG</button>
		</div>
	{/if}

	{#if assistantStore.lastError}
		<div class="border-retro-border bg-retro-red/25 flex items-center justify-between gap-2 rounded-xl border-2 px-4 py-3 text-xs">
			<div>
				<span class="font-bold uppercase">[ERROR]</span>
				<span class="ml-1 text-text-main">{assistantStore.lastError}</span>
			</div>
			<button type="button" class="retro-btn-sm" onclick={() => assistantStore.clearError()}>
				DISMISS
			</button>
		</div>
	{/if}

	<!-- Conversation Terminal -->
	<section class="retro-panel flex flex-col gap-4">
		<div class="border-retro-border flex items-center justify-between border-b-2 pb-2">
			<h2 class="text-sm uppercase tracking-wider">&gt; SESSION LOG</h2>
			<span class="text-text-muted text-xs">{assistantStore.history.length} MSG</span>
		</div>

		<div
			bind:this={logContainer}
			class="bg-primary border-retro-border flex h-[360px] flex-col gap-3 overflow-y-auto rounded-lg border-2 p-4 shadow-[inset_2px_2px_0_var(--shadow-color)]"
		>
			{#if assistantStore.history.length === 0}
				<div class="my-auto text-center">
					<p class="text-text-main text-sm font-bold">PURAL LOCAL OS // READY</p>
					<p class="mt-1 text-xs">
						Press [TALK] or enter a command below. Everything runs locally on your machine.
					</p>
				</div>
			{:else}
				{#each assistantStore.history as item, i (item.timestamp + '-' + i)}
					{#if item.type === 'user'}
						<div class="flex justify-end">
							<div class="border-retro-border bg-secondary max-w-[82%] rounded-xl border-2 px-4 py-2.5 shadow-[3px_3px_0_var(--shadow-color)]">
								<div class="mb-1 flex items-center justify-between gap-4 text-[10px] font-bold uppercase text-text-muted">
									<span>YOU</span>
									<span>{formatTime(item.timestamp)}</span>
								</div>
								<p class="text-text-main text-sm">{item.text}</p>
							</div>
						</div>
					{:else if item.type === 'announcement'}
						<div class="flex justify-center">
							<div class="border-retro-border bg-retro-yellow/35 max-w-[90%] rounded-xl border-2 px-4 py-2.5 shadow-[3px_3px_0_var(--shadow-color)]">
								<div class="mb-1 flex items-center justify-between gap-4 text-[10px] font-bold uppercase">
									<span>[ALERT]</span>
									<span class="text-text-muted">{formatTime(item.timestamp)}</span>
								</div>
								<p class="text-text-main text-sm font-bold">{item.text}</p>
							</div>
						</div>
					{:else}
						<div class="flex justify-start">
							<div class="border-retro-border bg-card max-w-[82%] rounded-xl border-2 px-4 py-2.5 shadow-[3px_3px_0_var(--shadow-color)]">
								<div class="mb-1 flex items-center justify-between gap-4 text-[10px] font-bold uppercase text-text-muted">
									<span class="text-text-main">PURAL</span>
									<span>{formatTime(item.timestamp)}</span>
								</div>
								<p class="text-text-main text-sm">{item.text}</p>
							</div>
						</div>
					{/if}
				{/each}
			{/if}
		</div>

		<!-- Text Command Bar -->
		<form class="flex gap-2" onsubmit={handleSubmit}>
			<input
				type="text"
				class="retro-input flex-1"
				bind:value={input}
				placeholder={assistantStore.awaitingAnswer
					? 'Answer the pending question (or type cancel)...'
					: 'Enter command (e.g. "what time is it", "system status")...'}
			/>
			<button
				type="submit"
				class="retro-btn bg-retro-green/35 hover:bg-retro-green/50 px-5 py-2 text-sm"
				disabled={!input.trim()}
			>
				SEND
			</button>
		</form>

		<!-- Quick Cartridge Commands -->
		<div class="flex flex-wrap items-center gap-2 pt-1">
			<span class="text-text-muted text-[11px] font-bold uppercase">QUICK:</span>
			{#each QUICK_COMMANDS as cmd}
				<button type="button" class="retro-btn-sm" onclick={() => runQuick(cmd)}>
					{cmd}
				</button>
			{/each}
		</div>
	</section>
</div>
