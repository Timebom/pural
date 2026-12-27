<script lang="ts">
	import RetroSelect, { type SelectOption } from '../RetroSelect.svelte';
	import type {
		AssistantSettings,
		AudioDevice,
		MoonshineModelKind,
		STTEngineKind,
		TTSEngineKind,
	} from '../../lib/types';

	interface Props {
		cfg: AssistantSettings;
		audioDevices: AudioDevice[];
		audioError: string | null;
	}

	let { cfg = $bindable(), audioDevices, audioError }: Props = $props();

	const TTS_ENGINES: { id: TTSEngineKind; label: string }[] = [
		{ id: 'piper', label: 'PIPER' },
		{ id: 'phonon', label: 'PHONON' },
		{ id: 'supertonic', label: 'SUPERTONIC' },
		{ id: 'kokoro', label: 'KOKORO' },
	];

	const STT_ENGINES: { id: STTEngineKind; label: string }[] = [
		{ id: 'whisper', label: 'WHISPER' },
		{ id: 'moonshine', label: 'MOONSHINE' },
	];

	const MOONSHINE_MODELS: MoonshineModelKind[] = [
		'tiny',
		'base',
		'tiny_streaming',
		'base_streaming',
		'small_streaming',
		'medium_streaming',
	];

	const MOONSHINE_OPTIONS: SelectOption[] = MOONSHINE_MODELS.map((m) => ({
		value: m,
		label: m,
	}));

	const PHONON_VOICES = ['everly', 'freya', 'lottie', 'russell', 'spencer', 'zoey'] as const;

	const SUPERTONIC_VOICES = ['F1', 'F2', 'F3', 'F4', 'F5', 'M1', 'M2', 'M3', 'M4', 'M5'] as const;

	const KOKORO_VOICES = ['af_heart', 'af_nova', 'af_sky', 'am_echo', 'am_puck'] as const;

	const WAKE_PHRASES: { value: string; label: string }[] = [
		{ value: 'hey_jarvis', label: 'Hey Jarvis' },
		{ value: 'alexa', label: 'Alexa' },
		{ value: 'hey_mycroft', label: 'Hey Mycroft' },
		{ value: 'hey_rhasspy', label: 'Hey Rhasspy' },
		{ value: 'timer', label: 'Timer' },
		{ value: 'weather', label: 'Weather' },
	];

	function formatWakeLabel(phrase: string): string {
		return phrase
			.split(/[_\s]+/)
			.filter(Boolean)
			.map((w) => capitalize(w))
			.join(' ');
	}

	const wakePhraseOptions = $derived.by<SelectOption[]>(() => {
		const list: SelectOption[] = WAKE_PHRASES.map((p) => ({
			value: p.value,
			label: p.label,
		}));
		const cur = cfg.wake.phrase.trim();
		if (cur && !WAKE_PHRASES.some((p) => p.value === cur)) {
			list.push({ value: cur, label: formatWakeLabel(cur) });
		}
		return list;
	});

	function capitalize(word: string): string {
		return word ? word.charAt(0).toUpperCase() + word.slice(1) : word;
	}

	function formatKokoroLabel(voiceId: string): string {
		const stripped = voiceId.replace(/^[a-z]{2}_/i, '');
		return capitalize(stripped);
	}

	const phononVoiceValue = $derived(cfg.tts.phonon.voice.trim().toLowerCase());

	const phononVoiceOptions = $derived.by<SelectOption[]>(() => {
		const list: SelectOption[] = PHONON_VOICES.map((v) => ({
			value: v,
			label: capitalize(v),
		}));
		if (phononVoiceValue && !PHONON_VOICES.includes(phononVoiceValue as (typeof PHONON_VOICES)[number])) {
			list.push({ value: phononVoiceValue, label: capitalize(phononVoiceValue) });
		}
		return list;
	});

	const supertonicVoiceOptions = $derived.by<SelectOption[]>(() => {
		const list: SelectOption[] = SUPERTONIC_VOICES.map((v) => ({
			value: v,
			label: v,
		}));
		const cur = cfg.tts.supertonic.voice.trim();
		if (cur && !SUPERTONIC_VOICES.includes(cur as (typeof SUPERTONIC_VOICES)[number])) {
			list.push({ value: cur, label: cur });
		}
		return list;
	});

	const kokoroVoiceOptions = $derived.by<SelectOption[]>(() => {
		const list: SelectOption[] = KOKORO_VOICES.map((v) => ({
			value: v,
			label: formatKokoroLabel(v),
		}));
		const cur = cfg.tts.kokoro.voice.trim();
		if (cur && !KOKORO_VOICES.includes(cur as (typeof KOKORO_VOICES)[number])) {
			list.push({ value: cur, label: formatKokoroLabel(cur) });
		}
		return list;
	});

	const inputDevices = $derived(audioDevices.filter((d) => d.inputs > 0));

	const micOptions = $derived<SelectOption[]>([
		{ value: '', label: 'System Default Microphone' },
		...inputDevices.map((dev) => ({
			value: String(dev.index),
			label: `[${dev.index}] ${dev.name}${dev.is_default_input ? ' (default)' : ''}`,
		})),
	]);
</script>

<div class="space-y-5">
	<!-- Input & Wake Word -->
	<div class="space-y-3">
		<div class="border-retro-border border-b-2 pb-2">
			<h2 class="text-base font-bold tracking-wide">Microphone &amp; Wake Word</h2>
		</div>

		<div class="grid gap-3.5 sm:grid-cols-2">
			<div class="sm:col-span-2">
				<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="mic-select">
					Microphone Input
				</label>
				<RetroSelect
					id="mic-select"
					value={cfg.audio.input_device === null ? '' : String(cfg.audio.input_device)}
					options={micOptions}
					onchange={(v) => {
						cfg.audio.input_device = v === '' ? null : Number(v);
					}}
				/>
				{#if audioError}
					<p class="mt-1 text-xs text-text-muted">{audioError}</p>
				{/if}
			</div>

			<div>
				<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="wake-phrase">
					Wake Phrase
				</label>
				<RetroSelect
					id="wake-phrase"
					value={cfg.wake.phrase.trim() || 'hey_jarvis'}
					options={wakePhraseOptions}
					onchange={(val) => {
						cfg.wake.phrase = val;
					}}
				/>
			</div>

			<div>
				<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="wake-thresh">
					Wake Threshold (0–1)
				</label>
				<input
					id="wake-thresh"
					type="number"
					min="0"
					max="1"
					step="0.05"
					class="retro-input"
					bind:value={cfg.wake.threshold}
				/>
			</div>

			<div>
				<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="cmd-silence">
					Command Silence (s)
				</label>
				<input
					id="cmd-silence"
					type="number"
					min="0.2"
					max="5"
					step="0.1"
					class="retro-input"
					bind:value={cfg.vad.command_silence}
				/>
			</div>

			<div>
				<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="ans-silence">
					Answer Silence (s)
				</label>
				<input
					id="ans-silence"
					type="number"
					min="0.2"
					max="5"
					step="0.1"
					class="retro-input"
					bind:value={cfg.vad.answer_silence}
				/>
			</div>
		</div>
	</div>

	<!-- Speech Recognition (STT) -->
	<div class="border-retro-border bg-secondary/40 space-y-3 rounded-xl border-2 p-3.5">
		<span class="block text-xs font-bold uppercase text-text-main">
			Speech Recognition (STT)
		</span>
		<div class="grid grid-cols-2 gap-2">
			{#each STT_ENGINES as eng}
				<button
					type="button"
					class={`retro-btn-sm py-2 ${cfg.stt.engine === eng.id ? 'bg-retro-blue/45' : ''}`}
					onclick={() => (cfg.stt.engine = eng.id)}
				>
					{eng.label}
				</button>
			{/each}
		</div>

		<div class="grid gap-3.5 sm:grid-cols-2">
			{#if cfg.stt.engine === 'whisper'}
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="whisper-model">
						Whisper Model
					</label>
					<input id="whisper-model" type="text" class="retro-input" bind:value={cfg.stt.model} />
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="whisper-root">
						Whisper Cache Dir
					</label>
					<input id="whisper-root" type="text" class="retro-input" bind:value={cfg.stt.download_root} />
				</div>
			{:else}
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="moonshine-model">
						Moonshine Model
					</label>
					<RetroSelect
						id="moonshine-model"
						value={cfg.stt.moonshine.model}
						options={MOONSHINE_OPTIONS}
						onchange={(val) => {
							cfg.stt.moonshine.model = val as MoonshineModelKind;
						}}
					/>
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="moonshine-root">
						Moonshine Cache Dir
					</label>
					<input id="moonshine-root" type="text" class="retro-input" bind:value={cfg.stt.moonshine.download_root} />
				</div>
			{/if}
		</div>
	</div>

	<!-- Speech Engine (TTS) -->
	<div class="border-retro-border bg-secondary/40 space-y-3 rounded-xl border-2 p-3.5">
		<span class="block text-xs font-bold uppercase text-text-main">
			Speech Engine (TTS)
		</span>
		<div class="grid grid-cols-2 gap-2 sm:grid-cols-4">
			{#each TTS_ENGINES as eng}
				<button
					type="button"
					class={`retro-btn-sm py-2 ${cfg.tts.engine === eng.id ? 'bg-retro-green/45' : ''}`}
					onclick={() => (cfg.tts.engine = eng.id)}
				>
					{eng.label}
				</button>
			{/each}
		</div>

		<div class="grid gap-3.5 sm:grid-cols-2">
			{#if cfg.tts.engine === 'piper'}
				<div class="sm:col-span-2">
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="piper-path">
						Piper Voice (.onnx)
					</label>
					<input id="piper-path" type="text" class="retro-input" bind:value={cfg.tts.path} />
				</div>
			{:else if cfg.tts.engine === 'phonon'}
				<div class="sm:col-span-2">
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="phonon-model">
						Phonon Model (blank = default HF Hub)
					</label>
					<input
						id="phonon-model"
						type="text"
						class="retro-input"
						bind:value={cfg.tts.phonon.model}
						placeholder="Blank = auto-download default Phonon 31M"
					/>
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="phonon-voice">
						Voice
					</label>
					<RetroSelect
						id="phonon-voice"
						value={phononVoiceValue}
						options={phononVoiceOptions}
						onchange={(val) => {
							cfg.tts.phonon.voice = val;
						}}
					/>
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="phonon-quant">
						Quantization
					</label>
					<input id="phonon-quant" type="text" class="retro-input" bind:value={cfg.tts.phonon.quant} />
				</div>
			{:else if cfg.tts.engine === 'supertonic'}
				<div class="sm:col-span-2">
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-dir">
						Supertonic Model Dir
					</label>
					<input id="st-dir" type="text" class="retro-input" bind:value={cfg.tts.supertonic.model_dir} />
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-voice">
						Voice (F1–F5 / M1–M5)
					</label>
					<RetroSelect
						id="st-voice"
						value={cfg.tts.supertonic.voice}
						options={supertonicVoiceOptions}
						onchange={(val) => {
							cfg.tts.supertonic.voice = val;
						}}
					/>
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-lang">
						Language
					</label>
					<input id="st-lang" type="text" class="retro-input" bind:value={cfg.tts.supertonic.lang} />
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-speed">
						Speed
					</label>
					<input
						id="st-speed"
						type="number"
						min="0.5"
						max="2"
						step="0.05"
						class="retro-input"
						bind:value={cfg.tts.supertonic.speed}
					/>
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="st-steps">
						Steps (higher = cleaner)
					</label>
					<input
						id="st-steps"
						type="number"
						min="1"
						max="50"
						step="1"
						class="retro-input"
						bind:value={cfg.tts.supertonic.steps}
					/>
				</div>
			{:else if cfg.tts.engine === 'kokoro'}
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-model">
						Kokoro Model (.onnx)
					</label>
					<input id="kokoro-model" type="text" class="retro-input" bind:value={cfg.tts.kokoro.model} />
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-voices">
						Kokoro Voices (.bin)
					</label>
					<input id="kokoro-voices" type="text" class="retro-input" bind:value={cfg.tts.kokoro.voices} />
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-voice">
						Voice
					</label>
					<RetroSelect
						id="kokoro-voice"
						value={cfg.tts.kokoro.voice}
						options={kokoroVoiceOptions}
						onchange={(val) => {
							cfg.tts.kokoro.voice = val;
						}}
					/>
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-lang">
						Language (en-us / en-gb)
					</label>
					<input id="kokoro-lang" type="text" class="retro-input" bind:value={cfg.tts.kokoro.lang} />
				</div>
				<div>
					<label class="mb-1 block text-xs font-bold uppercase text-text-sub" for="kokoro-speed">
						Speed
					</label>
					<input
						id="kokoro-speed"
						type="number"
						min="0.5"
						max="2"
						step="0.05"
						class="retro-input"
						bind:value={cfg.tts.kokoro.speed}
					/>
				</div>
			{/if}
		</div>
	</div>
</div>
