// Entry point: mounts <App/> into <div id="root"> in index.html.
import {StrictMode} from 'react';
import {createRoot} from 'react-dom/client';
import App from './App';
import './styles.css';

const root = document.getElementById('root');
if (!root) throw new Error('index.html has no <div id="root">');

// StrictMode runs extra checks in development only (e.g. mounts components twice to surface missing cleanups).
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
