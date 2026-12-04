<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';
	import { api } from '#lib/api/client.ts';
	import type { ProjectOut, ProjectSummaryOut } from '#lib/api/types.ts';
	import Button from '#lib/components/Button.svelte';
	import DropZone from '#lib/components/DropZone.svelte';
	import Modal from '#lib/components/Modal.svelte';
	import ProgressBar from '#lib/components/ProgressBar.svelte';
	import StatusBadge from '#lib/components/StatusBadge.svelte';
	import { hue, languagePair } from '#lib/format.ts';
	import { defaultTargetLanguage } from '#lib/languages.ts';
	import { current } from '#lib/stores/project.svelte.ts';
	import { toasts } from '#lib/stores/toasts.svelte.ts';

	let projects = $state<ProjectSummaryOut[] | null>(null);
	let presets = $state<string[]>(['fast', 'quality']);
	let targetLanguage = $state(defaultTargetLanguage());
	let deleting = $state<ProjectSummaryOut | null>(null);
	let confirmOpen = $state(false);
	let busy = $state(false);

	async function load() {
		try {
			projects = await api.projects();
		} catch {
			projects ??= [];
		}
	}

	onMount(() => {
		current.close();
		void load();
		api.presets({ toast: false }).then(
			(list) => (presets = list.map((p) => p.name)),
			() => undefined
		);
	});

	function imported(project: ProjectOut) {
		void goto(`/projects/${project.slug}/configure`);
	}

	function href(project: ProjectSummaryOut): string {
		return `/projects/${project.slug}/${project.latest_job ? 'run' : 'configure'}`;
	}

	function askDelete(project: ProjectSummaryOut) {
		deleting = project;
		confirmOpen = true;
	}

	async function confirmDelete() {
		if (!deleting) return;
		busy = true;
		const project = deleting;
		try {
			await api.deleteProject(project.slug);
			toasts.success(`Deleted “${project.title}”.`);
			confirmOpen = false;
			await load();
		} catch {
			// The toast shows the server's reason (e.g. a job is running).
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head>
	<title>Library – OpenBookTranslation</title>
</svelte:head>

<div class="page">
	<div class="page-head">
		<div>
			<h1>Library</h1>
			<p>Your books and their translations. Each book is a project on this computer.</p>
		</div>
	</div>

	<DropZone bind:targetLanguage {presets} onimported={imported} />

	<section class="section" aria-labelledby="books-title">
		<h2 id="books-title">Books</h2>
		{#if projects === null}
			<p class="muted">Loading your books…</p>
		{:else if projects.length === 0}
			<div class="empty">
				<p>No books yet. Import one above to start a translation.</p>
			</div>
		{:else}
			<ul class="shelf">
				{#each projects as project (project.slug)}
					{@const translated = project.progress.done + project.progress.edited}
					<li class="book" style:--spine-hue={hue(project.slug)}>
						<div class="spine" aria-hidden="true"></div>
						<div class="book-main">
							<h3 class="book-title"><a href={href(project)}>{project.title}</a></h3>
							<p class="book-meta">
								{#if project.authors.length}{project.authors.join(', ')}<br />{/if}
								{languagePair(project.source_language, project.target_language)}
							</p>
						</div>
						<div class="book-progress">
							<ProgressBar
								label="Translation progress of {project.title}"
								done={translated}
								failed={project.progress.failed}
								total={project.progress.total}
							/>
							<p class="num muted">
								{translated} of {project.progress.total} blocks{#if project.progress.failed}, {project
										.progress.failed} failed{/if}
							</p>
						</div>
						<div class="book-status">
							{#if project.latest_job}
								<StatusBadge status={project.latest_job.status} />
							{:else}
								<span class="muted">Not started</span>
							{/if}
						</div>
						<div class="book-actions">
							<Button size="sm" variant="ghost" onclick={() => askDelete(project)}>
								Delete <span class="visually-hidden">{project.title}</span>
							</Button>
						</div>
					</li>
				{/each}
			</ul>
		{/if}
	</section>
</div>

<Modal bind:open={confirmOpen} title="Delete this book?" onclose={() => (deleting = null)}>
	<p>
		“{deleting?.title}” and all its translations, edits and exports will be removed from this computer. This
		cannot be undone.
	</p>
	{#snippet actions()}
		<Button onclick={() => (confirmOpen = false)}>Keep it</Button>
		<Button variant="danger" {busy} onclick={confirmDelete}>Delete book</Button>
	{/snippet}
</Modal>

<style>
	.shelf {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.6rem;
	}

	.book {
		display: grid;
		grid-template-columns: 0.6rem minmax(0, 2.2fr) minmax(10rem, 1.3fr) 8rem auto;
		gap: 1.25rem;
		align-items: center;
		background: var(--leaf);
		border: 1px solid var(--rule);
		border-radius: var(--radius);
		padding: 0.9rem 1rem 0.9rem 0;
		overflow: hidden;
	}

	.spine {
		align-self: stretch;
		margin: -0.9rem 0;
		background: hsl(var(--spine-hue) 45% 42%);
		box-shadow: inset -2px 0 0 rgb(0 0 0 / 15%);
	}

	.book-title {
		font-family: var(--font-book);
		font-size: var(--step-1);
		font-weight: 600;
	}

	.book-title a {
		color: var(--ink);
		text-decoration: none;
	}

	.book-title a:hover {
		color: var(--accent);
		text-decoration: underline;
	}

	.book-meta {
		color: var(--ink-soft);
		font-size: var(--step--1);
		margin-top: 0.2rem;
	}

	.book-progress {
		display: grid;
		gap: 0.35rem;
		font-size: var(--step--1);
	}
</style>
