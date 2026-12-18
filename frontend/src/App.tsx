import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider } from './contexts/AuthContext';
import { AppearanceProvider } from './contexts/AppearanceContext';
import { ConversationProvider } from './contexts/ConversationContext';
import Layout from './components/Layout';
import ProtectedRoute, { PlatformPermission } from './components/ProtectedRoute';
import PlatformLayout from './components/platform/PlatformLayout';
import ToastContainer from './components/common/ToastContainer';
import { PageLoader } from './ui';

// Every page is its own chunk: the first load ships only what the route needs.
const LoginPage = lazy(() => import('./pages/LoginPage'));
const RegisterPage = lazy(() => import('./pages/RegisterPage'));
const ForgotPasswordPage = lazy(() => import('./pages/ForgotPasswordPage'));
const ResetPasswordPage = lazy(() => import('./pages/ResetPasswordPage'));
const VerifyEmailPage = lazy(() => import('./pages/VerifyEmailPage'));
const AcceptInvitePage = lazy(() => import('./pages/AcceptInvitePage'));
const ChatPage = lazy(() => import('./pages/ChatPage'));
const ConversationsPage = lazy(() => import('./pages/ConversationsPage'));
const DocumentsPage = lazy(() => import('./pages/DocumentsPage'));
const DocumentEditorPage = lazy(() => import('./pages/DocumentEditorPage'));
const ProfilePage = lazy(() => import('./pages/ProfilePage'));
const AdminOverviewPage = lazy(() => import('./pages/admin/AdminDashboard'));
const MembersPage = lazy(() => import('./pages/admin/UserManagement'));
const UsagePage = lazy(() => import('./pages/admin/UsagePage'));
const AuditLogPage = lazy(() => import('./pages/admin/AuditLogPage'));
const AISettingsPage = lazy(() => import('./pages/admin/AISettingsPage'));
const EvaluationPage = lazy(() => import('./pages/admin/EvaluationPage'));
const EvalSetPage = lazy(() => import('./pages/admin/EvalSetPage'));
const CustomizationPage = lazy(() => import('./pages/admin/CustomizationPage'));
const PlatformOverviewPage = lazy(() => import('./pages/platform/PlatformOverviewPage'));
const OrganizationsPage = lazy(() => import('./pages/platform/OrganizationsPage'));
const OrganizationDetailPage = lazy(() => import('./pages/platform/OrganizationDetailPage'));
const StaffPage = lazy(() => import('./pages/platform/StaffPage'));
const PlatformAuditPage = lazy(() => import('./pages/platform/PlatformAuditPage'));
const PlatformSupportPage = lazy(() => import('./pages/platform/SupportPage'));
const SupportAccessPage = lazy(() => import('./pages/admin/SupportAccessPage'));
const KnowledgeAccessPage = lazy(() => import('./pages/admin/KnowledgeAccessPage'));
const DataExportPage = lazy(() => import('./pages/admin/DataExportPage'));

const admin = (page: JSX.Element) => <ProtectedRoute adminOnly>{page}</ProtectedRoute>;
const needs = (permission: string, page: JSX.Element) => <PlatformPermission permission={permission}>{page}</PlatformPermission>;

function AppRoutes() {
  return (
    <>
      <ToastContainer />
      <Suspense fallback={<PageLoader />}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />
          <Route path="/verify-email" element={<VerifyEmailPage />} />
          <Route path="/accept-invite" element={<AcceptInvitePage />} />

          {/* The platform console: Novera's staff only, apart from every organization. */}
          <Route
            path="/platform/*"
            element={
              <ProtectedRoute area="platform">
                <PlatformLayout>
                  <Suspense fallback={<PageLoader />}>
                    <Routes>
                      <Route index element={needs('platform.tenants.read', <PlatformOverviewPage />)} />
                      <Route path="organizations" element={needs('platform.tenants.read', <OrganizationsPage />)} />
                      <Route path="organizations/:organizationId" element={needs('platform.tenants.read', <OrganizationDetailPage />)} />
                      <Route path="support" element={needs('platform.support.request', <PlatformSupportPage />)} />
                      <Route path="staff" element={needs('platform.roles.manage', <StaffPage />)} />
                      <Route path="audit" element={needs('platform.audit.read', <PlatformAuditPage />)} />
                      <Route path="profile" element={<ProfilePage />} />
                      <Route path="*" element={<Navigate to="/platform" replace />} />
                    </Routes>
                  </Suspense>
                </PlatformLayout>
              </ProtectedRoute>
            }
          />

          <Route
            path="/*"
            element={
              <ProtectedRoute>
                <Layout>
                  <Suspense fallback={<PageLoader />}>
                    <Routes>
                      <Route path="/" element={<Navigate to="/chat" replace />} />
                      <Route path="/chat" element={<ChatPage />} />
                      <Route path="/chat/:conversationId" element={<ChatPage />} />
                      <Route path="/conversations" element={<ConversationsPage />} />
                      <Route path="/documents" element={admin(<DocumentsPage />)} />
                      <Route path="/documents/:documentId/edit" element={admin(<DocumentEditorPage />)} />
                      <Route path="/profile" element={<ProfilePage />} />

                      <Route path="/admin" element={admin(<AdminOverviewPage />)} />
                      <Route path="/admin/members" element={admin(<MembersPage />)} />
                      <Route path="/admin/knowledge" element={admin(<KnowledgeAccessPage />)} />
                      <Route path="/admin/usage" element={admin(<UsagePage />)} />
                      <Route path="/admin/audit" element={admin(<AuditLogPage />)} />
                      <Route path="/admin/ai" element={admin(<AISettingsPage />)} />
                      <Route path="/admin/customization" element={admin(<CustomizationPage />)} />
                      <Route path="/admin/evaluation" element={admin(<EvaluationPage />)} />
                      <Route path="/admin/evaluation/:setId" element={admin(<EvalSetPage />)} />
                      <Route path="/admin/support" element={admin(<SupportAccessPage />)} />
                      <Route path="/admin/data" element={admin(<DataExportPage />)} />
                      {/* Old bookmarks */}
                      <Route path="/admin/branding" element={<Navigate to="/admin/customization" replace />} />
                      <Route path="/admin/users" element={<Navigate to="/admin/members" replace />} />
                      <Route path="*" element={<Navigate to="/chat" replace />} />
                    </Routes>
                  </Suspense>
                </Layout>
              </ProtectedRoute>
            }
          />
        </Routes>
      </Suspense>
    </>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppearanceProvider>
        <ConversationProvider>
          <AppRoutes />
        </ConversationProvider>
      </AppearanceProvider>
    </AuthProvider>
  );
}
