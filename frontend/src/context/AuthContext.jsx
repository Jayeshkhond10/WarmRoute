import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { createApiClient } from '../api/client.js';
import {
  buildCognitoLogoutUrl,
  completeCognitoCallback,
  isJwtExpired,
  startCognitoLogin,
} from '../api/cognito.js';

const STORAGE_KEY = 'warmroute_session_v1';
const AuthContext = createContext(null);

export const DEMO_ROLE_PRESETS = {
  admin: {
    user_id: 'USR-ADMIN-001',
    name: 'Priya Nair (NGO Coordinator)',
    email: 'coordinator@warmroute.org',
    role: 'admin',
    organization: 'WarmRoute Relief Foundation',
    label: 'NGO / Administrator',
    description: 'Manage inventory, shelters, WarmMatch approvals, deliveries & reports',
  },
  donor: {
    user_id: 'USR-DONOR-001',
    name: 'Arjun Mehta (Donor)',
    email: 'arjun.mehta@example.org',
    role: 'donor',
    organization: 'Northside Apparel Drive',
    label: 'Donor',
    description: 'Register winter donations and track allocation & delivery status',
  },
  shelter: {
    user_id: 'USR-SHELTER-001',
    name: 'Meera Sharma (Shelter Lead)',
    email: 'meera@ashraynight.org',
    role: 'shelter',
    organization: 'Ashray Night Shelter',
    shelter_id: 'SHL-001',
    label: 'Shelter Manager',
    description: 'Submit urgent supply requests, reconfirm needs & verify deliveries',
  },
  volunteer: {
    user_id: 'USR-VOL-001',
    name: 'Rohan Verma (Volunteer)',
    email: 'rohan.v@warmroute.org',
    role: 'volunteer',
    organization: 'City Winter Volunteers',
    label: 'Volunteer',
    description: 'Accept delivery tasks, confirm pickups & complete QR handoffs',
  },
};

function readStoredSession() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed?.idToken && isJwtExpired(parsed.idToken)) {
      localStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }) {
  const [session, setSession] = useState(readStoredSession);
  const [systemStatus, setSystemStatus] = useState(null);
  const [systemState, setSystemState] = useState('loading'); // 'loading' | 'ready' | 'unreachable'
  const [systemError, setSystemError] = useState('');
  const [authError, setAuthError] = useState('');

  const refreshSystemStatus = useCallback(async (probe = false) => {
    setSystemError('');
    try {
      const tempClient = createApiClient(null);
      const status = await tempClient.getSystemStatus(probe);
      setSystemStatus(status);
      setSystemState('ready');

      // Never allow a stored demo session to persist if backend is PRODUCTION.
      if (status?.app_mode === 'PRODUCTION') {
        setSession((current) => {
          if (current?.is_demo) {
            localStorage.removeItem(STORAGE_KEY);
            return null;
          }
          return current;
        });
      }
      return status;
    } catch (err) {
      // Fail closed: NEVER assume demo mode when backend cannot be reached.
      setSystemStatus(null);
      setSystemState('unreachable');
      setSystemError(err?.message || 'Unable to connect to the WarmRoute API.');
      return null;
    }
  }, []);

  useEffect(() => {
    let active = true;
    const bootstrap = async () => {
      const status = await refreshSystemStatus(false);
      if (!active || !status) return;

      // Handle OAuth2 PKCE redirect callback in Cognito mode
      if (status.auth_mode === 'cognito') {
        try {
          const tokens = await completeCognitoCallback();
          if (tokens?.id_token && active) {
            const client = createApiClient({ idToken: tokens.id_token, is_demo: false });
            const me = await client.getMe();
            const verifiedSession = {
              ...me.user,
              idToken: tokens.id_token,
              is_demo: false,
            };
            setSession(verifiedSession);
            localStorage.setItem(STORAGE_KEY, JSON.stringify(verifiedSession));
            setAuthError('');
          }
        } catch (err) {
          if (active) setAuthError(err?.message || 'Cognito authentication failed.');
        }
      }
    };
    bootstrap();
    return () => {
      active = false;
    };
  }, [refreshSystemStatus]);

  // Verify any restored Cognito JWT session directly with the backend (never trust localStorage role).
  useEffect(() => {
    if (systemState !== 'ready' || !session?.idToken) return;
    let active = true;
    const client = createApiClient(session);
    client
      .getMe()
      .then((me) => {
        if (!active) return;
        const verified = { ...me.user, idToken: session.idToken, is_demo: false };
        setSession(verified);
        localStorage.setItem(STORAGE_KEY, JSON.stringify(verified));
      })
      .catch(() => {
        if (!active) return;
        setSession(null);
        localStorage.removeItem(STORAGE_KEY);
      });
    return () => {
      active = false;
    };
  }, [systemState]); // eslint-disable-line react-hooks/exhaustive-deps

  const appMode = systemStatus?.app_mode || 'UNKNOWN';
  const isProductionMode = appMode === 'PRODUCTION';
  const isDemoMode = appMode === 'DEMO';
  const authMode = systemStatus?.auth_mode || (isProductionMode ? 'cognito' : 'unknown');

  const signInDemo = (role) => {
    // Explicitly impossible outside verified backend DEMO mode.
    if (!isDemoMode || authMode !== 'demo') return;
    const preset = DEMO_ROLE_PRESETS[role];
    if (!preset) return;
    const next = {
      user_id: preset.user_id,
      name: preset.name,
      email: preset.email,
      role: preset.role,
      organization: preset.organization,
      shelter_id: preset.shelter_id || null,
      is_demo: true,
    };
    setSession(next);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  };

  const signInCognito = async () => {
    setAuthError('');
    try {
      await startCognitoLogin();
    } catch (err) {
      setAuthError(err?.message || 'Unable to start Amazon Cognito sign-in.');
    }
  };

  const signOut = () => {
    const wasCognito = Boolean(session?.idToken);
    setSession(null);
    localStorage.removeItem(STORAGE_KEY);
    if (wasCognito) {
      const logoutUrl = buildCognitoLogoutUrl();
      if (logoutUrl) {
        window.location.assign(logoutUrl);
      }
    }
  };

  const api = useMemo(() => createApiClient(session), [session]);

  const value = {
    user: session,
    api,
    systemStatus,
    systemState,
    systemError,
    authError,
    appMode,
    authMode,
    isProductionMode,
    isDemoMode,
    isLoadingStatus: systemState === 'loading',
    refreshSystemStatus,
    signInDemo,
    signInCognito,
    signOut,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
