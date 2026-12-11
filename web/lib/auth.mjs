// Server-side authentication helpers for the Next.js "backend for frontend".
//
// The browser never holds an API token. After Cognito sign-in (OAuth code flow
// with PKCE), the access token is encrypted with AES-256-GCM into an HttpOnly
// cookie. On every /api/* request the Next.js server decrypts it and forwards
// `Authorization: Bearer <token>` to FastAPI, which verifies it again.
//
// Locally (APP_ENV=local, AUTH_MODE=local) there is no Cognito: the server
// injects an `X-Dev-User` header instead, which the API accepts only locally.
import {createHash, randomBytes, createCipheriv, createDecipheriv, timingSafeEqual} from 'node:crypto';

export const SESSION_COOKIE = 'research_session';
export const FLOW_COOKIE = 'research_auth_flow'; // holds PKCE verifier + state during sign-in

/** Read and validate configuration from the environment; throws on unsafe combinations. */
export function configuration(env = process.env) {
  const environment = env.APP_ENV || 'local';
  const local = env.AUTH_MODE === 'local';
  if (local && environment !== 'local') throw new Error('Local authentication is allowed only in local environment');
  if (!local && !env.AUTH_SESSION_SECRET) throw new Error('AUTH_SESSION_SECRET is required');
  const base = new URL(env.APP_BASE_URL || 'http://localhost:3000');
  if (!local && environment !== 'local' && base.protocol !== 'https:') throw new Error('HTTPS APP_BASE_URL is required');
  if (!local && (!env.COGNITO_DOMAIN || !env.COGNITO_CLIENT_ID)) throw new Error('Cognito domain and client ID are required');
  const domain = env.COGNITO_DOMAIN ? new URL(env.COGNITO_DOMAIN) : null;
  if (domain && domain.protocol !== 'https:') throw new Error('Cognito domain must use HTTPS');
  return {
    local,
    environment,
    base,
    domain,
    clientId: env.COGNITO_CLIENT_ID,
    secret: env.AUTH_SESSION_SECRET,
    devUser: env.DEV_USER || env.NEXT_PUBLIC_DEV_USER || 'demo@example.test',
  };
}

// Ending only the app cookie would leave the Cognito session alive, so the next
// "Log in" on the same browser would sign in again without a password.
export function logoutUrl(config) {
  if (config.local || !config.domain) return config.base;
  const url = new URL('/logout', config.domain);
  url.search = new URLSearchParams({client_id: config.clientId, logout_uri: config.base.origin}).toString();
  return url;
}

/** Cookie attributes for both cookies: HttpOnly, SameSite=Lax, Secure over HTTPS, host-only. */
export function cookieAttributes(config) {
  return {httpOnly: true, sameSite: 'lax', secure: config.base.protocol === 'https:', path: '/'};
}

/** Two session cookies in one request are ambiguous, so the proxy rejects them. */
export function hasDuplicateSessionCookies(raw = '') {
  return raw.split(';').filter(part => part.trim().startsWith(`${SESSION_COOKIE}=`)).length > 1;
}

/** `Set-Cookie` header(s) that store (maxAge > 0) or clear (maxAge = 0) the session cookie. */
export function sessionCookieHeaders(value, config, maxAge) {
  if (!Number.isInteger(maxAge) || maxAge < 0 || maxAge > 86400 || (maxAge > 0 && !/^[A-Za-z0-9_-]+$/.test(value))) {
    throw new Error('Invalid session cookie');
  }
  const secure = cookieAttributes(config).secure ? '; Secure' : '';
  return [`${SESSION_COOKIE}=${maxAge ? value : ''}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${maxAge}${secure}`];
}

/** A fresh PKCE verifier/challenge pair plus an independent random `state`. */
export function pkce() {
  const verifier = randomBytes(32).toString('base64url');
  return {
    verifier,
    state: randomBytes(32).toString('base64url'),
    challenge: createHash('sha256').update(verifier).digest('base64url'),
    createdAt: Date.now(),
  };
}

/** Constant-time comparison of the OAuth `state` parameter. */
export function stateMatches(expected, actual) {
  if (typeof expected !== 'string' || typeof actual !== 'string') return false;
  const a = Buffer.from(expected);
  const b = Buffer.from(actual);
  return a.length === b.length && timingSafeEqual(a, b);
}

/** Encrypt and authenticate a JSON value: base64url(iv | GCM tag | ciphertext). */
export function seal(value, secret) {
  if (!secret || secret.length < 32) throw new Error('Session secret must contain at least 32 characters');
  const iv = randomBytes(12);
  const cipher = createCipheriv('aes-256-gcm', createHash('sha256').update(secret).digest(), iv);
  const ciphertext = Buffer.concat([cipher.update(JSON.stringify(value)), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), ciphertext]).toString('base64url');
}

/** Inverse of `seal`; returns null for anything tampered with, truncated or wrongly keyed. */
export function unseal(token, secret) {
  try {
    if (!secret) return null;
    const bytes = Buffer.from(token || '', 'base64url');
    const decipher = createDecipheriv('aes-256-gcm', createHash('sha256').update(secret).digest(), bytes.subarray(0, 12));
    decipher.setAuthTag(bytes.subarray(12, 28));
    return JSON.parse(Buffer.concat([decipher.update(bytes.subarray(28)), decipher.final()]).toString());
  } catch {
    return null;
  }
}

/** Identity headers to forward to the API, or null when the user must sign in. */
export function sessionHeaders(cookie, config, now = Date.now()) {
  if (config.local) return {'X-Dev-User': config.devUser};
  const session = unseal(cookie, config.secret);
  if (!session?.accessToken || !session.expiresAt || session.expiresAt <= now) return null;
  return {Authorization: `Bearer ${session.accessToken}`};
}

/** CSRF defence: state-changing requests must come from the app's own origin. */
export function sameOriginMutation(request, config) {
  if (['GET', 'HEAD', 'OPTIONS'].includes(request.method)) return true;
  return request.headers.get('origin') === config.base.origin;
}
