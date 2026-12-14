import { Navigate, Route, Routes } from 'react-router-dom'

import { PublicOnly, RequireAdmin, RequireAuth, RequireStudent } from './components/auth/RouteGuards.jsx'
import AppShell from './components/layout/AppShell.jsx'
import AdminLoginPage from './pages/AdminLoginPage.jsx'
import AnalyticsPage from './pages/AnalyticsPage.jsx'
import ChatPage from './pages/ChatPage.jsx'
import DocumentsPage from './pages/DocumentsPage.jsx'
import HomePage from './pages/HomePage.jsx'
import InvestigationsPage from './pages/InvestigationsPage.jsx'
import LibraryPage from './pages/LibraryPage.jsx'
import LoginPage from './pages/LoginPage.jsx'
import NotificationsPage from './pages/NotificationsPage.jsx'
import PendingPage from './pages/PendingPage.jsx'
import RegisterPage from './pages/RegisterPage.jsx'
import RejectedPage from './pages/RejectedPage.jsx'
import SavedPage from './pages/SavedPage.jsx'
import StudentAlertsPage from './pages/StudentAlertsPage.jsx'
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
          <Route index element={<HomePage />} />
          <Route path="chat" element={<ChatPage key="new" />} />
          <Route path="c/:conversationId" element={<ChatPage />} />
          <Route path="library" element={<LibraryPage />} />
          <Route path="saved" element={<SavedPage />} />
          <Route element={<RequireStudent />}>
            <Route path="notifications" element={<NotificationsPage />} />
          </Route>
          <Route element={<RequireAdmin />}>
            <Route path="student-alerts" element={<StudentAlertsPage />} />
            <Route path="analytics" element={<AnalyticsPage />} />
            <Route path="investigations" element={<InvestigationsPage />} />
            <Route path="investigations/:investigationId" element={<InvestigationsPage />} />
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="users" element={<UsersPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Route>
    </Routes>
  )
}
