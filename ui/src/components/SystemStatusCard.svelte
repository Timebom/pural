<script lang="ts">
	import type { SystemStatusCardData } from '../lib/types';

	interface Props {
		card: SystemStatusCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	const SEGMENTS = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];

	function formatGb(gb: number): string {
		return gb >= 10 ? `${Math.round(gb)} GB free` : `${gb.toFixed(1)} GB free`;
	}

	function fillClass(percent: number, isBattery = false): string {
		if (isBattery) {
			if (percent <= 20) return 'bg-retro-red';
			if (percent <= 45) return 'bg-retro-yellow';
			return 'bg-retro-green';
		}
		if (percent >= 85) return 'bg-retro-red';
		if (percent >= 65) return 'bg-retro-yellow';
		return 'bg-retro-purple';
	}

	function filledCount(percent: number): number {
		return Math.max(0, Math.min(10, Math.round(percent / 10)));
	}

	interface MetricRow {
		id: 'battery' | 'cpu' | 'memory' | 'disk';
		label: string;
		percent: number;
		detail: string;
		isBattery?: boolean;
	}

	const rows = $derived.by<MetricRow[]>(() => {
		const list: MetricRow[] = [];
		if (card.battery_percent !== null) {
			const plugLabel =
				card.plugged_in === true
					? 'Charging / AC'
					: card.plugged_in === false
						? 'On battery'
						: '';
			list.push({
				id: 'battery',
				label: 'BATTERY',
				percent: card.battery_percent,
				detail: plugLabel,
				isBattery: true,
			});
		}
		list.push(
			{
				id: 'cpu',
				label: 'CPU',
				percent: card.cpu_percent,
				detail: 'Processor load',
			},
			{
				id: 'memory',
				label: 'RAM',
				percent: card.memory_percent,
				detail: formatGb(card.memory_free_gb),
			},
			{
				id: 'disk',
				label: 'DISK',
				percent: card.disk_percent,
				detail: formatGb(card.disk_free_gb),
			},
		);
		return list;
	});

	const powerBadge = $derived(
		card.battery_percent === null
			? 'DESKTOP'
			: card.plugged_in
				? 'AC POWER'
				: 'BATTERY',
	);
</script>

<article
	aria-label={spokenText || 'System status'}
	class="retro-scanline border-retro-border bg-card relative w-full max-w-[460px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<div class="flex items-center justify-between gap-3">
		<h2 class="text-retro-purple text-lg font-bold uppercase tracking-wider sm:text-xl">
			SYSTEM STATUS
		</h2>
		<span class="border-retro-border bg-retro-purple/35 text-text-main rounded-md border px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wider">
			{powerBadge}
		</span>
	</div>

	<hr class="border-retro-border my-3 border-t-2 border-dashed" />

	<div class="space-y-3">
		{#each rows as row (row.id)}
			<div
				class={`rounded-xl px-2.5 py-2 transition-colors ${
					card.focus === row.id ? 'border-retro-purple/70 bg-retro-purple/15 border-2' : ''
				}`}
			>
				<div class="mb-1.5 flex items-baseline justify-between gap-2">
					<div class="flex items-baseline gap-2">
						<span class="text-text-main text-xs font-bold uppercase tracking-wider sm:text-sm">
							{row.label}
						</span>
						{#if row.detail}
							<span class="text-text-muted text-xs">{row.detail}</span>
						{/if}
					</div>
					<span class="text-text-main text-sm font-bold tabular-nums sm:text-base">
						{row.percent}%
					</span>
				</div>

				<!-- 10-Block Segmented 8-Bit Pixel Gauge -->
				<div
					class="grid grid-cols-10 gap-1"
					role="progressbar"
					aria-label={`${row.label} usage`}
					aria-valuenow={row.percent}
					aria-valuemin={0}
					aria-valuemax={100}
				>
					{#each SEGMENTS as idx}
						<span
							class={`border-retro-border/60 h-3 rounded-xs border ${
								idx < filledCount(row.percent) ? fillClass(row.percent, row.isBattery) : 'bg-secondary/70'
							}`}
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
