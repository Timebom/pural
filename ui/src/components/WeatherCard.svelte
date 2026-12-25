<script lang="ts">
	import { assistantStore } from '../lib/store.svelte';
	import type { WeatherCardData } from '../lib/types';

	interface Props {
		card: WeatherCardData;
		spokenText?: string;
	}

	let { card, spokenText = '' }: Props = $props();

	const isDarkTheme = $derived(assistantStore.theme === 'dark');
	const hasTemp = $derived(card.temperature !== null);
	const hasHiLo = $derived(card.high !== null && card.low !== null);
	const isNight = $derived(card.scene === 'clear_night' || card.scene === 'partly_cloudy_night');
	const hasSun = $derived(card.scene === 'clear_day' || card.scene === 'partly_cloudy_day');
	const hasClouds = $derived(
		card.scene === 'partly_cloudy_day' ||
			card.scene === 'partly_cloudy_night' ||
			card.scene === 'cloudy' ||
			card.scene === 'rain' ||
			card.scene === 'thunderstorm' ||
			card.scene === 'snow',
	);
	const isDarkCloud = $derived(card.scene === 'rain' || card.scene === 'thunderstorm');
	const isRain = $derived(card.scene === 'rain' || card.scene === 'thunderstorm');
	const isStorm = $derived(card.scene === 'thunderstorm');
	const isSnow = $derived(card.scene === 'snow');
	const isFog = $derived(card.scene === 'fog');

	interface ScenePalette {
		s1: string;
		s2: string;
		s3: string;
		s4: string;
		h1: string;
		h2: string;
		cTop: string;
		cMid: string;
		cBot: string;
		lightInk: boolean;
	}

	// Theme-aware retro pastel/16-bit palettes tailored to Pural's warm cream (light) & slate (dark) UI.
	const palette = $derived.by<ScenePalette>(() => {
		if (!isDarkTheme) {
			switch (card.scene) {
				case 'clear_day':
					return {
						s1: '#8fa5d4', s2: '#aec2e6', s3: '#d2e0f0', s4: '#f5e6c4',
						h1: '#9dc4a1', h2: '#7ca882',
						cTop: '#fefdfb', cMid: '#f7f0e1', cBot: '#dfd6c5',
						lightInk: false,
					};
				case 'partly_cloudy_day':
					return {
						s1: '#96acd6', s2: '#b8c9e6', s3: '#d8e1ed', s4: '#f3ebd8',
						h1: '#9dc4a1', h2: '#80a886',
						cTop: '#fefdfb', cMid: '#f3ece0', cBot: '#d9d0c1',
						lightInk: false,
					};
				case 'cloudy':
					return {
						s1: '#aebbd1', s2: '#c5cfdf', s3: '#dce0e6', s4: '#eee7d8',
						h1: '#9bb39f', h2: '#7e9984',
						cTop: '#fefdfb', cMid: '#ebe4d6', cBot: '#cfc7b8',
						lightInk: false,
					};
				case 'fog':
					return {
						s1: '#bcc7c9', s2: '#d0d8d6', s3: '#e3e4dc', s4: '#f2ecdf',
						h1: '#a2b2aa', h2: '#899a92',
						cTop: '#fefdfb', cMid: '#ece8de', cBot: '#d4cfc5',
						lightInk: false,
					};
				case 'snow':
					return {
						s1: '#9fb6d4', s2: '#bdd0e6', s3: '#dce6f2', s4: '#f4f2eb',
						h1: '#e6edf5', h2: '#c8d6e6',
						cTop: '#ffffff', cMid: '#eef3f8', cBot: '#d2dde8',
						lightInk: false,
					};
				case 'rain':
					return {
						s1: '#6e84a8', s2: '#859bba', s3: '#a1b2cc', s4: '#c7cfd9',
						h1: '#6d877a', h2: '#556e62',
						cTop: '#dce3ed', cMid: '#b8c4d4', cBot: '#94a3b8',
						lightInk: true,
					};
				case 'thunderstorm':
					return {
						s1: '#49466e', s2: '#5e5885', s3: '#776d99', s4: '#9687ab',
						h1: '#484561', h2: '#36334a',
						cTop: '#7f7a9c', cMid: '#635e80', cBot: '#4c4766',
						lightInk: true,
					};
				case 'clear_night':
				case 'partly_cloudy_night':
					return {
						s1: '#3c3e66', s2: '#4f507d', s3: '#686596', s4: '#8b7fa8',
						h1: '#444663', h2: '#32344d',
						cTop: '#c4bdd9', cMid: '#9e97ba', cBot: '#7c7699',
						lightInk: true,
					};
			}
		}

		// Dark mode: rich cozy 16-bit retro hues harmonized with #2b2d31 / #35383d / #e8e2d5
		switch (card.scene) {
			case 'clear_day':
				return {
					s1: '#446aa3', s2: '#5d84bd', s3: '#7fa1d1', s4: '#b8a98a',
					h1: '#5a8262', h2: '#426349',
					cTop: '#f5efe2', cMid: '#e3dac8', cBot: '#c4bba8',
					lightInk: true,
				};
			case 'partly_cloudy_day':
				return {
					s1: '#4a6894', s2: '#627fa8', s3: '#8198ba', s4: '#aba79a',
					h1: '#56785e', h2: '#3f5c46',
					cTop: '#f2ece0', cMid: '#ded6c5', cBot: '#bfb6a4',
					lightInk: true,
				};
			case 'cloudy':
				return {
					s1: '#4b566b', s2: '#5e6b82', s3: '#758299', s4: '#8f98a6',
					h1: '#4b5c58', h2: '#394744',
					cTop: '#e8e2d5', cMid: '#cfc9bc', cBot: '#afa99d',
					lightInk: true,
				};
			case 'fog':
				return {
					s1: '#566266', s2: '#6b777a', s3: '#838e90', s4: '#9ca3a1',
					h1: '#4e5957', h2: '#3c4544',
					cTop: '#e8e4da', cMid: '#cfcbc0', cBot: '#b3afa4',
					lightInk: true,
				};
			case 'snow':
				return {
					s1: '#4a6180', s2: '#627b9c', s3: '#829bb8', s4: '#a9bed4',
					h1: '#b8cadb', h2: '#95adc4',
					cTop: '#f7f9fc', cMid: '#dfe8f2', cBot: '#bdcde0',
					lightInk: true,
				};
			case 'rain':
				return {
					s1: '#354561', s2: '#445778', s3: '#566c91', s4: '#6e82a3',
					h1: '#32424d', h2: '#25323b',
					cTop: '#96a5ba', cMid: '#76869e', cBot: '#5b6a82',
					lightInk: true,
				};
			case 'thunderstorm':
				return {
					s1: '#2d2b47', s2: '#3d395e', s3: '#514a78', s4: '#685e91',
					h1: '#2a283d', h2: '#1f1d2e',
					cTop: '#767094', cMid: '#5a5478', cBot: '#433e5c',
					lightInk: true,
				};
			case 'clear_night':
			case 'partly_cloudy_night':
				return {
					s1: '#282b4a', s2: '#373a61', s3: '#4a4c7a', s4: '#645f91',
					h1: '#30344f', h2: '#23263b',
					cTop: '#b5afd1', cMid: '#8f89ad', cBot: '#6e698c',
					lightInk: true,
				};
		}
	});

	const shortCondition = $derived(
		card.condition
			.replace(/\bskies\b/i, '')
			.trim()
			.replace(/^./, (c) => c.toUpperCase()),
	);
</script>

<article
	aria-label={spokenText || `Weather in ${card.location}`}
	class="border-retro-border relative w-full max-w-[430px] min-h-[168px] overflow-hidden rounded-2xl border-2 shadow-[4px_4px_0_var(--shadow-color)] select-none"
>
	<!-- Animated 8-bit Pixel-Art Weather Background -->
	<svg
		class="pointer-events-none absolute inset-0 h-full w-full"
		viewBox="0 0 80 34"
		preserveAspectRatio="xMidYMid slice"
		shape-rendering="crispEdges"
		aria-hidden="true"
	>
		<!-- Retro banded pixel sky -->
		<rect x="0" y="0" width="80" height="9" fill={palette.s1} />
		<rect x="0" y="9" width="80" height="8" fill={palette.s2} />
		<rect x="0" y="17" width="80" height="8" fill={palette.s3} />
		<rect x="0" y="25" width="80" height="9" fill={palette.s4} />

		<!-- Subtle 8-bit dither pixels along sky band transitions -->
		<g fill={palette.s2} opacity="0.6">
			<rect x="6" y="8" width="2" height="1" />
			<rect x="18" y="8" width="2" height="1" />
			<rect x="34" y="8" width="2" height="1" />
			<rect x="50" y="8" width="2" height="1" />
			<rect x="68" y="8" width="2" height="1" />
		</g>
		<g fill={palette.s3} opacity="0.55">
			<rect x="10" y="16" width="2" height="1" />
			<rect x="26" y="16" width="2" height="1" />
			<rect x="44" y="16" width="2" height="1" />
			<rect x="62" y="16" width="2" height="1" />
		</g>

		<!-- Thunderstorm sky flash -->
		{#if isStorm}
			<rect class="px-flash" x="0" y="0" width="80" height="34" fill="#fff5ba" />
		{/if}

		<!-- Pixel Stars & Crescent Moon (Night scenes — unobstructed in right sky!) -->
		{#if isNight}
			<g class="px-twinkle-a" fill="#f7f0e1">
				<rect x="36" y="4" width="1" height="1" />
				<rect x="47" y="7" width="1" height="1" />
				<rect x="53" y="3" width="1" height="1" />
				<rect x="74" y="5" width="1" height="1" />
				<rect x="42" y="12" width="1" height="1" />
			</g>
			<g class="px-twinkle-b" fill="#f5df8e">
				<rect x="40" y="8" width="1" height="1" />
				<rect x="56" y="11" width="1" height="1" />
				<rect x="75" y="13" width="1" height="1" />
				<rect x="31" y="6" width="1" height="1" />
			</g>
			<!-- Crisp Pixel Crescent Moon -->
			<g transform="translate(61, 3)">
				<rect x="3" y="0" width="5" height="1" fill="#f7e39c" />
				<rect x="2" y="1" width="4" height="1" fill="#f7e39c" />
				<rect x="1" y="2" width="3" height="1" fill="#fff1bd" />
				<rect x="0" y="3" width="3" height="3" fill="#fff1bd" />
				<rect x="1" y="6" width="3" height="1" fill="#f7e39c" />
				<rect x="2" y="7" width="4" height="1" fill="#f7e39c" />
				<rect x="3" y="8" width="5" height="1" fill="#e8cd74" />
			</g>
		{/if}

		<!-- Pixel Sun with alternating stepped rays (Clear & Partly Cloudy Day) -->
		{#if hasSun}
			<g transform="translate(61, 4)">
				<g class="px-sun-rays" fill="#ffe685">
					<rect x="3" y="-2" width="2" height="1" />
					<rect x="3" y="9" width="2" height="1" />
					<rect x="-2" y="3" width="1" height="2" />
					<rect x="9" y="3" width="1" height="2" />
					<rect x="-1" y="-1" width="1" height="1" />
					<rect x="8" y="-1" width="1" height="1" />
					<rect x="-1" y="8" width="1" height="1" />
					<rect x="8" y="8" width="1" height="1" />
				</g>
				<rect x="2" y="0" width="4" height="8" fill="#f0b841" />
				<rect x="0" y="2" width="8" height="4" fill="#f0b841" />
				<rect x="1" y="1" width="6" height="6" fill="#ffd966" />
				<rect x="2" y="2" width="4" height="4" fill="#fff2b2" />
			</g>
		{/if}

		<!-- Pixel Rolling Hills along bottom -->
		<g fill={palette.h1}>
			<rect x="0" y="28" width="22" height="6" />
			<rect x="4" y="27" width="14" height="1" />
			<rect x="22" y="29" width="20" height="5" />
			<rect x="40" y="27" width="24" height="7" />
			<rect x="45" y="26" width="14" height="1" />
			<rect x="62" y="28" width="18" height="6" />
		</g>
		<g fill={palette.h2}>
			<rect x="0" y="31" width="80" height="3" />
			<rect x="12" y="30" width="18" height="1" />
			<rect x="48" y="30" width="22" height="1" />
		</g>

		<!-- Drifting Pixel Clouds (positioned cleanly in the right/mid sky) -->
		{#if hasClouds || card.scene === 'clear_day'}
			<g class="px-cloud-slow" opacity={card.scene === 'clear_day' ? 0.85 : 0.98}>
				<g transform="translate(46, 9)">
					<rect x="3" y="0" width="7" height="2" fill={palette.cTop} />
					<rect x="1" y="2" width="12" height="2" fill={palette.cMid} />
					<rect x="0" y="4" width="15" height="2" fill={palette.cBot} />
				</g>
			</g>
		{/if}
		{#if hasClouds}
			<g class="px-cloud-fast" opacity="0.98">
				<g transform="translate(62, 14)">
					<rect x="2" y="0" width="6" height="2" fill={palette.cTop} />
					<rect x="0" y="2" width="11" height="2" fill={palette.cMid} />
					<rect x="1" y="4" width="9" height="1" fill={palette.cBot} />
				</g>
			</g>
		{/if}
		{#if card.scene === 'cloudy' || isRain}
			<g class="px-cloud-mid" opacity="0.92">
				<g transform="translate(36, 4)">
					<rect x="2" y="0" width="8" height="2" fill={palette.cTop} />
					<rect x="0" y="2" width="13" height="2" fill={palette.cMid} />
					<rect x="1" y="4" width="11" height="1" fill={palette.cBot} />
				</g>
			</g>
		{/if}

		<!-- Animated Pixel Rain Streaks -->
		{#if isRain}
			<g class="px-rain-a" fill={isDarkCloud ? '#b8d8ff' : '#9bc2f0'}>
				<rect x="38" y="10" width="1" height="3" />
				<rect x="46" y="14" width="1" height="3" />
				<rect x="54" y="11" width="1" height="3" />
				<rect x="62" y="16" width="1" height="3" />
				<rect x="70" y="12" width="1" height="3" />
				<rect x="75" y="18" width="1" height="3" />
				<rect x="43" y="20" width="1" height="3" />
				<rect x="58" y="22" width="1" height="3" />
			</g>
			<g class="px-rain-b" fill="#e0f0ff">
				<rect x="34" y="16" width="1" height="3" />
				<rect x="50" y="18" width="1" height="3" />
				<rect x="66" y="14" width="1" height="3" />
				<rect x="73" y="21" width="1" height="3" />
				<rect x="45" y="24" width="1" height="3" />
				<rect x="60" y="11" width="1" height="3" />
			</g>
		{/if}

		<!-- Pixel Lightning Bolt -->
		{#if isStorm}
			<g class="px-bolt" fill="#ffe869">
				<rect x="57" y="13" width="2" height="2" />
				<rect x="56" y="15" width="2" height="2" />
				<rect x="55" y="17" width="4" height="2" />
				<rect x="57" y="19" width="2" height="2" />
				<rect x="56" y="21" width="2" height="2" />
				<rect x="55" y="23" width="1" height="2" />
			</g>
		{/if}

		<!-- Animated Pixel Snowflakes -->
		{#if isSnow}
			<g class="px-snow-a" fill="#ffffff">
				<rect x="38" y="8" width="1" height="1" />
				<rect x="47" y="13" width="1" height="1" />
				<rect x="56" y="9" width="1" height="1" />
				<rect x="65" y="15" width="1" height="1" />
				<rect x="73" y="11" width="1" height="1" />
				<rect x="43" y="20" width="1" height="1" />
				<rect x="61" y="22" width="1" height="1" />
				<rect x="70" y="19" width="1" height="1" />
			</g>
			<g class="px-snow-b" fill="#eef5fc">
				<rect x="35" y="14" width="1" height="1" />
				<rect x="51" y="18" width="1" height="1" />
				<rect x="59" y="12" width="1" height="1" />
				<rect x="68" y="21" width="1" height="1" />
				<rect x="76" y="16" width="1" height="1" />
			</g>
		{/if}

		<!-- Layered Drifting Pixel Fog Bands -->
		{#if isFog}
			<g class="px-fog-a" fill="#fefdfb" opacity="0.55">
				<rect x="30" y="11" width="24" height="2" />
				<rect x="44" y="18" width="30" height="2" />
				<rect x="24" y="24" width="28" height="2" />
			</g>
			<g class="px-fog-b" fill="#efe6d4" opacity="0.5">
				<rect x="50" y="14" width="26" height="2" />
				<rect x="34" y="21" width="32" height="2" />
			</g>
		{/if}
	</svg>

	<!-- Foreground Layout (matches reference sketch with crisp, larger typography) -->
	<div
		class={`relative z-10 flex min-h-[168px] flex-col justify-between px-5 py-4 ${
			palette.lightInk ? 'ink-light text-[#f7f0e1]' : 'ink-dark text-[#242629]'
		}`}
	>
		<!-- Top Row: Big Temperature + subtle inline condition label (leaves right sky open for pixel art) -->
		<div class="flex flex-wrap items-baseline gap-2.5">
			{#if hasTemp}
				<div class="text-4xl font-bold leading-none tracking-tight sm:text-5xl">
					{card.temperature}°
				</div>
			{:else if hasHiLo}
				<div class="text-3xl font-bold leading-none tracking-tight sm:text-4xl">
					↑{card.high}° / ↓{card.low}°
				</div>
			{:else}
				<div class="text-2xl font-bold leading-none">{shortCondition}</div>
			{/if}

			<span
				class={`rounded-md border px-2 py-0.5 text-[11px] font-bold uppercase tracking-wider ${
					palette.lightInk
						? 'border-[#f7f0e1]/40 bg-black/25 text-[#f7f0e1]'
						: 'border-[#2a2a2a]/25 bg-[#f7f0e1]/65 text-[#2a2a2a]'
				}`}
			>
				{card.day === 'tomorrow' ? `Tomorrow · ${shortCondition}` : shortCondition}
			</span>
		</div>

		<!-- Middle Row: High / Low -->
		<div class="mt-3 text-base font-bold tracking-wide sm:text-lg">
			{#if hasTemp && hasHiLo}
				<span>↑{card.high}° / ↓{card.low}°</span>
			{:else if card.day === 'tomorrow'}
				<span>Tomorrow's forecast</span>
			{/if}
		</div>

		<!-- Bottom Row: Feels like (left) + City Name (right) -->
		<div class="mt-2 flex items-end justify-between gap-3">
			<div class="text-base font-bold sm:text-lg">
				{#if card.feels_like !== null}
					Feels like {card.feels_like}°
				{:else}
					{shortCondition}
				{/if}
			</div>

			<div class="text-right text-xl font-bold leading-none tracking-wide sm:text-2xl">
				{card.location}
			</div>
		</div>
	</div>
</article>

<style>
	.ink-light {
		text-shadow: 2px 2px 0 rgba(20, 22, 30, 0.72);
	}

	.ink-dark {
		text-shadow: 1px 1px 0 rgba(247, 240, 225, 0.85);
	}

	@keyframes px-sun-rays {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.45;
		}
	}

	@keyframes px-twinkle {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.2;
		}
	}

	@keyframes px-cloud-drift {
		0%,
		100% {
			transform: translateX(0px);
		}
		50% {
			transform: translateX(-6px);
		}
	}

	@keyframes px-rain-fall {
		0% {
			transform: translate(0px, -6px);
			opacity: 0.9;
		}
		100% {
			transform: translate(-3px, 12px);
			opacity: 0.25;
		}
	}

	@keyframes px-snow-fall {
		0% {
			transform: translate(0px, -4px);
			opacity: 0.95;
		}
		50% {
			transform: translate(-2px, 5px);
			opacity: 0.85;
		}
		100% {
			transform: translate(1px, 12px);
			opacity: 0.2;
		}
	}

	@keyframes px-lightning {
		0%,
		78%,
		84%,
		90%,
		100% {
			opacity: 0;
		}
		80%,
		87% {
			opacity: 1;
		}
	}

	@keyframes px-sky-flash {
		0%,
		78%,
		84%,
		90%,
		100% {
			opacity: 0;
		}
		80%,
		87% {
			opacity: 0.28;
		}
	}

	@keyframes px-fog-drift {
		0%,
		100% {
			transform: translateX(0px);
		}
		50% {
			transform: translateX(-8px);
		}
	}

	.px-sun-rays {
		animation: px-sun-rays 1.8s steps(2, end) infinite;
	}
	.px-twinkle-a {
		animation: px-twinkle 2.2s steps(2, end) infinite;
	}
	.px-twinkle-b {
		animation: px-twinkle 2.8s steps(2, end) 0.9s infinite;
	}
	.px-cloud-slow {
		animation: px-cloud-drift 9s steps(6, end) infinite;
	}
	.px-cloud-mid {
		animation: px-cloud-drift 7s steps(6, end) 1.5s infinite;
	}
	.px-cloud-fast {
		animation: px-cloud-drift 5.5s steps(6, end) 0.5s infinite;
	}
	.px-rain-a {
		animation: px-rain-fall 0.85s steps(5, end) infinite;
	}
	.px-rain-b {
		animation: px-rain-fall 0.85s steps(5, end) 0.42s infinite;
	}
	.px-snow-a {
		animation: px-snow-fall 3.2s steps(8, end) infinite;
	}
	.px-snow-b {
		animation: px-snow-fall 3.6s steps(8, end) 1.6s infinite;
	}
	.px-bolt {
		animation: px-lightning 4.2s steps(2, end) infinite;
	}
	.px-flash {
		animation: px-sky-flash 4.2s steps(2, end) infinite;
	}
	.px-fog-a {
		animation: px-fog-drift 8s steps(6, end) infinite;
	}
	.px-fog-b {
		animation: px-fog-drift 10s steps(6, end) 2s infinite;
	}
</style>
