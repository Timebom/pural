<script lang="ts">
	import { onMount } from 'svelte';
	import { fetchStatus } from '../lib/api';
	import type { CheckItem, CheckStatus, StatusResponse } from '../lib/types';

	let loading = $state(true);
	let error = $state<string | null>(null);
	let report = $state<StatusResponse | null>(null);

	const BADGE_STYLE: Record<CheckStatus, string> = {
		ok: 'bg-retro-green/40',
		warn: 'bg-retro-yellow/45',
		fail: 'bg-retro-red/45',
		off: 'bg-tertiary text-text-muted',
	};

	const grouped = $derived.by(() => {
		const groups: { title: string; items: CheckItem[] }[] = [];
		if (!report) return groups;
		for (const item of report.checks) {
			let bucket = groups.find((g) => g.title === item.group);
			if (!bucket) {
				bucket = { title: item.group, items: [] };
				groups.push(bucket);
			}
			bucket.items.push(item);
		}
		return groups;
	});

	async function runChecks(): Promise<void> {
		loading = true;
		error = null;
		try {
			report = await fetchStatus();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		void runChecks();
	});
</script>

<div class="space-y-6">
	<div class="border-retro-border flex flex-wrap items-center justify-between gap-2 border-b-2 pb-2">
		<h2 class="text-lg tracking-wide">System Status</h2>
		<button type="button" class="retro-btn-sm" disabled={loading} onclick={runChecks}>
			{loading ? 'SCANNING...' : 'RE-RUN'}
		</button>
	</div>

	{#if error}
		<div class="border-retro-border bg-retro-red/25 rounded-xl border-2 p-3 text-xs">
			<span class="font-bold">[ERROR]</span> {error}
		</div>
	{:else if report}
		<div class="grid grid-cols-4 gap-2.5">
			<div class="border-retro-border bg-retro-green/25 rounded-lg border-2 py-2 text-center">
				<div class="text-lg font-bold">{report.summary.ok}</div>
				<div class="text-[10px] font-bold uppercase">OK</div>
			</div>
			<div class="border-retro-border bg-retro-yellow/30 rounded-lg border-2 py-2 text-center">
				<div class="text-lg font-bold">{report.summary.warn}</div>
				<div class="text-[10px] font-bold uppercase">WARN</div>
			</div>
			<div class="border-retro-border bg-retro-red/30 rounded-lg border-2 py-2 text-center">
				<div class="text-lg font-bold">{report.summary.fail}</div>
				<div class="text-[10px] font-bold uppercase">FAIL</div>
			</div>
			<div class="border-retro-border bg-secondary rounded-lg border-2 py-2 text-center">
				<div class="text-lg font-bold">{report.summary.off}</div>
				<div class="text-[10px] font-bold uppercase">OFF</div>
			</div>
		</div>

		{#each grouped as group}
			<section class="space-y-1.5">
				<h3 class="text-xs uppercase tracking-wider text-text-muted">// {group.title}</h3>
				<div class="border-retro-border divide-retro-border/50 divide-y rounded-lg border-2 bg-primary/50 px-3">
					{#each group.items as item}
						<div class="flex flex-col gap-1 py-2 sm:flex-row sm:items-center sm:justify-between">
							<div class="flex items-center gap-2.5">
								<span class={`retro-badge w-14 justify-center text-[10px] ${BADGE_STYLE[item.status]}`}>
									{item.status}
								</span>
								<span class="text-text-main text-xs font-bold">{item.name}</span>
							</div>
							<span class="text-text-sub break-all text-xs sm:text-right">{item.detail}</span>
						</div>
					{/each}
				</div>
			</section>
		{/each}
	{:else}
		<div class="py-10 text-center text-sm text-text-muted">Running diagnostic scan...</div>
	{/if}
</div>
