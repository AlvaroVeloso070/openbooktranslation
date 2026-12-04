// The project open in the UI (one at a time), shared by the sidebar and the project screens.
import { api } from '#lib/api/client.ts';
import type { ProjectOut } from '#lib/api/types.ts';

class CurrentProject {
	slug = $state<string | null>(null);
	data = $state<ProjectOut | null>(null);
	error = $state<string | null>(null);
	loading = $state(false);
	/** Set while a screen has unsaved changes (the sidebar shows it). */
	dirty = $state(false);

	async open(slug: string): Promise<void> {
		if (this.slug !== slug) {
			this.slug = slug;
			this.data = null;
			this.dirty = false;
		}
		await this.refresh();
	}

	async refresh(): Promise<ProjectOut | null> {
		const slug = this.slug;
		if (!slug) return null;
		this.loading = true;
		try {
			const data = await api.project(slug, { toast: false });
			if (this.slug === slug) {
				this.data = data;
				this.error = null;
			}
			return data;
		} catch (error) {
			if (this.slug === slug) this.error = error instanceof Error ? error.message : String(error);
			return null;
		} finally {
			this.loading = false;
		}
	}

	close(): void {
		this.slug = null;
		this.data = null;
		this.error = null;
		this.dirty = false;
	}
}

export const current = new CurrentProject();
