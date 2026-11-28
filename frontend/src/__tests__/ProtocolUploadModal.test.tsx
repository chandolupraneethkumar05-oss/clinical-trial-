import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ProtocolUploadModal } from '../components/ProtocolUploadModal';

describe('ProtocolUploadModal template provenance, validation, and stale cancellation', () => {
  beforeEach(() => {
    localStorage.setItem('protocolshield_user', JSON.stringify({ token: 'doc-jwt', role: 'doctor' }));
  });

  afterEach(() => {
    cleanup();
    localStorage.clear();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('shows loading state then verified backend templates and enforces file validation', async () => {
    const fetchMock = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/protocol/templates')) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              source: 'backend',
              max_pdf_upload_mb: 25,
              templates: [
                {
                  type: 'nsclc',
                  protocol_id: 'PS-ONC-2026-001',
                  label: 'Phase III · NSCLC',
                  short_name: 'Anti-PD-1 + Chemotherapy',
                  highlights: ['14 Visits', '52 Weeks'],
                },
              ],
            }),
            { status: 200 }
          )
        );
      }
      if (url.includes('/api/v1/protocol/uploaded')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    const { container } = render(
      <ProtocolUploadModal onClose={vi.fn()} onProtocolLoaded={vi.fn()} />
    );

    expect(screen.getByText(/Loading protocol templates from backend/i)).toBeTruthy();
    await waitFor(() => {
      expect(screen.getByText(/Built-In Templates \(Live Server Catalog\)/i)).toBeTruthy();
      expect(screen.getByText('Anti-PD-1 + Chemotherapy')).toBeTruthy();
    });

    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;

    // 1. Non-PDF file shows immediate visible error
    const txtFile = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    fireEvent.change(fileInput, { target: { files: [txtFile] } });
    expect(screen.getByText(/Only PDF files \(\.pdf\) are accepted\./i)).toBeTruthy();

    // 2. Empty 0-byte PDF shows visible error
    const emptyPdf = new File([], 'empty.pdf', { type: 'application/pdf' });
    fireEvent.change(fileInput, { target: { files: [emptyPdf] } });
    expect(screen.getByText(/Selected PDF file is empty \(0 bytes\)\./i)).toBeTruthy();

    // 3. Oversized (> 25MB) PDF rejected client-side
    const hugePdf = new File(['x'], 'huge.pdf', { type: 'application/pdf' });
    Object.defineProperty(hugePdf, 'size', { value: 26 * 1024 * 1024 });
    fireEvent.change(fileInput, { target: { files: [hugePdf] } });
    expect(screen.getByText(/exceeds the 25 MB maximum upload limit/i)).toBeTruthy();
  });

  it('never silently presents offline fallback templates as live backend data when templates API fails', async () => {
    const fetchMock = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/protocol/templates')) {
        return Promise.resolve(new Response(JSON.stringify({ detail: 'Catalog offline' }), { status: 503 }));
      }
      if (url.includes('/api/v1/protocol/uploaded')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    render(<ProtocolUploadModal onClose={vi.fn()} onProtocolLoaded={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText(/Backend template metadata unavailable\./i)).toBeTruthy();
    });
    expect(screen.queryByText('Anti-PD-1 + Chemotherapy')).toBeNull();

    // User can explicitly opt in to clearly labeled offline sample shortcuts
    fireEvent.click(screen.getByRole('button', { name: /Show Offline Sample Shortcuts/i }));
    expect(screen.getByText(/Offline Sample Shortcuts \(Server Unavailable\)/i)).toBeTruthy();
    expect(screen.getAllByText('Offline Sample').length).toBe(3);
  });

  it('guards duplicate submissions and cancels stale upload responses safely', async () => {
    let resolveFirstUpload!: (res: Response) => void;
    let abortedFirst = false;

    const firstProto = { protocol_id: 'PS-STALE-OLD', title: 'Stale Protocol', visits: [] };
    const secondProto = {
      protocol_id: 'PS-FRESH-NEW',
      title: 'Fresh Protocol',
      phase: 'Phase III',
      indication: 'NSCLC',
      study_duration_weeks: 52,
      target_enrollment: 200,
      visits: [],
      eligibility: { inclusion_criteria: [], exclusion_criteria: [], structured_filters: {} },
    };

    const fetchMock = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/v1/protocol/templates')) {
        return Promise.resolve(
          new Response(JSON.stringify({ max_pdf_upload_mb: 25, templates: [] }), { status: 200 })
        );
      }
      if (url.includes('/api/v1/protocol/uploaded')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith('/api/v1/protocol/upload')) {
        const uploadCallCount = fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/api/v1/protocol/upload')).length;
        if (uploadCallCount === 1) {
          init?.signal?.addEventListener('abort', () => {
            abortedFirst = true;
          });
          return new Promise<Response>((res) => {
            resolveFirstUpload = res;
          });
        }
        return Promise.resolve(new Response(JSON.stringify(secondProto), { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    const onProtocolLoaded = vi.fn();
    const { container } = render(
      <ProtocolUploadModal onClose={vi.fn()} onProtocolLoaded={onProtocolLoaded} />
    );

    await waitFor(() => {
      expect(screen.getByText(/No built-in templates returned by server/i)).toBeTruthy();
    });

    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    const validPdf = new File(['%PDF-1.4\n1 0 obj\n<<>>\nendobj\n' + 'x'.repeat(100)], 'trial_a.pdf', {
      type: 'application/pdf',
    });
    fireEvent.change(fileInput, { target: { files: [validPdf] } });

    const submitBtn = screen.getByRole('button', { name: /Extract & Analyze Protocol/i });
    fireEvent.click(submitBtn);
    // Duplicate click while loading must not fire a second upload
    fireEvent.click(submitBtn);
    expect(fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/api/v1/protocol/upload'))).toHaveLength(1);

    // Cancel active upload and verify abort signal + late stale resolution ignored
    fireEvent.click(screen.getByRole('button', { name: /Cancel Upload/i }));
    expect(abortedFirst).toBe(true);
    resolveFirstUpload(new Response(JSON.stringify(firstProto), { status: 200 }));

    // Upload new file -> only PS-FRESH-NEW triggers callback
    const validPdfB = new File(['%PDF-1.4\n1 0 obj\n<<>>\nendobj\n' + 'y'.repeat(100)], 'trial_b.pdf', {
      type: 'application/pdf',
    });
    fireEvent.change(fileInput, { target: { files: [validPdfB] } });
    fireEvent.click(screen.getByRole('button', { name: /Extract & Analyze Protocol/i }));

    await waitFor(
      () => {
        expect(onProtocolLoaded).toHaveBeenCalledTimes(1);
        expect(onProtocolLoaded).toHaveBeenCalledWith(expect.objectContaining({ protocol_id: 'PS-FRESH-NEW' }));
      },
      { timeout: 2500 }
    );
  });

  it('displays OCR warning notice rather than green extraction success when ocr_required is returned', async () => {
    const ocrProto = {
      protocol_id: 'PS-EXT-OCR-001',
      title: 'Uploaded Protocol — scanned.pdf',
      phase: 'Unspecified',
      indication: 'Unspecified',
      study_duration_weeks: null,
      target_enrollment: null,
      visits: [],
      eligibility: {
        inclusion_criteria: [],
        exclusion_criteria: [],
        structured_filters: {},
        criteria: [],
        extraction_warnings: ['No extractable text layer was detected in this PDF (image/scanned document; OCR required).'],
        has_unverified_criteria: true,
        has_conflicting_criteria: false,
      },
      extraction_status: 'ocr_required',
    };

    const fetchMock = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/protocol/templates')) {
        return Promise.resolve(new Response(JSON.stringify({ max_pdf_upload_mb: 25, templates: [] }), { status: 200 }));
      }
      if (url.includes('/api/v1/protocol/uploaded')) {
        return Promise.resolve(new Response(JSON.stringify([]), { status: 200 }));
      }
      if (url.endsWith('/api/v1/protocol/upload')) {
        return Promise.resolve(new Response(JSON.stringify(ocrProto), { status: 200 }));
      }
      return Promise.reject(new Error(`Unexpected URL: ${url}`));
    });
    vi.stubGlobal('fetch', fetchMock);

    const onProtocolLoaded = vi.fn();
    const { container } = render(
      <ProtocolUploadModal onClose={vi.fn()} onProtocolLoaded={onProtocolLoaded} />
    );

    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    const scannedPdf = new File(['%PDF-1.4\n' + 'x'.repeat(100)], 'scanned.pdf', {
      type: 'application/pdf',
    });
    fireEvent.change(fileInput, { target: { files: [scannedPdf] } });
    fireEvent.click(screen.getByRole('button', { name: /Extract & Analyze Protocol/i }));

    await waitFor(() => {
      expect(screen.getByText(/OCR \/ Scanned PDF Detected/i)).toBeTruthy();
    });
    expect(screen.queryByText(/^Protocol Structure Extracted$/i)).toBeNull();
  });
});
