// "Glossary": every term of src/content/glossary.ts in one list, for readers on a phone (no hover) or with a screen
// reader, and for anyone who wants them all at once.
import {useRef} from 'react';
import {glossaryEntries} from '../content/glossary';

export function Glossary() {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button type="button" className="corner-button" onClick={() => dialog.current?.showModal()}>
        Glossary
      </button>
      {/* <dialog> + showModal(): the browser keeps focus inside, Escape closes it, focus returns to the button. */}
      <dialog ref={dialog} className="dialog" aria-labelledby="glossary-title">
        <h2 id="glossary-title">Glossary</h2>
        <dl className="glossary">
          {glossaryEntries().map((entry) => (
            <div key={entry.id}>
              <dt>{entry.term}</dt>
              <dd>
                {entry.definition}
                {entry.source && <span className="term-source">Source: {entry.source}</span>}
              </dd>
            </div>
          ))}
        </dl>
        <form method="dialog">
          <button type="submit" className="dialog-close">Close</button>
        </form>
      </dialog>
    </>
  );
}
