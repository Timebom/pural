<script lang="ts">
	import type { AssistantState } from '../lib/types';

	interface Props {
		value: string;
		optionsOpen: boolean;
		state: AssistantState;
		voiceAvailable: boolean;
		wakeEnabled: boolean;
		awaitingAnswer: boolean;
		onToggleOptions: () => void;
		onSubmit: (text: string) => void;
		onListen: () => void;
		onStopSpeaking: () => void;
	}

	let {
		value = $bindable(''),
		optionsOpen,
		state: assistantState,
		voiceAvailable,
		wakeEnabled,
		awaitingAnswer,
		onToggleOptions,
		onSubmit,
		onListen,
		onStopSpeaking,
	}: Props = $props();

	let inputEl = $state<HTMLInputElement | null>(null);

	export function focus(): void {
		inputEl?.focus();
	}

	const isListening = $derived(assistantState === 'listening');
	const isSpeaking = $derived(assistantState === 'speaking');

	function handleSubmit(event: SubmitEvent): void {
		event.preventDefault();
		const text = value.trim();
		if (!text) return;
		value = '';
		onSubmit(text);
	}
</script>

<form
	onsubmit={handleSubmit}
	class={`border-retro-border bg-card flex w-full items-stretch border-2 shadow-[5px_5px_0_var(--shadow-color)] transition-all duration-200 ${
		optionsOpen ? 'rounded-b-xl rounded-t-none' : 'rounded-xl'
	}`}
>
	<!-- Hamburger Menu Segment -->
	<button
		type="button"
		onclick={onToggleOptions}
		aria-label={optionsOpen ? 'Close options' : 'Open options and settings'}
		aria-expanded={optionsOpen}
		title={optionsOpen ? 'Close Options (Esc)' : 'Options & Settings'}
		class={`border-retro-border flex w-14 shrink-0 cursor-pointer items-center justify-center border-r-2 transition-colors duration-150 ${
			optionsOpen
				? 'bg-retro-blue/40 hover:bg-retro-blue/55'
				: 'bg-(--button-bg) hover:bg-(--button-hover)'
		}`}
	>
		<svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round">
			{#if optionsOpen}
				<path d="M6 6L18 18M18 6L6 18" />
			{:else}
				<path d="M4 7h16M4 12h16M4 17h16" />
			{/if}
		</svg>
	</button>

	<!-- Text Input Segment -->
	<input
		bind:this={inputEl}
		bind:value
		type="text"
		autocomplete="off"
		aria-label="Command input"
		aria-keyshortcuts="/"
		title="Press / to focus"
		placeholder={awaitingAnswer ? 'Type your answer...' : 'Text here (press / to focus)'}
		class="text-text-main placeholder:text-text-muted min-w-0 flex-1 bg-(--input-bg) px-4 py-3.5 text-sm outline-none sm:text-base"
	/>

	<!-- Microphone / Stop-Speaking Segment -->
	{#if isSpeaking}
		<button
			type="button"
			onclick={onStopSpeaking}
			aria-label="Stop speaking"
			title="Stop speaking (Esc)"
			class="border-retro-border bg-retro-red/50 hover:bg-retro-red/70 flex w-14 shrink-0 cursor-pointer items-center justify-center border-l-2 transition-colors duration-150"
		>
			<svg class="h-4 w-4" viewBox="0 0 16 16" fill="currentColor">
				<rect x="2.5" y="2.5" width="11" height="11" rx="2" />
			</svg>
		</button>
	{:else}
		<button
			type="button"
			onclick={onListen}
			disabled={!voiceAvailable || isListening}
			aria-label={isListening ? 'Listening' : 'Push to talk'}
			title={voiceAvailable ? (isListening ? 'Listening...' : 'Push to talk') : 'Voice capture unavailable'}
			class={`border-retro-border relative flex w-14 shrink-0 cursor-pointer items-center justify-center border-l-2 transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45 ${
				isListening
					? 'bg-retro-red/50 animate-pulse'
					: 'bg-(--button-bg) hover:bg-(--button-hover)'
			}`}
		>
			{#if wakeEnabled && !isListening}
				<span
					class="border-retro-border bg-retro-green absolute top-2 right-2 h-2 w-2 rounded-full border"
					aria-hidden="true"
				></span>
			{/if}
			<svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
				<rect x="9" y="3" width="6" height="11" rx="3" />
				<path d="M5 11a7 7 0 0 0 14 0" />
				<path d="M12 18v3" />
				<path d="M9 21h6" />
			</svg>
		</button>
	{/if}

	<!-- Enter / Send Segment -->
	<button
		type="submit"
		disabled={!value.trim()}
		aria-label="Send message"
		title="Send (Enter)"
		class="border-retro-border flex w-14 shrink-0 cursor-pointer items-center justify-center border-l-2 bg-(--button-bg) transition-colors duration-150 hover:bg-retro-green/40 disabled:cursor-not-allowed disabled:opacity-45"
	>
		<svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round">
			<path d="M19 6v6a2 2 0 0 1-2 2H6" />
			<path d="M10 10l-4 4 4 4" />
		</svg>
	</button>
</form>
