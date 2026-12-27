<script lang="ts">
	import { fetchClipboard, postClipboardAction } from '../lib/api';
	import type { ClipboardCardData, ClipboardContentKind } from '../lib/types';

	interface Props {
		card: ClipboardCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	let overrideCard = $state<ClipboardCardData | null>(null);
	let busy = $state<'copy' | 'save_note' | 'clear' | 'refresh' | null>(null);
	let statusNotice = $state<string | null>(null);
	let actionError = $state<string | null>(null);
	let showSource = $state(false);

	const view = $derived(overrideCard ?? card);
	const isTransform = $derived(view.mode === 'transform' && Boolean(view.result));
	const primaryText = $derived(isTransform ? view.result : view.text);
	const hasContent = $derived(Boolean(primaryText.trim()));

	const headerTitle = $derived.by(() => {
		if (view.mode === 'transform' && view.action_label) {
			return `CLIPBOARD · ${view.action_label}`;
		}
		if (view.mode === 'copied') return 'CLIPBOARD · COPIED';
		if (view.mode === 'cleared') return 'CLIPBOARD · CLEARED';
		return 'CLIPBOARD';
	});

	function kindTone(kind: ClipboardContentKind): string {
		if (kind === 'code') return 'bg-retro-purple/35';
		if (kind === 'url') return 'bg-retro-blue/35';
		if (kind === 'path') return 'bg-retro-green/35';
		return 'bg-secondary';
	}

	function flashStatus(msg: string): void {
		statusNotice = msg;
		setTimeout(() => {
			if (statusNotice === msg) statusNotice = null;
		}, 1800);
	}

	async function runAction(action: 'copy' | 'save_note' | 'clear'): Promise<void> {
		if (busy) return;
		busy = action;
		actionError = null;
		try {
			const payload = action === 'clear' ? '' : primaryText;
			const res = await postClipboardAction(action, payload);
			if (!res.ok) {
				actionError = res.message || 'Clipboard action failed.';
				return;
			}
			if (action === 'clear' && res.card && res.card.kind === 'clipboard') {
				overrideCard = res.card;
			}
			flashStatus(
				action === 'copy'
					? 'COPIED'
					: action === 'save_note'
						? 'SAVED NOTE'
						: 'CLEARED',
			);
		} catch (e) {
			actionError = e instanceof Error ? e.message : String(e);
		} finally {
			busy = null;
		}
	}

	async function handleRefresh(): Promise<void> {
		if (busy) return;
		busy = 'refresh';
		actionError = null;
		try {
			const res = await fetchClipboard();
			if (res.error) {
				actionError = res.error;
			} else if (res.card) {
				overrideCard = res.card;
				showSource = false;
				flashStatus('REFRESHED');
			}
		} catch (e) {
			actionError = e instanceof Error ? e.message : String(e);
		} finally {
			busy = null;
		}
	}
</script>

<article
	aria-label={spokenText || 'Clipboard contents'}
	class="retro-scanline border-retro-border bg-card relative w-full max-w-[500px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<div class="flex items-center justify-between gap-3">
		<h2 class="text-retro-purple min-w-0 truncate text-base font-bold uppercase tracking-wider sm:text-lg">
			{headerTitle}
		</h2>
		<span
			class={`retro-badge shrink-0 justify-center text-[10px] font-bold uppercase ${kindTone(view.content_kind)}`}
			title={view.backend || 'Native clipboard'}
		>
			{view.content_kind}
		</span>
	</div>

	<hr class="border-retro-border my-3 border-t-2 border-dashed" />

	{#if isTransform}
		<div class="border-retro-border/70 bg-secondary/45 max-h-56 overflow-y-auto rounded-xl border px-3.5 py-2.5">
			<p class="text-text-main text-sm leading-relaxed whitespace-pre-wrap break-words">
				{view.result}
			</p>
		</div>

		{#if view.text.trim()}
			<div class="mt-2">
				<button
					type="button"
					class="text-text-muted hover:text-text-main cursor-pointer text-[11px] font-bold uppercase underline"
					onclick={() => (showSource = !showSource)}
				>
					{showSource ? 'Hide original clipboard' : 'Show original clipboard'}
				</button>
				{#if showSource}
					<pre
						class="border-retro-border/50 bg-secondary/25 text-text-muted mt-1.5 max-h-32 overflow-y-auto rounded-lg border px-3 py-2 text-xs whitespace-pre-wrap break-words"
					>{view.text}</pre>
				{/if}
			</div>
		{/if}
	{:else if !view.text.trim()}
		<p class="text-text-muted py-2 text-sm">Your clipboard is empty.</p>
	{:else}
		<div class="border-retro-border/70 bg-secondary/45 max-h-48 overflow-y-auto rounded-xl border px-3.5 py-2.5">
			<pre
				class="text-text-main font-mono text-xs leading-relaxed whitespace-pre-wrap break-words sm:text-sm"
			>{view.text}</pre>
		</div>
		{#if view.truncated}
			<p class="text-text-muted mt-1 text-[11px]">
				Showing first 4,000 of {view.char_count.toLocaleString()} characters
			</p>
		{/if}
	{/if}

	<div class="mt-3 flex flex-wrap items-center justify-between gap-2">
		<span class="text-text-muted text-[11px] tabular-nums" title={view.backend}>
			{#if statusNotice}
				<strong class="text-text-main uppercase">[{statusNotice}]</strong>
			{:else if view.char_count > 0}
				{view.word_count} {view.word_count === 1 ? 'word' : 'words'} · {view.char_count} chars
			{:else if view.backend}
				{view.backend}
			{/if}
		</span>

		<div class="flex flex-wrap items-center gap-1.5">
			{#if hasContent}
				<button
					type="button"
					disabled={busy !== null}
					onclick={() => void runAction('copy')}
					class="retro-btn-sm bg-retro-purple/35 hover:bg-retro-purple/50 px-2.5 py-1 text-[10px]"
					title={isTransform ? 'Copy AI result to OS clipboard' : 'Copy text to OS clipboard'}
				>
					{busy === 'copy' ? '...' : isTransform ? 'COPY RESULT' : 'COPY'}
				</button>
				<button
					type="button"
					disabled={busy !== null}
					onclick={() => void runAction('save_note')}
					class="retro-btn-sm bg-retro-green/35 hover:bg-retro-green/50 px-2.5 py-1 text-[10px]"
					title="Save as a Quick Note"
				>
					{busy === 'save_note' ? '...' : 'SAVE NOTE'}
				</button>
			{/if}

			{#if !isTransform && view.text.trim()}
				<button
					type="button"
					disabled={busy !== null}
					onclick={() => void runAction('clear')}
					class="retro-btn-sm bg-retro-red/30 hover:bg-retro-red/45 px-2.5 py-1 text-[10px]"
					title="Clear OS clipboard"
				>
					{busy === 'clear' ? '...' : 'CLEAR'}
				</button>
			{/if}

			<button
				type="button"
				disabled={busy !== null}
				onclick={() => void handleRefresh()}
				class="retro-btn-sm px-2.5 py-1 text-[10px]"
				title="Read latest OS clipboard"
			>
				{busy === 'refresh' ? '...' : 'REFRESH'}
			</button>
		</div>
	</div>

	{#if actionError}
		<p class="border-retro-border bg-retro-red/20 text-text-main mt-3 rounded-lg border px-2.5 py-1.5 text-xs font-bold">
			[ERROR] {actionError}
		</p>
	{/if}
</article>
