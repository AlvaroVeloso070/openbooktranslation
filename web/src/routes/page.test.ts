import { render, screen } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import Page from './+page.svelte';

describe('placeholder page', () => {
	it('renders the app name as the main heading', () => {
		render(Page);

		expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('OpenBookTranslation');
	});

	it('says the interface is under construction', () => {
		render(Page);

		expect(screen.getByText(/under construction/i)).toBeInTheDocument();
	});
});
