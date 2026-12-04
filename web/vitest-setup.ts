import '@testing-library/jest-dom/vitest';
import { afterEach, vi } from 'vitest';

// jsdom has no <dialog> modal behaviour; enough of it for the Modal component.
if (typeof HTMLDialogElement !== 'undefined') {
	const proto = HTMLDialogElement.prototype as HTMLDialogElement & Record<string, unknown>;
	if (typeof proto.showModal !== 'function' || !('showModal' in proto)) {
		proto.showModal = function (this: HTMLDialogElement) {
			this.setAttribute('open', '');
		};
	}
	if (typeof proto.close !== 'function') {
		proto.close = function (this: HTMLDialogElement) {
			this.removeAttribute('open');
			this.dispatchEvent(new Event('close'));
		};
	}
}

afterEach(() => {
	vi.restoreAllMocks();
});
