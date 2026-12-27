<script lang="ts">
	import RetroSelect, { type SelectOption } from '../RetroSelect.svelte';
	import type { AssistantSettings } from '../../lib/types';

	interface Props {
		cfg: AssistantSettings;
	}

	let { cfg = $bindable() }: Props = $props();

	const SEARCH_BACKEND_OPTIONS: SelectOption[] = [
		{ value: 'duckduckgo', label: 'duckduckgo (private)' },
		{ value: 'auto', label: 'auto (multi-engine)' },
	];

	function parseRoots(raw: string): string[] {
		return raw
			.split(/[\n,]/)
			.map((s) => s.trim())
			.filter(Boolean);
	}

	let rootsText = $state('');

	$effect(() => {
		const current = cfg.tools.files?.roots ?? [];
		if (parseRoots(rootsText).join('\n') !== current.join('\n')) {
			rootsText = current.join(', ');
		}
	});
</script>

<div class="space-y-5">
	<div class="border-retro-border flex flex-wrap items-center justify-between gap-2 border-b-2 pb-2.5">
		<div>
			<h2 class="text-base font-bold tracking-wide">Tools &amp; Privacy</h2>
			<p class="text-[11px] text-text-muted">
				Control online lookups, local calendar, and system power permissions
			</p>
		</div>
		<label
			class={`retro-btn-sm flex items-center gap-2 ${cfg.tools.online ? 'bg-retro-green/40' : ''}`}
		>
			<input type="checkbox" bind:checked={cfg.tools.online} />
			<span>{cfg.tools.online ? 'ONLINE: ON' : 'OFFLINE ONLY'}</span>
		</label>
	</div>

	<div class="grid gap-4 sm:grid-cols-2">
		<div>
			<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="weather-city">
				Default Weather City
			</label>
			<input
				id="weather-city"
				type="text"
				class="retro-input"
				bind:value={cfg.tools.weather.default_location}
				placeholder="Blank = ask each time"
			/>
		</div>

		<div>
			<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="search-backend">
				Search Backend
			</label>
			<RetroSelect
				id="search-backend"
				bind:value={cfg.tools.search.backend}
				options={SEARCH_BACKEND_OPTIONS}
			/>
		</div>

		<div>
			<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="search-region">
				Search Region
			</label>
			<input id="search-region" type="text" class="retro-input" bind:value={cfg.tools.search.region} />
		</div>

		<div>
			<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="cal-path">
				Calendar Path (.ics)
			</label>
			<input id="cal-path" type="text" class="retro-input" bind:value={cfg.tools.calendar.path} />
		</div>

		<div class="sm:col-span-2">
			<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="notes-path">
				Quick Notes Folder (.md)
			</label>
			<input id="notes-path" type="text" class="retro-input" bind:value={cfg.tools.notes.path} />
		</div>

		<div class="sm:col-span-2">
			<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="files-roots">
				Offline File Finder Folders (comma-separated)
			</label>
			<textarea
				id="files-roots"
				rows="2"
				class="retro-input resize-y"
				value={rootsText}
				oninput={(e) => {
					rootsText = e.currentTarget.value;
					cfg.tools.files.roots = parseRoots(rootsText);
				}}
				placeholder="~/Desktop, ~/Documents, ~/Downloads, ~/Pictures, ~/Music, ~/Videos"
			></textarea>
			<p class="mt-1 text-[11px] text-text-muted">
				100% offline search roots (max depth {cfg.tools.files.max_depth}, skips hidden folders &amp; node_modules)
			</p>
		</div>
	</div>

	<!-- Power Safety Controls -->
	<div class="border-retro-border bg-secondary/45 space-y-2.5 rounded-xl border-2 p-3.5">
		<div>
			<span class="block text-xs font-bold uppercase text-text-main">Power Control Safety</span>
			<span class="text-[11px] text-text-muted">
				Shutdown &amp; sleep always require voice/text confirmation and never route through AI
			</span>
		</div>
		<div class="flex flex-wrap gap-2.5">
			<label
				class={`retro-btn-sm flex items-center gap-2 ${cfg.tools.power.enabled ? 'bg-retro-green/35' : ''}`}
			>
				<input type="checkbox" bind:checked={cfg.tools.power.enabled} />
				<span>POWER: {cfg.tools.power.enabled ? 'ON' : 'OFF'}</span>
			</label>
			<label
				class={`retro-btn-sm flex items-center gap-2 ${cfg.tools.power.dry_run ? 'bg-retro-yellow/45' : ''}`}
			>
				<input type="checkbox" bind:checked={cfg.tools.power.dry_run} />
				<span>DRY-RUN: {cfg.tools.power.dry_run ? 'ON' : 'OFF'}</span>
			</label>
		</div>
	</div>
</div>
