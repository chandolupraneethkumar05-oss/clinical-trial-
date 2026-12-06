import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { OnboardingSpotlight } from '../components/OnboardingSpotlight';
import App from '../App';

const MOCK_PATIENT = {
  id: 'usr-pat-onboard',
  name: 'Alex Morgan',
  email: 'alex.morgan@patient.org',
  role: 'patient',
  provider: 'email',
  token: 'pat-jwt',
};

describe('OnboardingSpotlight first-login feature tour', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    cleanup();
    localStorage.clear();
    window.location.hash = '#/';
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('steps through studio features with crisp labels and "Got it" button', () => {
    const onComplete = vi.fn();

    render(
      <div>
        <div data-tour-id="studio-upload">Upload Area</div>
        <div data-tour-id="studio-tabs">Tabs</div>
        <button data-tour-id="studio-optimizer" type="button">Optimizer</button>
        <button data-tour-id="studio-export" type="button">Export</button>
        <button data-tour-id="ai-agent-launcher" type="button">AI Agent</button>
        <OnboardingSpotlight activeView="studio" isOpen onComplete={onComplete} />
      </div>
    );

    expect(screen.getByRole('dialog', { name: /Upload Protocol PDF feature note/i })).toBeTruthy();
    expect(screen.getByText('Drop your protocol PDF or select a template here.')).toBeTruthy();
    expect(screen.getByText('1 / 5')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(screen.getByRole('dialog', { name: /Studio Views feature note/i })).toBeTruthy();
    expect(screen.getByText('2 / 5')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(screen.getByRole('dialog', { name: /AI Optimizer feature note/i })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(screen.getByRole('dialog', { name: /Export Dossier feature note/i })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(screen.getByRole('dialog', { name: /AI Assistant feature note/i })).toBeTruthy();
    expect(screen.getByText('5 / 5')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  it('auto-starts once on first login in App, persists dismissal, and replays via UserMenu', async () => {
    localStorage.setItem('protocolshield_user', JSON.stringify(MOCK_PATIENT));
    window.location.hash = '#/patient';

    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/api/v1/auth/me')) {
          return Promise.resolve(new Response(JSON.stringify({ success: true, user: MOCK_PATIENT }), { status: 200 }));
        }
        if (url.includes('/api/v1/patient/screenings') || url.includes('/api/v1/patient/interests')) {
          return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
        }
        if (url.includes('/api/v1/assistant/status')) {
          return Promise.resolve(
            new Response(JSON.stringify({ status: 'operational', mode: 'local_knowledge_base', llm_configured: false }), {
              status: 200,
            })
          );
        }
        return Promise.reject(new Error(`Unexpected call: ${url}`));
      })
    );

    render(<App />);

    await waitFor(
      () => {
        expect(screen.getByRole('dialog', { name: /Sample Profile feature note/i })).toBeTruthy();
      },
      { timeout: 5000 }
    );

    // Dismiss via Skip and verify completion is stored for subsequent logins
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));
    expect(screen.queryByRole('dialog', { name: /Sample Profile feature note/i })).toBeNull();
    expect(localStorage.getItem('protocolshield_onboarding_done:usr-pat-onboard:patient')).toBe('1');

    // Re-open via UserMenu "Replay Feature Tour"
    fireEvent.click(screen.getByRole('button', { name: /Account menu for Alex Morgan/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Replay Feature Tour/i }));
    expect(screen.getByRole('dialog', { name: /Sample Profile feature note/i })).toBeTruthy();
  });
});
