// "Copy link": puts the page's address on the clipboard (every scenario is a link: ui/sim/simState.ts) and says so in the
// button itself for a moment, and to screen readers. Both labels are always laid out, so the button never changes size.
import {useEffect, useState} from 'react';

export type CopyState = 'idle' | 'copied' | 'failed';

/** How long the confirmation stays. */
export const COPIED_MS = 1500;

export const COPY_LABELS: Record<CopyState, string> = {idle: 'Copy link', copied: 'Link copied ✓', failed: 'Could not copy'};

/** Copy, and say how it went. No clipboard (an insecure page) or a refused permission is "failed", never an error. */
export async function copyText(text: string, clipboard: Pick<Clipboard, 'writeText'> | undefined): Promise<CopyState> {
  try {
    if (!clipboard) return 'failed';
    await clipboard.writeText(text);
    return 'copied';
  } catch {
    return 'failed';
  }
}

export function CopyLink() {
  const [{state, turn}, setCopy] = useState<{state: CopyState; turn: number}>({state: 'idle', turn: 0});
  useEffect(() => {
    if (state === 'idle') return;
    const timer = window.setTimeout(() => setCopy((c) => ({...c, state: 'idle'})), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [state, turn]); // `turn`: a second click restarts the time
  const onClick = async () => {
    const result = await copyText(window.location.href, navigator.clipboard);
    setCopy((c) => ({state: result, turn: c.turn + 1}));
  };
  return (
    <>
      <button type="button" className="copy-link" onClick={() => void onClick()}>
        {(Object.keys(COPY_LABELS) as CopyState[]).map((label) => (
          <span key={label} className={label === state ? 'shown' : undefined} aria-hidden={label !== state}>
            {COPY_LABELS[label]}
          </span>
        ))}
      </button>
      <span className="visually-hidden" aria-live="polite">
        {state === 'idle' ? '' : COPY_LABELS[state].replace(' ✓', '')}
      </span>
    </>
  );
}
