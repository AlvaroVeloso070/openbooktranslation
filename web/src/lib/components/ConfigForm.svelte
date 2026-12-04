<!--
	The Configure form: languages, engine (with an on-demand health check and its setup hint),
	model, effort, preset, chunking, style prompt, output format and the glossary. Saves
	pipeline.yaml and the glossary; server validation errors appear next to their fields.
-->
<script lang="ts">
	import { ApiError, api } from '#lib/api/client.ts';
	import type { EngineOut, GlossaryEntry, PipelineConfig, PresetOut, ProjectOut } from '#lib/api/types.ts';
	import {
		applyPreset,
		cleanGlossary,
		clone,
		fieldId,
		glossaryPath,
		isFormField,
		mapFieldErrors,
		matchingPreset,
		sameData
	} from '#lib/configForm.ts';
	import { languageName } from '#lib/languages.ts';
	import { app } from '#lib/stores/app.svelte.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';
	import { onMount } from 'svelte';
	import Button from './Button.svelte';
	import CodeText from './CodeText.svelte';
	import Field from './Field.svelte';
	import GlossaryEditor from './GlossaryEditor.svelte';
	import LanguageInput from './LanguageInput.svelte';
	import Spinner from './Spinner.svelte';

	interface Props {
		project: ProjectOut;
		/** True while the form has unsaved changes. */
		dirty?: boolean;
		onsaved?: () => void;
	}

	let { project, dirty = $bindable(false), onsaved }: Props = $props();

	const CLAUDE_MODELS = ['claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5'];
	/** Model suggestions per engine id; `default`/`auto` keep the vendor tool's own default. */
	const MODEL_SUGGESTIONS: Record<string, string[]> = {
		'codex-cli': ['default'],
		'gemini-cli': ['auto', 'pro', 'flash', 'flash-lite'],
		ollama: []
	};
	/** What the engine's health check costs, by engine id. */
	const CHECK_NOTES: Record<string, string> = {
		'claude-subscription': 'Sends one tiny request with your plan.',
		'gemini-cli': 'Sends one tiny request.'
	};
	const EFFORTS = [
		{ value: 'low', label: 'Low (faster, cheaper)' },
		{ value: 'medium', label: 'Medium' },
		{ value: 'high', label: 'High (slower, more careful)' }
	] as const;

	let config = $state<PipelineConfig | null>(null);
	let saved = $state<PipelineConfig | null>(null);
	let glossary = $state<GlossaryEntry[]>([]);
	let savedGlossary = $state<GlossaryEntry[]>([]);
	let presets = $state<PresetOut[]>([]);
	let presetChoice = $state('');
	let errors = $state<Record<string, string>>({});
	let otherErrors = $state<string[]>([]);
	let saving = $state(false);
	let loadError = $state<string | null>(null);

	const engines = $derived<EngineOut[]>(app.engines);
	const selectedEngine = $derived(engines.find((e) => e.id === config?.engine.id));
	const supportsEffort = $derived(selectedEngine?.capabilities.supports_effort ?? true);
	const modelSuggestions = $derived(MODEL_SUGGESTIONS[config?.engine.id ?? ''] ?? CLAUDE_MODELS);
	const activePreset = $derived(config ? matchingPreset(config, presets, project.output_formats) : null);

	$effect(() => {
		dirty =
			!!config && !!saved && (!sameData(config, saved) || !sameData(cleanGlossary(glossary), savedGlossary));
	});

	export async function load() {
		try {
			const [pipeline, glossaryDoc, presetList] = await Promise.all([
				api.pipeline(project.slug, { toast: false }),
				api.glossary(project.slug, { toast: false }),
				api.presets({ toast: false })
			]);
			config = clone(pipeline);
			saved = clone(pipeline);
			glossary = clone(glossaryDoc.entries);
			savedGlossary = cleanGlossary(glossaryDoc.entries);
			presets = presetList;
			presetChoice =
				matchingPreset(pipeline, presetList, project.output_formats) ?? presetList[0]?.name ?? '';
			loadError = null;
		} catch (error) {
			loadError = error instanceof Error ? error.message : String(error);
		}
	}

	onMount(() => {
		void load();
		if (app.engines.length === 0) void app.load();
	});

	export function applySelectedPreset() {
		const preset = presets.find((p) => p.name === presetChoice);
		if (!config || !preset) return;
		config = applyPreset(config, preset, project.output_formats);
		toasts.info(`Applied the “${preset.name}” preset. Save to keep it.`);
	}

	export function reset() {
		if (!saved) return;
		config = clone(saved);
		glossary = clone(savedGlossary);
		errors = {};
		otherErrors = [];
	}

	function knownPath(path: string): boolean {
		return isFormField(path) || path.startsWith('glossary.');
	}

	export async function save(): Promise<boolean> {
		if (!config) return false;
		saving = true;
		errors = {};
		otherErrors = [];
		const entries = cleanGlossary(glossary);
		try {
			const stored = await api.savePipeline(project.slug, config, { toast: false });
			saved = clone(stored);
			config = clone(stored);
		} catch (error) {
			showErrors(error, '');
			saving = false;
			return false;
		}
		try {
			const stored = await api.saveGlossary(project.slug, entries, { toast: false });
			savedGlossary = cleanGlossary(stored.entries);
			glossary = clone(stored.entries);
		} catch (error) {
			showErrors(error, 'glossary');
			saving = false;
			return false;
		}
		saving = false;
		toasts.success('Settings saved.');
		onsaved?.();
		return true;
	}

	function showErrors(error: unknown, scope: '' | 'glossary') {
		if (error instanceof ApiError && error.fields.length > 0) {
			const fields =
				scope === 'glossary'
					? error.fields.map((f) => ({ ...f, path: glossaryPath(f.path) ?? f.path }))
					: error.fields;
			const mapped = mapFieldErrors(fields, knownPath);
			errors = mapped.byField;
			otherErrors = mapped.other;
			toasts.error('Some settings need fixing before they can be saved.');
			const first = Object.keys(mapped.byField)[0];
			if (first) {
				const id = first.startsWith('glossary.')
					? first.replace(/^glossary\.(\d+)\.(\w+)$/, 'glossary-$1-$2')
					: fieldId(first);
				document.getElementById(id)?.focus();
			}
		} else if (error instanceof ApiError) {
			toasts.error(error.message, error.hint ?? undefined);
		} else {
			toasts.error(String(error));
		}
	}

	const err = (path: string) => errors[path] ?? null;
	const health = $derived(config ? app.engineHealth[config.engine.id] : undefined);
	const HEALTH_TEXT: Record<string, string> = {
		ok: 'Ready to translate.',
		not_installed: 'Not installed.',
		auth_required: 'Signed out.',
		error: 'Not available right now.'
	};
</script>

{#if loadError}
	<p class="field-error">Could not load the settings: {loadError}</p>
{:else if !config}
	<p class="muted">Loading the settings…</p>
{:else}
	<form
		class="config"
		onsubmit={(event) => {
			event.preventDefault();
			void save();
		}}
		novalidate
	>
		<section class="panel group" aria-labelledby="cfg-languages">
			<h2 id="cfg-languages">Languages</h2>
			<div class="grid-2">
				<Field
					id={fieldId('source_language')}
					label="Original language"
					hint={project.book_language
						? `The book says ${languageName(project.book_language)} (${project.book_language}).`
						: 'Leave “auto” to let the engine detect it.'}
					error={err('source_language')}
				>
					{#snippet children({ id, describedby, invalid })}
						<LanguageInput {id} bind:value={config!.source_language} allowAuto {describedby} {invalid} />
					{/snippet}
				</Field>
				<Field id={fieldId('target_language')} label="Translate into" error={err('target_language')}>
					{#snippet children({ id, describedby, invalid })}
						<LanguageInput {id} bind:value={config!.target_language} {describedby} {invalid} />
					{/snippet}
				</Field>
			</div>
		</section>

		<section class="panel group" aria-labelledby="cfg-engine">
			<h2 id="cfg-engine">Engine</h2>
			<fieldset class="engines" aria-describedby="engine-note">
				<legend class="visually-hidden">Engine</legend>
				{#each engines as engine (engine.id)}
					{@const result = app.engineHealth[engine.id]}
					<label class="engine" class:selected={config.engine.id === engine.id}>
						<input
							type="radio"
							name="engine"
							value={engine.id}
							bind:group={config.engine.id}
							id={config.engine.id === engine.id ? fieldId('engine.id') : undefined}
						/>
						<span class="engine-name">{engine.display_name}</span>
						<span class="engine-kind muted">
							{engine.subscription_based
								? 'Uses your subscription'
								: engine.id === 'fake'
									? 'For testing'
									: engine.id === 'ollama'
										? 'Runs on your computer'
										: 'Pay per use'}
						</span>
						{#if result}
							<span class="engine-health health-{result.status}">{HEALTH_TEXT[result.status]}</span>
						{/if}
					</label>
				{/each}
			</fieldset>
			{#if err('engine.id')}<p class="field-error">{err('engine.id')}</p>{/if}
			{#if selectedEngine}
				<div class="engine-detail">
					<p id="engine-note">
						{#if health && health.status !== 'ok'}
							<strong>{health.message ?? HEALTH_TEXT[health.status]}</strong>
							<CodeText text={health.hint ?? selectedEngine.setup_hint} />
						{:else}
							<CodeText text={selectedEngine.setup_hint} />
						{/if}
					</p>
					<div class="row">
						{#if app.override}
							<p class="muted">Health checks are off: this server runs every job on the fake engine.</p>
						{:else}
							<Button
								size="sm"
								busy={!!app.checking[selectedEngine.id]}
								onclick={() => app.checkEngine(selectedEngine.id)}
							>
								Check {selectedEngine.display_name}
							</Button>
							{#if CHECK_NOTES[selectedEngine.id]}
								<span class="muted">{CHECK_NOTES[selectedEngine.id]}</span>
							{/if}
						{/if}
						{#if health}
							<span class="muted">Checked {new Date(health.checked_at).toLocaleTimeString('en')}</span>
						{/if}
					</div>
				</div>
			{/if}
			<div class="grid-3">
				<Field id={fieldId('engine.model')} label="Model" error={err('engine.model')}>
					{#snippet children({ id, describedby, invalid })}
						<input
							{id}
							class="input"
							list="model-options"
							bind:value={config!.engine.model}
							aria-describedby={describedby}
							aria-invalid={invalid}
						/>
						<datalist id="model-options">
							{#each modelSuggestions as model (model)}<option value={model}></option>{/each}
						</datalist>
					{/snippet}
				</Field>
				<Field
					id={fieldId('engine.effort')}
					label="Effort"
					hint={supportsEffort ? undefined : 'This engine ignores the effort setting.'}
					error={err('engine.effort')}
				>
					{#snippet children({ id, describedby, invalid })}
						<select
							{id}
							class="select"
							bind:value={config!.engine.effort}
							disabled={!supportsEffort}
							aria-describedby={describedby}
							aria-invalid={invalid}
						>
							{#each EFFORTS as effort (effort.value)}
								<option value={effort.value}>{effort.label}</option>
							{/each}
						</select>
					{/snippet}
				</Field>
				<Field
					id={fieldId('engine.concurrency')}
					label="Parallel requests"
					hint="Keep 1 or 2 with a subscription."
					error={err('engine.concurrency')}
				>
					{#snippet children({ id, describedby, invalid })}
						<input
							{id}
							class="input"
							type="number"
							min="1"
							max="16"
							bind:value={config!.engine.concurrency}
							aria-describedby={describedby}
							aria-invalid={invalid}
						/>
					{/snippet}
				</Field>
			</div>
		</section>

		<section class="panel group" aria-labelledby="cfg-pipeline">
			<h2 id="cfg-pipeline">Translation</h2>
			<div class="preset row">
				<div class="field">
					<label for="preset-choice">Preset</label>
					<div class="row">
						<select id="preset-choice" class="select preset-select" bind:value={presetChoice}>
							{#each presets as preset (preset.name)}
								<option value={preset.name}>{preset.name}</option>
							{/each}
						</select>
						<Button onclick={applySelectedPreset} disabled={!presetChoice}>Apply preset</Button>
					</div>
				</div>
				<p class="muted preset-note">
					{activePreset ? `These settings match the “${activePreset}” preset.` : 'Custom settings.'}
					Applying a preset keeps your languages and glossary.
				</p>
			</div>
			<div class="grid-3">
				<Field
					id={fieldId('stages.translate.chunk_tokens')}
					label="Chunk size (tokens)"
					hint="How much text goes into one request."
					error={err('stages.translate.chunk_tokens')}
				>
					{#snippet children({ id, describedby, invalid })}
						<input
							{id}
							class="input"
							type="number"
							min="1"
							step="100"
							bind:value={config!.stages.translate.chunk_tokens}
							aria-describedby={describedby}
							aria-invalid={invalid}
						/>
					{/snippet}
				</Field>
				<Field
					id={fieldId('stages.translate.context.previous_blocks')}
					label="Context paragraphs"
					hint="Earlier paragraphs sent along for continuity."
					error={err('stages.translate.context.previous_blocks')}
				>
					{#snippet children({ id, describedby, invalid })}
						<input
							{id}
							class="input"
							type="number"
							min="0"
							max="50"
							bind:value={config!.stages.translate.context.previous_blocks}
							aria-describedby={describedby}
							aria-invalid={invalid}
						/>
					{/snippet}
				</Field>
				<Field id={fieldId('output.format')} label="Output format" error={err('output.format')}>
					{#snippet children({ id, describedby, invalid })}
						<select
							{id}
							class="select"
							bind:value={config!.output.format}
							aria-describedby={describedby}
							aria-invalid={invalid}
						>
							{#each project.output_formats as format (format)}
								<option value={format}>{format.toUpperCase()}</option>
							{/each}
						</select>
					{/snippet}
				</Field>
			</div>
			<Field
				id={fieldId('stages.translate.style_prompt')}
				label="Style instructions"
				hint="Optional. For example: keep the archaic tone; translate idioms naturally."
				error={err('stages.translate.style_prompt')}
			>
				{#snippet children({ id, describedby, invalid })}
					<textarea
						{id}
						class="textarea"
						maxlength="10000"
						bind:value={config!.stages.translate.style_prompt}
						aria-describedby={describedby}
						aria-invalid={invalid}></textarea>
				{/snippet}
			</Field>
		</section>

		<section class="panel group" aria-labelledby="cfg-glossary">
			<h2 id="cfg-glossary">Glossary</h2>
			<p class="muted">Terms the engine must translate the same way throughout the book.</p>
			<GlossaryEditor bind:entries={glossary} {errors} filename="{project.slug}-glossary.csv" />
		</section>

		{#if otherErrors.length > 0}
			<div class="banner banner-danger" role="alert">
				<div>
					<h2 class="banner-title">These settings could not be saved</h2>
					<ul>
						{#each otherErrors as message (message)}<li>{message}</li>{/each}
					</ul>
				</div>
			</div>
		{/if}

		<div class="savebar" class:dirty>
			<p aria-live="polite">{dirty ? 'You have unsaved changes.' : 'All changes saved.'}</p>
			<div class="row">
				<Button onclick={reset} disabled={!dirty || saving}>Discard changes</Button>
				<Button type="submit" variant="primary" busy={saving} disabled={!dirty}>Save settings</Button>
			</div>
		</div>
	</form>
{/if}

{#if saving}<span class="visually-hidden" role="status"><Spinner /> Saving</span>{/if}

<style>
	.config {
		display: grid;
		gap: 1.25rem;
	}

	.group {
		display: grid;
		gap: 1rem;
	}

	.grid-2 {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 1rem 1.5rem;
	}

	.grid-3 {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 1rem 1.5rem;
	}

	.engines {
		border: 0;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(13rem, 1fr));
		gap: 0.75rem;
	}

	.engine {
		position: relative;
		display: grid;
		gap: 0.15rem;
		padding: 0.75rem 0.9rem 0.75rem 2.4rem;
		border: 1px solid var(--rule-strong);
		border-radius: var(--radius);
		cursor: pointer;
		background: var(--leaf);
	}

	.engine input {
		position: absolute;
		left: 0.9rem;
		top: 0.85rem;
		accent-color: var(--accent);
		width: 1rem;
		height: 1rem;
	}

	.engine.selected {
		border-color: var(--accent);
		box-shadow: inset 0 0 0 1px var(--accent);
		background: var(--accent-wash);
	}

	.engine-name {
		font-weight: 650;
	}

	.engine-kind,
	.engine-health {
		font-size: var(--step--1);
	}

	.health-ok {
		color: var(--ok);
	}

	.health-auth_required,
	.health-not_installed {
		color: var(--warn);
	}

	.health-error {
		color: var(--danger);
	}

	.engine-detail {
		display: grid;
		gap: 0.6rem;
		padding: 0.85rem 1rem;
		background: var(--leaf-sunk);
		border-radius: var(--radius);
		max-width: 75ch;
	}

	.preset {
		align-items: flex-end;
		gap: 1.5rem;
	}

	.preset-select {
		width: 12rem;
	}

	.preset-note {
		font-size: var(--step--1);
		max-width: 40ch;
	}

	.savebar {
		position: sticky;
		bottom: 0;
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 1rem;
		padding: 0.85rem 1.25rem;
		background: var(--leaf);
		border: 1px solid var(--rule);
		border-radius: var(--radius);
		box-shadow: var(--shadow);
	}

	.savebar.dirty {
		border-color: var(--accent);
	}

	.savebar p {
		color: var(--ink-soft);
	}

	ul {
		margin: 0.4rem 0 0;
		padding-left: 1.2rem;
	}
</style>
