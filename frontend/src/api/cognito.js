/**
 * Amazon Cognito Hosted UI OAuth2 Authorization Code + PKCE helper.
 * Authorization is ALWAYS re-verified server-side by API Gateway + Lambda JWT claims.
 */

const PKCE_VERIFIER_KEY = 'warmroute_pkce_verifier';
const PKCE_STATE_KEY = 'warmroute_oauth_state';

function base64UrlEncode(bytes) {
  let binary = '';
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

async function createCodeChallenge(verifier) {
  const data = new TextEncoder().encode(verifier);
  const digest = await crypto.subtle.digest('SHA-256', data);
  return base64UrlEncode(new Uint8Array(digest));
}

function randomString(byteLength = 32) {
  const bytes = new Uint8Array(byteLength);
  crypto.getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

export function getCognitoConfig() {
  const domain = (import.meta.env.VITE_COGNITO_DOMAIN || '').trim().replace(/\/$/, '');
  const clientId = (import.meta.env.VITE_COGNITO_CLIENT_ID || '').trim();
  const redirectUri = (import.meta.env.VITE_COGNITO_REDIRECT_URI || window.location.origin).trim().replace(/\/$/, '');
  return {
    domain: domain && !domain.startsWith('http') ? `https://${domain}` : domain,
    clientId,
    redirectUri,
    configured: Boolean(domain && clientId),
  };
}

export function parseJwtPayload(token) {
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return null;
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), '=');
    return JSON.parse(atob(padded));
  } catch {
    return null;
  }
}

export function isJwtExpired(token) {
  const payload = parseJwtPayload(token);
  if (!payload || typeof payload.exp !== 'number') return true;
  return Date.now() >= payload.exp * 1000 - 30_000;
}

export async function startCognitoLogin() {
  const cfg = getCognitoConfig();
  if (!cfg.configured) {
    throw new Error('Amazon Cognito Hosted UI domain and client ID are not configured.');
  }
  const verifier = randomString(48);
  const state = randomString(24);
  const challenge = await createCodeChallenge(verifier);

  sessionStorage.setItem(PKCE_VERIFIER_KEY, verifier);
  sessionStorage.setItem(PKCE_STATE_KEY, state);

  const params = new URLSearchParams({
    client_id: cfg.clientId,
    response_type: 'code',
    scope: 'openid email profile',
    redirect_uri: cfg.redirectUri,
    state,
    code_challenge_method: 'S256',
    code_challenge: challenge,
  });
  window.location.assign(`${cfg.domain}/login?${params.toString()}`);
}

export async function completeCognitoCallback() {
  const url = new URL(window.location.href);
  const code = url.searchParams.get('code');
  const state = url.searchParams.get('state');
  const oauthError = url.searchParams.get('error_description') || url.searchParams.get('error');

  if (oauthError) {
    url.searchParams.delete('error');
    url.searchParams.delete('error_description');
    window.history.replaceState({}, document.title, url.pathname);
    throw new Error(`Sign-in failed: ${oauthError}`);
  }
  if (!code) return null;

  const expectedState = sessionStorage.getItem(PKCE_STATE_KEY);
  const verifier = sessionStorage.getItem(PKCE_VERIFIER_KEY);
  sessionStorage.removeItem(PKCE_STATE_KEY);
  sessionStorage.removeItem(PKCE_VERIFIER_KEY);

  url.searchParams.delete('code');
  url.searchParams.delete('state');
  window.history.replaceState({}, document.title, url.pathname);

  if (!expectedState || state !== expectedState || !verifier) {
    throw new Error('Invalid authentication state. Please try signing in again.');
  }

  const cfg = getCognitoConfig();
  const body = new URLSearchParams({
    grant_type: 'authorization_code',
    client_id: cfg.clientId,
    code,
    redirect_uri: cfg.redirectUri,
    code_verifier: verifier,
  });

  const resp = await fetch(`${cfg.domain}/oauth2/token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: body.toString(),
  });
  if (!resp.ok) {
    throw new Error('Failed to exchange sign-in authorization code with Amazon Cognito.');
  }
  const tokens = await resp.json();
  if (!tokens.id_token) {
    throw new Error('Amazon Cognito did not return an identity token.');
  }
  return tokens;
}

export function buildCognitoLogoutUrl() {
  const cfg = getCognitoConfig();
  if (!cfg.configured) return null;
  const params = new URLSearchParams({
    client_id: cfg.clientId,
    logout_uri: cfg.redirectUri,
  });
  return `${cfg.domain}/logout?${params.toString()}`;
}
