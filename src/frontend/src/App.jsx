import { Navigate, Route, Routes } from 'react-router-dom'

import { PublicOnly, RequireAdmin, RequireAuth } from './components/auth/RouteGuards.jsx'
import AppShell from './components/layout/AppShell.jsx'
import AdminLoginPage from './pages/AdminLoginPage.jsx'
import ChatPage from './pages/ChatPage.jsx'
import DocumentsPage from './pages/DocumentsPage.jsx'
import LoginPage from './pages/LoginPage.jsx'
import PendingPage from './pages/PendingPage.jsx'
import RegisterPage from './pages/RegisterPage.jsx'
import RejectedPage from './pages/RejectedPage.jsx'
import UsersPage from './pages/UsersPage.jsx'

export default function App() {
  return (
    <Routes>
      <Route element={<PublicOnly />}>
        <Route path="login" element={<LoginPage />} />
        <Route path="login/admin" element={<AdminLoginPage />} />
        <Route path="register" element={<RegisterPage />} />
        <Route path="pending" element={<PendingPage />} />
        <Route path="rejected" element={<RejectedPage />} />
      </Route>

      <Route element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route index element={<ChatPage key="new" />} />
          <Route path="c/:conversationId" element={<ChatPage />} />
          <Route element={<RequireAdmin />}>
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="users" element={<UsersPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Route>
    </Routes>
  )
}
