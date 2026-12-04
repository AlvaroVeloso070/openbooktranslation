// App-wide state: server health, the engine list and on-demand engine health checks.
import { api } from '#lib/api/client.ts';
import type { EngineHealthOut, EngineOut, HealthOut } from '#lib/api/types.ts';

class AppStatus {
	health = $state<HealthOut | null>(null);
	/** The server could not be reached at the last check. */
	offline = $state(false);
	engines = $state<EngineOut[]>([]);
	engineHealth = $state<Record<string, EngineHealthOut>>({});
	checking = $state<Record<string, boolean>>({});

	/** `fake` when the server runs every job on the fake engine (`--engine-override fake`). */
	get override(): string | null {
		return this.health?.engine_override ?? null;
	}

	async load(): Promise<void> {
		try {
			const [health, engines] = await Promise.all([
				api.health({ toast: false }),
				api.engines({ toast: false })
			]);
			this.health = health;
			this.engines = engines;
			this.offline = false;
		} catch {
			this.offline = true;
		}
	}

	engine(id: string | null | undefined): EngineOut | undefined {
		return this.engines.find((engine) => engine.id === id);
	}

	/**
	 * Check an engine's health now. Only on request: for a subscription engine the check sends
	 * one tiny request with the user's plan (the server caches the answer for 30 s).
	 */
	async checkEngine(id: string): Promise<EngineHealthOut | null> {
		this.checking = { ...this.checking, [id]: true };
		try {
			const result = await api.engineHealth(id);
			this.engineHealth = { ...this.engineHealth, [id]: result };
			return result;
		} catch {
			return null;
		} finally {
			this.checking = { ...this.checking, [id]: false };
		}
	}
}

export const app = new AppStatus();
