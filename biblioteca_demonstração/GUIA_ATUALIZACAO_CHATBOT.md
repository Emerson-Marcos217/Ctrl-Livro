# Atualizar o chatbot da biblioteca

O novo chat Gemini usa conversação com ferramentas de leitura. Ele mantém a
janela flutuante e o mesmo banco configurado no Django. Esta alteração não cria
contas, não importa livros e não exige novas migrations.

## Arquivos

O pacote de atualização preserva o caminho `biblioteca_demonstração/`, usado no
repositório Ctrl-Livro. Extraia-o antes de atualizar os arquivos. Não envie o ZIP
como se fosse código: o GitHub não extrai automaticamente arquivos ZIP enviados.

Envie o conjunto completo. Os módulos `livro/chatbot.py` e
`livro/ferramentas_ia.py` são novos e obrigatórios. A view passa a importar o novo
chatbot. Atualizar somente as instruções antigas não ativa esta implementação.

As alterações de interface incluem `templates/base.html`,
`templates/livro/assistente.html`, `static/assistente.css`, `static/assistente.js`
e `livro/forms.py`. Preserve também os arquivos de testes e os guias atualizados.

## Teste local

No terminal em que a chave já foi configurada, dentro da pasta com `manage.py`:

```powershell
.\.venv\Scripts\python.exe manage.py diagnosticar_ia --chat
```

O diagnóstico usa catálogo fictício vazio e não consulta o banco nem pesquisa na
web. Ele consome chamadas Gemini. Não exibe a chave. Se o terminal perdeu a
configuração, execute `. .\configurar-ia.exemplo.ps1` para informar a chave no
campo oculto. Não envie credenciais no chat ou ao GitHub.

Para verificar também a pesquisa pública, execute `manage.py diagnosticar_ia --web`
com o mesmo Python. Esse segundo teste pode consumir cota de Google Search.
O `GUIA_IA.md` explica a avaliação opcional `livro.test_chatbot_real`, que testa
conversas com o modelo real e um acervo fictício isolado.

Para conferir o comportamento com seu acervo, inicie o Django no mesmo terminal
configurado com Gemini e com o banco desejado:

```powershell
.\.venv\Scripts\python.exe manage.py runserver 8001
```

Teste uma nova conversa: `oi`, `você tem Autor inexistente?`, `então o que você
tem aí?`, `prefiro drama` e `por que o primeiro?`. Confira os cartões no acervo.
Teste também um pedido com título real conhecido para confirmar uma busca exata.

## Publicação

1. Confira as alterações na cópia Git conectada ao repositório correto.
2. Envie os arquivos em uma branch de teste e valide a prévia da Vercel.
3. Nas variáveis do ambiente usado, mantenha `IA_PROVEDOR=gemini`,
   `GEMINI_API_KEY`, um `GEMINI_MODEL` disponível na conta e as configurações
   atuais do PostgreSQL/Cloud SQL. `IA_PESQUISA_WEB=1` habilita pesquisa pública
   (é o padrão); `0` a desativa. A pesquisa pode ter consumo próprio de cota.
4. Depois da revisão, incorpore à `main`. A integração já configurada na Vercel
   inicia a publicação de produção.
5. Aguarde o deploy concluir e repita os testes no endereço publicado.

As chaves permanecem nas variáveis protegidas da Vercel. Nenhuma nova biblioteca
Python é necessária: esta implementação reaproveita a integração REST existente.
O `vercel.json` mantém o limite de 120 segundos para a função Django.

## Limitações práticas

- O modo novo usa Gemini. Ollama mantém o fluxo local anterior.
- Histórico recente é por sessão, sem sincronização de conversas entre aparelhos.
- A busca recupera candidatos por texto e filtros; o Gemini interpreta as
  sinopses. Não há índice vetorial. Avalie a recuperação antes de ampliar muito
  o acervo.
- Cartões têm ID e evidência conferidos. Texto e interpretação da IA ainda
  precisam de avaliação com o modelo real. Uma citação literal não prova,
  sozinha, que a interpretação do trecho está correta.
- Pesquisa indisponível é informada ao modelo. Falha do banco interrompe a
  resposta para evitar informar falsamente que não há livros.
