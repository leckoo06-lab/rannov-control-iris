# Plano: aba MINHAS IAs com login e gestão das IAs

Escrito em 04/12/2026. Ainda não implementado: este é o roteiro para aprovar antes de mexer no código.

## Objetivo

Uma área do RANNOV CONTROL onde eu conecto as minhas contas de IA (Claude, ChatGPT/Codex, Gemini, Grok e
outras), vejo se cada uma está conectada e quanto já usei, e posso mandar uma tarefa para a IA certa por
texto ou pela Íris ("Íris, pergunta pro Gemini..."). A Íris continua local; as IAs da nuvem são
ferramentas que ela chama quando eu peço.

## Como hoje

`server/ias.py` (v12.2) só **lê o log** e mostra o histórico, os tokens e o custo estimado do Claude e da
IA local. Não tem login nem conexão com outras IAs. A ferramenta `consultar_especialista` usa uma chave de API.

## O ponto principal: assinatura não é API

Plano de chat (ChatGPT, Claude.ai, Gemini) e API são produtos diferentes. A API é cobrada à parte, por
uso. Mas três empresas oferecem uma **ferramenta de linha de comando que entra com a conta de assinatura**
e pode ser chamada por outro programa. É por aí que dá para usar o que você já tem sem pagar API.

| IA | Jeito de conectar | Custo | Situação |
| --- | --- | --- | --- |
| **Gemini** | Gemini CLI, entrando com a conta Google | Grátis: ~1.000 pedidos por dia ([cotas](https://www.geminicli.com/docs/resources/quota-and-pricing.md)) | Melhor opção grátis |
| **ChatGPT / Codex** | Codex CLI, entrando com a conta do ChatGPT ([ajuda OpenAI](https://help.openai.com/en/articles/11369540-using-codex-cli)) | Usa o limite do seu plano | As páginas da OpenAI se contradizem sobre o plano grátis; confirmar no login |
| **ChatGPT (chat)** | Janela própria com o chatgpt.com logado | Seu plano, até o grátis | Funciona para conversar; a Íris não "lê" a resposta |
| **Claude** | Claude Code CLI (`claude -p`), entrando com a assinatura | Usa o limite do seu plano | Já instalado neste PC |
| **Grok** | API da xAI com chave | Pago por uso | Pesquisar se há opção com conta |
| **Local (qwen3)** | Ollama, já funciona | Grátis | Pronto |

## Como vai funcionar (arquitetura)

1. **Conectores**, um por IA, todos com a mesma interface (`server/ias_conectores/`):
   `instalado()`, `conectado()`, `entrar()` (abre o login oficial no navegador), `sair()`,
   `perguntar(texto) -> resposta`, `uso()`.
2. **Login sempre pela página oficial.** O RANNOV nunca vê nem guarda senha: quem guarda o acesso é a própria
   ferramenta da empresa, na pasta do usuário. Chaves de API (Grok, se for o caso) ficam no cofre do
   Windows (Credential Manager), nunca no `config/`.
3. **Aba MINHAS IAs**: um cartão por IA com estado (não instalada · desconectada · conectada), botões
   Conectar/Desconectar, uso do dia/mês, e uma caixa para mandar uma pergunta e ver a resposta.
4. **Íris como coordenadora**: nova ferramenta `perguntar_ia(ia, pergunta)`. Ex.: "Íris, pede pro Gemini
   pesquisar X". Confirmação falada antes de mandar algo para a nuvem.
5. **Registro**: cada pedido vai para `logs/acoes.log` (quem, quando, tamanho, tempo), que a aba já lê.
6. **Privacidade**: nada da conversa local vai para a nuvem sem pedido explícito. A aba mostra o que foi enviado.

## Etapas

1. Conector Gemini CLI (grátis): instalar, login, perguntar, uso. Teste com uma pergunta simples.
2. Cartões na aba MINHAS IAs + ferramenta `perguntar_ia` para a Íris.
3. Conector Codex (ChatGPT) e Claude Code, com login pelas contas.
4. Janela do ChatGPT web (para o plano grátis), aberta no monitor HP.
5. Grok e outras, conforme a pesquisa de acesso.
6. Íris escolhendo a IA por tipo de tarefa (pesquisa, código, texto), sempre perguntando antes.

## Em aberto

- Codex está ou não no plano grátis do ChatGPT? Confirmar no primeiro login.
- Grok tem acesso por conta (sem API paga)? Pesquisar.
- Uso automatizado via CLI respeita os termos de cada empresa? Usamos só as ferramentas oficiais, do jeito que elas foram feitas para ser usadas.
