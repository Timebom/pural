<script lang="ts">
	import type { AssistantSettings } from '../../lib/types';

	interface Props {
		cfg: AssistantSettings;
		configPath: string;
		defaultToggleShortcut: string;
		recordingShortcut: boolean;
		onToggleRecord: () => void;
		onResetDefault: () => void;
	}

	let {
		cfg = $bindable(),
		configPath,
		defaultToggleShortcut,
		recordingShortcut,
		onToggleRecord,
		onResetDefault,
	}: Props = $props();
</script>

<div class="space-y-5">
	<div class="border-retro-border border-b-2 pb-2.5">
		<h2 class="text-base font-bold tracking-wide">Keybindings &amp; System</h2>
		<p class="text-[11px] text-text-muted">
			Unified desktop hotkey across Linux, macOS &amp; Windows
		</p>
	</div>

	<!-- Desktop Toggle Hotkey -->
	<div class="border-retro-border bg-secondary/50 space-y-2.5 rounded-xl border-2 p-3.5">
		<div>
			<label class="block text-xs font-bold uppercase text-text-main" for="shortcut-toggle">
				Desktop Toggle Hotkey (Show / Hide Pural)
			</label>
			<span class="text-xs text-text-muted">
				Default: {defaultToggleShortcut} · Leave blank to disable
			</span>
		</div>
		<div class="flex flex-wrap gap-2">
			<input
				id="shortcut-toggle"
				type="text"
				class="retro-input min-w-[180px] flex-1"
				bind:value={cfg.shortcuts.toggle_window}
				placeholder={defaultToggleShortcut}
			/>
			<button
				type="button"
				class={`retro-btn-sm shrink-0 ${recordingShortcut ? 'bg-retro-red/45' : 'bg-retro-purple/40'}`}
				onclick={onToggleRecord}
			>
				{recordingShortcut ? 'PRESS KEYS...' : 'RECORD'}
			</button>
			<button
				type="button"
				class="retro-btn-sm shrink-0"
				onclick={onResetDefault}
			>
				DEFAULT
			</button>
		</div>
	</div>

	<!-- Built-in UI Shortcuts -->
	<div class="border-retro-border bg-secondary/35 space-y-2 rounded-xl border-2 p-3.5">
		<span class="block text-xs font-bold uppercase text-text-main">Built-in Shortcuts</span>
		<div class="space-y-1.5 text-xs">
			<div class="flex items-center justify-between gap-2">
				<span class="text-text-sub">Focus command bar</span>
				<span class="retro-badge bg-card text-[11px]">/</span>
			</div>
			<div class="flex items-center justify-between gap-2">
				<span class="text-text-sub">Close drawer / stop speaking</span>
				<span class="retro-badge bg-card text-[11px]">Esc</span>
			</div>
			<div class="flex items-center justify-between gap-2">
				<span class="text-text-sub">Quit desktop app &amp; backend</span>
				<span class="retro-badge bg-card text-[11px]">Ctrl + Q</span>
			</div>
		</div>
	</div>

	<!-- Config File Path -->
	{#if configPath}
		<div class="border-retro-border/60 bg-secondary/25 rounded-lg border px-3 py-2.5 text-xs">
			<span class="block text-[10px] font-bold uppercase text-text-sub">Config File</span>
			<span class="mt-0.5 block break-all text-text-muted">{configPath}</span>
		</div>
	{/if}
</div>
