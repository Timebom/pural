<script lang="ts">
	import { isTauriApp, quitDesktopApp } from '../lib/runtime';
	import { assistantStore } from '../lib/store.svelte';
	import DiagnosticsPanel from './DiagnosticsPanel.svelte';
	import SettingsPanel from './SettingsPanel.svelte';

	interface Props {
		activeTab: 'settings' | 'status';
		onClose: () => void;
	}

	let { activeTab = $bindable('settings'), onClose }: Props = $props();
	const inDesktopApp = isTauriApp();
</script>

<section
	aria-label="Options and Settings"
	class="border-retro-border bg-card flex min-h-0 flex-1 flex-col overflow-hidden rounded-t-xl border-2 border-b-0 shadow-[5px_5px_0_var(--shadow-color)]"
>
	<!-- Compact Drawer Bar -->
	<div class="border-retro-border bg-secondary flex flex-wrap items-center justify-between gap-2 border-b-2 px-4 py-2.5">
		<div class="flex items-center gap-2">
			<button
				type="button"
				class={`retro-btn-sm ${activeTab === 'settings' ? 'bg-retro-purple/45' : ''}`}
				onclick={() => (activeTab = 'settings')}
			>
				SETTINGS
			</button>
			<button
				type="button"
				class={`retro-btn-sm ${activeTab === 'status' ? 'bg-retro-green/45' : ''}`}
				onclick={() => (activeTab = 'status')}
			>
				STATUS
			</button>
		</div>

		<div class="flex flex-wrap items-center gap-2">
			<button
				type="button"
				class={`retro-btn-sm ${assistantStore.wakeEnabled ? 'bg-retro-green/45' : ''}`}
				disabled={!assistantStore.wakeAvailable}
				onclick={() => assistantStore.toggleWake()}
				title={assistantStore.wakeAvailable
					? `Always-listening wake word ("${assistantStore.wakePhrase}")`
					: 'Wake-word mode unavailable'}
			>
				{assistantStore.wakeEnabled ? 'WAKE: ON' : 'WAKE: OFF'}
			</button>
			<button
				type="button"
				class="retro-btn-sm"
				onclick={() => assistantStore.toggleMute()}
				title={!assistantStore.hasSpeaker && assistantStore.ttsProblem
					? `Voice unavailable: ${assistantStore.ttsProblem}`
					: 'Toggle voice speech output'}
			>
				{assistantStore.muted ? 'SOUND: OFF' : 'SOUND: ON'}
			</button>
			<button
				type="button"
				class="retro-btn-sm"
				onclick={() => assistantStore.toggleTheme()}
				title="Toggle light/dark retro palette"
			>
				{assistantStore.theme === 'dark' ? 'LIGHT' : 'DARK'}
			</button>
			<button
				type="button"
				class="retro-btn-sm"
				onclick={onClose}
				title="Close options (Esc)"
			>
				BACK
			</button>
			{#if inDesktopApp}
				<button
					type="button"
					class="retro-btn-sm bg-retro-red/40 hover:bg-retro-red/55"
					onclick={() => quitDesktopApp()}
					title="Quit Pural completely and stop background server (Ctrl+Q)"
				>
					QUIT
				</button>
			{/if}
		</div>
	</div>

	<!-- Scrollable Content -->
	<div class="min-h-0 flex-1 overflow-y-auto px-5 py-5 sm:px-7">
		{#if activeTab === 'settings'}
			<SettingsPanel />
		{:else}
			<DiagnosticsPanel />
		{/if}
	</div>
</section>
