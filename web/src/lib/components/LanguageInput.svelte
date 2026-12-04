<!--
	A language picker: a text input with suggestions (BCP 47 tags with English names). Any
	well-formed tag can be typed; `allowAuto` adds "auto" (detect the book's language).
-->
<script lang="ts">
	import { LANGUAGE_OPTIONS, languageName } from '#lib/languages.ts';

	interface Props {
		id: string;
		value: string;
		allowAuto?: boolean;
		describedby?: string;
		invalid?: boolean;
		disabled?: boolean;
		onchange?: (value: string) => void;
	}

	let {
		id,
		value = $bindable(),
		allowAuto = false,
		describedby,
		invalid = false,
		disabled = false,
		onchange
	}: Props = $props();

	const listId = $derived(`${id}-options`);
	const name = $derived(value === 'auto' ? 'Detect from the book' : value ? languageName(value) : '');
</script>

<div class="language-input">
	<input
		{id}
		class="input"
		list={listId}
		bind:value
		autocomplete="off"
		spellcheck="false"
		placeholder={allowAuto ? 'auto' : 'e.g. pt-BR'}
		aria-describedby={describedby}
		aria-invalid={invalid}
		{disabled}
		oninput={() => onchange?.(value)}
	/>
	{#if name && name !== value}<span class="language-name" aria-hidden="true">{name}</span>{/if}
	<datalist id={listId}>
		{#if allowAuto}<option value="auto">Detect from the book</option>{/if}
		{#each LANGUAGE_OPTIONS as option (option.tag)}
			<option value={option.tag}>{option.name}</option>
		{/each}
	</datalist>
</div>

<style>
	.language-input {
		position: relative;
	}

	.language-name {
		position: absolute;
		right: 0.7rem;
		top: 50%;
		transform: translateY(-50%);
		color: var(--ink-faint);
		font-size: var(--step--1);
		pointer-events: none;
		max-width: 55%;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
</style>
