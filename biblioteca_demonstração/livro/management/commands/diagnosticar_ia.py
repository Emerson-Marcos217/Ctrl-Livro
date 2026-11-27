"""Testa o provedor configurado, enviando somente dados fictícios."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from livro.recomendacoes import ErroRecomendacao, consultar_ia
from livro.gemini import conferir_chave


class Command(BaseCommand):
    help = "Faz uma chamada de teste à IA, sem enviar o catálogo, e mostra o diagnóstico local."

    def add_arguments(self, parser):
        grupo = parser.add_mutually_exclusive_group()
        grupo.add_argument("--configuracao", action="store_true",
                            help="Confere apenas a colagem da chave Gemini, sem chamar a API.")
        grupo.add_argument("--chat", action="store_true",
                            help="Testa o chatbot Gemini com funções e catálogo fictício vazio, sem acessar o acervo.")
        grupo.add_argument("--web", action="store_true",
                            help="Testa uma pesquisa pública no Google, sem enviar catálogo nem histórico.")

    def handle(self, *args, **options):
        if options["web"]:
            if settings.IA_PROVEDOR != "gemini":
                raise CommandError("Configure IA_PROVEDOR=gemini para testar a pesquisa pública.")
            from livro.chatbot import extrair_pesquisa
            from livro.gemini import pesquisar_google
            self.stdout.write("Testando Google Search com uma consulta pública. Nenhum dado do acervo será enviado.")
            try:
                candidato = pesquisar_google("Informações literárias básicas sobre José de Alencar, com fontes verificáveis.")
                resultado, fontes, _ = extrair_pesquisa(candidato)
            except ErroRecomendacao as erro:
                raise CommandError(str(erro)) from None
            if not fontes:
                raise CommandError(resultado["erro"])
            self.stdout.write(self.style.SUCCESS(f"Pesquisa pública aceita. Fontes verificáveis recebidas: {len(fontes)}."))
            return
        if options["chat"]:
            if settings.IA_PROVEDOR != "gemini":
                raise CommandError("Configure IA_PROVEDOR=gemini para testar o chatbot.")
            from livro.chatbot import conversar
            self.stdout.write("Testando chatbot Gemini com catálogo fictício. O acervo real e a pesquisa web não serão usados.")
            try:
                conversar("Teste técnico: consulte buscar_livros para autor 'Autor de diagnóstico' e finalize com uma mensagem breve. O catálogo fictício está vazio.",
                          [], diagnostico=True)
            except ErroRecomendacao as erro:
                raise CommandError(str(erro)) from None
            self.stdout.write(self.style.SUCCESS("Chatbot e formato de funções aceitos pelo Gemini."))
            return
        if options["configuracao"]:
            if settings.IA_PROVEDOR != "gemini":
                raise CommandError("Configure IA_PROVEDOR=gemini para conferir a chave.")
            try:
                conferir_chave()
            except ErroRecomendacao as erro:
                raise CommandError(str(erro)) from None
            self.stdout.write("Formato da chave aceito localmente. A validade e a cota ainda precisam do teste da API.")
            return
        provedor = "Ollama local" if settings.IA_PROVEDOR == "ollama" else "Gemini"
        self.stdout.write(f"Testando {provedor} com dados fictícios. Nenhum dado do acervo será enviado.")
        try:
            consultar_ia({"pedido": "Quero romance", "historico": []},
                         diagnostico=True, etapa="preferencias")
            consultar_ia({
                "pedido": "Teste de conexão: responda com uma mensagem breve e nenhuma recomendação.",
                "historico": [],
                "catalogo": [],
            }, diagnostico=True)
        except ErroRecomendacao as erro:
            raise CommandError(str(erro)) from None
        self.stdout.write(self.style.SUCCESS(
            "Conexão e formato de resposta aceitos. Se o site ainda falhar, "
            "reinicie o servidor neste terminal e teste uma nova conversa com uma pergunta."
        ))
