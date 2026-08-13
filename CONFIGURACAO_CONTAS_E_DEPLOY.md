# Configuração das contas e deploy

Este guia reúne todas as ações que dependem das suas contas Google, Google Ads, Cloudflare e Claude. Execute as etapas na ordem apresentada.

## Resultado esperado

Ao final, você terá:

- Um MCP do Google Ads publicado no Cloudflare Workers.
- Autenticação OAuth para controlar quem pode conectar o MCP.
- Acesso somente leitura aos relatórios do Google Ads.
- Uma URL pública terminada em `/mcp` para adicionar ao Claude.

## Antes de começar

Você precisará de:

- Acesso à conta Cloudflare que receberá o Worker.
- Acesso ao Google Cloud Console.
- Acesso ao MCC ou às contas do Google Ads.
- Developer Token da Google Ads API.
- Um usuário Google com acesso às contas que serão consultadas.
- Claude Pro, Max, Team ou Enterprise com conectores personalizados.
- Node.js 22 ou superior e `pnpm` instalados.

Todos os comandos deste guia devem ser executados no Terminal, dentro desta pasta:

```bash
cd /Users/ph/Desktop/Python/google-ads-mcp-cloudflare
```

## 1. Instalar e validar o projeto localmente

### Onde executar

Terminal, na pasta do projeto.

### Comandos

```bash
pnpm install
pnpm check
pnpm exec wrangler deploy --dry-run
```

### Resultado esperado

- A verificação TypeScript termina sem erros.
- Os 15 testes passam.
- O dry run do Worker termina sem publicar nada.

O aviso `REPLACE_WITH_KV_NAMESPACE_ID` é esperado neste momento. Ele será resolvido na etapa do KV.

## 2. Selecionar ou criar o projeto no Google Cloud

### Onde configurar

[Google Cloud Console](https://console.cloud.google.com/)

### O que fazer

1. Entre com uma conta Google administrativa.
2. No seletor de projetos do topo, selecione **o mesmo projeto que gerou o cliente OAuth usado em `GOOGLE_ADS_CLIENT_ID`**. Ativar a API em outro projeto não libera as consultas desse cliente.
3. Anote o nome, o ID e o número do projeto para referência. O número normalmente aparece no início do Client ID OAuth, antes do primeiro hífen.
4. Acesse **APIs e serviços → Biblioteca**.
5. Procure por **Google Ads API**.
6. Clique em **Ativar**.

Use um projeto controlado pela empresa. Evite vincular a integração a uma conta pessoal sem recuperação e sem outro administrador.

## 3. Configurar a tela de consentimento OAuth do Google

### Onde configurar

Google Cloud Console, em **Google Auth Platform** ou **APIs e serviços → Tela de consentimento OAuth**, conforme a interface exibida na sua conta.

### O que fazer

1. Configure o nome do aplicativo, por exemplo `Google Ads MCP`.
2. Informe um e-mail de suporte.
3. Selecione o público:
   - **Interno**, se todos os usuários pertencem ao mesmo Google Workspace.
   - **Externo**, para contas Google fora da organização.
4. Informe os contatos do desenvolvedor.
5. Salve a configuração.

Se o aplicativo externo permanecer em modo de teste, adicione os e-mails autorizados como **usuários de teste**. Tokens de aplicativos em teste podem ter limitações e expiração reduzida. Para uma integração permanente, conclua a configuração necessária para produção.

## 4. Criar o OAuth Client para autenticação do MCP

Esse cliente identifica as pessoas autorizadas a conectar o MCP ao Claude. Ele não é o refresh token usado para consultar campanhas.

### Onde configurar

Google Cloud Console, em **APIs e serviços → Credenciais → Criar credenciais → ID do cliente OAuth**.

### O que fazer

1. Escolha o tipo **Aplicativo da Web**.
2. Use um nome como `Google Ads MCP - Login`.
3. Não finalize ainda se você não conhece a URL do Worker.
4. Depois do primeiro deploy, volte aqui e adicione a URI de redirecionamento:

```text
https://NOME-DO-WORKER.SEU-SUBDOMINIO.workers.dev/callback
```

5. Copie o **Client ID** e o **Client Secret**.

Esses dois valores serão configurados no Cloudflare como:

- `GOOGLE_OAUTH_CLIENT_ID`
- `GOOGLE_OAUTH_CLIENT_SECRET`

Se quiser concluir a criação antes do deploy, crie o cliente sem a callback definitiva e volte para adicioná-la assim que o Cloudflare informar a URL pública.

## 5. Conferir o Developer Token do Google Ads

### Onde configurar

Na interface do Google Ads, normalmente em sua conta de administrador MCC:

**Ferramentas e configurações → Configuração → Central da API**.

### O que fazer

1. Localize o **Developer Token**.
2. Verifique o nível de acesso do token.
3. Confirme que ele pode consultar contas reais de produção.
4. Guarde o token para configurar o Secret `GOOGLE_ADS_DEVELOPER_TOKEN`.

Um token com acesso apenas de teste não conseguirá consultar contas de produção.

## 6. Identificar o MCC e as contas de clientes

### Onde encontrar

Na interface do Google Ads.

### O que anotar

- ID de 10 dígitos da conta MCC que gerencia os clientes.
- Nome amigável e ID de 10 dígitos de cada conta que será consultada.

Exemplo:

```text
MCC: 790-888-4890
Cliente A: 111-222-3333
Cliente B: 444-555-6666
```

O ID do MCC será salvo como `GOOGLE_ADS_LOGIN_CUSTOMER_ID`. Ele deve ser o ID do gerenciador usado para acessar os clientes, não o ID da conta consultada.

As contas serão salvas em `ACCOUNTS_JSON`, por exemplo:

```
{
  "Banda Sim": "466-946-1974",
  "Mundo Senior": "148-867-2113",
  "Pinta Mundi Pompeia": "949-299-4725"
}
```

Confirme que o usuário que fornecerá o refresh token tem acesso ao MCC e a todas as contas desejadas.

## 7. Obter as credenciais OAuth para a Google Ads API

O Worker precisa de um Client ID, Client Secret e Refresh Token que tenham autorização para o escopo do Google Ads:

```text
https://www.googleapis.com/auth/adwords
```

### Opção recomendada

Use um OAuth Client destinado à integração do Google Ads. Ele pode ser separado do cliente usado para login no MCP.

### Onde criar o Client ID e Client Secret

Google Cloud Console, em **APIs e serviços → Credenciais → Criar credenciais → ID do cliente OAuth**.

Para geração administrativa de um único refresh token, você pode usar um cliente do tipo aplicativo para computador ou um cliente Web compatível com o fluxo escolhido.

Copie os valores que serão usados como:

- `GOOGLE_ADS_CLIENT_ID`
- `GOOGLE_ADS_CLIENT_SECRET`

### Como gerar o Refresh Token

Uma forma prática é usar o OAuth 2.0 Playground:

1. Acesse [OAuth 2.0 Playground](https://developers.google.com/oauthplayground/).
2. Abra as configurações pelo ícone de engrenagem.
3. Ative **Use your own OAuth credentials**.
4. Informe o Client ID e Client Secret criados para o Google Ads.
5. Se esse Client ID for do tipo **Aplicativo da Web**, abra o cliente no Google Cloud Console e adicione exatamente esta URI em **URIs de redirecionamento autorizados**:

```text
https://developers.google.com/oauthplayground
```

Essa URI pertence ao OAuth Playground. Não use a callback do Worker nesta etapa.

6. Aguarde alguns minutos após salvar a URI e recarregue o OAuth Playground.
7. No campo de escopos, informe:

```text
https://www.googleapis.com/auth/adwords
```

8. Clique em **Authorize APIs**.
9. Entre com o usuário Google que tem acesso ao MCC e às contas de clientes.
10. Autorize o acesso.
11. Troque o authorization code por tokens.
12. Copie o `refresh_token` retornado.

Ele será salvo como `GOOGLE_ADS_REFRESH_TOKEN`.

Depois que o refresh token estiver funcionando, você pode remover `https://developers.google.com/oauthplayground` das URIs autorizadas desse cliente. Essa URI é necessária apenas para gerar o token pelo Playground.

Não salve o refresh token em arquivos versionados, documentos compartilhados ou mensagens. Se ele for exposto, revogue-o e gere outro.

## 8. Autenticar o Wrangler na conta Cloudflare

### Onde executar

Terminal, na pasta do projeto.

### Comando

```bash
pnpm exec wrangler login
```

O navegador será aberto. Autorize o Wrangler na conta Cloudflare correta.

Para verificar a conta autenticada:

```bash
pnpm exec wrangler whoami
```

## 9. Criar o namespace KV para OAuth

O KV armazena estados temporários do fluxo OAuth e dados administrados pela biblioteca de autorização.

### Onde executar

Terminal, na pasta do projeto.

### Comando

```bash
pnpm exec wrangler kv namespace create OAUTH_KV
```

O comando retornará um ID parecido com:

```text
id = "0123456789abcdef0123456789abcdef"
```

### Onde colocar o ID

Abra o arquivo `wrangler.jsonc` e substitua:

```json
"id": "REPLACE_WITH_KV_NAMESPACE_ID"
```

por:

```json
"id": "0123456789abcdef0123456789abcdef"
```

Use exatamente o ID retornado para sua conta.

## 10. Definir os e-mails autorizados

### Onde configurar

No arquivo `wrangler.jsonc`, dentro de `vars`.

Substitua:

```json
"ALLOWED_GOOGLE_EMAILS": "your-email@example.com"
```

por um ou mais e-mails reais:

```json
"ALLOWED_GOOGLE_EMAILS": "paulo@empresa.com,gestor@empresa.com"
```

Somente esses e-mails poderão concluir o login que autoriza o Claude a usar o MCP.

Essa lista controla o acesso ao MCP, mas não concede acesso ao Google Ads. Para consultar campanhas, o usuário do refresh token precisa ter as permissões adequadas no Google Ads.

## 11. Configurar todos os Secrets no Cloudflare

### Onde executar

Terminal, na pasta do projeto.

Execute um comando por vez. O Wrangler pedirá o valor de forma interativa; cole o valor e confirme.

### Secrets do login no MCP

```bash
pnpm exec wrangler secret put GOOGLE_OAUTH_CLIENT_ID
pnpm exec wrangler secret put GOOGLE_OAUTH_CLIENT_SECRET
```

### Chave de criptografia do OAuth Provider

Gere uma chave aleatória:

```bash
openssl rand -hex 32
```

Copie o resultado e use-o no comando:

```bash
pnpm exec wrangler secret put COOKIE_ENCRYPTION_KEY
```

### Secrets da Google Ads API

```bash
pnpm exec wrangler secret put GOOGLE_ADS_DEVELOPER_TOKEN
pnpm exec wrangler secret put GOOGLE_ADS_CLIENT_ID
pnpm exec wrangler secret put GOOGLE_ADS_CLIENT_SECRET
pnpm exec wrangler secret put GOOGLE_ADS_REFRESH_TOKEN
pnpm exec wrangler secret put GOOGLE_ADS_LOGIN_CUSTOMER_ID
```

No `GOOGLE_ADS_LOGIN_CUSTOMER_ID`, informe apenas o ID do MCC. O código aceita hífens, mas usar somente os 10 dígitos reduz ambiguidades.

### Mapeamento das contas

```bash
pnpm exec wrangler secret put ACCOUNTS_JSON
```

Quando solicitado, cole o JSON completo em uma única linha:

```json
{"Cliente A":"111-222-3333","Cliente B":"444-555-6666"}
```

Não coloque `ACCOUNTS_JSON` diretamente no `wrangler.jsonc` se os nomes das contas forem confidenciais.

## 12. Fazer o primeiro deploy

### Onde executar

Terminal, na pasta do projeto.

### Validação anterior ao deploy

```bash
pnpm check
pnpm exec wrangler deploy --dry-run
```

### Publicação

```bash
pnpm deploy
```

Ao finalizar, o Wrangler mostrará uma URL semelhante a:

```text
https://google-ads-mcp.SEU-SUBDOMINIO.workers.dev
```

Anote essa URL. O endpoint do Claude será:

```text
https://google-ads-mcp.SEU-SUBDOMINIO.workers.dev/mcp
```

## 13. Atualizar a callback no Google OAuth

Depois de conhecer a URL do Worker, volte ao Google Cloud Console.

### Onde configurar

**APIs e serviços → Credenciais → cliente OAuth** `Google Ads MCP - Login`.

### URI autorizada

Adicione exatamente:

```text
https://google-ads-mcp.SEU-SUBDOMINIO.workers.dev/callback
```

Cuidados:

- Use `https`.
- Não acrescente `/mcp`.
- Não deixe uma barra adicional no final.
- O domínio precisa ser exatamente o informado pelo deploy.

Salve a alteração. O Google pode levar alguns minutos para propagá-la.

## 14. Verificar o Worker publicado

### Onde executar

Navegador ou Terminal.

### Health check

Abra:

```text
https://google-ads-mcp.SEU-SUBDOMINIO.workers.dev/health
```

Resposta esperada:

```json
{"status":"ok"}
```

### Readiness check

Abra:

```text
https://google-ads-mcp.SEU-SUBDOMINIO.workers.dev/ready
```

Resposta esperada:

```json
{"status":"ok","missing":[]}
```

Se aparecer `degraded`, configure novamente cada Secret listado em `missing`.

### Proteção do MCP

Executar sem autenticação:

```bash
curl -i https://google-ads-mcp.SEU-SUBDOMINIO.workers.dev/mcp
```

O esperado é `401 Unauthorized`. Isso confirma que o endpoint MCP não está público sem autenticação.

## 15. Conectar o MCP ao Claude

### Onde configurar

No Claude ou Claude Desktop, em **Settings → Connectors**, **Integrations** ou **Custom Connectors**, conforme a interface disponível no seu plano.

### O que fazer

1. Escolha adicionar um conector personalizado.
2. Informe um nome, por exemplo `Google Ads`.
3. Informe a URL:

```text
https://google-ads-mcp.SEU-SUBDOMINIO.workers.dev/mcp
```

4. Inicie a conexão.
5. O Claude deverá abrir a página de consentimento do MCP.
6. Clique em **Continuar com Google**.
7. Entre com um e-mail presente em `ALLOWED_GOOGLE_EMAILS`.
8. Autorize e retorne ao Claude.

Depois da conexão, o Claude deverá conseguir listar as ferramentas e chamar `google_ads_list_accounts`.

## 16. Testes recomendados no Claude

Comece com solicitações simples:

```text
Liste as contas do Google Ads disponíveis.
```

```text
Mostre o desempenho geral da conta Cliente A nos últimos 30 dias.
```

```text
Compare os últimos 30 dias com os 30 dias anteriores e explique as principais variações de custo, conversões, CPA e ROAS.
```

```text
Mostre o desempenho diário da conta Cliente A nos últimos 45 dias e identifique anomalias.
```

```text
Analise campanhas, grupos, palavras-chave e termos de pesquisa da conta Cliente A no mês passado.
```

No teste de 45 dias, o MCP deverá gerar datas explícitas com `BETWEEN`, pois `LAST_45_DAYS` não é um preset válido do GAQL.

## 17. Configurar rate limiting no Cloudflare

O OAuth protege o acesso, mas ainda é recomendável limitar volume para controlar abuso e custos.

### Onde configurar

Painel Cloudflare, na zona ou no domínio utilizado pelo Worker, em **Security**, **WAF** ou **Rate limiting rules**, conforme seu plano.

### Regra inicial sugerida

- Caminho: `/mcp`.
- Método: `POST`.
- Limite inicial: entre 30 e 60 solicitações por minuto por IP.
- Ação: bloquear ou desafiar por alguns minutos.

Ajuste o limite depois de observar o uso real. Não aplique uma regra extremamente baixa, pois uma única análise do Claude pode chamar várias ferramentas.

## 18. Acompanhar logs

### Onde executar

Terminal, na pasta do projeto.

```bash
pnpm exec wrangler tail
```

Use os logs para investigar erros de autenticação e Google Ads API. Não adicione logs de:

- Header `Authorization`.
- Developer Token.
- Client Secret.
- Refresh Token.
- Conteúdo completo das variáveis de ambiente.

## 19. Atualizar configurações posteriormente

### Adicionar ou remover contas

Execute novamente:

```bash
pnpm exec wrangler secret put ACCOUNTS_JSON
```

Cole o JSON completo já atualizado. O novo valor substitui o anterior.

### Trocar um Secret

Execute novamente o comando correspondente:

```bash
pnpm exec wrangler secret put NOME_DO_SECRET
```

### Alterar e-mails permitidos

Edite `ALLOWED_GOOGLE_EMAILS` no `wrangler.jsonc` e publique novamente:

```bash
pnpm deploy
```

### Revogar um refresh token comprometido

1. Revogue o acesso no Google.
2. Gere um novo refresh token.
3. Atualize `GOOGLE_ADS_REFRESH_TOKEN` no Cloudflare.
4. Teste `/ready` e uma consulta pelo Claude.

## 20. Solução de problemas

### `redirect_uri_mismatch`

Primeiro abra **Detalhes do erro** e identifique o valor de `redirect_uri`. Corrija o cliente OAuth indicado pelo `client_id` na mesma tela.

Se o erro ocorreu no OAuth Playground, cadastre exatamente esta URI no cliente Web usado para gerar o refresh token:

```text
https://developers.google.com/oauthplayground
```

Se o erro ocorreu ao conectar o Claude ao Worker, cadastre exatamente a callback pública do Worker no cliente usado pelos Secrets `GOOGLE_OAUTH_CLIENT_ID` e `GOOGLE_OAUTH_CLIENT_SECRET`:

Confira se está exatamente assim:

```text
https://DOMINIO-EXATO-DO-WORKER/callback
```

As duas callbacks têm finalidades diferentes. Não cadastre a callback `/callback` do Worker no cliente usado pelo Playground como substituta da URI do Playground.

### `403` após entrar com o Google

O e-mail não está presente em `ALLOWED_GOOGLE_EMAILS`, ou o Google não informou que o e-mail está verificado.

Edite a lista e faça novo deploy.

### `/ready` retorna `degraded`

Um ou mais Secrets obrigatórios estão ausentes. A resposta lista os nomes exatos. Execute novamente `wrangler secret put` para cada um.

### `DEVELOPER_TOKEN_NOT_APPROVED`

O Developer Token ainda não está aprovado para o nível de conta consultado. Verifique a Central da API no Google Ads.

### `GOOGLE_ADS_API_DISABLED` ou `PERMISSION_DENIED`

A Google Ads API está desativada no projeto que emitiu o cliente OAuth usado pelo Worker. A autenticação e `google_ads_list_accounts` podem funcionar mesmo assim, porque essa ferramenta apenas lê a configuração local; os relatórios falharão ao chamar a API.

1. Identifique o número do projeto no erro retornado pelo MCP ou no início de `GOOGLE_ADS_CLIENT_ID`.
2. Abra `https://console.cloud.google.com/apis/library/googleads.googleapis.com?project=NUMERO_DO_PROJETO`, substituindo o número.
3. Clique em **Ativar**.
4. Aguarde alguns minutos para a propagação.
5. No Claude, teste primeiro `google_ads_account_report` com `LAST_7_DAYS`.

Não basta ativar a Google Ads API em outro projeto Google Cloud.

### `USER_PERMISSION_DENIED`

O usuário que gerou o refresh token não tem acesso à conta solicitada ou ao MCC configurado.

### `CUSTOMER_NOT_ENABLED`

O customer ID pode estar incorreto, cancelado ou não habilitado para a Google Ads API.

### `LOGIN_CUSTOMER_ID_PARAMETER_MISSING`

Configure `GOOGLE_ADS_LOGIN_CUSTOMER_ID` com o ID do MCC que gerencia a conta consultada.

### Conta não aparece no Claude

Confira o conteúdo de `ACCOUNTS_JSON` e execute:

```bash
pnpm exec wrangler secret put ACCOUNTS_JSON
```

Depois desconecte e reconecte o MCP, se o Claude estiver mantendo dados antigos da sessão.

### Consulta GAQL inválida

Prefira as ferramentas específicas de relatório. Para datas arbitrárias, use `lastDays` ou `startDate` e `endDate`, deixando o servidor construir o filtro corretamente.

### O Claude não inicia o OAuth

Confirme:

- A URL termina em `/mcp`.
- O endpoint retorna `401` sem token.
- O Worker está publicado em HTTPS.
- O KV está corretamente vinculado.
- O cliente personalizado do Claude permite OAuth e Dynamic Client Registration.

### `Consentimento inválido ou expirado`

Confirme primeiro que o Worker publicado contém a versão mais recente do projeto:

```bash
pnpm check
pnpm deploy
```

Depois:

1. Remova ou desconecte o conector antigo no Claude.
2. Feche qualquer aba de autorização anterior.
3. Adicione novamente a URL do MCP terminada em `/mcp`.
4. Conclua o consentimento e o login Google em até dez minutos.

O estado temporário de consentimento é assinado com HMAC, expira em dez minutos e viaja no link de continuação/parâmetro OAuth. O fluxo não depende de cookies, formulário POST do navegador nem de leitura imediata no KV.

Se o erro continuar, execute os logs durante uma nova tentativa:

```bash
pnpm exec wrangler tail
```

As mensagens atuais diferenciam estado ausente, assinatura/expiração inválida, proteção CSRF inválida e callback OAuth inválida.

## Checklist final

- [ ] Google Ads API ativada no projeto Google Cloud.

- [ ] Tela de consentimento configurada.

- [ ] OAuth Client do login MCP criado.

- [ ] Callback `/callback` cadastrada no Google.

- [ ] Developer Token de produção disponível.

- [ ] OAuth Client e Refresh Token do Google Ads disponíveis.

- [ ] MCC e customer IDs revisados.

- [ ] Wrangler autenticado na conta Cloudflare correta.

- [ ] Namespace KV criado e ID colocado no `wrangler.jsonc`.

- [ ] E-mails autorizados configurados.

- [ ] Todos os Secrets cadastrados.

- [ ] `pnpm check` aprovado.

- [ ] Worker publicado.

- [ ] `/health` retorna `ok`.

- [ ] `/ready` retorna `ok` e `missing: []`.

- [ ] `/mcp` retorna `401` sem autenticação.

- [ ] Conector adicionado ao Claude.

- [ ] Login realizado com e-mail autorizado.

- [ ] Claude consegue listar contas e gerar um relatório.

- [ ] Rate limiting configurado.

- [ ] Processo de rotação e revogação de Secrets registrado internamente.
