import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { FloatingAIAgent } from '../components/FloatingAIAgent';
import type { AuthUser } from '../types/auth';

const PATIENT_USER: AuthUser = {
  id: 'usr-pat-1',
  name: 'John Miller',
  email: 'john.miller@patient.org',
  role: 'patient',
  provider: 'email',
  token: 'pat-jwt',
};

describe('FloatingAIAgent avatar, auto-welcome, Q&A & Voice Mode', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('auto-welcomes signed-in user and answers grounded project & clinical questions', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/assistant/status')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: 'operational',
              mode: 'local_knowledge_base',
              llm_configured: false,
              voice_browser_supported: true,
              voice_server_audio_supported: false,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes('/api/v1/assistant/chat')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              reply: 'ECOG stands for **Eastern Cooperative Oncology Group** Performance Status.',
              voice_script: 'ECOG stands for Eastern Cooperative Oncology Group Performance Status.',
              mode: 'local_knowledge_base',
              sources: ['ECOG'],
              suggested_questions: ['What is eGFR?'],
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected call: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(
      <FloatingAIAgent user={PATIENT_USER} activeView="patient" onSessionExpired={vi.fn()} />
    );

    // Floating welcome bubble greets user automatically
    expect(screen.getByText(/Welcome, John/i)).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /Chat with Agent/i }));
    expect(screen.getByLabelText(/ProtocolShield AI Guide Assistant/i)).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText(/Ask any project or term/i), {
      target: { value: 'What is full form of ECOG?' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Send question/i }));

    await waitFor(() => {
      expect(screen.getByText(/Eastern Cooperative Oncology Group/i)).toBeTruthy();
    });
  });

  it('activates Voice Mode and handles speech synthesis safely', async () => {
    const speakMock = vi.fn();
    const cancelMock = vi.fn();
    vi.stubGlobal('speechSynthesis', { speak: speakMock, cancel: cancelMock });
    vi.stubGlobal(
      'SpeechSynthesisUtterance',
      class {
        text: string;
        rate = 1;
        pitch = 1;
        onstart: (() => void) | null = null;
        onend: (() => void) | null = null;
        onerror: (() => void) | null = null;
        constructor(t: string) {
          this.text = t;
        }
      }
    );

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: 'operational',
            mode: 'local_knowledge_base',
            llm_configured: false,
            voice_browser_supported: true,
            voice_server_audio_supported: false,
          }),
          { status: 200 }
        )
      )
    );

    render(
      <FloatingAIAgent user={PATIENT_USER} activeView="patient" onSessionExpired={vi.fn()} />
    );

    fireEvent.click(screen.getByRole('button', { name: /Voice Mode/i }));
    expect(screen.getByRole('button', { name: /Disable Voice Mode/i })).toBeTruthy();
    expect(speakMock).toHaveBeenCalled();
  });

  it('renders asterisk markdown bullets with bold titles cleanly without leaked asterisks', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/assistant/status')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: 'operational',
              mode: 'gemini',
              llm_configured: true,
              voice_browser_supported: true,
              voice_server_audio_supported: true,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes('/api/v1/assistant/chat')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              reply: '* **Eliminates long travel:** Brings routine trial visits home.\n* **Expands access:** Helps rural patients.',
              voice_script: 'Eliminates long travel and expands access.',
              mode: 'gemini',
              sources: ['FDORA'],
              suggested_questions: [],
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected call: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<FloatingAIAgent user={PATIENT_USER} activeView="patient" onSessionExpired={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /Chat with Agent/i }));
    fireEvent.change(screen.getByPlaceholderText(/Ask any project or term/i), {
      target: { value: 'Why decentralized nursing?' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Send question/i }));

    await waitFor(() => {
      const strongEl = screen.getByText('Eliminates long travel:');
      expect(strongEl.tagName.toLowerCase()).toBe('strong');
      expect(screen.queryByText(/\*Eliminates long travel:\*/)).toBeNull();
    });
  });

  it('displays degradedNotice cleanly when Gemini model fails over or degrades to local knowledge base', async () => {
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/assistant/status')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: 'operational',
              mode: 'gemini',
              llm_configured: true,
              voice_browser_supported: true,
              voice_server_audio_supported: true,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes('/api/v1/assistant/chat')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              reply: 'PBI quantifies patient dwell, invasiveness, and cognitive burden.',
              voice_script: 'PBI quantifies patient burden.',
              mode: 'local_knowledge_base',
              fallback_used: true,
              degraded_notice: 'Gemini API rate limit reached; answered from verified local knowledge base.',
              sources: ['PBI'],
              suggested_questions: [],
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected call: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<FloatingAIAgent user={PATIENT_USER} activeView="patient" onSessionExpired={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /Chat with Agent/i }));
    fireEvent.change(screen.getByPlaceholderText(/Ask any project or term/i), {
      target: { value: 'What is PBI?' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Send question/i }));

    await waitFor(() => {
      expect(screen.getByText(/Gemini API rate limit reached; answered from verified local knowledge base\./i)).toBeTruthy();
    });
  });

  it('populates spoken SpeechRecognition transcript into draft without auto-dispatching until Send is pressed', async () => {
    const recCallbacks: {
      onresult:
        | ((ev: { results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void)
        | null;
      onend: (() => void) | null;
    } = { onresult: null, onend: null };
    let startedRec = false;

    class MockSpeechRecognition {
      lang = 'en-US';
      interimResults = true;
      maxAlternatives = 1;
      continuous = false;
      set onresult(fn: typeof recCallbacks.onresult) {
        recCallbacks.onresult = fn;
      }
      get onresult() {
        return recCallbacks.onresult;
      }
      onerror: ((ev: { error?: string }) => void) | null = null;
      set onend(fn: typeof recCallbacks.onend) {
        recCallbacks.onend = fn;
      }
      get onend() {
        return recCallbacks.onend;
      }
      start() {
        startedRec = true;
      }
      stop() {
        recCallbacks.onend?.();
      }
    }
    vi.stubGlobal('SpeechRecognition', MockSpeechRecognition);

    let chatCallCount = 0;
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/assistant/status')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: 'operational',
              mode: 'local_knowledge_base',
              llm_configured: false,
              voice_browser_supported: true,
              voice_server_audio_supported: false,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes('/api/v1/assistant/chat')) {
        chatCallCount += 1;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              reply: 'eGFR measures estimated kidney filtration rate.',
              voice_script: 'eGFR measures kidney function.',
              mode: 'local_knowledge_base',
              sources: ['eGFR'],
              suggested_questions: [],
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected call: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<FloatingAIAgent user={PATIENT_USER} activeView="patient" onSessionExpired={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /Chat with Agent/i }));

    fireEvent.click(screen.getByRole('button', { name: /Ask with voice microphone/i }));
    expect(startedRec).toBe(true);

    recCallbacks.onresult?.({
      results: [{ isFinal: true, 0: { transcript: 'What is eGFR' } }],
    });
    recCallbacks.onend?.();

    await waitFor(() => {
      const inputEl = screen.getByPlaceholderText(/Ask any project or term/i) as HTMLInputElement;
      expect(inputEl.value).toBe('What is eGFR');
      expect(screen.getByText(/press Send to dispatch/i)).toBeTruthy();
    });
    // Crucial: must NOT auto-dispatch after speech ends
    expect(chatCallCount).toBe(0);

    // User manually presses Send
    fireEvent.click(screen.getByRole('button', { name: /Send question/i }));
    await waitFor(() => {
      expect(chatCallCount).toBe(1);
      expect(screen.getByText(/estimated kidney filtration rate/i)).toBeTruthy();
    });
  });

  it('stages MediaRecorder voice clip on stop and dispatches only when Send is manually clicked', async () => {
    const trackStopMock = vi.fn();
    vi.stubGlobal('navigator', {
      ...window.navigator,
      mediaDevices: {
        getUserMedia: vi.fn().mockResolvedValue({
          getTracks: () => [{ stop: trackStopMock }],
        }),
      },
    });

    let recOnData: ((ev: { data: Blob }) => void) | null = null;
    let recOnStop: (() => void) | null = null;
    let startedRecorder = false;

    class MockMediaRecorder {
      static isTypeSupported() {
        return true;
      }
      state = 'inactive';
      set ondataavailable(fn: typeof recOnData) {
        recOnData = fn;
      }
      get ondataavailable() {
        return recOnData;
      }
      set onstop(fn: typeof recOnStop) {
        recOnStop = fn;
      }
      get onstop() {
        return recOnStop;
      }
      start() {
        this.state = 'recording';
        startedRecorder = true;
      }
      stop() {
        this.state = 'inactive';
        recOnData?.({ data: new Blob(['audio-bytes'], { type: 'audio/webm' }) });
        recOnStop?.();
      }
    }
    vi.stubGlobal('MediaRecorder', MockMediaRecorder);

    let voiceCallCount = 0;
    const fetchMock = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/assistant/status')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              status: 'operational',
              mode: 'gemini',
              llm_configured: true,
              voice_browser_supported: false,
              voice_server_audio_supported: true,
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes('/api/v1/assistant/voice-chat')) {
        voiceCallCount += 1;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              success: true,
              transcript: 'Explain PBI',
              reply: 'PBI tracks visit frequency and procedure invasiveness.',
              voice_script: 'PBI tracks visit burden.',
              mode: 'gemini',
              sources: ['PBI'],
              suggested_questions: [],
            }),
            { status: 200 }
          )
        );
      }
      return Promise.reject(new Error(`Unexpected call: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<FloatingAIAgent user={PATIENT_USER} activeView="patient" onSessionExpired={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /Chat with Agent/i }));

    // Wait for statusInfo.voice_server_audio_supported to load
    await waitFor(() => {
      expect(screen.getByText(/Gemini AI/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole('button', { name: /Ask with voice microphone/i }));
    await waitFor(() => {
      expect(startedRecorder).toBe(true);
    });

    // Stop recording -> clip should be staged, NOT sent automatically
    fireEvent.click(screen.getByRole('button', { name: /Stop voice input/i }));
    await waitFor(() => {
      expect(screen.getByText(/Voice clip ready — press Send to dispatch/i)).toBeTruthy();
      expect(screen.getByRole('button', { name: /Discard/i })).toBeTruthy();
    });
    expect(voiceCallCount).toBe(0);

    // Manually press Send
    fireEvent.click(screen.getByRole('button', { name: /Send question/i }));
    await waitFor(() => {
      expect(voiceCallCount).toBe(1);
      expect(screen.getByText(/PBI tracks visit frequency/i)).toBeTruthy();
    });
  });
});
