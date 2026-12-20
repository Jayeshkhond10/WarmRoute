import {
  AlertCircle,
  Building2,
  HeartHandshake,
  LogIn,
  Package,
  RefreshCw,
  ShieldCheck,
  Truck,
} from 'lucide-react';
import { getCognitoConfig } from '../api/cognito.js';
import { DEMO_ROLE_PRESETS, useAuth } from '../context/AuthContext.jsx';

const ROLE_ICONS = {
  admin: ShieldCheck,
  donor: Package,
  shelter: Building2,
  volunteer: Truck,
};

export default function Login() {
  const {
    systemState,
    systemError,
    authError,
    systemStatus,
    isDemoMode,
    isProductionMode,
    refreshSystemStatus,
    signInDemo,
    signInCognito,
  } = useAuth();

  const cognitoCfg = getCognitoConfig();

  return (
    <div className="login-page">
      <div className="login-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 14 }}>
          <div className="brand-mark" style={{ width: 42, height: 42 }}>
            <HeartHandshake size={22} />
          </div>
          <div>
            <h1 style={{ fontSize: 22, fontWeight: 700, color: '#0f223d' }}>WarmRoute</h1>
            <p style={{ fontSize: 13, color: '#64748b' }}>
              The right warmth. The right place. At the right time.
            </p>
          </div>
        </div>

        <p style={{ fontSize: 13.5, color: '#475569', marginBottom: 18 }}>
          Humanitarian winter relief coordination connecting donors, NGOs, shelters, and volunteers with explainable resource matching and verified delivery tracking.
        </p>

        {authError && (
          <div className="alert alert-danger">
            <AlertCircle size={16} style={{ flexShrink: 0 }} />
            <span>{authError}</span>
          </div>
        )}

        {systemState === 'loading' && (
          <div className="alert alert-info">
            <RefreshCw size={16} style={{ flexShrink: 0 }} />
            <span>Connecting to WarmRoute backend and verifying environment configuration…</span>
          </div>
        )}

        {systemState === 'unreachable' && (
          <div className="stack-sm">
            <div className="alert alert-danger" style={{ marginBottom: 6 }}>
              <AlertCircle size={17} style={{ flexShrink: 0 }} />
              <div>
                <strong>API Service Unavailable</strong>
                <p style={{ marginTop: 4, fontSize: 12.5 }}>
                  {systemError || 'Cannot reach the WarmRoute backend API.'}
                </p>
                <p style={{ marginTop: 4, fontSize: 12 }}>
                  WarmRoute will not switch to sample data or demo sign-in when the backend is unreachable.
                </p>
              </div>
            </div>
            <button type="button" className="btn btn-primary" onClick={() => refreshSystemStatus(false)}>
              <RefreshCw size={15} /> Retry Connection
            </button>
          </div>
        )}

        {systemState === 'ready' && isProductionMode && (
          <div className="stack-md">
            <div
              style={{
                border: '1px solid #e2e8f0',
                borderRadius: 8,
                padding: 16,
                background: '#f8fafc',
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
                <strong style={{ fontSize: 14, color: '#0f223d' }}>Organization Sign-In</strong>
                <span className="badge badge-green">Production · Cognito</span>
              </div>
              <p style={{ fontSize: 12.5, color: '#475569', marginBottom: 14 }}>
                Sign in using your authorized Amazon Cognito account. Role permissions (Administrator, Donor, Shelter Manager, or Volunteer) are verified server-side from your JWT token groups.
              </p>

              {!systemStatus?.config_valid && (
                <div className="alert alert-danger" style={{ marginBottom: 12 }}>
                  <AlertCircle size={15} style={{ flexShrink: 0 }} />
                  <div>
                    <strong>Backend Configuration Issue</strong>
                    <ul style={{ margin: '4px 0 0 16px', padding: 0, fontSize: 12 }}>
                      {(systemStatus?.config_issues || []).map((issue, idx) => (
                        <li key={idx}>{issue}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}

              {cognitoCfg.configured ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  style={{ width: '100%' }}
                  disabled={!systemStatus?.config_valid}
                  onClick={signInCognito}
                >
                  <LogIn size={16} /> Continue with Amazon Cognito
                </button>
              ) : (
                <div className="alert alert-warning" style={{ marginBottom: 0 }}>
                  <div>
                    <strong>Cognito Hosted UI Not Configured</strong>
                    <p style={{ marginTop: 4, fontSize: 12 }}>
                      Set <span className="mono">VITE_COGNITO_DOMAIN</span> and <span className="mono">VITE_COGNITO_CLIENT_ID</span> in your AWS Amplify environment variables to enable sign-in.
                    </p>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {systemState === 'ready' && isDemoMode && (
          <>
            <div className="alert alert-warning" style={{ marginBottom: 12 }}>
              <span>
                <strong>Local Demo Environment:</strong> Choose a role to explore WarmRoute with sample data and <span className="mono">InMemoryStore</span>. Demo switching is disabled in Production.
              </span>
            </div>

            <div className="role-grid">
              {Object.values(DEMO_ROLE_PRESETS).map((preset) => {
                const Icon = ROLE_ICONS[preset.role];
                return (
                  <button
                    key={preset.role}
                    type="button"
                    className="role-card"
                    onClick={() => signInDemo(preset.role)}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6, color: '#1e56a0' }}>
                      <Icon size={17} />
                      <strong style={{ margin: 0 }}>{preset.label}</strong>
                    </div>
                    <span>{preset.description}</span>
                    <span style={{ marginTop: 6, color: '#475569', fontWeight: 500 }}>
                      {preset.name}
                    </span>
                  </button>
                );
              })}
            </div>
          </>
        )}

        <p style={{ fontSize: 11.5, color: '#64748b', marginTop: 20, textAlign: 'center' }}>
          WarmRoute Humanitarian Logistics Platform
        </p>
      </div>
    </div>
  );
}
