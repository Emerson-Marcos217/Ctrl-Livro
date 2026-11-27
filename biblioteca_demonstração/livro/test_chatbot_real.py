"""Avaliação opcional com Gemini real e livros fictícios no banco de teste."""

import os
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from .chatbot import ConversaGemini
from .models import Categoria, Exemplar, Livro


@skipUnless(os.environ.get("TESTAR_GEMINI") == "1", "Requer TESTAR_GEMINI=1 e uma chave Gemini configurada")
@override_settings(IA_PROVEDOR="gemini", IA_PESQUISA_WEB=False)
class GeminiChatRealTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        usuario = get_user_model().objects.create_user("teste-chat-real")
        cls.drama = Livro.objects.create(cadastrado_por=usuario, nome="O Que Ficou na Gaveta", autor="Elisa Duarte",
            sinopse="Depois da morte da mãe, Helena volta ao Brasil para reencontrar o irmão e reconstruir os laços da família.")
        cls.romance = Livro.objects.create(cadastrado_por=usuario, nome="Cartas de Paris", autor="Helena Vasconcelos",
            sinopse="Na França, uma professora conhece um músico e inicia uma história de amor.")
        cls.futuro = Livro.objects.create(cadastrado_por=usuario, nome="A Cidade Depois do Amanhã", autor="Renata Avelar",
            sinopse="Em 2147, uma inteligência artificial administra São Paulo, no Brasil, e uma técnica investiga o desaparecimento de bairros dos mapas.")
        for livro, categoria in ((cls.drama, "Drama"), (cls.romance, "Romance"), (cls.futuro, "Ficção científica")):
            livro.categorias.add(Categoria.objects.create(nome=categoria))
            Exemplar.objects.create(livro=livro, codigo=f"TESTE-REAL-{livro.pk}")

    def test_conversa_com_autor_ausente_e_abertura_para_outros_livros(self):
        historico = []
        oi = ConversaGemini("oi", historico).responder()
        self.assertTrue(oi["mensagem"].strip())
        self.assertEqual(oi["recomendacoes"], [])
        historico += [{"papel": "leitor", "mensagem": "oi"}, {"papel": "assistente", **oi}]
        sessao = ConversaGemini("Você tem José de Alencar?", historico)
        ausente = sessao.responder()
        self.assertTrue(sessao.consultou_acervo)
        self.assertEqual(ausente["recomendacoes"], [])
        historico += [{"papel": "leitor", "mensagem": "Você tem José de Alencar?"}, {"papel": "assistente", **ausente}]
        opcoes = ConversaGemini("Então o que você tem aí?", historico).responder()
        self.assertTrue(opcoes["recomendacoes"], "A busca aberta deveria mostrar ao menos um dos livros fictícios.")
        self.assertTrue(all(r["id"] in {self.drama.pk, self.romance.pk, self.futuro.pk} for r in opcoes["recomendacoes"]))

    def test_regiao_europeia_por_significado(self):
        r = ConversaGemini("Me recomende uma história europeia.", []).responder()
        self.assertEqual([l["id"] for l in r["recomendacoes"]], [self.romance.pk])

    def test_futuristica_por_data_da_sinopse(self):
        r = ConversaGemini("Quero uma história futurística.", []).responder()
        self.assertEqual([l["id"] for l in r["recomendacoes"]], [self.futuro.pk])
