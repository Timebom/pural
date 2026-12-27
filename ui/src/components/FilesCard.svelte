<script lang="ts">
	import { postOpenFile } from '../lib/api';
	import type { FilesCardData, FilesCardEntry } from '../lib/types';

	interface Props {
		card: FilesCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	let busyKey = $state<Record<string, boolean>>({});
	let doneLabel = $state<Record<string, string>>({});
	let actionError = $state<string | null>(null);

	const DOC_EXTS = new Set([
		'PDF', 'DOC', 'DOCX', 'ODT', 'RTF', 'TXT', 'MD', 'CSV', 'XLS', 'XLSX', 'PPT', 'PPTX',
	]);
	const MEDIA_EXTS = new Set([
		'PNG', 'JPG', 'JPEG', 'WEBP', 'GIF', 'SVG', 'BMP',
		'MP3', 'WAV', 'FLAC', 'OGG', 'M4A', 'AAC',
		'MP4', 'MKV', 'MOV', 'AVI', 'WEBM',
	]);
	const CODE_EXTS = new Set([
		'PY', 'TS', 'JS', 'RS', 'GO', 'C', 'CPP', 'H', 'JAVA', 'SH', 'SVELTE',
		'JSON', 'YAML', 'YML', 'TOML', 'HTML', 'CSS', 'ZIP', 'TAR', 'GZ', '7Z',
	]);

	function badgeTone(entry: FilesCardEntry): string {
		if (entry.is_dir) return 'bg-retro-purple/35';
		if (DOC_EXTS.has(entry.ext)) return 'bg-retro-blue/35';
		if (MEDIA_EXTS.has(entry.ext)) return 'bg-retro-green/35';
		if (CODE_EXTS.has(entry.ext)) return 'bg-retro-yellow/40';
		return 'bg-secondary';
	}

	async function trigger(entry: FilesCardEntry, action: 'open' | 'reveal'): Promise<void> {
		const key = `${action}:${entry.path}`;
		if (busyKey[key]) return;
		busyKey = { ...busyKey, [key]: true };
		actionError = null;
		try {
			const res = await postOpenFile(entry.path, action);
			if (res.ok) {
				doneLabel = { ...doneLabel, [key]: action === 'reveal' ? 'SHOWN' : 'OPENED' };
				setTimeout(() => {
					const next = { ...doneLabel };
					delete next[key];
					doneLabel = next;
				}, 1800);
			} else {
				actionError = res.message || 'Could not open item.';
			}
		} catch (e) {
			actionError = e instanceof Error ? e.message : String(e);
		} finally {
			busyKey = { ...busyKey, [key]: false };
		}
	}
</script>

<article
	aria-label={spokenText || `File search results for ${card.query}`}
	class="retro-scanline border-retro-border bg-card relative w-full max-w-[500px] overflow-hidden rounded-2xl border-2 px-5 py-4 shadow-[4px_4px_0_var(--shadow-color)]"
>
	<div class="flex items-center justify-between gap-3">
		<h2
			class="text-retro-purple min-w-0 truncate text-base font-bold uppercase tracking-wider sm:text-lg"
			title={card.query}
		>
			FILES · {card.query}
		</h2>
		<span class="retro-badge bg-secondary shrink-0 text-[10px] font-bold uppercase">
			{card.results.length} {card.results.length === 1 ? 'MATCH' : 'MATCHES'}
		</span>
	</div>

	<hr class="border-retro-border my-3 border-t-2 border-dashed" />

	{#if card.results.length === 0}
		<div class="space-y-1 py-2">
			<p class="text-text-main text-sm">No files or folders matched "{card.query}".</p>
			<p class="text-text-muted text-xs">
				You can add more search folders in Settings → Tools.
			</p>
		</div>
	{:else}
		<ul class="space-y-2">
			{#each card.results as entry (entry.path)}
				<li
					class="border-retro-border/70 bg-secondary/45 flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5"
				>
					<div class="flex min-w-0 flex-1 items-center gap-2.5">
						<span
							class={`retro-badge shrink-0 justify-center text-[10px] font-bold uppercase ${badgeTone(entry)}`}
						>
							{entry.ext}
						</span>
						<div class="min-w-0 flex-1 text-left">
							<p
								class="text-text-main truncate text-sm font-bold leading-snug"
								title={entry.path}
							>
								{entry.name}
							</p>
							<p
								class="text-text-muted mt-0.5 truncate text-[11px]"
								title={entry.display_path}
							>
								{entry.display_path}{#if entry.size_label} · {entry.size_label}{/if}{#if entry.modified_label} · {entry.modified_label}{/if}
							</p>
						</div>
					</div>

					<div class="flex shrink-0 items-center gap-1.5">
						<button
							type="button"
							disabled={Boolean(busyKey[`open:${entry.path}`])}
							onclick={() => void trigger(entry, 'open')}
							class={`retro-btn-sm px-2.5 py-1 text-[10px] ${
								doneLabel[`open:${entry.path}`]
									? 'bg-retro-green/45'
									: 'bg-retro-purple/35 hover:bg-retro-purple/50'
							}`}
							title={entry.is_dir ? 'Open folder' : 'Open file'}
						>
							{busyKey[`open:${entry.path}`]
								? '...'
								: (doneLabel[`open:${entry.path}`] ?? 'OPEN')}
						</button>
						{#if !entry.is_dir}
							<button
								type="button"
								disabled={Boolean(busyKey[`reveal:${entry.path}`])}
								onclick={() => void trigger(entry, 'reveal')}
								class={`retro-btn-sm px-2.5 py-1 text-[10px] ${
									doneLabel[`reveal:${entry.path}`] ? 'bg-retro-green/45' : ''
								}`}
								title="Reveal in folder"
							>
								{busyKey[`reveal:${entry.path}`]
									? '...'
									: (doneLabel[`reveal:${entry.path}`] ?? 'SHOW')}
							</button>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
	{/if}

	{#if actionError}
		<p class="border-retro-border bg-retro-red/20 text-text-main mt-3 rounded-lg border px-2.5 py-1.5 text-xs font-bold">
			[ERROR] {actionError}
		</p>
	{/if}
</article>
