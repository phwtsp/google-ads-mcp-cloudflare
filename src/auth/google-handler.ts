import type { AuthRequest, OAuthHelpers } from "@cloudflare/workers-oauth-provider";
import { Hono } from "hono";
import { allowedEmails } from "../config";
import type { AuthProps, Env } from "../env";
import { createSignedState, verifySignedState } from "./signed-state";

interface GoogleIdentity {
  email: string;
  email_verified: boolean;
  name?: string;
}

interface GoogleTokenPayload {
  access_token?: string;
  error_description?: string;
}

type Bindings = Env & { OAUTH_PROVIDER: OAuthHelpers };
const app = new Hono<{ Bindings: Bindings }>();
const STATE_TTL_SECONDS = 600;

interface ConsentState {
  request: AuthRequest;
  csrfToken: string;
}

interface OAuthState {
  request: AuthRequest;
  state: string;
}

app.get("/", (context) => context.json({ name: "Google Ads MCP", status: "ok", mcp: "/mcp" }));
app.get("/health", (context) => context.json({ status: "ok" }));
app.get("/ready", (context) => {
  const required = [
    "GOOGLE_OAUTH_CLIENT_ID",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "GOOGLE_ADS_DEVELOPER_TOKEN",
    "GOOGLE_ADS_CLIENT_ID",
    "GOOGLE_ADS_CLIENT_SECRET",
    "GOOGLE_ADS_REFRESH_TOKEN",
  ] as const;
  const missing = required.filter((name) => !context.env[name]);
  return context.json({ status: missing.length ? "degraded" : "ok", missing }, missing.length ? 503 : 200);
});

app.get("/authorize", async (context) => {
  const request = await context.env.OAUTH_PROVIDER.parseAuthRequest(context.req.raw);
  if (!request.clientId) return context.text("OAuth client inválido.", 400);
  const csrfToken = crypto.randomUUID();
  const consentState = await createSignedState<ConsentState>(
    { request, csrfToken },
    context.env.COOKIE_ENCRYPTION_KEY,
    STATE_TTL_SECONDS,
  );
  const client = await context.env.OAUTH_PROVIDER.lookupClient(request.clientId);
  context.header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'");
  context.header("Referrer-Policy", "no-referrer");
  context.header("Cache-Control", "no-store");
  return context.html(consentPage(client?.clientName || "Claude", consentState, csrfToken));
});

app.post("/authorize", async (context) => {
  const form = await context.req.formData();
  const signedConsent = form.get("consent_state");
  const csrfToken = form.get("csrf_token");
  if (typeof signedConsent !== "string") {
    return context.text("Estado de consentimento ausente. Reinicie a conexão no Claude.", 400);
  }
  const consent = await verifySignedState<ConsentState>(
    signedConsent,
    context.env.COOKIE_ENCRYPTION_KEY,
  );
  if (!consent) return context.text("Estado de consentimento inválido ou expirado. Reinicie a conexão no Claude.", 400);
  if (typeof csrfToken !== "string" || consent.csrfToken !== csrfToken) {
    return context.text("Proteção CSRF inválida. Reinicie a conexão no Claude.", 400);
  }
  return redirectToGoogle(context.env, context.req.url, consent.request);
});

app.get("/authorize/continue", async (context) => {
  const signedConsent = context.req.query("consent_state");
  const consent = await verifySignedState<ConsentState>(signedConsent, context.env.COOKIE_ENCRYPTION_KEY);
  if (!consent) return context.text("Estado de consentimento inválido ou expirado. Reinicie a conexão no Claude.", 400);
  return redirectToGoogle(context.env, context.req.url, consent.request);
});

app.get("/callback", async (context) => {
  const state = context.req.query("state");
  const code = context.req.query("code");
  const oauthState = await verifySignedState<OAuthState>(state, context.env.COOKIE_ENCRYPTION_KEY);
  if (!state || !code || !oauthState) {
    return context.text("Estado OAuth ausente, inválido ou expirado. Reinicie a conexão no Claude.", 400);
  }
  const accessToken = await exchangeGoogleCode(context.env, code, new URL("/callback", context.req.url).href);
  const identityResponse = await fetch("https://openidconnect.googleapis.com/v1/userinfo", {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  const identity = (await identityResponse.json()) as GoogleIdentity;
  if (!identityResponse.ok || !identity.email_verified || !allowedEmails(context.env).has(identity.email.toLocaleLowerCase())) {
    return context.text("Este e-mail não tem permissão para acessar o MCP.", 403);
  }
  const props: AuthProps = { email: identity.email, name: identity.name || identity.email };
  const { redirectTo } = await context.env.OAUTH_PROVIDER.completeAuthorization({
    request: oauthState.request,
    userId: identity.email,
    metadata: { label: props.name },
    scope: oauthState.request.scope,
    props,
  });
  context.header("Cache-Control", "no-store");
  return context.redirect(redirectTo);
});

async function exchangeGoogleCode(env: Env, code: string, redirectUri: string): Promise<string> {
  const response = await fetch("https://oauth2.googleapis.com/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      client_id: env.GOOGLE_OAUTH_CLIENT_ID,
      client_secret: env.GOOGLE_OAUTH_CLIENT_SECRET,
      code,
      redirect_uri: redirectUri,
      grant_type: "authorization_code",
    }),
  });
  const payload = (await response.json()) as GoogleTokenPayload;
  if (!response.ok || !payload.access_token) throw new Error(payload.error_description || "Falha na autenticação Google.");
  return payload.access_token;
}

async function redirectToGoogle(env: Env, requestUrl: string, request: AuthRequest): Promise<Response> {
  const oauthState = await createSignedState<OAuthState>(
    { request, state: crypto.randomUUID() },
    env.COOKIE_ENCRYPTION_KEY,
    STATE_TTL_SECONDS,
  );
  const authorizeUrl = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  authorizeUrl.search = new URLSearchParams({
    client_id: env.GOOGLE_OAUTH_CLIENT_ID,
    redirect_uri: new URL("/callback", requestUrl).href,
    response_type: "code",
    scope: "openid email profile",
    state: oauthState,
    prompt: "select_account",
  }).toString();
  return new Response(null, {
    status: 302,
    headers: { Location: authorizeUrl.href, "Cache-Control": "no-store" },
  });
}

function consentPage(clientName: string, consentState: string, csrfToken: string): string {
  const continueUrl = `/authorize/continue?consent_state=${encodeURIComponent(consentState)}`;
  return `<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Autorizar Google Ads MCP</title><style>body{font-family:system-ui;max-width:600px;margin:10vh auto;padding:24px;color:#17202a}.button{display:inline-block;background:#155eef;color:white;border:0;border-radius:8px;padding:12px 18px;font-weight:600;text-decoration:none}li{margin:8px 0}</style></head>
<body><h1>Autorizar ${escapeHtml(clientName)}</h1><p>Este conector solicita acesso somente de leitura aos relatórios configurados do Google Ads.</p>
<ul><li>Consultar contas e desempenho</li><li>Executar relatórios GAQL de leitura</li><li>Gerar comparações e insights</li></ul>
<a class="button" href="${continueUrl}" rel="noreferrer">Continuar com Google</a>
<form method="post" action="/authorize" hidden><input type="hidden" name="consent_state" value="${consentState}"><input type="hidden" name="csrf_token" value="${csrfToken}"></form></body></html>`;
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]!);
}

export { app as GoogleAuthHandler };
