import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './index.css'
import './theme.css'

// light / dark, remembered per browser (default: the system setting)
const saved = localStorage.getItem('bodyprot-theme')
document.documentElement.dataset.theme =
  saved === 'light' || saved === 'dark' ? saved : window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
