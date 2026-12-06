# Estrategia de Cadencia e Acompanhamento

Este documento define as regras operacionais aplicadas automaticamente pelos scripts de `envio/`.

## 1. Cadencia em 3 toques

| Toque | Quando | Objetivo | Fio de e-mail |
| :--- | :--- | :--- | :--- |
| **1** | D0 | Abertura humana baseada em lacuna verificada (sem pitch longo) | Abre o fio (`Message-ID` gravado no SQLite) |
| **2** | D+3 dias uteis | Retomada curta facilitando resposta rapida ("ja resolvemos / pendente / outra pessoa") | Responde no mesmo fio (`In-Reply-To` / `References`) |
| **3** | D+8 dias uteis | Encerramento educado (sem pressao; abre porta para indicacao do responsavel) | Responde no mesmo fio |
| **Fim** | Apos toque 3 | Sem resposta vira `SEM_RETORNO` (nutrir no futuro; trava de 30+ dias) | Nao envia mais |

## 2. Regras de seguranca e reputacao

- **Intervalo aleatorio (jitter):** cada e-mail aguarda um tempo sorteado entre `120s` e `240s` (configuravel via `--min-delay` e `--max-delay`) para simular envio humano e evitar bloqueio por disparo em rajada.
- **Teto diario separado:** recomenda-se começar com `20` a `35` contatos novos/dia + `10` a `15` follow-ups/dia por conta de e-mail aquecida. Follow-ups sempre saem antes de contatos novos.
- **Parada automatica ao responder:** qualquer resposta detectada por `sincronizar_respostas.py` muda a etapa do lead para `RESPONDIDO` e zera o proximo follow-up.
- **Resposta automatica (ferias / protocolo):** nao encerra a cadencia; apenas adia o proximo toque em `+3` dias uteis.
- **Bounce (e-mail invalido):** muda o lead para `BOUNCE`, adiciona o endereco na lista de supressao e nunca mais tenta enviar. Se a taxa de bounce do lote passar de `5%`, pare e revise sua fonte de coleta.
- **Lista de supressao (opt-out):** verificada antes de cada envio. Quem pediu remocao nunca volta para a fila.

## 3. Etapas do funil

- `NOVO`: na fila, ainda nao recebeu o 1o contato.
- `CONTATO_FEITO`: recebeu 1 ou 2 toques e aguarda resposta ou proximo follow-up.
- `RESPONDIDO`: respondeu (cadencia encerrada; entra atendimento humano).
- `REUNIAO`: conversa/demonstracao agendada.
- `PROPOSTA`: proposta enviada.
- `FECHADO`: cliente conquistado.
- `SEM_RETORNO`: concluiu os 3 toques sem resposta.
- `PERDIDO`: recusou ou optou por nao seguir.
- `BOUNCE`: endereco invalido ou bloqueado.

## 4. Banco vs. Planilha

- O banco SQLite (`banco/prospeccao.db`) e sempre a **fonte da verdade**.
- A planilha Excel (`banco/CRM_Prospeccao.xlsx`), gerada por `envio/exportar_crm.py`, e o **espelho visual** para acompanhar o funil, a fila do dia e os indicadores.
