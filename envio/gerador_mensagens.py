#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gerador_mensagens.py - Gera variacoes combinatorias de assunto e corpo de e-mail
a partir de `configuracao/mensagens.yaml` (com fallback para `mensagens.example.yaml`).

Variar assunto e corpo entre os envios reduz drasticamente a chance de o servidor
de destino classificar a campanha como disparo em massa/spam.
"""
from __future__ import annotations

import json
import os
import random
from typing import Any

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MENSAGENS_REAL = os.path.join(ROOT_DIR, "configuracao", "mensagens.yaml")
MENSAGENS_EXEMPLO = os.path.join(ROOT_DIR, "configuracao", "mensagens.example.yaml")

MODELOS_FALLBACK: dict[str, Any] = {
    "primeiro_toque": {
        "padrao": {
            "assuntos": [
                "Duvida rapida sobre a {empresa}",
                "Sobre o contato da {empresa}",
                "Pergunta rapida — {empresa} ({municipio})",
            ],
            "saudacoes": ["Ola, tudo bem?", "Bom dia, tudo bem?"],
            "aberturas": [
                "Estava pesquisando empresas de {segmento} em {municipio} e passei pelo cadastro da {empresa}.",
                "Vi o registro da {empresa} em {municipio}-{uf} e fiquei com uma duvida rapida.",
            ],
            "ganchos": [
                "Notei um ponto especifico ({diagnostico}) e queria confirmar se voces ja estao cuidando disso internamente.",
                "Voces ja resolveram a questao de {diagnostico} ou isso ainda esta na fila?",
            ],
            "fechamentos": [
                "Se fizer sentido, me responda por aqui mesmo e te passo o resumo em 2 minutos.",
                "Se nao for com voce, poderia me indicar quem cuida dessa area?",
            ],
            "assinaturas": ["Abraco,\n{remetente}", "Obrigado,\n{remetente}"],
        }
    },
    "followup_2": {
        "blocos": [
            "Ola, tudo bem?\n\nPassando so para subir o e-mail que mandei em {data_anterior} sobre a {empresa}.\nMe avisa se ja resolveram, se ainda esta pendente ou se devo falar com outra pessoa.\n\nAbraco,\n{remetente}"
        ]
    },
    "followup_3": {
        "blocos": [
            "Ola, tudo bem?\n\nUltimo contato por aqui para nao lotar sua caixa. Vou encerrar o acompanhamento sobre a {empresa} por enquanto.\nSe quiser retomar no futuro, e so responder este e-mail.\n\nAbraco,\n{remetente}"
        ]
    },
}


class _SafeDict(dict):
    def __missing__(self, key):
        return ""


def carregar_modelos() -> dict[str, Any]:
    if yaml is None:
        return MODELOS_FALLBACK
    caminho = MENSAGENS_REAL if os.path.exists(MENSAGENS_REAL) else MENSAGENS_EXEMPLO
    if not os.path.exists(caminho):
        return MODELOS_FALLBACK
    with open(caminho, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or MODELOS_FALLBACK


def resumir_diagnostico(diagnostico_raw: str | None) -> str:
    """Transforma a lista JSON de defeitos/lacunas em frase legivel."""
    if not diagnostico_raw:
        return "sua presenca digital atual"
    try:
        itens = json.loads(diagnostico_raw)
        if isinstance(itens, list) and itens:
            mapa = {
                "sem_site_inferido": "nao encontramos um site oficial ativo",
                "dominio_sem_resposta": "o dominio registrado nao esta respondendo",
                "em_construcao": "o site aparece como em construcao",
                "estacionado": "o dominio esta estacionado",
                "sem_ssl": "o site esta abrindo sem cadeado de seguranca (HTTPS)",
                "certificado_vencido": "o certificado de seguranca do site esta vencido",
                "sem_viewport": "o site nao esta adaptado para celular",
                "hospedagem_gratuita": "o site esta em endereco gratuito",
            }
            legiveis = [mapa.get(str(x), str(x).replace("_", " ")) for x in itens[:2]]
            return " e ".join(legiveis)
    except Exception:
        pass
    return str(diagnostico_raw)


def _contexto_lead(lead: dict[str, Any], remetente: str, data_anterior: str = "") -> _SafeDict:
    empresa = (lead.get("nome_fantasia") or lead.get("razao_social") or "sua empresa").strip()
    contato = (lead.get("nome_contato") or "pessoal").strip()
    municipio = (lead.get("municipio") or "sua cidade").strip()
    uf = (lead.get("uf") or "").strip().upper()
    segmento = (lead.get("segmento") or lead.get("cnae_descricao") or "seu setor").strip()
    site = (lead.get("url_encontrada") or lead.get("site") or "").strip()
    diag = resumir_diagnostico(lead.get("diagnostico"))

    return _SafeDict(
        empresa=empresa,
        contato=contato,
        municipio=municipio,
        uf=uf,
        segmento=segmento,
        site=site,
        diagnostico=diag,
        remetente=remetente or "Equipe",
        data_anterior=data_anterior or "dias atras",
    )


def gerar_primeiro_toque(lead: dict[str, Any], remetente: str = "Equipe") -> dict[str, str]:
    modelos = carregar_modelos()
    rotas = modelos.get("primeiro_toque") or {}
    rota_nome = (lead.get("rota") or "padrao").strip()
    rota = rotas.get(rota_nome) or rotas.get("padrao") or next(iter(rotas.values()))

    ctx = _contexto_lead(lead, remetente)
    assunto = random.choice(rota["assuntos"]).format_map(ctx).strip()
    partes = [
        random.choice(rota["saudacoes"]).format_map(ctx).strip(),
        "",
        random.choice(rota["aberturas"]).format_map(ctx).strip(),
        random.choice(rota["ganchos"]).format_map(ctx).strip(),
        "",
        random.choice(rota["fechamentos"]).format_map(ctx).strip(),
        "",
        random.choice(rota["assinaturas"]).format_map(ctx).strip(),
    ]
    corpo = "\n".join(partes)
    return {"assunto": assunto, "corpo": corpo, "rota": rota_nome}


def gerar_followup(lead: dict[str, Any], numero_toque: int, data_anterior: str, remetente: str = "Equipe") -> dict[str, str]:
    modelos = carregar_modelos()
    chave = "followup_2" if numero_toque <= 2 else "followup_3"
    blocos = (modelos.get(chave) or {}).get("blocos") or []
    if not blocos:
        corpo = f"Ola, passando para retomar meu e-mail de {data_anterior}.\n\nAbraco,\n{remetente}"
    else:
        ctx = _contexto_lead(lead, remetente, data_anterior=data_anterior)
        corpo = random.choice(blocos).format_map(ctx).strip()
    return {"corpo": corpo}
