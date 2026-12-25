<script lang="ts">
	import { onDestroy } from 'svelte';
	import type { DictionaryCardData } from '../lib/types';

	interface Props {
		card: DictionaryCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	let playing = $state(false);
	let audioEl: HTMLAudioElement | null = null;

	function stopAudio(): void {
		if (audioEl) {
			audioEl.pause();
			audioEl.currentTime = 0;
		}
		playing = false;
	}

	function togglePronunciation(): void {
		if (!card.audio) return;
		if (playing) {
			stopAudio();
			return;
		}
		if (!audioEl || audioEl.src !== card.audio) {
			audioEl = new Audio(card.audio);
			audioEl.addEventListener('ended', () => {
				playing = false;
			});
			audioEl.addEventListener('error', () => {
				playing = false;
			});
		}
		audioEl.currentTime = 0;
		playing = true;
		void audioEl.play().catch(() => {
			playing = false;
		});
	}

	onDestroy(() => {
		stopAudio();
		audioEl = null;
	});
</script>

<article
	aria-label={spokenText || `Definition of ${card.word}`}
	class="dict-card border-retro-border bg-card relative w-full max-w-[540px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<!-- Header: Word + Phonetic (left) and Audio Pronunciation Button (right) -->
	<div class="flex items-start justify-between gap-3">
		<div class="min-w-0">
			<h2 class="dict-word text-retro-purple break-words text-2xl font-bold uppercase tracking-wider sm:text-3xl">
				{card.word}
			</h2>
			{#if card.phonetic}
				<div class="text-text-sub mt-0.5 text-sm sm:text-base">{card.phonetic}</div>
			{/if}
		</div>

		{#if card.audio}
			<button
				type="button"
				onclick={togglePronunciation}
				aria-label={playing ? `Stop pronunciation of ${card.word}` : `Play pronunciation of ${card.word}`}
				title={playing ? 'Stop pronunciation' : 'Play pronunciation'}
				class={`retro-btn-sm flex h-10 w-10 shrink-0 items-center justify-center p-0 ${
					playing ? 'bg-retro-purple/45' : ''
				}`}
			>
				{#if playing}
					<svg class="text-retro-purple h-3.5 w-3.5" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
						<rect x="3" y="3" width="10" height="10" rx="1.5" />
					</svg>
				{:else}
					<svg class="text-retro-purple h-4 w-4 translate-x-0.5" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
						<path d="M4 2.5L13 8L4 13.5V2.5Z" />
					</svg>
				{/if}
			</button>
		{/if}
	</div>

	<hr class="border-retro-border my-3.5 border-t-2 border-dashed" />

	<!-- Scrollable Meanings Body -->
	<div class="max-h-[320px] space-y-5 overflow-y-auto pr-1">
		{#each card.meanings as meaning (meaning.part_of_speech)}
			<section class="space-y-2.5">
				<span class="border-retro-border bg-retro-purple/45 text-text-main inline-block rounded-md border px-2.5 py-0.5 text-xs font-bold uppercase tracking-wider">
					{meaning.part_of_speech}
				</span>

				<ul class="space-y-2.5">
					{#each meaning.definitions as item, idx (idx)}
						<li class="flex items-start gap-2.5">
							<span class="text-retro-purple shrink-0 font-bold select-none" aria-hidden="true">&gt;</span>
							<div class="min-w-0 flex-1 space-y-1">
								<p class="text-text-main text-sm leading-relaxed sm:text-[15px]">
									{item.definition}
								</p>
								{#if item.example}
									<p class="text-text-muted text-xs italic sm:text-sm">
										"{item.example}"
									</p>
								{/if}
							</div>
						</li>
					{/each}
				</ul>

				{#if meaning.synonyms.length > 0 || meaning.antonyms.length > 0}
					<div class="space-y-1 pt-1 text-xs sm:text-sm">
						{#if meaning.synonyms.length > 0}
							<p class="text-text-sub">
								<span class="text-retro-purple font-bold uppercase">SYNONYMS:</span>
								{' '}{meaning.synonyms.join(', ')}
							</p>
						{/if}
						{#if meaning.antonyms.length > 0}
							<p class="text-text-sub">
								<span class="text-retro-purple font-bold uppercase">ANTONYMS:</span>
								{' '}{meaning.antonyms.join(', ')}
							</p>
						{/if}
					</div>
				{/if}
			</section>
		{/each}
	</div>
</article>

<style>
	.dict-card {
		background-image: repeating-linear-gradient(
			to bottom,
			transparent 0px,
			transparent 3px,
			rgba(128, 128, 128, 0.06) 3px,
			rgba(128, 128, 128, 0.06) 4px
		);
	}

	.dict-word {
		text-shadow: 1px 1px 0 var(--shadow-color);
	}
</style>
