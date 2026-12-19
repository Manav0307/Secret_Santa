import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router'
import { createQueryClient } from './api/queryClient'
import { AppRoutes } from './App'
import { AuthProvider } from './auth/AuthProvider'
import { configureAmplify } from './auth/cognito'
import { FramedNotice } from './components/layout/FramedNotice'
import { ToastProvider } from './components/ui/ToastProvider'
import { isFramed } from './lib/framing'
import './styles/index.css'

const root = createRoot(document.getElementById('root')!)

if (isFramed()) {
  // Clickjacking protection: never render the app (or touch the session) inside a frame.
  root.render(<FramedNotice />)
} else {
  configureAmplify()
  const queryClient = createQueryClient()
  root.render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <AuthProvider>
            <ToastProvider>
              <AppRoutes />
            </ToastProvider>
          </AuthProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </StrictMode>,
  )
}
