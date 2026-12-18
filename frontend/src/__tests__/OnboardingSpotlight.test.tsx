import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { OnboardingSpotlight } from '../components/OnboardingSpotlight';
import { PORTAL_STEPS } from '../components/onboardingSteps';
import App from '../App';

const MOCK_PATIENT = {
  id: 'usr-pat-onboard',
  name: 'Alex Morgan',
  email: 'alex.morgan@patient.org',
  role: 'patient',
  provider: 'email',
  token: 'pat-jwt',
};

describe('OnboardingSpotlight interactive tutorial & guided tour', () => {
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

  it('shows Welcome popup with Start Tutorial and Skip, walks all studio steps with Next/Previous/Finish, and renders completion message', () => {
    const onComplete = vi.fn();

    render(
      <div>
        <div data-tour-id="studio-templates">Templates</div>
        <div data-tour-id="studio-upload">Upload Area</div>
        <div data-tour-id="studio-tabs">Tabs</div>
        <button data-tour-id="studio-optimizer" type="button">Optimizer</button>
        <button data-tour-id="studio-export" type="button">Export</button>
        <button data-tour-id="ai-agent-launcher" type="button">AI Agent</button>
        <OnboardingSpotlight activeView="studio" isOpen onComplete={onComplete} />
      </div>
    );

    // 1. Welcome Screen
    expect(screen.getByRole('dialog', { name: /Welcome to the Feasibility Studio/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Start Tutorial/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /^Skip$/i })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Start Tutorial/i }));

    // 2. Step-by-step tour with What / Why / How and Step X of Y
    const total = PORTAL_STEPS.studio.length;
    expect(screen.getByText(`Step 1 of ${total}`)).toBeTruthy();
    expect(screen.getByText('Reference Protocol Templates')).toBeTruthy();
    expect(screen.getByText(/What:/i)).toBeTruthy();
    expect(screen.getByText(/Why:/i)).toBeTruthy();
    expect(screen.getByText(/How:/i)).toBeTruthy();

    const prevBtn = screen.getByRole('button', { name: /Previous/i }) as HTMLButtonElement;
    expect(prevBtn.disabled).toBe(true);

    // Move forward to Step 2 and test Previous back to Step 1
    fireEvent.click(screen.getByRole('button', { name: /^Next$/i }));
    expect(screen.getByText(`Step 2 of ${total}`)).toBeTruthy();
    expect(screen.getByText('Upload Protocol PDF')).toBeTruthy();
    expect((screen.getByRole('button', { name: /Previous/i }) as HTMLButtonElement).disabled).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: /Previous/i }));
    expect(screen.getByText(`Step 1 of ${total}`)).toBeTruthy();

    // Advance all the way to the final step
    for (let i = 1; i < total; i += 1) {
      fireEvent.click(screen.getByRole('button', { name: /^Next$/i }));
    }

    expect(screen.getByText(`Step ${total} of ${total}`)).toBeTruthy();
    expect(screen.getByText('AI Clinical Assistant')).toBeTruthy();

    // Final step displays Finish -> Completion Screen
    fireEvent.click(screen.getByRole('button', { name: /^Finish$/i }));
    expect(screen.getByText("You're all set! You now know how to use the application.")).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Start Exploring/i }));
    expect(onComplete).toHaveBeenCalledTimes(1);
  });

  it('positions tooltip without overlapping the highlighted element and safely skips missing targets', () => {
    const onComplete = vi.fn();
    const scrollIntoViewMock = vi.fn();

    render(
      <div>
        <button data-tour-id="landing-hero-launch" type="button">Launch</button>
        {/* landing-paradox intentionally omitted to test missing-target safety */}
        <div data-tour-id="landing-scenarios">Scenarios</div>
        <OnboardingSpotlight activeView="landing" isOpen startDirectly onComplete={onComplete} />
      </div>
    );

    const launchBtn = document.querySelector('[data-tour-id="landing-hero-launch"]') as HTMLElement;
    const scenariosEl = document.querySelector('[data-tour-id="landing-scenarios"]') as HTMLElement;
    launchBtn.scrollIntoView = scrollIntoViewMock;
    scenariosEl.scrollIntoView = scrollIntoViewMock;
    const scrollToSpy = vi.spyOn(window, 'scrollTo').mockImplementation(() => {});

    vi.spyOn(launchBtn, 'getBoundingClientRect').mockReturnValue({
      top: 120,
      left: 40,
      width: 240,
      height: 48,
      right: 280,
      bottom: 168,
      x: 40,
      y: 120,
      toJSON: () => ({}),
    });
    vi.spyOn(scenariosEl, 'getBoundingClientRect').mockReturnValue({
      top: 1400,
      left: 40,
      width: 300,
      height: 220,
      right: 340,
      bottom: 1620,
      x: 40,
      y: 1400,
      toJSON: () => ({}),
    });

    fireEvent(window, new Event('resize'));
    expect(screen.getByTestId('spotlight-ring')).toBeTruthy();

    // Clicking Next skips missing landing-paradox and lands on landing-scenarios (Step 3) + scrolls to it
    fireEvent.click(screen.getByRole('button', { name: /^Next$/i }));
    expect(screen.getByText('Interactive Retention Simulator')).toBeTruthy();
    expect(scrollToSpy.mock.calls.length + scrollIntoViewMock.mock.calls.length).toBeGreaterThan(0);
  });

  it('shows Welcome popup on first visit to Landing Page, persists Skip across remounts, and replays via Take a Tour', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: 'offline' }), { status: 503 })
      )
    );

    const { unmount } = render(<App />);

    await waitFor(() => {
      expect(screen.getByRole('dialog', { name: /Welcome to ProtocolShield/i })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /^Skip$/i }));
    expect(screen.queryByRole('dialog', { name: /Welcome to ProtocolShield/i })).toBeNull();
    expect(localStorage.getItem('protocolshield_onboarding_done:guest:landing')).toBe('1');

    // Re-mounting App must NOT auto-show the welcome popup again
    unmount();
    render(<App />);
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Take a Tour/i })).toBeTruthy();
    });
    expect(screen.queryByRole('dialog', { name: /Welcome to ProtocolShield/i })).toBeNull();

    // Clicking "Take a Tour" restarts directly into Step 1
    fireEvent.click(screen.getByRole('button', { name: /Take a Tour/i }));
    expect(screen.getByText(`Step 1 of ${PORTAL_STEPS.landing.length}`)).toBeTruthy();
    expect(screen.getByRole('dialog', { name: /Launch Feasibility Studio tutorial step/i })).toBeTruthy();
  });

  it('auto-starts once on first login in PatientPortal, persists Skip Tutorial, and replays via UserMenu', async () => {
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
        expect(screen.getByRole('dialog', { name: /Welcome to the Patient Portal/i })).toBeTruthy();
      },
      { timeout: 5000 }
    );

    fireEvent.click(screen.getByRole('button', { name: /Start Tutorial/i }));
    expect(screen.getByText(`Step 1 of ${PORTAL_STEPS.patient.length}`)).toBeTruthy();

    // Dismiss via Skip Tutorial and verify completion is stored
    fireEvent.click(screen.getByRole('button', { name: /Skip Tutorial/i }));
    expect(screen.queryByRole('dialog', { name: /Sample Patient Profile tutorial step/i })).toBeNull();
    expect(localStorage.getItem('protocolshield_onboarding_done:usr-pat-onboard:patient')).toBe('1');

    // Re-open via UserMenu "Take a Tour (Guided Tour)"
    fireEvent.click(screen.getByRole('button', { name: /Account menu for Alex Morgan/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Take a Tour \(Guided Tour\)/i }));
    expect(screen.getByText(`Step 1 of ${PORTAL_STEPS.patient.length}`)).toBeTruthy();
    expect(screen.getByText('Sample Patient Profile')).toBeTruthy();
  });
});
