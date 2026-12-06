import { useCallback, useEffect, useMemo, useState } from 'react';
import type { CSSProperties, FC } from 'react';
import { AgentAvatar } from './AgentAvatar';

export type OnboardingView = 'landing' | 'patient' | 'studio' | 'admin';

export interface OnboardingStep {
  id: string;
  targetId: string;
  title: string;
  note: string;
}

const PORTAL_STEPS: Record<'studio' | 'patient' | 'admin', OnboardingStep[]> = {
  studio: [
    {
      id: 'studio-upload',
      targetId: 'studio-upload',
      title: 'Upload Protocol PDF',
      note: 'Drop your protocol PDF or select a template here.',
    },
    {
      id: 'studio-tabs',
      targetId: 'studio-tabs',
      title: 'Studio Views',
      note: 'Switch Sandbox, Schedule, Burden, Benchmarks, and Audit.',
    },
    {
      id: 'studio-optimizer',
      targetId: 'studio-optimizer',
      title: 'AI Optimizer',
      note: 'Optimize eligibility rules with AI suggestions here.',
    },
    {
      id: 'studio-export',
      targetId: 'studio-export',
      title: 'Export Dossier',
      note: 'Export your feasibility summary report here.',
    },
    {
      id: 'ai-agent',
      targetId: 'ai-agent-launcher',
      title: 'AI Assistant',
      note: 'Click here to use the AI agent by text or voice.',
    },
  ],
  patient: [
    {
      id: 'patient-demo-btn',
      targetId: 'patient-demo-btn',
      title: 'Sample Profile',
      note: 'Load a sample patient profile here.',
    },
    {
      id: 'patient-form',
      targetId: 'patient-form',
      title: 'Clinical Parameters',
      note: 'Enter age, stage, and lab values here.',
    },
    {
      id: 'patient-screen-btn',
      targetId: 'patient-screen-btn',
      title: 'Trial Screening',
      note: 'Check matching clinical trials against your values here.',
    },
    {
      id: 'ai-agent',
      targetId: 'ai-agent-launcher',
      title: 'AI Assistant',
      note: 'Click here to ask the AI agent about any lab term.',
    },
  ],
  admin: [
    {
      id: 'admin-tabs',
      targetId: 'admin-tabs',
      title: 'Admin Consoles',
      note: 'Switch Ops, Users, Clinical Queue, and Audit here.',
    },
    {
      id: 'admin-studio-btn',
      targetId: 'admin-studio-btn',
      title: 'Doctor Studio',
      note: 'Jump into the Protocol Feasibility Studio here.',
    },
    {
      id: 'admin-refresh-btn',
      targetId: 'admin-refresh-btn',
      title: 'Live Refresh',
      note: 'Refresh live DuckDB health and audit verification here.',
    },
    {
      id: 'ai-agent',
      targetId: 'ai-agent-launcher',
      title: 'AI Assistant',
      note: 'Click here to ask the AI agent about audits or system ops.',
    },
  ],
};

interface MeasuredBox {
  top: number;
  left: number;
  width: number;
  height: number;
}

const CARD_WIDTH = 304;
const CARD_HEIGHT_ESTIMATE = 164;
const SPOTLIGHT_PAD = 6;
const VIEWPORT_MARGIN = 12;

function clamp(val: number, min: number, max: number): number {
  if (max < min) return min;
  return Math.max(min, Math.min(max, val));
}

function measureTarget(targetId: string): { element: HTMLElement | null; box: MeasuredBox | null } {
  if (typeof document === 'undefined') return { element: null, box: null };
  const el = document.querySelector<HTMLElement>(`[data-tour-id="${targetId}"]`);
  if (!el) return { element: null, box: null };
  const rect = el.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) {
    return { element: el, box: null };
  }
  return {
    element: el,
    box: {
      top: rect.top,
      left: rect.left,
      width: rect.width,
      height: rect.height,
    },
  };
}

function computePopoverStyle(target: MeasuredBox | null): CSSProperties {
  if (!target || typeof window === 'undefined') {
    return {
      top: '50%',
      left: '50%',
      transform: 'translate(-50%, -50%)',
      width: `min(${CARD_WIDTH}px, calc(100vw - 24px))`,
    };
  }

  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const safeWidth = Math.min(CARD_WIDTH, vw - VIEWPORT_MARGIN * 2);

  // Place alongside tall side-column panels (such as Patient Clinical Form) when space permits.
  if (target.height > vh * 0.5 && vw - (target.left + target.width) >= safeWidth + 24) {
    return {
      top: clamp(target.top + 16, VIEWPORT_MARGIN, vh - CARD_HEIGHT_ESTIMATE - VIEWPORT_MARGIN),
      left: target.left + target.width + 16,
      width: safeWidth,
    };
  }

  const spaceBelow = vh - (target.top + target.height + SPOTLIGHT_PAD);
  const placeBelow = spaceBelow >= CARD_HEIGHT_ESTIMATE + 14 || target.top < CARD_HEIGHT_ESTIMATE + 20;

  const top = placeBelow
    ? clamp(target.top + target.height + SPOTLIGHT_PAD + 12, VIEWPORT_MARGIN, vh - CARD_HEIGHT_ESTIMATE - VIEWPORT_MARGIN)
    : clamp(target.top - SPOTLIGHT_PAD - CARD_HEIGHT_ESTIMATE - 12, VIEWPORT_MARGIN, vh - CARD_HEIGHT_ESTIMATE - VIEWPORT_MARGIN);

  const alignedLeft = target.left + target.width / 2 - safeWidth / 2;
  const left = clamp(alignedLeft, VIEWPORT_MARGIN, vw - safeWidth - VIEWPORT_MARGIN);

  return {
    top,
    left,
    width: safeWidth,
  };
}

interface OnboardingSpotlightProps {
  activeView: OnboardingView;
  isOpen: boolean;
  onComplete: () => void;
}

const OnboardingSpotlightInner: FC<{
  activeView: 'patient' | 'studio' | 'admin';
  onComplete: () => void;
}> = ({ activeView, onComplete }) => {
  const [stepIndex, setStepIndex] = useState(0);
  const [targetBox, setTargetBox] = useState<MeasuredBox | null>(null);

  const steps = useMemo<OnboardingStep[]>(() => PORTAL_STEPS[activeView] || [], [activeView]);
  const activeStep = steps[stepIndex] ?? steps[0] ?? null;

  const refreshMeasurement = useCallback(() => {
    if (!activeStep) {
      setTargetBox(null);
      return;
    }
    const { box } = measureTarget(activeStep.targetId);
    setTargetBox(box);
  }, [activeStep]);

  // Scroll the highlighted control into view and track resize/scroll/lazy mount updates.
  useEffect(() => {
    if (!activeStep) return;

    const { element } = measureTarget(activeStep.targetId);
    if (element && typeof element.scrollIntoView === 'function') {
      const rect = element.getBoundingClientRect();
      if (rect.width > 0 && (rect.top < 64 || rect.bottom > window.innerHeight - 24)) {
        element.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
      }
    }

    const rafId = window.requestAnimationFrame(refreshMeasurement);
    // Delayed re-measure catches lazy-loaded FloatingAIAgent mounting & smooth scroll settling.
    const t1 = window.setTimeout(refreshMeasurement, 120);
    const t2 = window.setTimeout(refreshMeasurement, 360);

    window.addEventListener('resize', refreshMeasurement);
    window.addEventListener('scroll', refreshMeasurement, true);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
      window.removeEventListener('resize', refreshMeasurement);
      window.removeEventListener('scroll', refreshMeasurement, true);
    };
  }, [activeStep, refreshMeasurement]);

  // Escape shortcut exits the spotlight tour cleanly.
  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onComplete();
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [onComplete]);

  if (!activeStep) return null;

  const handleGotIt = () => {
    // Skip responsive-hidden steps in real viewports when moving forward.
    let nextIdx = stepIndex + 1;
    while (nextIdx < steps.length) {
      const candidate = steps[nextIdx];
      const { element, box } = measureTarget(candidate.targetId);
      const anyVisibleOnPage = Boolean(targetBox);
      if (anyVisibleOnPage && element && !box) {
        nextIdx += 1;
        continue;
      }
      break;
    }

    if (nextIdx >= steps.length) {
      onComplete();
      return;
    }
    setStepIndex(nextIdx);
  };

  const popoverStyle = computePopoverStyle(targetBox);

  return (
    <div className="fixed inset-0 z-[85] pointer-events-none" aria-live="polite">
      {/* Subtle scrim halo centered over highlighted feature when layout box exists */}
      {targetBox ? (
        <div
          data-testid="spotlight-ring"
          style={{
            top: targetBox.top - SPOTLIGHT_PAD,
            left: targetBox.left - SPOTLIGHT_PAD,
            width: targetBox.width + SPOTLIGHT_PAD * 2,
            height: targetBox.height + SPOTLIGHT_PAD * 2,
            boxShadow:
              '0 0 0 9999px rgba(9, 16, 12, 0.56), 0 0 0 4px rgba(228, 105, 77, 0.34)',
          }}
          className="fixed rounded-2xl border-2 border-terracotta-400 transition-all duration-300 pointer-events-none"
        />
      ) : (
        <div className="fixed inset-0 bg-[#09100C]/45 pointer-events-none" />
      )}

      {/* Compact Avatar Feature Note Card */}
      <div
        role="dialog"
        aria-modal="false"
        aria-label={`${activeStep.title} feature note`}
        style={popoverStyle}
        className="fixed z-[90] pointer-events-auto rounded-2xl bg-charcoal-950 text-white border border-sage-700/60 shadow-[0_20px_50px_-12px_rgba(0,0,0,0.65)] overflow-hidden transition-all duration-200"
      >
        <div className="h-1 bg-gradient-to-r from-sage-600 via-terracotta-500 to-amber-400" />
        <div className="p-3.5 space-y-2.5">
          <div className="flex items-center justify-between gap-2.5">
            <div className="flex items-center gap-2.5 min-w-0">
              <AgentAvatar isActive size="sm" />
              <div className="min-w-0">
                <h3 className="font-serif text-sm font-bold text-white leading-tight truncate">
                  {activeStep.title}
                </h3>
                <span className="text-[10px] font-mono text-sage-300">
                  {stepIndex + 1} / {steps.length}
                </span>
              </div>
            </div>

            <button
              type="button"
              onClick={onComplete}
              className="text-[11px] font-mono text-slate-400 hover:text-white px-1.5 py-0.5 rounded transition-colors cursor-pointer shrink-0"
            >
              Skip
            </button>
          </div>

          <p className="text-xs text-slate-200 leading-snug">{activeStep.note}</p>

          <div className="flex items-center justify-between gap-2 pt-0.5">
            <div className="flex items-center gap-1" aria-hidden="true">
              {steps.map((s, idx) => (
                <span
                  key={s.id}
                  className={`h-1.5 rounded-full transition-all ${
                    idx === stepIndex
                      ? 'w-4 bg-terracotta-500'
                      : idx < stepIndex
                        ? 'w-1.5 bg-sage-500'
                        : 'w-1.5 bg-white/20'
                  }`}
                />
              ))}
            </div>

            <button
              type="button"
              onClick={handleGotIt}
              className="px-4 py-1.5 rounded-xl bg-terracotta-600 hover:bg-terracotta-500 text-white text-xs font-semibold shadow-sm transition-colors cursor-pointer"
            >
              Got it
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

/**
 * First-login interactive feature spotlight guided by the ProtocolShield agent avatar.
 * Highlights one core control at a time with a crisp callout and a "Got it" progression button.
 */
export const OnboardingSpotlight: FC<OnboardingSpotlightProps> = ({
  activeView,
  isOpen,
  onComplete,
}) => {
  if (!isOpen || activeView === 'landing') return null;

  return <OnboardingSpotlightInner key={activeView} activeView={activeView} onComplete={onComplete} />;
};
