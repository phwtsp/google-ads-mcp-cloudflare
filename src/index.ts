import OAuthProvider from "@cloudflare/workers-oauth-provider";
import { createMcpHandler } from "agents/mcp/server";
import { GoogleAuthHandler } from "./auth/google-handler";
import type { Env } from "./env";
import { createGoogleAdsMcpServer } from "./mcp/server";

const mcpApiHandler = {
  fetch(request, env, context) {
    const handler = createMcpHandler(() => createGoogleAdsMcpServer(env));
    return handler(request, env, context);
  },
} satisfies ExportedHandler<Env>;

export default new OAuthProvider({
  apiRoute: "/mcp",
  apiHandler: mcpApiHandler,
  authorizeEndpoint: "/authorize",
  tokenEndpoint: "/token",
  clientRegistrationEndpoint: "/register",
  defaultHandler: GoogleAuthHandler,
});
