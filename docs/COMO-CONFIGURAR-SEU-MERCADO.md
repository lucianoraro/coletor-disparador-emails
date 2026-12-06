# Como Configurar o Sistema para o Seu Mercado

O código deste repositório foi pensado para que você **não precise reescrever a lógica de envio ou acompanhamento** ao mudar de nicho. O que muda de um mercado para outro são os parâmetros: **quem você procura, qual lacuna você verifica, o que você escreve e qual ritmo você usa**.

Siga os 6 passos abaixo para adaptar tudo à sua realidade.

---

## Passo 1 — Defina sua oferta e limites em `configuracao/CONFIG.yaml`

Copie `configuracao/CONFIG.example.yaml` para `configuracao/CONFIG.yaml` e preencha:

1. **Oferta clara em 1 frase:** o que você resolve na prática, sem jargões.
2. **Público-alvo (ICP):** porte, região, segmento e quem decide a compra.
3. **Promessas proibidas:** tudo que você (ou sua IA) nunca pode prometer.
4. **Cadência:** comece conservador (ex.: 15–20 novos/dia na primeira semana) e suba para 30–35/dia quando o domínio estiver aquecido.

---

## Passo 2 — Escolha a coleta certa para o seu nicho

### Cenário A: Você vende para empresas locais ou recém-abertas no Brasil
Use o fluxo de **Dados Abertos do CNPJ (Receita Federal)**:

1. Baixe os arquivos da competência mensal em [arquivos.receitafederal.gov.br](https://arquivos.receitafederal.gov.br/dados/cnpj/dados_abertos_cnpj/) (basta uma fatia inicial como `Estabelecimentos0.zip` + `Empresas0.zip` + `Cnaes.zip` + `Municipios.zip` dentro de uma pasta `dados/`).
2. Escolha os 2 primeiros dígitos dos **CNAEs do seu mercado** (exemplos):
   - `45` — Comércio e reparação de veículos
   - `47` — Comércio varejista
   - `55` / `56` — Hotéis, restaurantes e alimentação
   - `62` — Tecnologia da informação
   - `69` — Jurídico e contabilidade
   - `71` — Engenharia e arquitetura
   - `75` — Clínicas veterinárias
   - `85` — Educação e cursos
   - `86` — Clínicas, médicos, dentistas e saúde
   - `96` — Serviços pessoais (estética, lavanderia, etc.)
3. Rode o coletor:
   ```bash
   python coleta/coletar_cnpjs.py --dir dados/2026-11 --dias 60 --cnaes 86 --uf SC --saida candidatos.csv --limite 300
   ```
4. **Dica de ouro (evite falar com o contador):** empresas recém-abertas costumam cadastrar o e-mail do escritório de contabilidade na Receita. Use `extrair_contabilidades.py` + `observar_contatos.py` para separar automaticamente e-mails próprios (`proprio`) de e-mails de contador (`contador`) e lixo (`placeholder`). O disparador só envia para contatos próprios!
5. Se sua oferta envolve presença digital, rode `classificar.py` para verificar DNS/SSL/HTTP de cada empresa e gerar o diagnóstico real automaticamente.

### Cenário B: Você vende para empresas B2B, órgãos públicos ou listas de domínios
Use o **Crawler de E-mails em Sites (`coletor_emails_web.py`)**:

1. Monte um arquivo `sites.txt` com um site por linha (ex.: empresas de um diretório setorial, expositores de uma feira ou clientes potenciais da sua região).
2. Ajuste `--priorizar` para os departamentos que compram de você:
   - Vende software financeiro/fiscal? `--priorizar "financeiro,fiscal,tributos,contabilidade"`
   - Vende matéria-prima ou logística? `--priorizar "compras,suprimentos,logistica"`
   - Vende marketing ou comercial? `--priorizar "comercial,marketing,vendas,diretoria"`
3. Execute:
   ```bash
   python coleta/coletor_emails_web.py --lista sites.txt --priorizar "compras,comercial,diretoria" --saida coletados.csv
   ```
   O script visita a home + páginas de contato, decodifica e-mails escondidos pelo Cloudflare e respeita limite de taxa por IP.

### Cenário C: Você já tem uma planilha própria (CRM antigo, indicações, eventos)
Formate sua planilha seguindo `coleta/exemplo_leads.example.csv` e importe com:
```bash
python coleta/importar_csv.py --csv minha_base.csv --campanha feira-2026
```

---

## Passo 3 — Escreva mensagens que pareçam escritas por uma pessoa

Copie `configuracao/mensagens.example.yaml` para `configuracao/mensagens.yaml`.

Regras práticas que mais aumentam taxa de resposta:
- **Texto puro, curto (3 a 5 linhas):** nada de banner, logotipo gigante, botão colorido ou HTML pesado no 1º contato.
- **Mencione algo específico e verificável:** use `{empresa}`, `{municipio}`, `{segmento}` e `{diagnostico}`.
- **Nunca faça pitch longo nem mande preço frio no 1º e-mail:** o objetivo do primeiro e-mail não é fechar a venda — é abrir uma conversa de 2 minutos.
- **Crie múltiplas rotas se você tiver perfis diferentes:** por exemplo, crie no YAML uma rota `sem_site` e outra `decisor_direto`, e preencha a coluna `rota` do lead no banco ou CSV.
- **Sempre rode `--preview 5` antes de disparar** para ler em voz alta e ver se soa natural.

---

## Passo 4 — Configure sua conta de e-mail com segurança

Antes de disparar em produção, verifique 4 itens no DNS do seu domínio remetente:
1. **SPF** publicado corretamente para seu provedor (Zoho, Google Workspace, etc.).
2. **DKIM** ativado no painel do provedor.
3. **DMARC** configurado (pelo menos `p=none` ou `p=quarantine`).
4. **Conta separada para prospecção (recomendado):** se puder, use uma caixa dedicada (ou domínio secundário parecido com o principal) para não misturar cota de prospecção com o e-mail de atendimento aos clientes atuais.

Depois rode:
```bash
python envio/disparador_email.py --configurar
```

---

## Passo 5 — Ajuste o ritmo e a tabela de acompanhamento

- **Intervalo aleatório:** mantenha `--min-delay 120 --max-delay 240` (2 a 4 minutos entre cada e-mail). Se quiser ainda mais conservador, use `180` a `360`.
- **Ordem do dia:**
  1. `sincronizar_respostas.py` (para quem respondeu sair da cadência na hora)
  2. `disparar_followup.py` (quem já recebeu o 1º contato converte mais do que lista fria)
  3. `disparador_email.py` (novos contatos)
  4. `exportar_crm.py` (atualiza a planilha `banco/CRM_Prospeccao.xlsx`)
- **Trava de qualidade:** olhe a aba **Resumo** do Excel semanalmente. Se a taxa de bounce passar de **5%**, pare os envios e melhore a filtragem da coleta antes de continuar.

---

## Passo 6 — Use as 8 Skills de IA para escrever e negociar melhor

Os scripts automatizam coleta, cadência e planilha — mas **quem vende de verdade é a conversa depois que o lead responde**.

As 8 skills na pasta `skills/` funcionam com qualquer agente de IA compatível (Claude Code, Antigravity, Cursor, etc.):
- Use **`01-prospeccao-fria`** + **`06-lista-negra-e-governanca`** para gerar e revisar seus blocos em `configuracao/mensagens.yaml` sem jargões proibidos.
- Use **`02-pesquisa-de-lead`** antes de abordar contas de ticket alto.
- Use **`03-negociacao-whatsapp`**, **`04-quebra-de-objecoes`** e **`07-psicologia-por-perfil`** sempre que um lead responder pedindo preço, dizendo "vou ver com meu sócio" ou travando a negociação.
