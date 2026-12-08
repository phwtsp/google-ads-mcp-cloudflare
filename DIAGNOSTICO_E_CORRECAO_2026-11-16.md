# Diagnóstico do Google Ads MCP (Cloudflare) — 16/11/2026

Worker: `https://google-ads-mcp.phwtsp.workers.dev`
Endpoint MCP: `https://google-ads-mcp.phwtsp.workers.dev/mcp`

## Resumo

O Worker está no ar e o login funciona. **As consultas ao Google Ads devem estar falhando** porque o refresh token do Google Ads foi recusado pelo Google (`invalid_grant`). Na prática, o conector abre no Claude, mas qualquer relatório retorna erro de autenticação.

## O que foi testado

| Verificação | Resultado |
|---|---|
| `GET /` e `/health` | OK (200) |
| `GET /ready` (secrets presentes) | OK, nenhum secret faltando |
| Metadados OAuth (`/.well-known/...`) | OK |
| `POST /mcp` sem token | 401 com `WWW-Authenticate` correto (esperado) |
| Registro dinâmico de cliente (`/register`) | OK |
| Tela de consentimento (`/authorize`) e redirect para o Google | OK |
| Callback `/callback` cadastrada no OAuth Client de login | OK (o Google abre a tela de login, sem `redirect_uri_mismatch`) |
| **Refresh token do Google Ads** (`GOOGLE_ADS_REFRESH_TOKEN`) | **FALHA: `invalid_grant`** |
| Versão da API (`v25`) | OK, válida até agosto de 2027 |
| Código local (`pnpm check`) | OK: typecheck + 18 testes passando |
| Segredos no histórico do Git (repo é **público**) | OK, nenhum segredo commitado |

> O teste do refresh token usou os valores do `.dev.vars`. O Client ID de login do Worker em produção é o mesmo do `.dev.vars`, então é muito provável que o refresh token em produção seja o mesmo e esteja com o mesmo problema. O passo 2 abaixo confirma isso antes de mexer em qualquer coisa.

## Causa provável

`invalid_grant` significa que o Google invalidou o refresh token. As causas mais comuns, nesta ordem:

1. **App OAuth em modo "Teste" com público "Externo"**: o Google expira refresh tokens em **7 dias**. O token foi gerado em agosto, o que bate com isso.
2. A senha da conta Google `phwtsp@gmail.com` foi trocada (isso revoga tokens com escopo do Gmail/Ads).
3. O acesso foi revogado em <https://myaccount.google.com/permissions>.
4. O Client Secret do OAuth Client foi trocado/rotacionado depois que o token foi gerado.

---

## Passo a passo para corrigir

### 1. Fazer login no Wrangler

O token do Wrangler nesta máquina expirou. No Terminal:

```bash
cd /Users/ph/Desktop/Python/google-ads-mcp-cloudflare
npx wrangler login
npx wrangler whoami
```

Confirme que aparece a conta dona do subdomínio `phwtsp.workers.dev`.

### 2. Confirmar o erro em produção (2 minutos)

Num Terminal, deixe os logs rodando:

```bash
npx wrangler tail google-ads-mcp
```

No Claude, use o conector e peça algo simples, por exemplo: *"liste minhas contas do Google Ads e traga o relatório da conta MCC dos últimos 7 dias"*.

- Se aparecer `invalid_grant` (ou erro ao renovar token do Google) nos logs ou na resposta, siga para o passo 3.
- Se o relatório vier normalmente, o secret de produção está bom e só o `.dev.vars` local está desatualizado. Nesse caso, faça só o passo 6.

### 3. Colocar o app OAuth em produção (evita que volte a expirar)

1. Abra o [Google Cloud Console](https://console.cloud.google.com/), projeto **Agents** (`gen-lang-client-0054814290`).
2. Vá em **Google Auth Platform → Público** (ou **APIs e serviços → Tela de consentimento OAuth**).
3. Se o status for **Em teste** e o tipo for **Externo**, clique em **Publicar app** → **Confirmar**.
   - Para uso interno com poucas contas, o Google permite publicar sem passar pela verificação completa. Na hora do login, vai aparecer o aviso "Google não verificou este app"; basta clicar em **Avançado → Acessar Google Ads MCP**.
4. Se o tipo for **Interno** (Workspace), não precisa publicar; a causa é outra (itens 2 a 4 da lista acima) e basta gerar um token novo.

> Faça este passo **antes** de gerar o novo refresh token. Token gerado com o app em teste continua expirando em 7 dias, mesmo depois de publicar.

### 4. Gerar um novo refresh token do Google Ads

1. No Cloud Console, em **APIs e serviços → Credenciais**, abra o OAuth Client usado pelo Google Ads (Client ID começando com `566841809685-`).
2. Confira se em **URIs de redirecionamento autorizados** existe:
   ```text
   https://developers.google.com/oauthplayground
   ```
   Se não existir, adicione e salve (pode levar alguns minutos para valer).
3. Abra o [OAuth 2.0 Playground](https://developers.google.com/oauthplayground).
4. Clique na engrenagem (canto superior direito):
   - Marque **Use your own OAuth credentials**.
   - Cole o **Client ID** e o **Client Secret** do Google Ads (os mesmos de `GOOGLE_ADS_CLIENT_ID` / `GOOGLE_ADS_CLIENT_SECRET`).
   - **Access type: Offline**.
5. No campo **Input your own scopes**, digite:
   ```text
   https://www.googleapis.com/auth/adwords
   ```
6. Clique em **Authorize APIs** e entre com a conta Google que tem acesso ao MCC `790-888-4890`.
7. Clique em **Exchange authorization code for tokens**.
8. Copie o **Refresh token** (começa com `1//`).

### 5. Testar o token novo antes de subir

Substitua os valores e rode no Terminal:

```bash
curl -s https://oauth2.googleapis.com/token \
  -d client_id='CLIENT_ID_DO_GOOGLE_ADS' \
  -d client_secret='CLIENT_SECRET_DO_GOOGLE_ADS' \
  -d refresh_token='NOVO_REFRESH_TOKEN' \
  -d grant_type=refresh_token
```

Tem que voltar um JSON com `access_token`. Se voltar `invalid_grant` ou `invalid_client`, o Client ID/Secret não é o mesmo usado no Playground; refaça o passo 4.

Opcional, para validar também o Developer Token (use o `access_token` retornado acima):

```bash
curl -s https://googleads.googleapis.com/v25/customers:listAccessibleCustomers \
  -H "Authorization: Bearer ACCESS_TOKEN" \
  -H "developer-token: SEU_DEVELOPER_TOKEN"
```

Deve listar `customers/...`. Se der `DEVELOPER_TOKEN_NOT_APPROVED`, o token só tem acesso de teste e precisa de aprovação Basic/Standard na Central da API do Google Ads.

### 6. Atualizar o secret no Cloudflare e o `.dev.vars`

```bash
npx wrangler secret put GOOGLE_ADS_REFRESH_TOKEN
```

Cole o novo token quando pedir. O secret vale na hora, sem novo deploy.

Atualize também a linha `GOOGLE_ADS_REFRESH_TOKEN=` no arquivo `.dev.vars` local.

### 7. Validar ponta a ponta

1. `https://google-ads-mcp.phwtsp.workers.dev/ready` deve responder `{"status":"ok","missing":[]}`.
2. Com `npx wrangler tail google-ads-mcp` rodando, peça um relatório no Claude.
3. O relatório deve vir com dados e sem erros nos logs.
4. Se o Claude ainda mostrar erro de autenticação do **conector** (e não do Google Ads), desconecte e reconecte o conector em **Configurações → Conectores**.

---

## Atualização (16/11): `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION`

Com o novo refresh token, o login no Google passou a funcionar, mas todas as contas retornam:

> `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION`: The Google Cloud project is only approved for use with test accounts.

Desde setembro de 2026 o nível de acesso à Google Ads API pertence ao **projeto do Google Cloud** que emitiu o OAuth Client, e não mais ao Developer Token ([anúncio do Google](https://ads-developers.googleblog.com/2026/09/new-onboarding-experience-for-google-ads-api.html)). O novo OAuth Client (`774900312563-...`) foi criado num projeto que só tem acesso de teste.

**Opção A: pedir acesso Explorer para o projeto novo (recomendado)**

1. No Cloud Console, selecione o projeto do cliente `774900312563-...`.
2. Abra a [Google Ads API Overview](https://console.cloud.google.com/google/ads-apis/overview).
3. Confirme que a Google Ads API está ativada e clique em **Apply for Explorer access**.
4. O Explorer permite leitura de contas reais com limite diário, o suficiente para relatórios.
5. Depois da aprovação, não precisa trocar nada no Worker.

**Opção B: usar o projeto original (`Agents`, `566841809685`)**

1. Abra a [Google Ads API Overview](https://console.cloud.google.com/google/ads-apis/overview) no projeto `Agents` e confira o nível de acesso.
2. Se for Explorer, Basic ou Standard, crie o OAuth Client nesse projeto (ou reaproveite o antigo `566841809685-m73e...`).
3. Gere o refresh token no Playground com esse cliente.
4. Atualize `GOOGLE_ADS_CLIENT_ID`, `GOOGLE_ADS_CLIENT_SECRET` e `GOOGLE_ADS_REFRESH_TOKEN` no Cloudflare e no `.dev.vars`.

O Worker agora mostra o código detalhado do erro do Google Ads (`googleAdsErrors`), o que facilita diagnósticos futuros.

## Pontos secundários (não impedem o funcionamento)

1. **Alteração não commitada em `src/mcp/server.ts`** (título, descrição e ícone do servidor). O código compila e os testes passam, mas não dá para saber se ela já foi publicada. Se quiser publicar:
   ```bash
   npx -y pnpm@11.19.0 check
   npx wrangler deploy
   git add src/mcp/server.ts assets GoogleAdsLogo.*
   git commit -m "google-ads-mcp-cloudflare: add server title and icon"
   ```
   Observação: `pnpm` não está instalado globalmente; use `npx -y pnpm@11.19.0` ou `corepack enable`.
2. **`COOKIE_ENCRYPTION_KEY` no `.dev.vars` é o texto de exemplo** (`generate-a-r...`). Só afeta o ambiente local, mas confirme que o secret de produção é aleatório. Para trocar (vai invalidar logins em andamento, nada mais):
   ```bash
   openssl rand -base64 32 | npx wrangler secret put COOKIE_ENCRYPTION_KEY
   ```
3. **`Config_preenchida.md` tem Client Secret e Developer Token em texto puro.** Está no `.gitignore` e não foi para o GitHub (o repo é **público**), mas convém apagar os valores do arquivo ou mover para um cofre de senhas.
4. **Versão da API**: `v25` vale até agosto de 2027. Planeje subir `GOOGLE_ADS_API_VERSION` para `v26` ou superior até meados de 2027.
5. **Wrangler local desatualizado** (4.122 no projeto, 4.163 disponível). Não é urgente.
