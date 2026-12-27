<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import CalendarCard from './components/CalendarCard.svelte';
	import ClipboardCard from './components/ClipboardCard.svelte';
	import CommandBar from './components/CommandBar.svelte';
	import DictionaryCard from './components/DictionaryCard.svelte';
	import FilesCard from './components/FilesCard.svelte';
	import MusicCard from './components/MusicCard.svelte';
	import NotesCard from './components/NotesCard.svelte';
	import OptionsDrawer, { type DrawerTab } from './components/OptionsDrawer.svelte';
	import RemindersCard from './components/RemindersCard.svelte';
	import SystemStatusCard from './components/SystemStatusCard.svelte';
	import TimerCard from './components/TimerCard.svelte';
	import WeatherCard from './components/WeatherCard.svelte';
	import WelcomeWizard from './components/WelcomeWizard.svelte';
	import { isTauriApp, quitDesktopApp } from './lib/runtime';
	import { assistantStore } from './lib/store.svelte';
	import type { AssistantState } from './lib/types';

	let input = $state('');
	let optionsOpen = $state(false);
	let optionsTab = $state<DrawerTab>('general');
	let manualWelcomeOpen = $state(false);
	let logContainer = $state<HTMLElement | null>(null);
	let commandBar = $state<{ focus: () => void } | null>(null);

	const showWelcome = $derived(
		manualWelcomeOpen || (assistantStore.snapshotReceived && !assistantStore.onboardingCompleted),
	);
	const hasMessages = $derived(
		assistantStore.history.length > 0 || assistantStore.streamingText.length > 0,
	);
	const isActive = $derived(assistantStore.state !== 'idle');

	const STATE_LABELS: Record<AssistantState, { text: string; bar: string }> = {
		idle: { text: '', bar: 'bg-retro-green' },
		listening: { text: 'Listening...', bar: 'bg-retro-red' },
		transcribing: { text: 'Transcribing...', bar: 'bg-retro-blue' },
		thinking: { text: 'Thinking...', bar: 'bg-retro-yellow' },
		speaking: { text: 'Speaking...', bar: 'bg-retro-purple' },
	};

	const activeMeta = $derived(STATE_LABELS[assistantStore.state]);

	$effect(() => {
		assistantStore.history.length;
		assistantStore.streamingText.length;
		if (logContainer) {
			logContainer.scrollTop = logContainer.scrollHeight;
		}
	});

	function isEditableTarget(target: EventTarget | null): boolean {
		if (!(target instanceof HTMLElement)) return false;
		const tag = target.tagName;
		return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
	}

	function handleKeydown(event: KeyboardEvent): void {
		if (
			isTauriApp() &&
			(event.ctrlKey || event.metaKey) &&
			!event.altKey &&
			event.key.toLowerCase() === 'q'
		) {
			event.preventDefault();
			void quitDesktopApp();
			return;
		}
		if (event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey) {
			if (isEditableTarget(event.target)) return;
			event.preventDefault();
			commandBar?.focus();
			return;
		}
		if (event.key !== 'Escape') return;
		if (optionsOpen) {
			optionsOpen = false;
			commandBar?.focus();
		} else if (assistantStore.state === 'speaking') {
			void assistantStore.stopSpeaking();
		}
	}

	onMount(() => {
		assistantStore.connect();
		window.addEventListener('keydown', handleKeydown);
	});

	onDestroy(() => {
		assistantStore.disconnect();
		if (typeof window !== 'undefined') {
			window.removeEventListener('keydown', handleKeydown);
		}
	});

	async function handleSend(text: string): Promise<void> {
		if (optionsOpen) {
			optionsOpen = false;
		}
		await assistantStore.sendChat(text, !assistantStore.muted);
	}

	async function handleListen(): Promise<void> {
		if (optionsOpen) {
			optionsOpen = false;
		}
		await assistantStore.triggerListen();
	}

	function openSettingsFromBanner(target: DrawerTab = 'general'): void {
		optionsTab = target;
		optionsOpen = true;
	}

	function handleWelcomeComplete(initialCommand?: string): void {
		manualWelcomeOpen = false;
		optionsOpen = false;
		if (initialCommand) {
			void handleSend(initialCommand);
		}
	}
</script>

<div class="mx-auto flex h-screen max-w-3xl flex-col px-4 py-5 sm:px-6">
	{#if showWelcome}
		<div class="flex min-h-0 flex-1 flex-col justify-center py-2">
			<WelcomeWizard onComplete={handleWelcomeComplete} />
		</div>
	{:else if !hasMessages && !optionsOpen}
		<!-- INITIAL PAGE (matches Sketch 2: clean centered title + unified command bar) -->
		<main class="my-auto flex flex-col items-center gap-7 pb-12">
			<div class="flex flex-col items-center gap-2 text-center">
				<h1 class="text-4xl font-bold tracking-wider sm:text-5xl">Pural</h1>

				{#if isActive}
					<div class="flex items-center gap-2">
						<div class="flex h-4 items-end gap-0.5" aria-hidden="true">
							{#each [0, 1, 2, 3, 4] as idx}
								<span
									class={`retro-bar h-3.5 w-1 rounded-xs ${activeMeta.bar}`}
									style={`animation-delay: ${idx * 100}ms`}
								></span>
							{/each}
						</div>
						<span class="text-text-sub text-xs font-bold uppercase tracking-wider">
							{activeMeta.text}
						</span>
						{#if assistantStore.state === 'speaking'}
							<button
								type="button"
								class="retro-btn-sm bg-retro-red/40 py-0.5 text-[10px]"
								onclick={() => assistantStore.stopSpeaking()}
							>
								STOP
							</button>
						{/if}
					</div>
				{:else if assistantStore.connection !== 'open'}
					<span class="text-text-muted text-xs uppercase tracking-wider">
						{assistantStore.connection === 'connecting' ? 'Connecting...' : 'Offline — reconnecting...'}
					</span>
				{:else if assistantStore.wakeEnabled}
					<button
						type="button"
						onclick={() => assistantStore.toggleWake()}
						title="Click to turn off wake-word listening"
						class="retro-badge bg-retro-green/30 hover:bg-retro-green/45 cursor-pointer text-[10px] transition-colors"
					>
						WAKE: "{assistantStore.wakePhrase}"
					</button>
				{/if}
			</div>

			<div class="w-full max-w-2xl">
				<CommandBar
					bind:this={commandBar}
					bind:value={input}
					{optionsOpen}
					state={assistantStore.state}
					voiceAvailable={assistantStore.voiceAvailable}
					wakeEnabled={assistantStore.wakeEnabled}
					awaitingAnswer={assistantStore.awaitingAnswer}
					onToggleOptions={() => (optionsOpen = !optionsOpen)}
					onSubmit={handleSend}
					onListen={handleListen}
					onStopSpeaking={() => assistantStore.stopSpeaking()}
				/>
			</div>

			{#if assistantStore.ttsProblem}
				<button
					type="button"
					onclick={() => openSettingsFromBanner('models')}
					class="border-retro-border bg-retro-yellow/25 hover:bg-retro-yellow/40 cursor-pointer rounded-lg border-2 px-3 py-1.5 text-xs transition-colors"
				>
					Voice muted (models missing) · click to select or download Models Directory
				</button>
			{/if}

			{#if assistantStore.llmProblem}
				<button
					type="button"
					onclick={() => openSettingsFromBanner('ai')}
					class="border-retro-border bg-retro-yellow/25 hover:bg-retro-yellow/40 cursor-pointer rounded-lg border-2 px-3 py-1.5 text-xs transition-colors"
				>
					Mode A (rules only) · {assistantStore.llmProblem}
				</button>
			{/if}

			{#if assistantStore.lastError}
				<div class="border-retro-border bg-retro-red/25 flex items-center gap-3 rounded-lg border-2 px-3 py-1.5 text-xs">
					<span>{assistantStore.lastError}</span>
					<button type="button" class="font-bold underline cursor-pointer" onclick={() => assistantStore.clearError()}>
						dismiss
					</button>
				</div>
			{/if}
		</main>
	{:else if optionsOpen}
		<!-- OPTIONS / SETTINGS PAGE (matches Sketch 3: panel fused directly above bottom command bar) -->
		<div class="flex min-h-0 flex-1 flex-col justify-end pt-2">
			<div class="mx-auto flex min-h-0 w-full max-w-2xl flex-1 flex-col justify-end">
				<OptionsDrawer
					bind:activeTab={optionsTab}
					onReplayWelcome={() => {
						optionsOpen = false;
						manualWelcomeOpen = true;
					}}
				/>
				<CommandBar
					bind:this={commandBar}
					bind:value={input}
					{optionsOpen}
					state={assistantStore.state}
					voiceAvailable={assistantStore.voiceAvailable}
					wakeEnabled={assistantStore.wakeEnabled}
					awaitingAnswer={assistantStore.awaitingAnswer}
					onToggleOptions={() => (optionsOpen = !optionsOpen)}
					onSubmit={handleSend}
					onListen={handleListen}
					onStopSpeaking={() => assistantStore.stopSpeaking()}
				/>
			</div>
		</div>
	{:else}
		<!-- CONVERSATION PAGE (matches Sketch 1: centered "Pural", right/left bubbles, bottom bar) -->
		<header class="mb-3 flex shrink-0 flex-col items-center gap-1.5 text-center">
			<h1 class="text-2xl font-bold tracking-wider sm:text-3xl">Pural</h1>

			<div class="flex min-h-5 flex-wrap items-center justify-center gap-2">
				{#if isActive}
					<div class="flex items-center gap-1.5">
						<div class="flex h-3.5 items-end gap-0.5" aria-hidden="true">
							{#each [0, 1, 2, 3, 4] as idx}
								<span
									class={`retro-bar h-3 w-1 rounded-xs ${activeMeta.bar}`}
									style={`animation-delay: ${idx * 100}ms`}
								></span>
							{/each}
						</div>
						<span class="text-text-sub text-xs font-bold uppercase tracking-wider">
							{activeMeta.text}
						</span>
						{#if assistantStore.state === 'speaking'}
							<button
								type="button"
								class="retro-btn-sm bg-retro-red/40 py-0.5 text-[10px]"
								onclick={() => assistantStore.stopSpeaking()}
							>
								STOP
							</button>
						{/if}
					</div>
				{:else if assistantStore.connection !== 'open'}
					<span class="retro-badge bg-retro-red/35 text-[10px]">
						{assistantStore.connection === 'connecting' ? 'SYNCING' : 'OFFLINE'}
					</span>
				{:else if assistantStore.wakeEnabled}
					<button
						type="button"
						onclick={() => assistantStore.toggleWake()}
						title="Click to turn off wake-word listening"
						class="retro-badge bg-retro-green/30 hover:bg-retro-green/45 cursor-pointer text-[10px] transition-colors"
					>
						WAKE: "{assistantStore.wakePhrase}"
					</button>
				{/if}

				{#if assistantStore.awaitingAnswer}
					<span class="retro-badge bg-retro-yellow/40 text-[10px]">AWAITING ANSWER</span>
					<button
						type="button"
						class="retro-btn-sm py-0.5 text-[10px]"
						onclick={() => assistantStore.cancel()}
					>
						CANCEL
					</button>
				{/if}

				{#if assistantStore.muted}
					<span class="retro-badge bg-tertiary text-text-muted text-[10px]">MUTED</span>
				{/if}
			</div>

			{#if assistantStore.lastError}
				<div class="border-retro-border bg-retro-red/25 mt-1 flex items-center gap-3 rounded-lg border-2 px-3 py-1 text-xs">
					<span>{assistantStore.lastError}</span>
					<button type="button" class="cursor-pointer font-bold underline" onclick={() => assistantStore.clearError()}>
						dismiss
					</button>
				</div>
			{/if}
		</header>

		<main
			bind:this={logContainer}
			class="mx-auto mb-4 flex min-h-0 w-full max-w-2xl flex-1 flex-col gap-4 overflow-y-auto px-1 py-2"
		>
			{#each assistantStore.history as item, i (item.timestamp + '-' + i)}
				{#if item.type === 'user'}
					<div class="flex justify-end">
						<div class="border-retro-border bg-secondary max-w-[82%] rounded-2xl border-2 px-5 py-2.5 shadow-[3px_3px_0_var(--shadow-color)]">
							<p class="text-text-main text-sm sm:text-base">{item.text}</p>
						</div>
					</div>
				{:else if item.type === 'announcement'}
					<div class="flex justify-center">
						<div class="border-retro-border bg-retro-yellow/35 max-w-[88%] rounded-2xl border-2 px-5 py-2.5 text-center shadow-[3px_3px_0_var(--shadow-color)]">
							<p class="text-text-main text-sm font-bold">{item.text}</p>
						</div>
					</div>
				{:else if item.card?.kind === 'weather'}
					<div class="flex justify-start">
						<WeatherCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'dictionary'}
					<div class="flex justify-start">
						<DictionaryCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'music'}
					<div class="flex justify-start">
						<MusicCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'system_status'}
					<div class="flex justify-start">
						<SystemStatusCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'timer'}
					<div class="flex justify-start">
						<TimerCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'calendar'}
					<div class="flex justify-start">
						<CalendarCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'reminders'}
					<div class="flex justify-start">
						<RemindersCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'notes'}
					<div class="flex justify-start">
						<NotesCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'files'}
					<div class="flex justify-start">
						<FilesCard card={item.card} spokenText={item.text} />
					</div>
				{:else if item.card?.kind === 'clipboard'}
					<div class="flex justify-start">
						<ClipboardCard card={item.card} spokenText={item.text} />
					</div>
				{:else}
					<div class="flex justify-start">
						<div class="border-retro-border bg-card max-w-[82%] rounded-2xl border-2 px-5 py-2.5 shadow-[3px_3px_0_var(--shadow-color)]">
							<p class="text-text-main text-sm sm:text-base">{item.text}</p>
						</div>
					</div>
				{/if}
			{/each}

			{#if assistantStore.streamingText}
				<div class="flex justify-start">
					<div class="border-retro-border bg-card max-w-[82%] rounded-2xl border-2 px-5 py-2.5 shadow-[3px_3px_0_var(--shadow-color)]">
						<p class="text-text-main text-sm sm:text-base">
							{assistantStore.streamingText}<span class="text-retro-purple ml-0.5 inline-block animate-pulse font-bold" aria-hidden="true">▌</span>
						</p>
					</div>
				</div>
			{/if}
		</main>

		<footer class="mx-auto w-full max-w-2xl shrink-0">
			<CommandBar
				bind:this={commandBar}
				bind:value={input}
				{optionsOpen}
				state={assistantStore.state}
				voiceAvailable={assistantStore.voiceAvailable}
				wakeEnabled={assistantStore.wakeEnabled}
				awaitingAnswer={assistantStore.awaitingAnswer}
				onToggleOptions={() => (optionsOpen = !optionsOpen)}
				onSubmit={handleSend}
				onListen={handleListen}
				onStopSpeaking={() => assistantStore.stopSpeaking()}
			/>
		</footer>
	{/if}
</div>
