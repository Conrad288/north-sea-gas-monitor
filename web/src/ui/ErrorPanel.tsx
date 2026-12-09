// Shown instead of the map when a file could not be loaded or the map could not start: which file, and why.
// A blank globe would hide the problem; this names it.
import type {FileProblem} from '../data/load';

export function ErrorPanel({files}: {files: FileProblem[]}) {
  return (
    <div className="error-panel" role="alert">
      <h2>The map could not be shown</h2>
      {files.map(({file, problems}) => (
        <section key={file}>
          <h3>{file}</h3>
          <ul>
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </section>
      ))}
      <p className="error-hint">
        Locally: run <code>npm run dev</code> from <code>web/</code> (it copies <code>data/public/</code> first), then
        check the browser console and network tab.
      </p>
    </div>
  );
}
