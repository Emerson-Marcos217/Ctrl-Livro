"""Consultas de leitura para o chatbot. Nenhum SQL ou dado de conta vem do modelo."""

from heapq import nlargest
import re

from django.db.models import Count

from .catalogo import catalogo_atual
from .models import Categoria, Livro
from .preferencias import (
    contem, corresponde_ambientacao, normalizar, normalizar_categoria,
    pede_ambientacao_futura,
)


def validar_argumentos(valor, esquema):
    """Valida também no servidor os parâmetros das funções declaradas à IA."""
    tipo = esquema["type"]
    valido = {
        "object": isinstance(valor, dict), "array": isinstance(valor, list),
        "string": isinstance(valor, str), "integer": type(valor) is int,
        "boolean": type(valor) is bool,
    }[tipo]
    if not valido:
        raise ValueError("Tipo inválido")
    if tipo == "object":
        campos = esquema.get("properties", {})
        if set(esquema.get("required", [])) - valor.keys() or valor.keys() - campos.keys():
            raise ValueError("Campos inválidos")
        for campo, conteudo in valor.items():
            validar_argumentos(conteudo, campos[campo])
    elif tipo == "array":
        if not esquema.get("minItems", 0) <= len(valor) <= esquema.get("maxItems", 12):
            raise ValueError("Quantidade inválida")
        for item in valor:
            validar_argumentos(item, esquema["items"])
    elif tipo == "string":
        if not esquema.get("minLength", 0) <= len(valor) <= esquema.get("maxLength", 2000):
            raise ValueError("Texto inválido")
        if "enum" in esquema and valor not in esquema["enum"]:
            raise ValueError("Opção inválida")
    elif tipo == "integer":
        if not esquema.get("minimum", 0) <= valor <= esquema.get("maximum", 2**63-1):
            raise ValueError("Número inválido")


def serializar_livro(livro):
    return {
        "id": livro.pk, "titulo": livro.nome, "autor": livro.autor, "coautor": livro.co_autor,
        "categorias": [c.nome for c in livro.categorias.all()],
        "sinopse": livro.sinopse[:1200], "exemplares_disponiveis": livro.disponiveis,
    }


_PALAVRAS_COMUNS = frozenset((
    "a", "o", "as", "os", "um", "uma", "uns", "umas", "de", "da", "do", "das", "dos",
    "no", "na", "nos", "nas", "em", "e", "ou", "que", "com", "para", "por", "sobre",
    "quero", "gostaria", "livro", "livros", "historia", "historias", "leitura", "algo",
))


def buscar_livros(**filtros):
    """Percorre o acervo em lotes, mantendo em memória só os melhores candidatos.

    A busca textual recupera candidatos; a avaliação de significado cabe ao Gemini.
    Não há limite global de títulos ativos. Para acervos muito grandes, o ranking
    pode ser substituído por um índice de busca, sem alterar o contrato da função.
    """
    consulta = filtros.get("consulta", "")
    termos = [t for t in dict.fromkeys(re.findall(r"\w+", normalizar(consulta)))
              if t not in _PALAVRAS_COMUNS][:12]
    autor, titulo = filtros.get("autor", ""), filtros.get("titulo", "")
    categorias = filtros.get("categorias", [])
    qualquer = filtros.get("categorias_qualquer", [])
    excluir = filtros.get("excluir_categorias", [])
    local = filtros.get("ambientacao", "")
    limite, inicio = filtros.get("limite", 10), filtros.get("inicio", 0)
    total = 0

    def candidatos():
        nonlocal total
        for livro in catalogo_atual().iterator(chunk_size=200):
            dados = serializar_livro(livro)
            if autor and not (contem(dados["autor"], autor) or contem(dados["coautor"], autor)):
                continue
            if titulo and not contem(dados["titulo"], titulo):
                continue
            nomes = {normalizar_categoria(c) for c in dados["categorias"]}
            if categorias and not all(normalizar_categoria(c) in nomes for c in categorias):
                continue
            if qualquer and not any(normalizar_categoria(c) in nomes for c in qualquer):
                continue
            if excluir and any(normalizar_categoria(c) in nomes for c in excluir):
                continue
            if filtros.get("so_disponiveis", False) and not dados["exemplares_disponiveis"]:
                continue
            if local and not pede_ambientacao_futura(local) and not corresponde_ambientacao(dados["sinopse"], local):
                continue
            pontos = 0
            for termo in termos:
                pontos += 6 * contem(dados["titulo"], termo)
                pontos += 4 * any(contem(c, termo) for c in dados["categorias"])
                pontos += 3 * contem(dados["autor"] + " " + dados["coautor"], termo)
                pontos += contem(dados["sinopse"], termo)
            if termos and not pontos:
                continue
            total += 1
            yield (pontos, int(dados["exemplares_disponiveis"] > 0), -dados["id"], dados)

    melhores = nlargest(inicio + limite + 1, candidatos(), key=lambda item: item[:3])
    pagina = melhores[inicio:inicio + limite]
    return {
        "filtros": filtros, "total_correspondencias": total,
        "livros": [item[3] for item in pagina],
        "ha_mais": total > inicio + limite,
        "proximo_inicio": inicio + limite if total > inicio + limite else None,
        "observacao": (
            "Busca textual e por filtros. Avalie o significado das sinopses para recomendar. "
            "Se faltar vocabulário, reformule consulta com termos relacionados, "
            "ou use uma consulta vazia para examinar opções. Categoria, autor, título e "
            "disponibilidade só devem restringir a busca quando o leitor os exigir. "
            "Épocas amplas como futuro precisam de avaliação da sinopse."
        ),
    }


def consultar_livro(id):
    livro = catalogo_atual().filter(pk=id).first()
    return {"livro": serializar_livro(livro) if livro else None}


def resumir_acervo():
    categorias = Categoria.objects.filter(livros__ativo=True).annotate(
        quantidade=Count("livros", distinct=True),
    ).order_by("-quantidade", "nome")
    return {
        "total_titulos": Livro.objects.filter(ativo=True).count(),
        "categorias": list(categorias.values("nome", "quantidade")[:12]),
        "observacao": "O total inclui títulos sem exemplar disponível. Busque livros para conferir disponibilidade.",
    }
