# Skills de Prospecção e Vendas para Agentes de IA

Esta pasta reúne **8 skills modulares** (em formato `SKILL.md`) que ensinam um agente de IA (Claude Code, Antigravity, Cursor, Windsurf, Codex ou similares) a operar a parte consultiva e estratégica da prospecção ativa:

| Skill | O que faz |
| :--- | :--- |
| [`01-prospeccao-fria`](01-prospeccao-fria/SKILL.md) | Priorização de fila (Tier A/B/C), mapeamento de lacunas reais, regras de opt-out e primeiras mensagens humanas sem pitch agressivo. |
| [`02-pesquisa-de-lead`](02-pesquisa-de-lead/SKILL.md) | Pesquisa pré-abordagem em fontes públicas para montar dossiê de decisor, gatilho de momento e lacuna verificada (sem inventar dados). |
| [`03-negociacao-whatsapp`](03-negociacao-whatsapp/SKILL.md) | Condução consultiva após a primeira resposta (e-mail, WhatsApp, LinkedIn ou Direct): empatia tática, diagnóstico, valor e fechamento. |
| [`04-quebra-de-objecoes`](04-quebra-de-objecoes/SKILL.md) | Classifica dúvida real vs. receio vs. "não" definitivo e trata objeções comuns sem brigar e sem dar desconto por reflexo. |
| [`05-follow-up-e-reconquista`](05-follow-up-e-reconquista/SKILL.md) | Cadência de até 3 toques úteis, trava rígida de 30 dias, parada automática no primeiro "não" e protocolo de reconquista tardia. |
| [`06-lista-negra-e-governanca`](06-lista-negra-e-governanca/SKILL.md) | Lista negra de jargões banidos, opt-out definitivo entre canais, limites anti-spam e auditoria pós-perda. |
| [`07-psicologia-por-perfil`](07-psicologia-por-perfil/SKILL.md) | Adaptação de linguagem, prova e ritmo conforme o perfil do comprador (gestor prático, técnico, profissional liberal, etc.). |
| [`08-arquitetura-operacao-24-7`](08-arquitetura-operacao-24-7/SKILL.md) | Blueprint técnico para escalar a operação com segurança, filas, limites anti-bloqueio e logs de conversão. |

## Como usar no seu agente de IA

1. Copie as pastas `01-*` a `08-*` para o diretório de skills do seu agente (por exemplo `.agent/skills/` ou `.claude/skills/`).
2. Preencha seu arquivo `configuracao/CONFIG.yaml` com sua oferta, público-alvo, preço e proibições.
3. Peça ao agente para ler `configuracao/CONFIG.yaml` junto com a skill correspondente — por exemplo:
   - *"Use a skill `01-prospeccao-fria` e meu `CONFIG.yaml` para criar 5 variações de primeiro e-mail em `configuracao/mensagens.yaml`."*
   - *"Use a skill `04-quebra-de-objecoes` para me ajudar a responder este e-mail que um lead mandou..."*
