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

<div class="space-y-5">
	<!-- Top Scoreboard -->
	<section class="retro-panel flex flex-wrap items-center justify-between gap-4">
		<div>
			<h2 class="text-base uppercase tracking-wider">SYSTEM DIAGNOSTICS</h2>
			<p class="text-xs">Live read-only checks for audio, models, LLM, and all 13 tools.</p>
		</div>

		<button type="button" class="retro-btn-sm py-2" disabled={loading} onclick={runChecks}>
			{loading ? 'SCANNING...' : 'RE-RUN CHECKS'}
		</button>
	</section>

	{#if error}
		<div class="retro-panel bg-retro-red/25 text-xs">
			<span class="font-bold">[ERROR]</span> {error}
		</div>
	{:else if report}
		<!-- Score Counters -->
		<div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
			<div class="retro-panel bg-retro-green/25 py-3 text-center">
				<div class="text-2xl font-bold">{report.summary.ok}</div>
				<div class="text-xs font-bold uppercase tracking-wider">OK</div>
			</div>
			<div class="retro-panel bg-retro-yellow/30 py-3 text-center">
				<div class="text-2xl font-bold">{report.summary.warn}</div>
				<div class="text-xs font-bold uppercase tracking-wider">WARN</div>
			</div>
			<div class="retro-panel bg-retro-red/30 py-3 text-center">
				<div class="text-2xl font-bold">{report.summary.fail}</div>
				<div class="text-xs font-bold uppercase tracking-wider">FAIL</div>
			</div>
			<div class="retro-panel bg-secondary py-3 text-center">
				<div class="text-2xl font-bold">{report.summary.off}</div>
				<div class="text-xs font-bold uppercase tracking-wider">OFF</div>
			</div>
		</div>

		<!-- Grouped Check Cards -->
		{#each grouped as group}
			<section class="retro-card">
				<h3 class="border-retro-border mb-3 border-b-2 pb-2 text-sm uppercase tracking-wider">
					// {group.title}
				</h3>
				<div class="divide-retro-border/50 divide-y">
					{#each group.items as item}
						<div class="flex flex-col gap-1.5 py-2.5 sm:flex-row sm:items-center sm:justify-between">
							<div class="flex items-center gap-3">
								<span class={`retro-badge w-16 justify-center ${BADGE_STYLE[item.status]}`}>
									{item.status}
								</span>
								<span class="text-text-main text-sm font-bold">{item.name}</span>
							</div>
							<span class="text-text-sub break-all text-xs sm:text-right">{item.detail}</span>
						</div>
					{/each}
				</div>
			</section>
		{/each}
	{:else}
		<div class="retro-panel text-center text-sm">RUNNING DIAGNOSTIC SCAN...</div>
	{/if}
</div>
