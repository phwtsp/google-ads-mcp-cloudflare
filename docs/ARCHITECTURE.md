# Arquitetura e decisões

## Limites de confiança

1. O Claude autentica no servidor por OAuth 2.1.
2. O Worker solicita consentimento e autentica a pessoa pelo Google OpenID Connect.
3. A allowlist limita quais identidades podem concluir a autorização.
4. Estados curtos de consentimento e callback são assinados com HMAC, enviados no formulário/parâmetro OAuth e expiram em dez minutos.
5. O OAuth Provider do Cloudflare emite e valida os tokens usados pelo cliente MCP.
6. As ferramentas acessam o Google Ads com credenciais server-to-server armazenadas como Secrets.

O token de identidade Google não é persistido nos `props` MCP. Somente nome e e-mail autorizados são associados ao grant.

## Camadas

- `src/auth`: autorização MCP e identidade Google.
- `src/mcp`: contratos e ferramentas disponíveis para o Claude.
- `src/google-ads/client.ts`: OAuth refresh e transporte REST.
- `src/google-ads/queries.ts`: construção controlada de GAQL.
- `src/google-ads/date-range.ts`: presets e intervalos válidos.
- `src/google-ads/report.ts`: normalização monetária e métricas derivadas.
- `src/google-ads/analytics.ts`: comparação e detecção determinística de variações.

## Decisões de execução

- Stateless MCP reduz estado, cold starts e dependência de Durable Objects para as ferramentas.
- Estados assinados com HMAC e validade de dez minutos protegem as transições imediatas de consentimento e callback sem depender de cookies do navegador.
- KV permanece vinculado ao OAuth Provider, mas não é usado para comunicação read-after-write entre etapas do navegador.
- `googleAds:search` foi escolhido no lugar de `searchStream` para permitir paginação e limitar respostas antes de enviá-las ao Claude.
- Métricas monetárias mantêm os micros originais e recebem valores decimais auxiliares.
- Insights são regras transparentes; a interpretação estratégica final fica com o Claude.

## Evolução recomendada

- Adicionar cache de relatórios agregados quando volume e custo justificarem.
- Persistir snapshots diários em D1 ou R2 para análises históricas além das janelas da API.
- Criar ferramentas específicas para Performance Max, geografia e Auction Insights conforme as contas utilizadas.
- Adicionar rate limiting por usuário com um binding nativo ou política WAF.
- Adicionar testes de contrato contra uma conta Google Ads de teste em um ambiente separado.
