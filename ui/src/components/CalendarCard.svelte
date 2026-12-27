<script lang="ts">
	import type { CalendarCardData } from '../lib/types';

	interface Props {
		card: CalendarCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	const headerTitle = $derived(
		card.mode === 'next' ? 'NEXT EVENT' : `CALENDAR · ${card.label.toUpperCase()}`,
	);
</script>

<article
	aria-label={spokenText || 'Calendar schedule'}
	class="retro-scanline border-retro-border bg-card relative w-full max-w-[460px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<div class="flex items-center justify-between gap-3">
		<h2 class="text-retro-purple min-w-0 text-base font-bold uppercase tracking-wider sm:text-lg">
			{headerTitle}
		</h2>
		<span class="retro-badge bg-secondary shrink-0 text-[10px] font-bold uppercase">
			{card.events.length} {card.events.length === 1 ? 'EVENT' : 'EVENTS'}
		</span>
	</div>

	<hr class="border-retro-border my-3 border-t-2 border-dashed" />

	{#if card.events.length === 0}
		<p class="text-text-muted py-2 text-sm">No scheduled events {card.label}.</p>
	{:else}
		<ul class="space-y-2.5">
			{#each card.events as ev, idx (`${ev.title}-${ev.date_label}-${ev.time_label}-${idx}`)}
				<li class="border-retro-border/70 bg-secondary/45 flex items-center gap-3.5 rounded-xl border px-3.5 py-2.5">
					<div class="flex shrink-0 flex-col items-center justify-center">
						<span
							class={`retro-badge justify-center text-[10px] font-bold uppercase tabular-nums ${
								ev.all_day ? 'bg-retro-blue/35' : 'bg-retro-purple/35'
							}`}
						>
							{ev.time_label}
						</span>
						{#if card.mode !== 'day'}
							<span class="text-text-muted mt-1 text-center text-[10px] uppercase leading-tight">
								{ev.date_label}
							</span>
						{/if}
					</div>

					<div class="min-w-0 flex-1 text-left">
						<p class="text-text-main text-sm font-bold leading-snug break-words">{ev.title}</p>
						{#if ev.location}
							<p class="text-text-muted mt-0.5 truncate text-xs">@ {ev.location}</p>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</article>
