import React from 'react';
import ReactDOM from 'react-dom/client';
import { AuthApp } from './AuthApp';
import './styles/tokens.css';
import './styles/auth.css';
import './styles/workspace.css';
import './styles/spatial.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AuthApp />
  </React.StrictMode>
);
