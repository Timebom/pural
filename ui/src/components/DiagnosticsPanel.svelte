<script lang="ts">
	import { onMount } from 'svelte';
	import { clearCNNFeedback, fetchCNNFeedback, fetchStatus } from '../lib/api';
	import type {
		CheckItem,
		CheckStatus,
		CNNFeedbackResponse,
		FeedbackReason,
		StatusResponse,
	} from '../lib/types';

	let loading = $state(true);
	let error = $state<string | null>(null);
	let report = $state<StatusResponse | null>(null);
	let feedback = $state<CNNFeedbackResponse | null>(null);
	let copyNotice = $state<string | null>(null);

	const BADGE_STYLE: Record<CheckStatus, string> = {
		ok: 'bg-retro-green/40',
		warn: 'bg-retro-yellow/45',
		fail: 'bg-retro-red/45',
		off: 'bg-tertiary text-text-muted',
	};

	const REASON_STYLE: Record<FeedbackReason, string> = {
		unknown: 'bg-retro-red/35',
		low_confidence: 'bg-retro-yellow/45',
		borderline: 'bg-retro-blue/35',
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
			const [statusRes, feedbackRes] = await Promise.all([
				fetchStatus(),
				fetchCNNFeedback().catch(() => null),
			]);
			report = statusRes;
			feedback = feedbackRes;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}

	async function handleClearFeedback(): Promise<void> {
		try {
			await clearCNNFeedback();
			feedback = await fetchCNNFeedback();
		} catch {
			// ignore transient clear errors
		}
	}

	async function handleCopyFeedback(): Promise<void> {
		if (!feedback || feedback.entries.length === 0) return;
		try {
			await navigator.clipboard.writeText(JSON.stringify(feedback.entries, null, 2));
			copyNotice = 'COPIED';
			setTimeout(() => {
				copyNotice = null;
			}, 1500);
		} catch {
			copyNotice = 'COPY FAILED';
			setTimeout(() => {
				copyNotice = null;
			}, 1500);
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

		{#if feedback?.enabled}
			<section class="space-y-2">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<h3 class="text-xs uppercase tracking-wider text-text-muted">
						// Session CNN Feedback ({feedback.count}/{feedback.max_entries} in RAM)
					</h3>
					<div class="flex items-center gap-2">
						<button
							type="button"
							class="retro-btn-sm"
							disabled={feedback.count === 0}
							onclick={handleCopyFeedback}
						>
							{copyNotice ?? 'COPY JSON'}
						</button>
						<button
							type="button"
							class="retro-btn-sm"
							disabled={feedback.count === 0}
							onclick={handleClearFeedback}
						>
							CLEAR
						</button>
					</div>
				</div>

				<div class="border-retro-border divide-retro-border/50 divide-y rounded-lg border-2 bg-primary/50 px-3">
					{#if feedback.entries.length === 0}
						<div class="py-3 text-xs text-text-muted">
							No missed or borderline CNN phrases recorded in this session yet. Cleared automatically on exit.
						</div>
					{:else}
						{#each [...feedback.entries].reverse() as entry}
							<div class="space-y-1 py-2.5">
								<div class="flex flex-wrap items-center justify-between gap-2">
									<span class="text-text-main text-xs font-bold">"{entry.text}"</span>
									<span class={`retro-badge text-[10px] ${REASON_STYLE[entry.reason]}`}>
										{entry.reason.replace('_', ' ')}
									</span>
								</div>
								<div class="text-[11px] text-text-sub">
									Top guesses:
									{#each entry.top_k as [lbl, prob], i}
										<span>{i > 0 ? ' · ' : ''}{lbl} ({Math.round(prob * 100)}%)</span>
									{/each}
								</div>
							</div>
						{/each}
					{/if}
				</div>
			</section>
		{/if}
	{:else}
		<div class="py-10 text-center text-sm text-text-muted">Running diagnostic scan...</div>
	{/if}
</div>
