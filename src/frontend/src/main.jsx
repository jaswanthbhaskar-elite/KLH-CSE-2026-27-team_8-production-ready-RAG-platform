import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'

import './styles/tokens.css'
import './styles/base.css'
import './styles/common.css'
import './styles/layout.css'
import './styles/chat.css'
import './styles/documents.css'
import './styles/auth.css'
import './styles/workspace.css'
import './styles/home.css'
import './styles/system.css'
import './styles/obsidian.css'
import './styles/studio.css'
import './styles/investigations.css'
import './styles/alerts.css'
import App from './App.jsx'
import { AuthProvider } from './context/AuthContext.jsx'
import { ToastProvider } from './context/ToastContext.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <ToastProvider>
          <App />
        </ToastProvider>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
)
