<script lang="ts">
	import { postDeleteReminder } from '../lib/api';
	import type { RemindersCardData, RemindersCardItem } from '../lib/types';

	interface Props {
		card: RemindersCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	let deleted = $state<Record<string, boolean>>({});
	let deleting = $state<Record<string, boolean>>({});

	const isAlarms = $derived(card.mode === 'alarms');
	const activeCount = $derived(card.items.filter((i) => !deleted[i.id]).length);

	async function handleDelete(item: RemindersCardItem): Promise<void> {
		if (deleting[item.id] || deleted[item.id]) return;
		deleting = { ...deleting, [item.id]: true };
		try {
			const res = await postDeleteReminder(item.id);
			if (res.ok) {
				deleted = { ...deleted, [item.id]: true };
			}
		} catch {
			// ignore transient error
		} finally {
			deleting = { ...deleting, [item.id]: false };
		}
	}
</script>

<article
	aria-label={spokenText || (isAlarms ? 'Alarms' : 'Reminders')}
	class="retro-scanline border-retro-border bg-card relative w-full max-w-[460px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<div class="flex items-center justify-between gap-2">
		<h2 class="text-retro-purple text-base font-bold uppercase tracking-wider sm:text-lg">
			{isAlarms ? 'ALARMS' : 'REMINDERS'}
		</h2>
		<span class="retro-badge bg-secondary text-[10px] font-bold uppercase">
			{activeCount} ACTIVE
		</span>
	</div>

	<hr class="border-retro-border my-3 border-t-2 border-dashed" />

	{#if card.items.length === 0}
		<p class="text-text-muted py-2 text-sm">
			{isAlarms ? 'No active alarms set.' : 'No pending reminders.'}
		</p>
	{:else}
		<ul class="space-y-2.5">
			{#each card.items as item (item.id)}
				<li
					class={`border-retro-border/70 flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 ${
						deleted[item.id] ? 'bg-secondary/20 opacity-55' : 'bg-secondary/45'
					}`}
				>
					<div class="min-w-0 flex-1">
						<div class="flex flex-wrap items-center gap-1.5">
							<span
								class={`text-sm font-bold text-text-main ${
									deleted[item.id] ? 'line-through' : ''
								}`}
							>
								{item.title}
							</span>
							{#if item.repeat}
								<span class="retro-badge bg-retro-green/35 text-[10px] uppercase">
									{item.repeat}
								</span>
							{/if}
						</div>
						<p class="text-text-muted mt-0.5 text-xs">{item.time_label}</p>
					</div>

					<div class="shrink-0">
						{#if deleted[item.id]}
							<span class="border-retro-border bg-tertiary text-text-muted rounded-md border px-2 py-0.5 text-[10px] font-bold uppercase">
								{isAlarms ? 'CANCELLED' : 'REMOVED'}
							</span>
						{:else}
							<button
								type="button"
								disabled={Boolean(deleting[item.id])}
								onclick={() => void handleDelete(item)}
								class="retro-btn-sm bg-retro-red/35 hover:bg-retro-red/50 px-2.5 py-1 text-[10px]"
								title={isAlarms ? 'Cancel alarm' : 'Delete reminder'}
							>
								{deleting[item.id] ? '...' : '×'}
							</button>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</article>
