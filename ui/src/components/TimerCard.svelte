<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import { postCancelTimer } from '../lib/api';
	import type { TimerCardData, TimerCardEntry } from '../lib/types';

	interface Props {
		card: TimerCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	const SEGMENTS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];

	let nowMs = $state(Date.now());
	let cancelled = $state<Record<string, boolean>>({});
	let cancelling = $state<Record<string, boolean>>({});
	let intervalId: ReturnType<typeof setInterval> | null = null;

	function remainingSec(t: TimerCardEntry): number {
		if (cancelled[t.label]) return 0;
		const diff = Math.ceil((t.ends_at * 1000 - nowMs) / 1000);
		return Math.max(0, diff);
	}

	function formatClock(totalSec: number): string {
		const hrs = Math.floor(totalSec / 3600);
		const mins = Math.floor((totalSec % 3600) / 60);
		const secs = totalSec % 60;
		const mm = String(mins).padStart(2, '0');
		const ss = String(secs).padStart(2, '0');
		if (hrs > 0) {
			return `${String(hrs).padStart(2, '0')}:${mm}:${ss}`;
		}
		return `${mm}:${ss}`;
	}

	function progressSegments(t: TimerCardEntry, rem: number): number {
		if (cancelled[t.label] || t.total_seconds <= 0) return 0;
		const ratio = Math.max(0, Math.min(1, rem / t.total_seconds));
		return Math.ceil(ratio * SEGMENTS.length);
	}

	function segmentColor(t: TimerCardEntry, idx: number): string {
		const isCancelled = Boolean(cancelled[t.label]);
		const rem = remainingSec(t);
		const isDone = !isCancelled && rem === 0;
		if (isDone) return 'bg-retro-green';
		if (idx >= progressSegments(t, rem)) return 'bg-secondary/70';
		const lowTime = t.total_seconds > 0 && rem / t.total_seconds <= 0.2;
		return lowTime ? 'bg-retro-yellow' : 'bg-retro-purple';
	}

	async function handleCancel(t: TimerCardEntry): Promise<void> {
		if (cancelling[t.label] || cancelled[t.label]) return;
		cancelling = { ...cancelling, [t.label]: true };
		try {
			const res = await postCancelTimer(t.label);
			if (res.ok) {
				cancelled = { ...cancelled, [t.label]: true };
			}
		} catch {
			// ignore transient error
		} finally {
			cancelling = { ...cancelling, [t.label]: false };
		}
	}

	onMount(() => {
		intervalId = setInterval(() => {
			nowMs = Date.now();
		}, 250);
	});

	onDestroy(() => {
		if (intervalId !== null) {
			clearInterval(intervalId);
			intervalId = null;
		}
	});
</script>

<article
	aria-label={spokenText || 'Active timer'}
	class="retro-scanline border-retro-border bg-card relative w-full max-w-[440px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<div class="flex items-center justify-between gap-2">
		<h2 class="text-retro-purple text-base font-bold uppercase tracking-wider sm:text-lg">
			{card.timers.length > 1 ? `TIMERS (${card.timers.length})` : 'TIMER'}
		</h2>
		<span class="text-text-muted text-xs font-bold uppercase">COUNTDOWN</span>
	</div>

	<hr class="border-retro-border my-3 border-t-2 border-dashed" />

	<div class="space-y-4">
		{#each card.timers as timer (timer.label + '-' + timer.ends_at)}
			<div class="space-y-2">
				<div class="flex items-center justify-between gap-3">
					<div class="min-w-0">
						<div class="text-text-main text-3xl font-bold leading-none tabular-nums sm:text-4xl">
							{formatClock(remainingSec(timer))}
						</div>
						<div class="text-text-sub mt-1 truncate text-xs uppercase tracking-wide">
							{timer.label}
						</div>
					</div>

					<div class="shrink-0">
						{#if cancelled[timer.label]}
							<span class="border-retro-border bg-tertiary text-text-muted rounded-md border px-2.5 py-1 text-xs font-bold uppercase">
								CANCELLED
							</span>
						{:else if remainingSec(timer) === 0}
							<span class="border-retro-border bg-retro-green/50 text-text-main rounded-md border px-2.5 py-1 text-xs font-bold uppercase">
								DONE!
							</span>
						{:else}
							<button
								type="button"
								disabled={Boolean(cancelling[timer.label])}
								onclick={() => handleCancel(timer)}
								class="retro-btn-sm bg-retro-red/35 hover:bg-retro-red/50"
							>
								{cancelling[timer.label] ? '...' : 'CANCEL'}
							</button>
						{/if}
					</div>
				</div>

				<!-- 12-Block Segmented Countdown Bar -->
				<div class="grid grid-cols-12 gap-1" aria-hidden="true">
					{#each SEGMENTS as idx}
						<span
							class={`border-retro-border/60 h-2.5 rounded-xs border transition-colors ${segmentColor(timer, idx)}`}
						></span>
					{/each}
				</div>
			</div>
		{/each}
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
</style>
