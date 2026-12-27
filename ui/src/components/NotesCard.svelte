<script lang="ts">
	import { postDeleteNote } from '../lib/api';
	import type { NotesCardData, NotesCardEntry } from '../lib/types';

	interface Props {
		card: NotesCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	let deleted = $state<Record<string, boolean>>({});
	let deleting = $state<Record<string, boolean>>({});

	const remainingCount = $derived(card.notes.filter((n) => !deleted[n.id]).length);

	async function handleDelete(note: NotesCardEntry): Promise<void> {
		if (deleting[note.id] || deleted[note.id]) return;
		deleting = { ...deleting, [note.id]: true };
		try {
			const res = await postDeleteNote(note.id);
			if (res.ok) {
				deleted = { ...deleted, [note.id]: true };
			}
		} catch {
			// ignore transient error
		} finally {
			deleting = { ...deleting, [note.id]: false };
		}
	}
</script>

<article
	aria-label={spokenText || 'Quick notes'}
	class="retro-scanline border-retro-border bg-card relative w-full max-w-[460px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<div class="flex items-center justify-between gap-2">
		<h2 class="text-retro-purple text-base font-bold uppercase tracking-wider sm:text-lg">
			{card.mode === 'single' ? 'NOTE SAVED' : 'QUICK NOTES'}
		</h2>
		<span class="retro-badge bg-secondary text-[10px] font-bold uppercase">
			{remainingCount} {remainingCount === 1 ? 'NOTE' : 'NOTES'}
		</span>
	</div>

	<hr class="border-retro-border my-3 border-t-2 border-dashed" />

	{#if card.notes.length === 0}
		<p class="text-text-muted py-2 text-sm">
			No saved notes yet. Try "take a note: buy milk".
		</p>
	{:else}
		<ul class="space-y-2.5">
			{#each card.notes as note (note.id)}
				<li
					class={`border-retro-border/70 flex items-start justify-between gap-3 rounded-xl border px-3.5 py-2.5 ${
						deleted[note.id] ? 'bg-secondary/20 opacity-55' : 'bg-secondary/45'
					}`}
				>
					<div class="min-w-0 flex-1">
						<p
							class={`text-sm leading-snug whitespace-pre-wrap break-words text-text-main ${
								deleted[note.id] ? 'line-through' : ''
							}`}
						>
							{note.body}
						</p>
						<span class="text-text-muted mt-1 block text-[11px]">{note.created_label}</span>
					</div>

					<div class="shrink-0">
						{#if deleted[note.id]}
							<span class="border-retro-border bg-tertiary text-text-muted rounded-md border px-2 py-0.5 text-[10px] font-bold uppercase">
								DELETED
							</span>
						{:else}
							<button
								type="button"
								disabled={Boolean(deleting[note.id])}
								onclick={() => void handleDelete(note)}
								class="retro-btn-sm bg-retro-red/35 hover:bg-retro-red/50 px-2.5 py-1 text-[10px]"
								title="Delete note"
							>
								{deleting[note.id] ? '...' : '×'}
							</button>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</article>
