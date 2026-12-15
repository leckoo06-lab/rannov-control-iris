# Registro de mudanças

Toda mudança no projeto entra aqui, da mais nova para a mais antiga: data, o que mudou, por quê, onde
está a cópia de segurança. O histórico anterior está em `01-historia.md`.

## 15/12/2026, 15h — Vídeo do portfólio narrado pela Íris

- `docs/apresentacao/export-2026-12-15/videos/RANNOV-CONTROL-narrado-pela-Iris.mp4` (80 s, 1920×1080, 8 cenas com
  legenda) + `.srt` + `roteiro-narrado.json` + falas em `narracao/`. Narração gerada pelo serviço de voz
  (`POST /falar`, só arquivo, sem tocar som); cada fala conferida pelo Whisper local e refeita até sair sem
  "rabicho". Montado com Pillow (slides) e ffmpeg.
- O dono confirmou que a dona da voz autoriza o uso no portfólio. Nenhum código mudou.

## 15/12/2026, 14h — Exportação para o portfólio

- Criada `docs/apresentacao/export-2026-12-15/` (resumo, números com os comandos, funcionalidades, arquitetura,
  problemas resolvidos, linha do tempo, 9 prints sem dados pessoais e roteiro de vídeos), a pedido do dono, para
  outra sessão montar o PDF e o vídeo. Nenhum código mudou.

## 15/12/2026, 13h — v13.10: mouse sem aviso de "site não confiável" + certificado do RANNOV no celular

Cópia de segurança: `C:/RannovBackups/RannovControl-antes-certificado-2026-12-15` (server, dashboard e o
certificado antigo em `https-antigo`).

- **Problema do dono:** ao abrir o mouse pelo celular aparecia "site não confiável" e não deixava continuar. Não é o
  Windows: é o celular desconfiando do certificado feito pelo próprio PC (https da porta 8443).
- **Caminho direto:** o QR do mouse agora abre no endereço normal (`http://IP:8765/mouse`), sem aviso nenhum.
  Mouse, teclado, volume, enviar foto/arquivo e colar pela caixa funcionam assim.
- **Para o 🎤 e o colar com 1 toque** (o celular só libera em https): o PC agora tem uma **autoridade própria
  "RANNOV CONTROL"** (`dados/https/ca.pem`, 10 anos; a chave nunca sai do PC) e o certificado do https é assinado
  por ela (800 dias, refeito se o IP mudar, sem precisar reinstalar no celular).
  - Página pública **`/certificado`** com o passo a passo: perfil do iPhone (`/certificado/rannov.mobileconfig`:
    Ajustes → Perfil Baixado → Instalar → Ajustes de Confiança de Certificados) e `.crt` do Android.
  - No painel: janela 📱 CELULAR → "🔒 TIRAR O AVISO…" com QR para essa página.
  - Na tela de mouse em http, o 🎤 mostra: "JÁ CONFIEI → ABRIR SEGURO" ou "CONFIAR NO RANNOV (1ª vez)".
- **Testado no PC:** com a autoridade confiável, `https://192.168.0.10:8443` e `https://luther.local:8443` abrem sem
  aviso; sem ela, avisa (esperado). Perfil e .crt baixam certos. Não testado no iPhone.

## 12/12/2026, 18h40 — iPhone: ABRIR NO SAFARI e COPIAR que funciona

Cópia: `C:/RannovBackups/RannovControl-antes-safari-2026-12-12` (app.js, index.html, mouse.js).

- **Problema do dono (iPhone, Brave):** "não dá para copiar" e "o Safari não abre pelo link" (para pôr o painel
  como app na tela de início, só o Safari tem essa opção). O registro mostra que nenhum pedido do Safari chegou:
  os QR codes abrem no navegador padrão (Brave).
- **ABRIR NO SAFARI (para virar app):** na janela 📱 CELULAR, só aparece no iPhone fora do Safari. Gera um convite
  novo e abre no Safari pelo esquema `x-safari-http://` (iOS 17+); no Safari: compartilhar → Adicionar à Tela de
  Início. Se não abrir, mostra o endereço `luther.local:8765` para digitar.
- **COPIAR:** no iPhone, em endereço sem https, o navegador não deixa usar a cópia moderna. Agora usa o jeito
  antigo (caixa de texto + copiar) dentro do próprio toque. Mesmo ajuste no "COPIAR NO CELULAR" da tela de mouse.
- Não testado no iPhone (só a sintaxe do código).

## 12/12/2026, 18h20 — MODO LEVE sem faixa na tela

Cópia: `C:/RannovBackups/RannovControl-antes-reforco-e-colar-2026-12-12`.

- **Pedido do dono:** a faixa amarela "MODO LEVE LIGADO" cobria o painel (no celular, no meio da tela). Tirada.
  O próprio botão do topo mostra o estado ("⚡ LEVE LIGADO", amarelo aceso) e um toque nele religa a Íris.

## 12/12/2026, 18h — v13.9: REFORÇO DO FONE (Equalizer APO) + COPIAR E COLAR celular ↔ PC

Cópia de segurança: `C:/RannovBackups/RannovControl-antes-reforco-e-colar-2026-12-12` (server + dashboard).

- **Equalizer APO 1.4.2 instalado** (autorizado pelo dono; instalador oficial do SourceForge, MD5 conferido com o
  publicado: 410aab97…). O instalador silencioso (`/S`) já colocou o efeito no fone e na TV PHILCO; o
  `config.txt` só mexe no fone (`Device: {f60fe5b5-…}`). A pasta `C:\Program Files\EqualizerAPO\config` ganhou
  permissão de escrita para Usuários (o painel ajusta sem pedir senha). Serviço de áudio reiniciado; não precisou
  reiniciar o PC. Reforço inicial: **+6 dB**.
  - Painel, aba ÁUDIO: faixa **🎧 REFORÇO DO FONE** com NORMAL / +3 / +6 / +9 / +12 / +15 dB (`GET/POST
    /api/audio/reforco`). Muito alto pode distorcer em música já alta.
  - Para desinstalar: `C:\Program Files\EqualizerAPO\Uninstall.exe`.
- **Copiar e colar** (pedido do dono, digitando no celular): na tela de mouse, seção **📋 COPIAR E COLAR**.
  - Celular → PC: "COLAR O QUE COPIEI NO CELULAR" (lê a área de transferência do celular: texto ou imagem), caixa
    para colar/escrever, e "📎 FOTO / ARQUIVO". Vai para a área de transferência do PC e, se marcado, já aperta
    Ctrl+V onde o cursor estiver. Imagens entram como imagem (WhatsApp, Word, Paint…) e como arquivo; cópias dos
    recebidos ficam em `Downloads\Do celular`.
  - PC → celular: "TRAZER O QUE ESTÁ COPIADO NO PC": texto (já copia no celular), imagem (segurar para salvar /
    baixar) ou arquivos copiados no Explorer (baixar cada um).
  - `server/transferencia.py` (área de transferência via Windows, sem programa extra) + `POST/GET
    /api/transferencia` e `GET /api/transferencia/arquivo`. Nova dependência local: Pillow.
- **Testado no PC:** reforço lido e gravado; texto e imagem enviados e lidos de volta (o que o dono tinha copiado
  foi restaurado depois). Não testado num celular de verdade; o som com reforço precisa do ouvido do dono.

## 12/12/2026, 16h30 — Volume baixo no fone ("Had fone")

Sem mudança de código. Ajuste do Windows: chave `HKCU\Software\Microsoft\Multimedia\Audio\UserDuckingPreference`
(antes **ausente** = padrão; para desfazer, apague a chave).

- **Problema do dono:** o painel mostra tudo no volume máximo, mas no fone o som sai muito baixo.
- **Medido:** o painel está certo. O fone (Alto-falantes High Definition Audio Device) está em 100% (0 dB), os
  dois canais em 100% e sem mudo; Chrome e Brave também em 100%.
- **Causa 1 (corrigida):** em ligação (WhatsApp etc.) o Windows **abaixava os outros sons em 80%** (padrão de
  fábrica). Ajustado para **"não fazer nada"** (`UserDuckingPreference = 3`). Vale a partir da próxima ligação.
- **Causa 2 (não corrigida, precisa do dono):** o som da placa-mãe (Realtek ALC887, placa ASUS) está com o
  **driver genérico da Microsoft**, sem o driver Realtek. A saída é fraca para fone e não há ganho extra no
  Windows: 100% já é o teto. Caminhos possíveis:
  - instalar o driver de áudio Realtek do site da ASUS para a placa-mãe;
  - instalar o **Equalizer APO** (grátis, local) e dar +6 a +12 dB só no fone;
  - usar a porta de trás (verde), que costuma ser mais forte que a da frente, ou um fone de menor impedância.
  Todos pedem senha de administrador.

## 12/12/2026, 16h — v13.8: QR visível + 🎤 MANDAR ÁUDIO no celular (ditado para o PC)

Cópia de segurança: a da v13.7 (`C:/RannovBackups/RannovControl-antes-conectar-mouse-2026-12-12`).

- **QR escondido:** o aviso da agenda ("Beber água", camada 90) ficava por cima do QR (camada 60). A janela
  CONECTAR CELULAR agora fica acima de tudo (camada 200).
- **Pedido do dono:** na tela de mouse, um botão que usa o microfone do celular para mandar o que ele fala
  (pesquisar no YouTube etc.).
  - Botão **🎤 MANDAR ÁUDIO**: toca, fala, toca de novo. O áudio vai para o PC, o **Whisper local** (no processador,
    não pesa a placa de vídeo, funciona no MODO LEVE) transcreve e o texto é **digitado onde o cursor estiver**.
    Opção "ENTER no fim" (para já pesquisar). Rota `POST /api/ditado`.
  - Modelo `modelos/whisper-small` carrega na 1ª vez e é solto após 5 min sem uso. ~3 s por frase curta.
  - Decodificação própria com PyAV (a do faster-whisper não funciona com o PyAV 19 instalado): webm/opus do
    Android, mp4/aac do iPhone e wav.
- **Endereço seguro (https) na porta 8443:** o celular só libera o microfone em página https. O mesmo servidor
  agora atende também `https://IP:8443` (mesmo app e sessões, sem religar telemetria/escuta), com certificado
  gerado no próprio PC (`dados/https/`, refeito se o IP mudar). O QR do mouse já aponta para o https. Na 1ª vez o
  celular avisa "conexão não particular": Avançado → Continuar. O painel normal segue em `http://IP:8765`.
- **Testado no PC:** QR por cima do aviso; convite https → /mouse; WebSocket seguro do mouse; ditado de uma frase
  gravada em silêncio (voz do Windows salva em arquivo) nos 3 formatos: "Pesquisar receitas de bolo de cenoura".
  Não testado num celular de verdade.

## 12/12/2026, 15h — v13.7: CONECTAR CELULAR (QR code + compartilhar) e CELULAR COMO MOUSE

Cópia de segurança: `C:/RannovBackups/RannovControl-antes-conectar-mouse-2026-12-12` (server + dashboard).

- **Problema do dono:** o celular não conectava mais no painel.
- **Causa:** o endereço do PC na rede mudou. Antes era 192.168.1.x (último acesso do celular: 192.168.1.103,
  23/11); agora o roteador dá **192.168.0.10**. O link salvo no celular apontava para um endereço que não existe
  mais. Servidor, porta 8765 e firewall estavam certos (python liberado inclusive em rede "Pública").
- **Botão 📱 CELULAR** na barra do painel abre "CONECTAR CELULAR":
  - QR code de **convite**: o celular lê com a câmera e entra direto, sem senha. Vale 10 min e uma vez só; só quem
    já está logado consegue gerar. Rota pública `GET /entrar?c=…&ir=/|/mouse`; gerar: `GET /api/conectar`.
  - **COMPARTILHAR LINK** (menu de compartilhar do celular, ou WhatsApp no PC), **COPIAR** e **NOVO QR**.
  - Mostra o endereço atual (IP e `http://luther.local:8765`, que não muda com o IP), lido na hora, não fixo.
- **Celular vira mouse:** aba "CELULAR VIRA MOUSE" gera o QR que abre `/mouse` (touchpad). No celular, botão
  "USAR ESTE CELULAR COMO MOUSE".
  - 1 dedo move; toque clica; 2 dedos tocando é o botão direito; 2 dedos arrastando rolam; segurar parado arrasta.
  - Botões esquerdo, meio e direito; teclado que digita direto no PC; volume, mudo, play/pausa; velocidade.
  - WebSocket `/ws/mouse` (só com sessão e mesma origem) → `SendInput` do Windows (`server/celular.py`).
- Nova dependência local: `segno` (gera o QR code no próprio PC, sem serviço externo).
- **Testado no PC:** convite pelo IP da rede entra e cai em /mouse; reusar o convite dá 403; WebSocket sem login é
  recusado e com login aceita comando. Ainda não testado num celular de verdade.
- **Fora de casa (outros lugares):** ainda não existe. Hoje só funciona no mesmo Wi-Fi; acesso de fora precisa de
  um caminho privado (ex.: Meshnet do NordVPN, que já está instalado, ou Tailscale). Fica para decidir com o dono.

## 08/12/2026, 01h — v13.6: MODO LEVE (jogar sem a Íris pesando)

Sem cópia nova (só acrescenta): código anterior na cópia `C:/RannovBackups/RannovControl-antes-audio-simples-2026-12-06`.

- **Pedido do dono (abrindo o Cyberpunk):** um botão fácil para desligar tudo o que pesa; durante o jogo, só o
  painel de temperatura e uso.
- **Na hora:** modelo do Ollama descarregado, voz XTTS e janela 3D encerradas, escuta desligada. Placa de vídeo
  caiu para ~0,8 GB em uso (de 12 GB).
- **Botão ⚡ MODO LEVE** no topo do painel (e faixa "RELIGAR A ÍRIS" embaixo enquanto ligado). Novo
  `server/modo_leve.py` + `GET/POST /api/modo-leve`; estado em `config/modo_leve.json` e no `/api/eventos`.
  - Ligar: desliga a escuta, tira o cérebro da placa (keep_alive 0), encerra iris-voz e iris-janela.
  - Enquanto ligado: a IA recusa conversas (aviso claro), o cérebro não é pré-aquecido, o cuidador não roda, e
    reiniciar o servidor não religa a escuta.
  - Desligar: religa voz e janela como processos independentes (como no boot) e a escuta, se estava ligada.
- **Testado:** ligado com o jogo aberto, nada pesado rodando, painel mostrando temperatura e uso. O "religar"
  ainda não foi testado (religaria a voz na placa no meio do jogo).

## 06/12/2026, 17h35 — v13.5 (parte 5): LIGAÇÕES no fone, separadas do som do PC

Cópia de segurança: a da parte 4 (`C:/RannovBackups/RannovControl-antes-audio-simples-2026-12-06`) + parte 2.

- **Problema do dono (no meio de uma ligação com o filho):** o WhatsApp não obedecia à troca para o fone.
- **Causa:** em ligação, o WhatsApp (e Discord, Teams, Zoom) usa o papel de **comunicação** do Windows, separado
  do de música/vídeo. A saída por programa só mudava multimídia e console; o papel de comunicação do WhatsApp
  continuava vazio e caía no padrão (ME6S).
- **Correção:** a saída por programa agora muda os três papéis (multimídia, console e comunicação). OUVIR EM e
  FALAR POR mudam só multimídia + console (o PC), e as ligações têm controle próprio.
- **Nova faixa LIGAÇÕES** na aba ÁUDIO: "📞 OUVIR A LIGAÇÃO EM" e "🎙 FALAR NA LIGAÇÃO POR", um botão por
  aparelho (`POST /api/audio/comunicacao`). Vale para WhatsApp, Discord, Teams e Zoom sem regra por programa.
- **Aplicado agora, a pedido:** ligações → Had fone; Chrome e Brave sem exceção (tocam no padrão, Alto-falantes ME6S).
- **Microfone do fone (P2):** o Windows não enxerga; só existe o microfone ME6S. Precisa plugar o microfone do
  fone na entrada ROSA (fone de plugue único com 4 anéis precisa de um adaptador P2 "Y" divisor).

## 06/12/2026, 17h30 — v13.5 (parte 4): áudio refeito para ser simples

Cópia de segurança: `C:\RannovBackups\RannovControl-antes-audio-simples-2026-12-06` (regras, apelidos e voz
antes da limpeza) + a cópia da parte 2 para o código.

- **Pedido do dono:** "bagunçou meu PC todo… até o microfone parou de funcionar. Para tudo e refaz a melhor
  lógica… fluido, inteligente, botões claros, mostrando cada aparelho disponível."
- **Onde erramos:** microfone POR PROGRAMA apontava apps (Claude, WhatsApp, Brave, Chrome) para um microfone
  que depois sumiu, e o Windows guardava isso: os apps ficavam sem microfone. Regras de saída também ficavam
  presas a aparelhos desligados. E havia controles demais em dois lugares (ÁUDIO e TELAS).
- **Limpeza feita:** todas as regras apagadas e `ClearAllPersistedApplicationDefaultEndpoints` do Windows
  (tudo voltou a seguir o padrão do PC).
- **Lógica nova (como SoundSwitch/EarTrumpet):**
  1. O principal é o PADRÃO do PC: **OUVIR EM** (um botão por saída) e **FALAR POR** (um botão por microfone; a
     Íris escuta o mesmo).
  2. Microfone por programa foi **retirado** (rota `app-entrada` removida).
  3. Saída por programa é só **exceção**, com botões embaixo de cada programa em CADA PROGRAMA
     ("PADRÃO · Dell", "Alto-falantes", "HP 2009"…). Se o aparelho escolhido desliga, o programa volta na hora
     para o padrão (nunca fica mudo) e a exceção espera o aparelho voltar ("⏸ … desligado · tocando no padrão").
  4. A tabela de aparelhos e trocas ficou recolhida em "TODOS OS APARELHOS E ÚLTIMAS TROCAS" (ÁUDIO).
  5. TELAS ficou só com telas: o que passa em cada uma e mover; mostra onde cada programa toca, sem controles de som.
- **Testes:** fotos do painel num Edge invisível (computador e celular); vigia com aparelho sumido devolveu o
  programa ao padrão e não repetiu.

## 06/12/2026, 18h40 — v13.5 (parte 3): tabela "quem está conectado no quê"

Cópia de segurança: a da parte 2 (`C:\RannovBackups\RannovControl-antes-telas-por-monitor-2026-12-06`); esta
parte só acrescenta código.

- **Pedido do dono:** não conseguiu trocar para o microfone do fone e não via as trocas; quer uma tabela com
  quem está conectado no quê, o que está disponível e as trocas marcadas.
- **Tabela** na aba ÁUDIO (embaixo) e na gaveta TELAS: cada saída e microfone com a situação
  (● CONECTADO, ○ NADA PLUGADO, ○ DESATIVADO NO WINDOWS, ✕ NÃO ENCONTRADO), ★ PADRÃO DO PC ou LIVRE P/ USAR,
  e quem usa (programas com regra em destaque, os que seguem o padrão, e a Íris no microfone que ela escuta).
  Aparelhos com apelido ou regra aparecem mesmo desligados da tomada.
- **ÚLTIMAS TROCAS:** o servidor compara os aparelhos a cada aviso do Windows (e a cada 15 s) e anota
  "🔌 Conectado", "✕ Desconectado", "★ Agora é o padrão" com a hora; também vai para o registro (`aparelho_audio`).
  Rota nova: `GET /api/audio/mapa`.
- **Correção:** se o PC ficar sem nenhum microfone e depois um aparecer, a escuta da Íris reabre nele (antes só
  reabria quando um microfone trocava por outro).
- **Diagnóstico do momento:** o Windows não enxergava nenhum microfone (o USB ME6S tinha sido tirado e a
  entrada de microfone da placa aparecia como "não encontrado").

## 06/12/2026, 18h — v13.5 (parte 2): aba TELAS por tela, microfone por programa e detecção automática

Cópia de segurança: `C:\RannovBackups\RannovControl-antes-telas-por-monitor-2026-12-06`.

- **Pedido do dono:** na TELAS, escolher o que passa na tela 1 e na tela 2, onde o som de cada um sai e qual
  microfone cada um escuta; e tudo detectado sozinho ao trocar microfone/porta, atualizando na hora.
- **TELAS** (gaveta, agora "TELAS DO PC"): um cartão por tela com o nome do monitor (Dell U2713H, HP). Cada
  programa aberto aparece no cartão da tela onde está, com **SOM** (onde sai) e **MIC** (qual microfone
  escuta), e botão **→ TELA N** para levar o programa para a outra tela. "＋ Passar outro programa nesta tela"
  traz um programa de outra tela. A janela vai ocupar a tela **sem ser ativada** (não rouba o foco nem tira
  jogo da frente). A lista antiga "trazer para a frente" continua embaixo.
- **Microfone por programa:** mesma interface interna do Windows da saída por programa, no fluxo de captura;
  regras em `config/audio_por_app.json` (`regras_entrada`), rota `PUT /api/audio/app-entrada`.
- **Detecção automática:** o servidor recebe os avisos do Windows desde a subida; o `/api/eventos` (lido pelo
  painel a cada ~1 s) leva `audio_versao`, e quando muda o painel relê saídas, microfones e telas na hora e
  avisa "Microfone detectado: …" / "Um microfone foi desconectado". Se o Windows trocar o microfone padrão
  sozinho (plugou headset), a escuta da Íris reabre no novo em até ~2 s + recarga do Whisper.
- **Rotas novas:** `GET /api/telas`, `POST /api/telas/mover`, `PUT /api/audio/app-entrada`.
- **Testes:** janela de teste criada sem ativar no monitor HP e movida para ocupar o HP (1600×852, foco não
  mudou); microfone por programa no Brave apontado para o microfone atual e liberado; pedidos inválidos
  recusados; troca automática de microfone simulada avisou a escuta. Nenhuma janela real foi movida.

## 06/12/2026, 16h50 — v13.5: cada programa no seu aparelho de som, e troca rápida de microfone

Cópia de segurança: `C:\RannovBackups\RannovControl-antes-audio-por-app-2026-12-06` (server, dashboard,
config e docs, antes de qualquer mudança).

- **Pedido do dono:** escolher onde cada programa toca (ex.: Chrome no home theater, Brave no fone) e escolher
  qual microfone usar (o principal ou o do headset), trocando quando quiser.
- **Saída por programa** (aba ÁUDIO > MIXER POR APLICATIVO): cada programa que está tocando ganha um seletor
  "↳ Saída padrão / ↳ aparelho". A escolha vira regra salva por nome do programa (`config/audio_por_app.json`)
  e aparece embaixo do mixer ("SEMPRE: chrome → Home theater", com ✕ para tirar). Um vigia (a cada 4 s)
  aplica a regra quando o programa começa a tocar, porque o Windows só aceita a troca de um programa que já
  tem som aberto. Usa a mesma interface interna do Windows que o EarTrumpet e as Configurações de Som usam
  (pesquisa em `docs/05-pesquisa-audio-por-aplicativo.md`).
- **Microfone** (aba ÁUDIO, faixa nova MICROFONE): toca no microfone e ele vira o padrão do Windows (os três
  papéis); a escuta da Íris reabre na hora no microfone novo (~6 s, o tempo de recarregar o Whisper).
  Apelidos (botão APELIDOS da saída) também valem para microfones.
- **Rotas novas:** `PUT /api/audio/app-saida`, `GET /api/audio/entradas`, `POST /api/audio/entrada-padrao`;
  `GET /api/audio` passou a dizer em qual aparelho cada programa toca e as regras salvas.
- **Testes (sem mudar nada audível):** Brave apontado para o aparelho que já era o padrão e depois liberado,
  pela função e pela rota; nomes e aparelhos inválidos recusados; microfone "trocado" para o mesmo, e a
  Íris voltou a escutar sozinha. A troca real (Chrome → home theater, headset ↔ principal) fica para o dono.
- **Limite conhecido:** em alguns builds do Windows 11 um programa que já está tocando só muda de aparelho ao
  começar um som novo (pausar e dar play resolve). Navegadores (Chrome, Brave) contam como um programa só:
  todas as abas vão para o mesmo aparelho.

## 04/12/2026, 00h10 — v13.4: melhorias da pesquisa aplicadas

Cópia de segurança: `C:\RannovBackups\RannovControl-antes-aec-20261203-233058` (feita antes de qualquer
mudança de código desta etapa).

- **Por que ela saiu do ar às 23h44:** o servidor e a janela tinham sido religados de dentro de uma sessão do
  Claude; quando o app do Claude reiniciou a sessão, levou os dois junto. Agora são iniciados de forma
  independente (como o `iniciar.vbs` faz no boot).
- **Voz travava para sempre** (`iris-voz/servidor.py`): se quem ouvia caía no meio da fala, a geração ficava
  presa segurando a placa, e toda fala seguinte esperava sem fim (ia para a voz do Windows). Agora a geração
  roda numa thread própria que nunca espera mais de 20 s por quem ouve, e `/falar` desiste em 60 s.
  Teste: ouvinte cai no meio → próxima fala sai em ~3 s.
- **Cancelador de eco** (novo `server/eco.py`, pacote `pywebrtc-audio` no `.venv`): AEC3 do WebRTC subtrai
  do microfone o som que a Íris está tocando (`notificacao_pc.referencia_eco`). Teste sem som, com a voz
  real dela e eco de sala simulado: eco reduzido em ~18–35 dB; trechos só de eco que "pareciam você"
  caíram de 75% para 0–3%. Liga/desliga: `cancelar_eco` em `config/voz.json`.
- **Interrupção confirmada:** falou por cima dela → a voz abaixa para 30% por 0,6 s, o Whisper transcreve, e
  ela só para se for "para/espera/Íris" ou uma frase de verdade que não seja a fala dela voltando. Se não,
  volta ao volume normal e registra `voz_eco_ignorado`. Liga/desliga: `confirmar_interrupcao`.
- **Agenda:** "o que tem NA agenda" não é mais lido como "agendar"; todas as datas da frase saem do título;
  "tenho evento dia 11" sem nome conta o que já existe no dia em vez de criar "Evento dia 11". 29 testes ok.
- **Cérebro:** temperatura 0,15 quando o pedido parece ação (0,55 na conversa); ferramenta inventada recebe
  erro estruturado; afirmou ação sem ferramenta → aviso estruturado e, se insistir, resposta honesta.
- **Plano da aba MINHAS IAs:** `docs/04-plano-minhas-ias.md`.

Pendente: o item "Evento dia 11" criado pelo bug continua na agenda real (não apaguei sem você pedir).

## 03/12/2026 — Apresentação reposicionada: foco em trabalho

- O PDF (`docs/apresentacao/`) passou a apresentar o projeto como central de trabalho: gestão das IAs,
  monitoramento do computador, assistente 100% local e o celular como terceira tela. Jogos ficaram como
  área secundária ("lazer e criação").
- Pedido do dono: o propósito principal é trabalho, organização e fluxo de trabalho, não jogos.
- A versão anterior do HTML não foi guardada no projeto, só numa pasta temporária. Nenhum código mudou.

## 03/12/2026, 23h30 — Pasta de documentação e pesquisa

- Criada a pasta `docs/` com a história, o estado atual, a pesquisa sobre o diálogo por voz e este registro.
- Criada a apresentação em PDF do projeto (`docs/apresentacao/`).
- Pesquisa feita antes de corrigir: nenhuma linha de código mudou.
- Cópia de segurança: `C:\RannovBackups\RannovControl-antes-aec-20261203-233058`.

## 03/12/2026, 22h42 — v13.3 estabilização

Login persistente até o PC reiniciar, agenda por voz sem IA, trava contra "marquei" falso, corte do
"rabicho" da voz, janela da Íris que sai sozinha da tela. Cópia: `RannovControl-antes-estabilizacao-20261203-224222`.

## 03/12/2026, 22h12 — v13.2 janela própria

Janela no monitor HP sem roubar foco; correções de voz (respostas longas e interrupção).
Cópias: `RannovControl-antes-janela-20261203-221245`, `RannovControl-antes-fix-trava-voz-20261203-222751`.

## 03/12/2026 — v12.5 a v13.1

Voz clonada, holograma, olhos e boca, tela cheia. Cópias: `antes-luther-local`, `antes-iris`, `antes-holograma`.
