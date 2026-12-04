<script lang="ts">
	import '../app.css';
	import favicon from '#lib/assets/favicon.svg';
	import { page } from '$app/state';
	import EngineStatus from '#lib/components/EngineStatus.svelte';
	import Toaster from '#lib/components/Toaster.svelte';
	import { app } from '#lib/stores/app.svelte.ts';
	import { current } from '#lib/stores/project.svelte.ts';
	import { onMount } from 'svelte';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();

	onMount(() => {
		void app.load();
	});

	// The project's screens, in the order a translation goes through them.
	const STEPS = [
		{ path: 'configure', label: 'Configure' },
		{ path: 'run', label: 'Run' },
		{ path: 'review', label: 'Review' },
		{ path: 'preview', label: 'Preview' },
		{ path: 'export', label: 'Export' }
	] as const;

	const slug = $derived(page.params.slug ?? null);
	const section = $derived(page.url.pathname.split('/')[3] ?? '');
	const title = $derived(current.slug === slug ? (current.data?.title ?? slug) : slug);
	const progress = $derived(current.slug === slug ? current.data?.progress : undefined);
</script>

<svelte:head>
	<link rel="icon" href={favicon} />
</svelte:head>

<a class="skip-link" href="#main">Skip to content</a>

<div class="shell">
	<aside class="sidebar">
		<a class="brand" href="/">
			<svg viewBox="0 0 32 32" width="26" height="26" aria-hidden="true">
				<path d="M4 7c4-2 8-2 12 1v18c-4-3-8-3-12-1z" fill="currentColor" opacity="0.35" />
				<path d="M28 7c-4-2-8-2-12 1v18c4-3 8-3 12-1z" fill="currentColor" />
			</svg>
			<span>OpenBook<wbr />Translation</span>
		</a>
		<nav aria-label="Main">
			<a class="nav-link" href="/" aria-current={page.url.pathname === '/' ? 'page' : undefined}>Library</a>
			{#if slug}
				<div class="book-nav">
					<p class="book-nav-title" title={title ?? ''}>{title}</p>
					{#if progress && progress.total > 0}
						<p class="book-nav-meta num">
							{progress.done + progress.edited} of {progress.total} blocks translated
						</p>
					{/if}
					<ol>
						{#each STEPS as step, i (step.path)}
							<li>
								<a
									class="nav-link step"
									href="/projects/{slug}/{step.path}"
									aria-current={section === step.path ? 'page' : undefined}
								>
									<span class="step-n" aria-hidden="true">{i + 1}</span>{step.label}
								</a>
							</li>
						{/each}
					</ol>
				</div>
			{/if}
		</nav>
		<p class="sidebar-foot">
			Runs on this computer. Nothing leaves it except the requests to the engine you choose.
			{#if app.health}<br /><span class="num">Version {app.health.version}</span>{/if}
		</p>
	</aside>

	<div class="main-col">
		<header class="topbar">
			<EngineStatus />
		</header>
		<main id="main" tabindex="-1">
			{@render children()}
		</main>
	</div>
</div>

<Toaster />

<style>
	.skip-link {
		position: absolute;
		left: 1rem;
		top: -3rem;
		background: var(--accent);
		color: var(--accent-ink);
		padding: 0.5rem 1rem;
		border-radius: var(--radius);
		z-index: 100;
	}

	.skip-link:focus {
		top: 1rem;
	}

	.shell {
		display: grid;
		grid-template-columns: var(--sidebar) minmax(0, 1fr);
		min-height: 100vh;
	}

	.sidebar {
		position: sticky;
		top: 0;
		height: 100vh;
		display: flex;
		flex-direction: column;
		gap: 1.5rem;
		padding: 1.25rem 1rem;
		background: var(--leaf);
		border-right: 1px solid var(--rule);
		overflow-y: auto;
	}

	.brand {
		display: flex;
		align-items: center;
		gap: 0.55rem;
		color: var(--ink);
		text-decoration: none;
		font-family: var(--font-book);
		font-weight: 650;
		font-size: 1.05rem;
		padding: 0.25rem 0.5rem;
	}

	.brand svg {
		color: var(--accent);
		flex: none;
	}

	nav {
		display: grid;
		gap: 0.25rem;
		flex: 1;
		align-content: start;
	}

	.nav-link {
		display: flex;
		align-items: center;
		gap: 0.6rem;
		padding: 0.45rem 0.6rem;
		border-radius: var(--radius);
		color: var(--ink-soft);
		text-decoration: none;
		font-weight: 600;
	}

	.nav-link:hover {
		background: var(--leaf-sunk);
		color: var(--ink);
	}

	.nav-link[aria-current='page'] {
		background: var(--accent-wash);
		color: var(--accent);
	}

	.book-nav {
		margin-top: 1rem;
		padding-top: 1rem;
		border-top: 1px solid var(--rule);
	}

	.book-nav-title {
		font-family: var(--font-book);
		font-weight: 600;
		font-size: 1rem;
		line-height: 1.3;
		padding: 0 0.6rem;
		display: -webkit-box;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}

	.book-nav-meta {
		padding: 0.2rem 0.6rem 0;
		font-size: var(--step--1);
		color: var(--ink-soft);
	}

	ol {
		list-style: none;
		margin: 0.75rem 0 0;
		padding: 0;
		display: grid;
		gap: 0.15rem;
	}

	.step-n {
		display: inline-grid;
		place-items: center;
		width: 1.35rem;
		height: 1.35rem;
		border-radius: 50%;
		border: 1.5px solid currentColor;
		font-size: 0.72rem;
		font-weight: 700;
		flex: none;
	}

	.sidebar-foot {
		font-size: var(--step--1);
		color: var(--ink-soft);
		padding: 0 0.5rem;
	}

	.main-col {
		min-width: 0;
		display: flex;
		flex-direction: column;
	}

	.topbar {
		position: sticky;
		top: 0;
		z-index: 10;
		display: flex;
		justify-content: flex-end;
		align-items: center;
		min-height: 3.25rem;
		padding: 0.5rem 2.5rem;
		background: color-mix(in srgb, var(--paper) 88%, transparent);
		backdrop-filter: blur(6px);
		border-bottom: 1px solid var(--rule);
	}

	main {
		flex: 1;
		outline: none;
	}
</style>
