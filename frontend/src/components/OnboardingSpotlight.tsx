import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties, FC } from 'react';
import { ArrowLeft, ArrowRight, CheckCircle2, Compass, Sparkles, X } from 'lucide-react';
import { AgentAvatar } from './AgentAvatar';
import {
  PORTAL_STEPS,
  VIEW_WELCOME_META,
  type OnboardingStep,
  type OnboardingView,
} from './onboardingSteps';

type TutorialPhase = 'welcome' | 'tour' | 'complete';

interface MeasuredBox {
  top: number;
  left: number;
  width: number;
  height: number;
}

interface CardDimensions {
  width: number;
  height: number;
}

const DEFAULT_CARD_WIDTH = 340;
const DEFAULT_CARD_HEIGHT = 270;
const SPOTLIGHT_PAD = 8;
const POPOVER_GAP = 14;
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

function overlapArea(a: MeasuredBox, b: MeasuredBox): number {
  const xOverlap = Math.max(0, Math.min(a.left + a.width, b.left + b.width) - Math.max(a.left, b.left));
  const yOverlap = Math.max(0, Math.min(a.top + a.height, b.top + b.height) - Math.max(a.top, b.top));
  return xOverlap * yOverlap;
}

function computePopoverStyle(target: MeasuredBox | null, cardSize: CardDimensions): CSSProperties {
  if (!target || typeof window === 'undefined') {
    return {
      top: '50%',
      left: '50%',
      transform: 'translate(-50%, -50%)',
      width: `min(${DEFAULT_CARD_WIDTH}px, calc(100vw - 24px))`,
      maxHeight: 'calc(100vh - 24px)',
    };
  }

  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const safeWidth = Math.min(DEFAULT_CARD_WIDTH, vw - VIEWPORT_MARGIN * 2);
  const safeHeight = Math.min(cardSize.height || DEFAULT_CARD_HEIGHT, vh - VIEWPORT_MARGIN * 2);

  const spot: MeasuredBox = {
    top: target.top - SPOTLIGHT_PAD,
    left: target.left - SPOTLIGHT_PAD,
    width: target.width + SPOTLIGHT_PAD * 2,
    height: target.height + SPOTLIGHT_PAD * 2,
  };

  const centeredLeft = clamp(
    target.left + target.width / 2 - safeWidth / 2,
    VIEWPORT_MARGIN,
    vw - safeWidth - VIEWPORT_MARGIN
  );
  const centeredTop = clamp(
    target.top + 12,
    VIEWPORT_MARGIN,
    vh - safeHeight - VIEWPORT_MARGIN
  );

  // Candidate non-overlapping placements ordered by UX preference.
  const candidates: Array<{ top: number; left: number; fits: boolean }> = [
    // Below target
    {
      top: spot.top + spot.height + POPOVER_GAP,
      left: centeredLeft,
      fits: spot.top + spot.height + POPOVER_GAP + safeHeight <= vh - VIEWPORT_MARGIN,
    },
    // Above target
    {
      top: spot.top - POPOVER_GAP - safeHeight,
      left: centeredLeft,
      fits: spot.top - POPOVER_GAP - safeHeight >= VIEWPORT_MARGIN,
    },
    // Right of target
    {
      top: centeredTop,
      left: spot.left + spot.width + POPOVER_GAP,
      fits: spot.left + spot.width + POPOVER_GAP + safeWidth <= vw - VIEWPORT_MARGIN,
    },
    // Left of target
    {
      top: centeredTop,
      left: spot.left - POPOVER_GAP - safeWidth,
      fits: spot.left - POPOVER_GAP - safeWidth >= VIEWPORT_MARGIN,
    },
  ];

  const cleanFit = candidates.find((c) => c.fits);
  if (cleanFit) {
    return {
      top: clamp(cleanFit.top, VIEWPORT_MARGIN, vh - safeHeight - VIEWPORT_MARGIN),
      left: clamp(cleanFit.left, VIEWPORT_MARGIN, vw - safeWidth - VIEWPORT_MARGIN),
      width: safeWidth,
      maxHeight: `calc(100vh - ${VIEWPORT_MARGIN * 2}px)`,
    };
  }

  // Fallback for tall elements on compact viewports: pick the clamped candidate
  // (preferring bottom or top dock) with the smallest overlap against the spotlight.
  const dockedOptions = [
    { top: vh - safeHeight - VIEWPORT_MARGIN, left: centeredLeft },
    { top: VIEWPORT_MARGIN, left: centeredLeft },
    ...candidates.map((c) => ({
      top: clamp(c.top, VIEWPORT_MARGIN, vh - safeHeight - VIEWPORT_MARGIN),
      left: clamp(c.left, VIEWPORT_MARGIN, vw - safeWidth - VIEWPORT_MARGIN),
    })),
  ];

  let best = dockedOptions[0];
  let bestOverlap = Infinity;
  for (const option of dockedOptions) {
    const area = overlapArea(
      { top: option.top, left: option.left, width: safeWidth, height: safeHeight },
      spot
    );
    if (area < bestOverlap) {
      bestOverlap = area;
      best = option;
    }
  }

  return {
    top: best.top,
    left: best.left,
    width: safeWidth,
    maxHeight: `calc(100vh - ${VIEWPORT_MARGIN * 2}px)`,
  };
}

interface OnboardingSpotlightProps {
  activeView: OnboardingView;
  isOpen: boolean;
  startDirectly?: boolean;
  onComplete: () => void;
}

const OnboardingSpotlightInner: FC<{
  activeView: OnboardingView;
  startDirectly: boolean;
  onComplete: () => void;
}> = ({ activeView, startDirectly, onComplete }) => {
  const [phase, setPhase] = useState<TutorialPhase>(startDirectly ? 'tour' : 'welcome');
  const [stepIndex, setStepIndex] = useState(0);
  const [targetBox, setTargetBox] = useState<MeasuredBox | null>(() => {
    if (!startDirectly) return null;
    const first = PORTAL_STEPS[activeView]?.[0];
    return first ? measureTarget(first.targetId).box : null;
  });
  const [cardSize, setCardSize] = useState<CardDimensions>({
    width: DEFAULT_CARD_WIDTH,
    height: DEFAULT_CARD_HEIGHT,
  });
  const cardRef = useRef<HTMLDivElement | null>(null);

  const steps = useMemo<OnboardingStep[]>(() => PORTAL_STEPS[activeView] || [], [activeView]);
  const welcomeMeta = VIEW_WELCOME_META[activeView];

  const isTargetAvailable = useCallback(
    (step: OnboardingStep, hasAnyVisibleTarget: boolean): boolean => {
      const { element, box } = measureTarget(step.targetId);
      if (!hasAnyVisibleTarget) return true;
      return Boolean(element && box);
    },
    []
  );

  const activeStep = steps[stepIndex] ?? steps[0] ?? null;

  const refreshMeasurement = useCallback(() => {
    if (phase !== 'tour' || !activeStep) {
      setTargetBox(null);
      return;
    }
    const { box } = measureTarget(activeStep.targetId);
    setTargetBox(box);
    if (cardRef.current) {
      const cardRect = cardRef.current.getBoundingClientRect();
      if (cardRect.width > 0 && cardRect.height > 0) {
        setCardSize((prev) =>
          Math.abs(prev.width - cardRect.width) > 2 || Math.abs(prev.height - cardRect.height) > 2
            ? { width: cardRect.width, height: cardRect.height }
            : prev
        );
      }
    }
  }, [phase, activeStep]);

  // Scroll highlighted element into a viewport band that leaves room for the tooltip without overlapping.
  useEffect(() => {
    if (phase !== 'tour' || !activeStep) return;

    const { element } = measureTarget(activeStep.targetId);
    if (element) {
      const rect = element.getBoundingClientRect();
      if (rect.width > 0) {
        const vh = window.innerHeight || 800;
        const headerSafeTop = window.innerWidth < 640 ? 76 : 92;
        const currentCardHeight =
          cardRef.current?.getBoundingClientRect().height || DEFAULT_CARD_HEIGHT;
        const neededCardSpace = currentCardHeight + POPOVER_GAP + VIEWPORT_MARGIN + SPOTLIGHT_PAD;
        const spaceBelow = vh - rect.bottom - SPOTLIGHT_PAD;
        const spaceAbove = rect.top - headerSafeTop - SPOTLIGHT_PAD;
        const fitsSide =
          window.innerWidth - (rect.right + SPOTLIGHT_PAD + POPOVER_GAP) >= DEFAULT_CARD_WIDTH + VIEWPORT_MARGIN ||
          rect.left - SPOTLIGHT_PAD - POPOVER_GAP >= DEFAULT_CARD_WIDTH + VIEWPORT_MARGIN;

        const isOutOfView = rect.top < headerSafeTop || rect.bottom > vh - VIEWPORT_MARGIN;
        const needsBetterFraming = !fitsSide && spaceBelow < neededCardSpace && spaceAbove < neededCardSpace;

        if (isOutOfView || needsBetterFraming) {
          if (typeof window.scrollTo === 'function' && rect.height + neededCardSpace <= vh - headerSafeTop) {
            const targetTopInDoc = rect.top + window.scrollY;
            window.scrollTo({
              top: Math.max(0, targetTopInDoc - headerSafeTop - SPOTLIGHT_PAD),
              behavior: 'smooth',
            });
          } else if (typeof element.scrollIntoView === 'function') {
            element.scrollIntoView({
              behavior: 'smooth',
              block: rect.height > vh * 0.5 ? 'start' : 'center',
              inline: 'nearest',
            });
          }
        }
      }
    }

    const rafId = window.requestAnimationFrame(refreshMeasurement);
    const t1 = window.setTimeout(refreshMeasurement, 140);
    const t2 = window.setTimeout(refreshMeasurement, 380);
    const t3 = window.setTimeout(refreshMeasurement, 680);

    let resizeObserver: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined' && element) {
      resizeObserver = new ResizeObserver(refreshMeasurement);
      resizeObserver.observe(element);
    }

    window.addEventListener('resize', refreshMeasurement);
    window.addEventListener('scroll', refreshMeasurement, true);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.clearTimeout(t1);
      window.clearTimeout(t2);
      window.clearTimeout(t3);
      resizeObserver?.disconnect();
      window.removeEventListener('resize', refreshMeasurement);
      window.removeEventListener('scroll', refreshMeasurement, true);
    };
  }, [phase, activeStep, refreshMeasurement]);

  const handleStartTutorial = useCallback(() => {
    setStepIndex(0);
    setPhase('tour');
  }, []);

  const handleNext = useCallback(() => {
    const anyVisibleOnPage = steps.some((s) => Boolean(measureTarget(s.targetId).box));
    let nextIdx = stepIndex + 1;
    while (nextIdx < steps.length && !isTargetAvailable(steps[nextIdx], anyVisibleOnPage)) {
      nextIdx += 1;
    }
    if (nextIdx >= steps.length) {
      setPhase('complete');
      return;
    }
    setStepIndex(nextIdx);
  }, [stepIndex, steps, isTargetAvailable]);

  const handlePrevious = useCallback(() => {
    const anyVisibleOnPage = steps.some((s) => Boolean(measureTarget(s.targetId).box));
    let prevIdx = stepIndex - 1;
    while (prevIdx >= 0 && !isTargetAvailable(steps[prevIdx], anyVisibleOnPage)) {
      prevIdx -= 1;
    }
    if (prevIdx >= 0) {
      setStepIndex(prevIdx);
    }
  }, [stepIndex, steps, isTargetAvailable]);

  // Keyboard navigation: Escape exits, ArrowRight/ArrowLeft step forward/backward.
  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onComplete();
        return;
      }
      if (phase === 'tour') {
        if (e.key === 'ArrowRight') {
          e.preventDefault();
          handleNext();
        } else if (e.key === 'ArrowLeft') {
          e.preventDefault();
          handlePrevious();
        }
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [phase, onComplete, handleNext, handlePrevious]);

  // Welcome Popup
  if (phase === 'welcome') {
    return (
      <div
        className="fixed inset-0 z-[90] flex items-center justify-center p-4 bg-[#09100C]/60 backdrop-blur-[2px]"
        aria-live="polite"
      >
        <div
          role="dialog"
          aria-modal="true"
          aria-label={welcomeMeta.heading}
          className="tour-card-animate w-full max-w-md rounded-3xl bg-charcoal-950 text-white border border-sage-700/60 shadow-[0_25px_65px_-12px_rgba(0,0,0,0.75)] overflow-hidden"
        >
          <div className="h-1.5 bg-gradient-to-r from-sage-600 via-terracotta-500 to-amber-400" />
          <div className="p-6 space-y-5">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <AgentAvatar isActive size="md" />
                <div>
                  <span className="inline-flex items-center gap-1 text-[10px] font-mono uppercase tracking-widest text-terracotta-300 font-semibold">
                    <Compass className="h-3 w-3" />
                    <span>{welcomeMeta.badge}</span>
                  </span>
                  <h2 className="font-serif text-xl font-bold text-white leading-tight mt-0.5">
                    {welcomeMeta.heading}
                  </h2>
                </div>
              </div>
              <button
                type="button"
                onClick={onComplete}
                aria-label="Close welcome dialog"
                className="p-1.5 rounded-full text-slate-400 hover:text-white hover:bg-white/10 transition-colors cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <p className="text-sm text-slate-200 leading-relaxed">
              {welcomeMeta.description}
            </p>

            <div className="rounded-2xl bg-white/5 border border-white/10 p-3.5 text-xs text-slate-300 space-y-1.5">
              <div className="flex items-center gap-2 text-sage-300 font-semibold">
                <Sparkles className="h-3.5 w-3.5 shrink-0" />
                <span>{steps.length}-step interactive walkthrough</span>
              </div>
              <p className="text-[11px] text-slate-400 leading-snug">
                Learn what each control does, why it matters, and how to interact with it—or skip anytime.
              </p>
            </div>

            <div className="flex flex-col-reverse sm:flex-row sm:items-center sm:justify-end gap-2.5 pt-1">
              <button
                type="button"
                onClick={onComplete}
                className="w-full sm:w-auto px-4 py-2.5 rounded-xl border border-white/20 text-xs font-semibold text-slate-200 hover:text-white hover:bg-white/10 transition-colors cursor-pointer"
              >
                Skip
              </button>
              <button
                type="button"
                onClick={handleStartTutorial}
                className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-5 py-2.5 rounded-xl bg-terracotta-600 hover:bg-terracotta-500 text-white text-xs font-semibold shadow-md transition-colors cursor-pointer"
              >
                <span>Start Tutorial</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // Completion Screen
  if (phase === 'complete') {
    return (
      <div
        className="fixed inset-0 z-[90] flex items-center justify-center p-4 bg-[#09100C]/60 backdrop-blur-[2px]"
        aria-live="polite"
      >
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Tutorial Complete"
          className="tour-card-animate w-full max-w-md rounded-3xl bg-charcoal-950 text-white border border-sage-600/70 shadow-[0_25px_65px_-12px_rgba(0,0,0,0.75)] overflow-hidden"
        >
          <div className="h-1.5 bg-gradient-to-r from-sage-500 via-emerald-400 to-terracotta-500" />
          <div className="p-6 text-center space-y-4">
            <div className="mx-auto h-12 w-12 rounded-2xl bg-sage-600/20 border border-sage-500/40 flex items-center justify-center text-sage-300">
              <CheckCircle2 className="h-6 w-6" />
            </div>

            <div className="space-y-2">
              <span className="text-[10px] font-mono uppercase tracking-widest text-sage-300 font-semibold block">
                Guided Tour Complete
              </span>
              <h2 className="font-serif text-lg sm:text-xl font-bold text-white leading-snug">
                You&apos;re all set! You now know how to use the application.
              </h2>
              <p className="text-xs text-slate-300 leading-relaxed">
                You can reopen this walkthrough anytime from the header or account menu.
              </p>
            </div>

            <div className="flex flex-col-reverse sm:flex-row items-center justify-center gap-2.5 pt-2">
              <button
                type="button"
                onClick={handleStartTutorial}
                className="w-full sm:w-auto px-4 py-2.5 rounded-xl border border-white/20 text-xs font-semibold text-slate-200 hover:text-white hover:bg-white/10 transition-colors cursor-pointer"
              >
                Replay Steps
              </button>
              <button
                type="button"
                onClick={onComplete}
                className="w-full sm:w-auto inline-flex items-center justify-center gap-1.5 px-6 py-2.5 rounded-xl bg-terracotta-600 hover:bg-terracotta-500 text-white text-xs font-semibold shadow-md transition-colors cursor-pointer"
              >
                <span>Start Exploring</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (!activeStep) return null;

  const isFirstStep = stepIndex === 0;
  const isLastStep = stepIndex >= steps.length - 1;
  const popoverStyle = computePopoverStyle(targetBox, cardSize);

  return (
    <div className="fixed inset-0 z-[85] pointer-events-none" aria-live="polite">
      {/* Spotlight halo over highlighted element while slightly dimming the rest of the screen */}
      {targetBox ? (
        <div
          data-testid="spotlight-ring"
          style={{
            top: targetBox.top - SPOTLIGHT_PAD,
            left: targetBox.left - SPOTLIGHT_PAD,
            width: targetBox.width + SPOTLIGHT_PAD * 2,
            height: targetBox.height + SPOTLIGHT_PAD * 2,
            boxShadow:
              '0 0 0 9999px rgba(9, 16, 12, 0.58), 0 0 0 4px rgba(228, 105, 77, 0.42)',
          }}
          className="fixed rounded-2xl border-2 border-terracotta-400 transition-all duration-300 ease-out pointer-events-none"
        />
      ) : (
        <div className="fixed inset-0 bg-[#09100C]/50 pointer-events-none transition-opacity duration-300" />
      )}

      {/* Non-overlapping Guided Tour Tooltip Card */}
      <div
        ref={cardRef}
        role="dialog"
        aria-modal="false"
        aria-label={`${activeStep.title} tutorial step`}
        style={popoverStyle}
        className="tour-card-animate fixed z-[90] pointer-events-auto rounded-2xl bg-charcoal-950 text-white border border-sage-700/60 shadow-[0_20px_50px_-12px_rgba(0,0,0,0.7)] overflow-y-auto transition-all duration-250 ease-out"
      >
        <div className="h-1 bg-gradient-to-r from-sage-600 via-terracotta-500 to-amber-400" />
        <div className="p-3.5 space-y-2.5">
          {/* Header: Avatar, Title, Progress Label, Skip Tutorial */}
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-center gap-2.5 min-w-0">
              <AgentAvatar isActive size="sm" />
              <div className="min-w-0">
                <span className="text-[10px] font-mono text-sage-300 uppercase tracking-wider block">
                  Step {stepIndex + 1} of {steps.length}
                </span>
                <h3 className="font-serif text-sm font-bold text-white leading-tight">
                  {activeStep.title}
                </h3>
              </div>
            </div>

            <button
              type="button"
              onClick={onComplete}
              className="text-[11px] font-mono text-slate-300 hover:text-white px-2 py-0.5 rounded-lg hover:bg-white/10 transition-colors cursor-pointer shrink-0"
            >
              Skip Tutorial
            </button>
          </div>

          {/* What / Why / How Structured Explanation */}
          <div className="space-y-1 text-[11px] leading-snug bg-white/5 border border-white/10 rounded-xl p-2.5">
            <p className="text-slate-100">
              <span className="font-mono text-[10px] uppercase text-terracotta-300 font-semibold mr-1.5">
                What:
              </span>
              {activeStep.what}
            </p>
            <p className="text-slate-300">
              <span className="font-mono text-[10px] uppercase text-sage-300 font-semibold mr-1.5">
                Why:
              </span>
              {activeStep.why}
            </p>
            <p className="text-slate-200">
              <span className="font-mono text-[10px] uppercase text-amber-300 font-semibold mr-1.5">
                How:
              </span>
              {activeStep.how}
            </p>
          </div>

          {/* Progress Indicators */}
          <div className="flex items-center gap-1" aria-hidden="true">
            {steps.map((s, idx) => (
              <span
                key={s.id}
                className={`h-1.5 rounded-full transition-all duration-200 ${
                  idx === stepIndex
                    ? 'flex-1 bg-terracotta-500'
                    : idx < stepIndex
                      ? 'w-2.5 bg-sage-500'
                      : 'w-2.5 bg-white/20'
                }`}
              />
            ))}
          </div>

          {/* Controls: Previous + Next / Finish */}
          <div className="flex items-center justify-between gap-2 pt-0.5">
            <button
              type="button"
              onClick={handlePrevious}
              disabled={isFirstStep}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl border border-white/15 text-xs font-semibold text-slate-200 hover:bg-white/10 disabled:opacity-40 disabled:cursor-not-allowed transition-colors cursor-pointer"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              <span>Previous</span>
            </button>

            <button
              type="button"
              onClick={handleNext}
              className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl bg-terracotta-600 hover:bg-terracotta-500 text-white text-xs font-semibold shadow-sm transition-colors cursor-pointer"
            >
              <span>{isLastStep ? 'Finish' : 'Next'}</span>
              {isLastStep ? (
                <CheckCircle2 className="h-3.5 w-3.5" />
              ) : (
                <ArrowRight className="h-3.5 w-3.5" />
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

/**
 * Interactive Guided Tour with Welcome Screen, Spotlight Walkthrough, Progress Controls,
 * Completion Message, and Replay Support across all ProtocolShield views.
 */
export const OnboardingSpotlight: FC<OnboardingSpotlightProps> = ({
  activeView,
  isOpen,
  startDirectly = false,
  onComplete,
}) => {
  if (!isOpen) return null;

  return (
    <OnboardingSpotlightInner
      key={`${activeView}-${startDirectly ? 'direct' : 'welcome'}`}
      activeView={activeView}
      startDirectly={startDirectly}
      onComplete={onComplete}
    />
  );
};
