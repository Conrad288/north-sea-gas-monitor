// The guided tour's card: "Step n of 4", a title, two or three short paragraphs, and Back / Next / Skip. The camera
// moves with each card (App.tsx sends the card's camera target to the map; a cut under reduced motion).
//
// Keyboard: Tab between the buttons; Right arrow = Next, Left arrow = Back, Escape = Skip. A non-modal dialog: the
// map and the panels stay usable while it is open. Focus moves to the card when it opens.
import {useEffect, useId, useRef} from 'react';
import {TOUR_TEXT} from '../../content/tour';
import {nextStep, previousStep, stepLabel, type TourStep} from './tourSteps';

interface TourProps {
  steps: TourStep[];
  step: number;
  onStep: (step: number) => void;
  /** The tour ends: Done on the last card, Skip, or Escape. */
  onClose: () => void;
}

export function Tour({steps, step, onStep, onClose}: TourProps) {
  const titleId = useId();
  const card = useRef<HTMLElement>(null);
  const current = steps[step]!;
  const next = nextStep(step, steps.length);
  const goNext = () => (next === null ? onClose() : onStep(next));
  const goBack = () => onStep(previousStep(step));

  // When the tour opens, move focus to the card, so the keys work and a screen reader reads the first card.
  useEffect(() => card.current?.focus(), []);

  return (
    <section
      ref={card}
      className="tour"
      role="dialog"
      aria-modal="false"
      aria-labelledby={titleId}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key === 'Escape') onClose();
        else if (event.key === 'ArrowRight') goNext();
        else if (event.key === 'ArrowLeft') goBack();
        else return;
        event.preventDefault();
      }}
    >
      {/* aria-live: a screen reader reads each new card as Next or Back changes it. */}
      <div aria-live="polite">
        <p className="tour-count">{stepLabel(step, steps.length)}</p>
        <h2 id={titleId}>{current.title}</h2>
        {current.body.map((paragraph) => (
          <p key={paragraph}>{paragraph}</p>
        ))}
        {current.sources && current.sources.length > 0 && (
          <p className="tour-source">
            {TOUR_TEXT.source}:{' '}
            {current.sources.map((source, i) => (
              <span key={source.url}>
                {i > 0 && '; '}
                <a href={source.url} target="_blank" rel="noopener noreferrer">
                  {source.label}
                </a>
              </span>
            ))}
          </p>
        )}
      </div>
      <div className="tour-actions">
        <button type="button" className="tour-skip" onClick={onClose}>
          {TOUR_TEXT.buttons.skip}
        </button>
        <span className="tour-dots" aria-hidden="true">
          {steps.map((_, i) => (
            <i key={i} className={i === step ? 'on' : ''} />
          ))}
        </span>
        {/* aria-disabled, not disabled: a disabled button would drop the keyboard focus on the first card. */}
        <button type="button" onClick={goBack} aria-disabled={step === 0}>
          {TOUR_TEXT.buttons.back}
        </button>
        <button type="button" className="tour-next" onClick={goNext}>
          {next === null ? TOUR_TEXT.buttons.done : TOUR_TEXT.buttons.next}
        </button>
      </div>
    </section>
  );
}
