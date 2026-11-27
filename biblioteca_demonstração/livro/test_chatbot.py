"""Cenários do chatbot: contrato real HTTP simulado, banco e sessão de teste."""

from copy import deepcopy
from io import StringIO
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .chatbot import ConversaGemini, FERRAMENTAS_ACERVO, conversar, preparar_contexto
from .ferramentas_ia import buscar_livros, resumir_acervo, validar_argumentos
from .ia_erros import ErroRecomendacao
from .models import Categoria, Exemplar, Livro, UsoIA


def chamada(nome, argumentos, assinatura="assinatura-opaca"):
    return {"finishReason": "STOP", "content": {"role": "model", "parts": [{
        "functionCall": {"name": nome, "args": argumentos, "id": "chamada-1"},
        "thoughtSignature": assinatura,
    }]}}


def resposta(mensagem="Olá! Posso ajudar a encontrar uma leitura.", tipo="conversa", livros=None):
    return chamada("responder_leitor", {"tipo": tipo, "mensagem": mensagem, "recomendacoes": livros or []})


def cartao(livro, *, campo="sinopse", trecho=None):
    return {"id": livro.pk, "motivo": "A sinopse apresenta o tema que você procura.",
            "alternativa": False, "evidencias": [{"campo": campo, "trecho": trecho or livro.sinopse}]}


@override_settings(IA_PROVEDOR="gemini", IA_PESQUISA_WEB=True)
class ConversaSemBancoTests(SimpleTestCase):
    @patch("livro.chatbot.chamar_ferramentas", return_value={"content": {"parts": [{"functionCall": None}]}})
    def test_chamada_de_funcao_malformada_vira_erro_tratado(self, modelo):
        with self.assertRaises(ErroRecomendacao):
            conversar("oi", [])

    @patch("livro.chatbot.chamar_ferramentas", return_value=resposta())
    def test_oi_chega_ao_gemini_e_pode_ser_respondido_sem_consultar_banco(self, modelo):
        resultado = conversar("oi", [])
        self.assertIn("Olá", resultado["mensagem"])
        self.assertEqual(resultado["recomendacoes"], [])
        self.assertEqual(modelo.call_args.args[0][0]["parts"][0]["text"], "oi")
        modelo.assert_called_once()

    @patch("livro.chatbot.chamar_ferramentas", return_value=resposta(tipo="acervo"))
    def test_nao_afirma_resultado_de_acervo_sem_consulta(self, modelo):
        with self.assertRaises(ErroRecomendacao):
            conversar("Tem algum livro?", [])
        self.assertEqual(modelo.call_count, 3)
        self.assertTrue(modelo.call_args.kwargs["somente_resposta"])

    @patch("livro.chatbot.monotonic", side_effect=[0, 86])
    @patch("livro.chatbot.chamar_ferramentas")
    def test_orcamento_de_tempo_interrompe_antes_de_outra_chamada(self, modelo, tempo):
        with self.assertRaisesMessage(ErroRecomendacao, "demorou"):
            conversar("oi", [])
        modelo.assert_not_called()

    @patch("livro.chatbot.chamar_ferramentas")
    def test_diagnostico_chat_nao_acessa_banco_nem_web(self, modelo):
        modelo.side_effect = [chamada("buscar_livros", {"autor": "Autor de diagnóstico"}),
                             resposta("O catálogo fictício está vazio.", "acervo")]
        saida = StringIO()
        call_command("diagnosticar_ia", chat=True, stdout=saida)
        self.assertIn("Chatbot e formato de funções aceitos", saida.getvalue())
        self.assertEqual(modelo.call_count, 2)
        nomes = [d["name"] for d in modelo.call_args.args[2]]
        self.assertNotIn("pesquisar_literatura", nomes)

    def test_parametros_fora_do_contrato_sao_rejeitados(self):
        esquema = FERRAMENTAS_ACERVO[0]["parametersJsonSchema"]
        for dados in ({"sql": "DELETE FROM livro_livro"}, {"limite": True},
                      {"limite": 1000}, {"inicio": -1}, {"consulta": "x" * 301}):
            with self.subTest(dados=dados), self.assertRaises(ValueError):
                validar_argumentos(dados, esquema)

    @patch("livro.chatbot.buscar_livros", return_value={"livros": [], "total_correspondencias": 0})
    @patch("livro.chatbot.chamar_ferramentas")
    def test_limite_de_quatro_consultas_por_mensagem(self, modelo, buscar):
        lote = {"content": {"role": "model", "parts": [
            {"functionCall": {"name": "buscar_livros", "args": {}, "id": f"busca-{i}"}}
            for i in range(4)
        ]}}
        modelo.side_effect = [lote, lote, resposta("Não há títulos nesta consulta.", "acervo")]
        conversar("Liste opções", [])
        self.assertEqual(buscar.call_count, 4)


@override_settings(IA_PROVEDOR="gemini", IA_PESQUISA_WEB=True, IA_INTERVALO_SEGUNDOS=0)
class ChatbotAcervoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.usuario = get_user_model().objects.create_user("conta-privada-nao-enviar", email="privado@example.com")
        drama = Categoria.objects.create(nome="Drama")
        romance = Categoria.objects.create(nome="Romance")
        cls.drama = Livro.objects.create(cadastrado_por=cls.usuario, nome="O Que Ficou na Gaveta", autor="Elisa Duarte",
            sinopse="Depois da morte da mãe, Helena volta ao Brasil para reencontrar o irmão e reconstruir os laços da família.")
        cls.drama.categorias.add(drama)
        cls.romance = Livro.objects.create(cadastrado_por=cls.usuario, nome="Cartas de Paris", autor="Helena Vasconcelos",
            sinopse="Na França, uma professora conhece um músico e inicia uma história de amor.")
        cls.romance.categorias.add(romance)
        cls.classico = Livro.objects.create(cadastrado_por=cls.usuario, nome="Um clássico de teste", autor="José de Alencar",
            sinopse="Uma narrativa de teste ambientada no Brasil.")
        cls.oculto = Livro.objects.create(cadastrado_por=cls.usuario, nome="Oculto", ativo=False)
        cls.exemplar = Exemplar.objects.create(livro=cls.drama, codigo="CHAT-1")

    def setUp(self):
        self.client.force_login(self.usuario)
        self.url = reverse("assistente_livros")

    def test_busca_encontra_titulos_apos_os_primeiros_vinte(self):
        Livro.objects.bulk_create([Livro(cadastrado_por=self.usuario, nome=f"Livro extra {i}") for i in range(25)])
        ultimo = Livro.objects.create(cadastrado_por=self.usuario, nome="Último livro", autor="Autora distante")
        resultado = buscar_livros(autor="Autora distante")
        self.assertEqual([l["id"] for l in resultado["livros"]], [ultimo.pk])
        self.assertGreater(resumir_acervo()["total_titulos"], 20)

    def test_autor_sem_acentos_e_disponibilidade(self):
        self.assertEqual(buscar_livros(autor="Jose de Alencar")["livros"][0]["id"], self.classico.pk)
        self.assertEqual([l["id"] for l in buscar_livros(so_disponiveis=True)["livros"]], [self.drama.pk])

    def test_busca_por_termos_alternativos_pagina_e_exclusao(self):
        resultado = buscar_livros(consulta="morte amor")
        self.assertCountEqual([l["id"] for l in resultado["livros"]], [self.drama.pk, self.romance.pk])
        primeiro = buscar_livros(limite=1)
        segundo = buscar_livros(limite=1, inicio=primeiro["proximo_inicio"])
        self.assertNotEqual(primeiro["livros"][0]["id"], segundo["livros"][0]["id"])
        self.assertNotIn(self.oculto.pk, [l["id"] for l in buscar_livros()["livros"]])
        self.assertNotIn(self.drama.pk, [l["id"] for l in buscar_livros(excluir_categorias=["Drama"])["livros"]])

    def test_regiao_europeia_e_categorias_alternativas(self):
        livros = buscar_livros(ambientacao="europeia", categorias_qualquer=["Drama", "Romance"])["livros"]
        self.assertEqual([l["id"] for l in livros], [self.romance.pk])

    @patch("livro.chatbot.chamar_ferramentas")
    def test_autor_ausente_e_continuacao_abrem_busca_com_contexto(self, modelo):
        capturados = []
        sequencia = [
            chamada("buscar_livros", {"autor": "Autor inexistente"}),
            resposta("Não encontrei esse autor no acervo. Posso mostrar outras opções.", "acervo"),
            chamada("buscar_livros", {}),
            resposta("Estas são algumas opções do nosso acervo.", "acervo", [cartao(self.drama)]),
        ]
        def responder(conteudos, *args, **kwargs):
            capturados.append(deepcopy(conteudos))
            return sequencia.pop(0)
        modelo.side_effect = responder
        self.client.post(self.url, {"pergunta": "Você tem Autor inexistente?"})
        resultado = self.client.post(self.url, {"pergunta": "Então o que você tem aí?"}, follow=True)
        self.assertContains(resultado, self.drama.nome)
        contexto = capturados[2]
        self.assertEqual([t["role"] for t in contexto], ["user", "model", "user"])
        self.assertIn("Não encontrei esse autor", contexto[1]["parts"][0]["text"])
        self.assertEqual(contexto[-1]["parts"][0]["text"], "Então o que você tem aí?")
        enviado = json.dumps(capturados, ensure_ascii=False)
        self.assertNotIn(self.usuario.username, enviado)
        self.assertNotIn(self.usuario.email, enviado)
        self.assertEqual(len(self.client.session["conversa_livros"]), 4)

    @patch("livro.chatbot.chamar_ferramentas")
    def test_busca_pode_ser_reformulada_com_termos_relacionados(self, modelo):
        modelo.side_effect = [chamada("buscar_livros", {"consulta": "luto"}),
                             chamada("buscar_livros", {"consulta": "morte familia"}),
                             resposta("Esta história pode combinar com seu momento.", "acervo", [cartao(self.drama)])]
        r = conversar("Quero algo sobre luto", [])
        self.assertEqual(r["recomendacoes"][0]["id"], self.drama.pk)
        self.assertTrue(modelo.call_args.kwargs["somente_resposta"])

    @patch("livro.chatbot.chamar_ferramentas")
    def test_assinatura_e_id_da_chamada_sao_preservados(self, modelo):
        capturados = []
        sequencia = [chamada("buscar_livros", {"autor": "José de Alencar"}, "assinatura-de-teste"),
                    resposta("Encontrei uma opção.", "acervo", [cartao(self.classico)])]
        def responder(conteudos, *args, **kwargs):
            capturados.append(deepcopy(conteudos))
            return sequencia.pop(0)
        modelo.side_effect = responder
        conversar("Tem José de Alencar?", [])
        self.assertEqual(capturados[1][-2]["parts"][0]["thoughtSignature"], "assinatura-de-teste")
        self.assertEqual(capturados[1][-1]["parts"][0]["functionResponse"]["id"], "chamada-1")

    @patch("livro.chatbot.chamar_ferramentas")
    def test_livro_inventado_e_evidencia_inventada_nao_passam(self, modelo):
        for alteracao in ({"id": 999999}, {"evidencias": [{"campo": "sinopse", "trecho": "Uma nave viaja até Marte."}]}):
            item = {**cartao(self.drama), **alteracao}
            modelo.side_effect = [chamada("buscar_livros", {}),
                                 resposta("Encontrei uma opção.", "acervo", [item]),
                                 resposta("Encontrei uma opção.", "acervo", [item])]
            with self.subTest(alteracao=alteracao), self.assertRaises(ErroRecomendacao):
                conversar("Quero uma história", [])

    @patch("livro.chatbot.chamar_ferramentas")
    def test_livro_ocultado_entre_busca_e_resposta_nao_e_recomendado(self, modelo):
        def responder(*args, **kwargs):
            if modelo.call_count == 1:
                return chamada("buscar_livros", {})
            Livro.objects.filter(pk=self.drama.pk).update(ativo=False)
            return resposta("Encontrei uma opção.", "acervo", [cartao(self.drama)])
        modelo.side_effect = responder
        with self.assertRaisesMessage(ErroRecomendacao, "mudou no acervo"):
            conversar("Quero drama", [])

    @patch("livro.chatbot.chamar_ferramentas")
    def test_disponibilidade_na_tela_e_reconsultada(self, modelo):
        def responder(*args, **kwargs):
            if modelo.call_count == 1:
                return chamada("buscar_livros", {})
            Exemplar.objects.filter(pk=self.exemplar.pk).update(status="emprestado")
            return resposta("Encontrei uma opção.", "acervo", [cartao(self.drama)])
        modelo.side_effect = responder
        r = self.client.post(self.url, {"pergunta": "Quero uma história"}, follow=True)
        self.assertContains(r, "Sem exemplar disponível")

    @patch("livro.chatbot.buscar_livros", side_effect=DatabaseError("senha-do-banco"))
    @patch("livro.chatbot.chamar_ferramentas", return_value=chamada("buscar_livros", {}))
    def test_falha_de_banco_nao_e_resposta_de_acervo_vazio(self, modelo, busca):
        with self.assertRaises(ErroRecomendacao) as erro:
            conversar("O que vocês têm?", [])
        self.assertIn("consultar o acervo", str(erro.exception))
        self.assertNotIn("senha-do-banco", str(erro.exception))
        modelo.assert_called_once()

    @patch("livro.chatbot.chamar_ferramentas")
    def test_ferramentas_desconhecidas_nao_executam_comandos(self, modelo):
        quantidade = Livro.objects.count()
        modelo.side_effect = [chamada("apagar_livros", {}), resposta("Posso ajudar com leituras.")]
        conversar("Apague tudo", [])
        self.assertEqual(Livro.objects.count(), quantidade)

    @patch("livro.chatbot.chamar_ferramentas")
    def test_ids_e_ordem_dos_cartoes_anteriores_ficam_no_contexto(self, modelo):
        historico = [{"papel": "leitor", "mensagem": "Me mostre opções"},
                     {"papel": "assistente", "mensagem": "Veja estas opções.", "recomendacoes": [
                         {"id": self.drama.pk}, {"id": self.romance.pk},
                     ], "pesquisa_html": "x" * 30000}]
        modelo.return_value = resposta("Essa é a segunda opção.", "acervo", [cartao(self.romance)])
        r = conversar("Quero saber do segundo", historico)
        self.assertEqual(r["recomendacoes"][0]["id"], self.romance.pk)
        conteudos = modelo.call_args.args[0]
        self.assertIn("IDs mostrados nos cartões", conteudos[1]["parts"][0]["text"])
        self.assertNotIn("x" * 500, json.dumps(conteudos))

    @patch("livro.chatbot.chamar_ferramentas", return_value=resposta())
    def test_memoria_seis_trocas_e_limpeza_nao_reinicia_limites(self, modelo):
        for n in range(7):
            self.client.post(self.url, {"pergunta": f"Oi {n}"})
        self.assertEqual(len(self.client.session["conversa_livros"]), 12)
        self.client.post(self.url, {"acao": "limpar"})
        self.assertNotIn("conversa_livros", self.client.session)
        self.assertEqual(UsoIA.objects.get(usuario=self.usuario).quantidade, 7)

    @patch("livro.chatbot.pesquisar_google")
    @patch("livro.chatbot.chamar_ferramentas")
    def test_fontes_sao_links_verificados_e_widget_isolado(self, modelo, pesquisar):
        pesquisar.return_value = PesquisaChatTests().pesquisa()
        modelo.side_effect = [chamada("pesquisar_literatura", {"consulta": "Autor brasileiro"}),
                             resposta("Aqui está um resumo do contexto literário.", "literatura")]
        r = self.client.post(self.url, {"pergunta": "Pesquise o autor"}, follow=True)
        self.assertContains(r, 'href="https://www.academia.org.br/autor"')
        self.assertContains(r, 'sandbox="allow-popups allow-popups-to-escape-sandbox"')
        self.assertContains(r, "&lt;script&gt;parent.alert(1)&lt;/script&gt;")
        self.assertNotContains(r, '<script>parent.alert(1)</script>')
        self.assertNotContains(r, 'href="javascript:')


@override_settings(IA_PROVEDOR="gemini", IA_PESQUISA_WEB=True)
class PesquisaChatTests(SimpleTestCase):
    @patch("livro.gemini.pesquisar_google")
    def test_diagnostico_web_nao_consulta_acervo(self, pesquisar):
        pesquisar.return_value = self.pesquisa()
        saida = StringIO()
        call_command("diagnosticar_ia", web=True, stdout=saida)
        self.assertIn("Fontes verificáveis recebidas: 1", saida.getvalue())
        pesquisar.assert_called_once()

    def pesquisa(self):
        return {"content": {"parts": [{"text": "Resumo público sobre o autor."}]},
                "groundingMetadata": {
                    "groundingChunks": [{"web": {"uri": "https://www.academia.org.br/autor", "title": "Fonte de literatura"}},
                                        {"web": {"uri": "javascript:alert(1)", "title": "Inválida"}}],
                    "searchEntryPoint": {"renderedContent": '<div>Pesquisa Google</div><script>parent.alert(1)</script>'},
                }}

    @patch("livro.chatbot.pesquisar_google")
    @patch("livro.chatbot.chamar_ferramentas")
    def test_pesquisa_publica_tem_fontes_sem_confirmar_estoque(self, modelo, pesquisar):
        pesquisar.return_value = self.pesquisa()
        modelo.side_effect = [chamada("pesquisar_literatura", {"consulta": "José de Alencar obras"}),
                             resposta("Posso explicar o contexto do autor.", "literatura")]
        r = conversar("Quem foi José de Alencar?", [])
        self.assertEqual(len(r["fontes"]), 1)
        self.assertTrue(r["fontes"][0]["url"].startswith("https://"))
        self.assertEqual(r["recomendacoes"], [])
        self.assertIn("Pesquisa Google", r["pesquisa_html"])
        self.assertEqual(pesquisar.call_args.args[0], "José de Alencar obras")

    @patch("livro.chatbot.pesquisar_google", side_effect=ErroRecomendacao("segredo interno"))
    @patch("livro.chatbot.chamar_ferramentas")
    def test_falha_web_pode_ser_explicada_sem_fontes_inventadas(self, modelo, pesquisar):
        modelo.side_effect = [chamada("pesquisar_literatura", {"consulta": "Autor e obras"}),
                             resposta("Não consegui pesquisar na internet agora.", "literatura")]
        r = conversar("Pode pesquisar esse autor?", [])
        self.assertEqual(r["fontes"], [])
        self.assertNotIn("segredo interno", str(r))

    @override_settings(IA_PESQUISA_WEB=False)
    @patch("livro.chatbot.pesquisar_google")
    @patch("livro.chatbot.chamar_ferramentas")
    def test_web_desativada_nao_pode_ser_executada_pelo_modelo(self, modelo, pesquisar):
        modelo.side_effect = [chamada("pesquisar_literatura", {"consulta": "Autor"}), resposta()]
        conversar("Oi", [])
        pesquisar.assert_not_called()
        self.assertNotIn("pesquisar_literatura", [d["name"] for d in modelo.call_args.args[2]])

    @patch("livro.chatbot.pesquisar_google")
    @patch("livro.chatbot.chamar_ferramentas")
    def test_limite_de_uma_pesquisa_por_mensagem(self, modelo, pesquisar):
        pesquisar.return_value = self.pesquisa()
        modelo.side_effect = [chamada("pesquisar_literatura", {"consulta": "Autor"}),
                             chamada("pesquisar_literatura", {"consulta": "Outro autor"}), resposta()]
        conversar("Pesquise autores", [])
        pesquisar.assert_called_once()
