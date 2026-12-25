<script lang="ts" module>
	export type DrawerTab = 'general' | 'status' | 'ai' | 'voice' | 'models' | 'tools' | 'keys';
</script>

<script lang="ts">
	import { isTauriApp, quitDesktopApp } from '../lib/runtime';
	import DiagnosticsPanel from './DiagnosticsPanel.svelte';
	import SettingsPanel, { type SettingsSection } from './SettingsPanel.svelte';

	interface Props {
		activeTab: DrawerTab;
		onReplayWelcome?: () => void;
	}

	let { activeTab = $bindable<DrawerTab>('general'), onReplayWelcome }: Props = $props();
	const inDesktopApp = isTauriApp();

	let missingActiveModels = $state(0);

	const NAV_TABS: { id: DrawerTab; label: string; activeClass: string }[] = [
		{ id: 'general', label: 'SETTINGS', activeClass: 'bg-retro-purple/45' },
		{ id: 'status', label: 'STATUS', activeClass: 'bg-retro-green/45' },
		{ id: 'ai', label: 'AI & INTENT', activeClass: 'bg-retro-purple/45' },
		{ id: 'voice', label: 'VOICE', activeClass: 'bg-retro-purple/45' },
		{ id: 'models', label: 'MODELS', activeClass: 'bg-retro-purple/45' },
		{ id: 'tools', label: 'TOOLS', activeClass: 'bg-retro-purple/45' },
		{ id: 'keys', label: 'KEYS', activeClass: 'bg-retro-purple/45' },
	];

	const settingsSection = $derived<SettingsSection>(
		activeTab === 'status' ? 'general' : activeTab,
	);
</script>

<section
	aria-label="Options and Settings"
	class="border-retro-border bg-card flex min-h-0 flex-1 flex-col overflow-hidden rounded-t-xl border-2 border-b-0 shadow-[5px_5px_0_var(--shadow-color)]"
>
	<!-- Single Clean Top Row -->
	<div
		role="tablist"
		aria-label="Drawer tabs"
		class="border-retro-border bg-secondary flex shrink-0 items-center gap-1.5 overflow-x-auto border-b-2 px-3 py-2"
	>
		{#each NAV_TABS as tab}
			<button
				type="button"
				role="tab"
				aria-selected={activeTab === tab.id}
				class={`retro-btn-sm flex shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 py-1 text-[11px] ${
					activeTab === tab.id ? tab.activeClass : ''
				}`}
				onclick={() => (activeTab = tab.id)}
			>
				<span>{tab.label}</span>
				{#if tab.id === 'models' && missingActiveModels > 0}
					<span
						aria-label={`${missingActiveModels} missing model(s)`}
						class="bg-retro-red border-retro-border inline-block h-2 w-2 rounded-full border"
					></span>
				{/if}
			</button>
		{/each}

		{#if inDesktopApp}
			<button
				type="button"
				class="retro-btn-sm bg-retro-red/40 hover:bg-retro-red/55 ml-auto shrink-0 whitespace-nowrap px-2.5 py-1 text-[11px]"
				onclick={() => quitDesktopApp()}
				title="Quit Pural completely and stop background server (Ctrl+Q)"
			>
				QUIT
			</button>
		{/if}
	</div>

	<!-- Drawer Body (keep SettingsPanel mounted while on STATUS so unsaved edits persist) -->
	<div class={`min-h-0 flex-1 flex-col ${activeTab === 'status' ? 'hidden' : 'flex'}`}>
		<SettingsPanel
			section={settingsSection}
			bind:missingActiveModels
			onSelectSection={(next) => (activeTab = next)}
			{onReplayWelcome}
		/>
	</div>

	{#if activeTab === 'status'}
		<div class="min-h-0 flex-1 overflow-y-auto px-5 py-5 sm:px-7">
			<DiagnosticsPanel />
		</div>
	{/if}
</section>
