<script lang="ts">
	import { postMusicAction } from '../lib/api';
	import type { MusicCardData } from '../lib/types';

	interface Props {
		card: MusicCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	let liveOverride = $state<MusicCardData | null>(null);
	let busy = $state(false);

	const current = $derived(liveOverride ?? card);
	const isPlaying = $derived(current.status === 'playing');

	async function runAction(action: 'play' | 'pause' | 'next' | 'previous'): Promise<void> {
		if (busy) return;
		busy = true;
		try {
			const res = await postMusicAction(action);
			if (res.card) {
				liveOverride = res.card;
			} else if (res.ok && (action === 'play' || action === 'pause')) {
				liveOverride = { ...current, status: action === 'play' ? 'playing' : 'paused' };
			}
		} catch {
			// ignore transient transport error
		} finally {
			busy = false;
		}
	}
</script>

<article
	aria-label={spokenText || `Now playing ${current.title}`}
	class="retro-scanline border-retro-border bg-card relative w-full max-w-[440px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<div class="flex items-center gap-4">
		<!-- 8-bit Pixel Cassette Icon -->
		<div class="border-retro-border bg-secondary flex h-14 w-16 shrink-0 items-center justify-center rounded-xl border-2">
			<svg
				class="h-10 w-12"
				viewBox="0 0 24 16"
				shape-rendering="crispEdges"
				aria-hidden="true"
			>
				<!-- Cassette shell -->
				<rect x="1" y="1" width="22" height="14" fill="var(--border-color)" />
				<rect x="2" y="2" width="20" height="12" fill="var(--card-bg)" />
				<!-- Label strip -->
				<rect x="3" y="3" width="18" height="3" fill="var(--accent-purple)" opacity="0.65" />
				<!-- Tape window -->
				<rect x="4" y="7" width="16" height="4" fill="var(--bg-tertiary)" />
				<!-- Left reel -->
				<g class={isPlaying ? 'reel-spin-a' : ''}>
					<rect x="6" y="8" width="2" height="2" fill="var(--text-primary)" />
					<rect x="7" y="8" width="1" height="1" fill="var(--accent-purple)" />
				</g>
				<!-- Right reel -->
				<g class={isPlaying ? 'reel-spin-b' : ''}>
					<rect x="16" y="8" width="2" height="2" fill="var(--text-primary)" />
					<rect x="16" y="9" width="1" height="1" fill="var(--accent-green)" />
				</g>
				<!-- Tape ribbon -->
				<rect x="9" y="8" width="6" height="2" fill="var(--text-muted)" opacity="0.55" />
				<!-- Bottom trapezoid -->
				<rect x="6" y="12" width="12" height="2" fill="var(--border-color)" />
			</svg>
		</div>

		<!-- Track Title, Artist & Status Badge -->
		<div class="min-w-0 flex-1">
			<div class="flex items-center gap-2">
				<span
					class={`border-retro-border inline-block rounded-md border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${
						isPlaying ? 'bg-retro-green/45 text-text-main' : 'bg-retro-yellow/45 text-text-main'
					}`}
				>
					{isPlaying ? 'PLAYING' : 'PAUSED'}
				</span>
			</div>
			<h2 class="text-text-main mt-1.5 truncate text-base font-bold sm:text-lg" title={current.title}>
				{current.title}
			</h2>
			{#if current.artist}
				<p class="text-text-sub truncate text-xs sm:text-sm" title={current.artist}>
					{current.artist}
				</p>
			{/if}
		</div>

		<!-- 5-Bar Retro Equalizer -->
		<div class="flex h-8 shrink-0 items-end gap-1" aria-hidden="true">
			{#each [0, 1, 2, 3, 4] as idx}
				<span
					class={`w-1.5 rounded-xs ${
						isPlaying ? 'retro-bar bg-retro-purple h-7' : 'bg-retro-border h-2'
					}`}
					style={isPlaying ? `animation-delay: ${idx * 110}ms` : ''}
				></span>
			{/each}
		</div>
	</div>

	<hr class="border-retro-border my-3.5 border-t-2 border-dashed" />

	<!-- Inline Transport Controls -->
	<div class="grid grid-cols-3 gap-2">
		<button
			type="button"
			disabled={busy}
			onclick={() => runAction('previous')}
			aria-label="Previous track"
			class="retro-btn-sm flex items-center justify-center gap-1.5 py-2"
		>
			<svg class="h-3.5 w-3.5" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
				<rect x="2" y="3" width="2" height="10" />
				<path d="M13 3L6 8L13 13V3Z" />
			</svg>
			<span>PREV</span>
		</button>

		<button
			type="button"
			disabled={busy}
			onclick={() => runAction(isPlaying ? 'pause' : 'play')}
			aria-label={isPlaying ? 'Pause music' : 'Play music'}
			class={`retro-btn-sm flex items-center justify-center gap-1.5 py-2 ${
				isPlaying ? 'bg-retro-purple/45' : 'bg-retro-green/45'
			}`}
		>
			{#if isPlaying}
				<svg class="h-3.5 w-3.5" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
					<rect x="3" y="3" width="3.5" height="10" />
					<rect x="9.5" y="3" width="3.5" height="10" />
				</svg>
				<span>PAUSE</span>
			{:else}
				<svg class="h-3.5 w-3.5" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
					<path d="M4 2.5L13 8L4 13.5V2.5Z" />
				</svg>
				<span>PLAY</span>
			{/if}
		</button>

		<button
			type="button"
			disabled={busy}
			onclick={() => runAction('next')}
			aria-label="Next track"
			class="retro-btn-sm flex items-center justify-center gap-1.5 py-2"
		>
			<span>NEXT</span>
			<svg class="h-3.5 w-3.5" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
				<path d="M3 3L10 8L3 13V3Z" />
				<rect x="12" y="3" width="2" height="10" />
			</svg>
		</button>
	</div>
</article>

<style>
	.retro-scanline {
		background-image: repeating-linear-gradient(
			to bottom,
			transparent 0px,
			transparent 3px,
			rgba(128, 128, 128, 0.06) 3px,
			rgba(128, 128, 128, 0.06) 4px
		);
	}

	@keyframes reel-blink {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.45;
		}
	}

	.reel-spin-a {
		animation: reel-blink 0.6s steps(2, end) infinite;
	}

	.reel-spin-b {
		animation: reel-blink 0.6s steps(2, end) 0.3s infinite;
	}
</style>
