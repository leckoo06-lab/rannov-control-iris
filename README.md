# Íris — a inteligência que vive no seu computador

**Você chama pelo nome. Ela ouve, entende, decide e faz.**

A Íris não é um painel de monitoramento nem mais um assistente de voz de nuvem. É uma presença inteligente que mora na sua máquina: escuta com cancelamento de eco de verdade, percebe quando você termina de falar sem apertar botão, pensa com um modelo de linguagem rodando localmente, escolhe entre 63 ferramentas para agir no Windows — agenda, áudio por programa, telas, jogos, arquivos, casa — e responde com voz própria, em fluxo, em cerca de 2 segundos. Você pode interrompê-la falando por cima, como numa conversa de verdade. E ela confirma em voz alta antes de qualquer ação perigosa.

Tudo isso sem nuvem, sem mensalidade e sem mandar sua voz para servidor de ninguém: reconhecimento de fala, cérebro, voz sintetizada e holograma 3D rodam no próprio PC, num hardware comum de jogos. Custo de operação: R$ 0.

É um sistema vivo, em evolução contínua: nasceu em novembro de 2026 e já está na versão 13.10, com cada problema real encontrado, pesquisado, resolvido e documentado. 36,9 mil linhas de código, 167 rotas de API, 1.329 funções — construído em 23 dias.

O **Rannov Control** é o corpo dela: o painel que abre no PC e no celular, mostra o computador em tempo real e controla som, telas, programas, agenda e jogos por toque e por voz.

![Painel no PC](docs/prints/01-painel-inicio.png)

## O problema

Quem passa o dia no computador, com várias telas, vários aparelhos de som e várias IAs, tem tudo espalhado em programas diferentes. Assistentes de voz prontos dependem da nuvem, cobram por uso e não controlam o próprio PC. Mudar onde cada programa toca, mover janelas entre monitores ou controlar o PC pelo celular exigia vários cliques ou não era possível.

## A solução

Painel único (PWA) no PC e no celular, mais uma assistente de voz local com 63 ferramentas. Tudo roda na própria máquina, com custo de nuvem zero.

## Números do projeto

Contados em 15/12/2026.

| Item | Número |
| --- | --- |
| Linhas de código | **36.900** (22.334 Python + 14.566 JS/HTML/CSS) |
| Módulos Python / funções | 69 / 1.329 |
| Rotas de API (HTTP e WebSocket) | 167 |
| Ferramentas que a IA aciona | 63 |
| Versões | v5 → v13.10, com CHANGELOG de cada mudança |
| Tempo de desenvolvimento | 23 dias (22/11 a 15/12/2026) |
| Custo de nuvem | R$ 0 |

## Da fala à ação

```
Microfone → cancelador de eco (AEC3 do WebRTC) → Vosk ("Íris") → Silero VAD + Smart Turn (fim da fala)
  → faster-whisper (texto) → regras sem IA (hora, contas, agenda, alarmes)
  → se não resolveu: qwen3:8b no Ollama escolhe entre 63 ferramentas → ação no Windows
  → voz XTTS-v2 em fluxo (~2 s até o primeiro som) → holograma reage ao estado e ao volume
```

## Arquitetura e stack

| Serviço | Função | Porta | Tecnologia |
| --- | --- | --- | --- |
| Servidor do painel (`server/`) | Painel, API, escuta, ferramentas, vigia de áudio | 8765 / 8443 | Python, FastAPI, Uvicorn |
| Voz da Íris (`iris-voz/`) | Voz sintetizada em fluxo | 8766 (local) | Python, Coqui XTTS-v2 |
| Janela da Íris (`iris-janela/`) | Holograma no monitor secundário, sem roubar o foco | 8767 (local) | pywebview, Three.js |
| Cérebro | Modelo de linguagem com chamada de ferramentas | 11434 (local) | Ollama, qwen3:8b |
| Painel (`dashboard/`) | Interface no PC e no celular | — | JavaScript, HTML, CSS, PWA |

Outras peças: faster-whisper, Vosk, Silero VAD, Pipecat Smart Turn, pywebrtc-audio (AEC3), pycaw e COM do Windows (áudio por programa), Equalizer APO, segno (QR code), cryptography (certificado próprio), Open-Meteo e AwesomeAPI.

Roda num PC de jogos comum: Intel Core i7-4790S, 16 GB de RAM, RTX 3060 de 12 GB, Windows 11.

## Funcionalidades entregues

| Área | O que faz |
| --- | --- |
| Monitoramento | CPU, RAM, GPU, temperaturas, memória de vídeo, rede, ping e alertas em tempo real |
| Íris | Chamada pelo nome, fim da fala sem botão, IA local com 63 ferramentas, voz natural, interrupção falando por cima, confirmação falada antes de ações perigosas |
| Agenda e rotina | Compromissos, lembretes, alarmes, timers, notas de voz, briefing da manhã (29 testes automáticos) |
| Áudio | Saída e microfone com 1 toque, cada programa no seu aparelho (reaplicado sozinho), ligações separadas do som do PC, reforço do fone |
| Telas | O que está aberto em cada monitor; mover programas entre telas sem roubar o foco |
| Celular | Painel no celular, QR de convite (10 min, uso único), celular como mouse e teclado, copiar e colar celular ↔ PC, ditado |
| Jogos | Abre jogos de Steam, Epic, GOG e Ubisoft; FPS, GPU e consumo; **Modo Leve** libera a placa de vídeo para o jogo |
| Segurança | Senha com PBKDF2 (200 mil rodadas), bloqueio após tentativas, proteção contra pedidos forjados, CSP, registro de ações, certificado HTTPS próprio |

| | |
| --- | --- |
| ![Áudio](docs/prints/03-audio.png) | ![Modo jogar](docs/prints/08-jogar.png) |
| ![Desempenho](docs/prints/09-desempenho.png) | ![Minhas IAs](docs/prints/07-minhas-ias.png) |

<p>
<img src="docs/prints/05-celular-painel.png" width="220" alt="Painel no celular">
<img src="docs/prints/06-celular-mouse.png" width="220" alt="Celular como mouse">
</p>

## Problemas reais resolvidos

| Problema | Causa | Solução | Resultado |
| --- | --- | --- | --- |
| A Íris se interrompia com o próprio eco | Microfone captava a caixa de som | Cancelador de eco AEC3 e interrupção confirmada | Falsos "alguém falou" de 75% para 0–3% (eco −18 a −35 dB) |
| A voz travava para sempre | Geração presa na GPU quando o ouvinte caía | Geração em linha própria com tempos-limite | Volta em ~3 s |
| WhatsApp ignorava a troca de som em ligação | Chamadas usam o papel "comunicação" do Windows | Troca cobrindo os três papéis e faixa LIGAÇÕES | Ligação no fone, resto na caixa |
| O jogo travava com tudo "fechado" | IA, voz e escuta seguiam na placa de vídeo | Modo Leve | GPU de 10,7 GB para ~0,9 GB com o jogo aberto |
| O celular parou de conectar | O roteador trocou o endereço do PC | QR de convite com endereço atual e nome fixo na rede | Conexão de volta, convite não reutilizável |
| "Site não confiável" no celular | Microfone exige https; certificado desconhecido | Autoridade de certificado própria, instalada uma vez | Endereço seguro abre sem aviso (testado no PC) |
| A IA dizia que fez o que não fez | Modelo afirmava ações sem chamar a ferramenta | Temperatura baixa, erro estruturado, agenda por regras | 29 testes da agenda ok |
| Serviços morriam sozinhos | Iniciados dentro de uma sessão de ferramenta | Serviços sempre como processos independentes | Reinícios não derrubam mais o sistema |

## Decisões de engenharia

1. **Tudo local:** custo zero, privacidade e funciona sem internet. O qwen2.5:7b foi descartado porque escrevia as ferramentas como texto.
2. **Regras antes da IA:** o que é previsível responde na hora e sem "alucinação".
3. **Voz num serviço separado e sempre carregada:** rápida e isolada; se travar, o painel continua.
4. **Cancelador de eco de verdade** em vez de "ignorar o microfone enquanto fala": permite interromper a Íris.
5. **Janela só no monitor secundário e sem roubar o foco**, depois que um teste atrapalhou um jogo.
6. **Pesquisar e documentar antes de corrigir**, com cópia de segurança antes de cada mudança (`docs/`).

## Como rodar

Feito para Windows 11 com placa NVIDIA. O que fica fora deste repositório, de propósito:

- `config/` e `dados/`: preferências, agenda, memória, senha e certificados. São criados no primeiro uso.
- `modelos/`: faster-whisper small, Vosk pt e o modelo de verificação de locutor. Baixe nos sites oficiais de cada projeto.
- `iris-voz/amostras/`: as amostras de voz para o XTTS-v2. Use uma voz que você tenha autorização para clonar.
- Ollama com `ollama pull qwen3:8b`.

Para subir tudo: `iniciar.vbs`, que inicia o servidor, a voz e a janela. A documentação técnica está em [`docs/`](docs/), com história, estado atual, pesquisas e CHANGELOG.

## Licenças de terceiros

Three.js (MIT), modelo de cabeça 3D MPFB (CC0), XTTS-v2 (licença CPML, uso não comercial), faster-whisper (MIT), Vosk (Apache 2.0), Silero VAD (MIT).

---

Desenvolvido por **Francisco Alisson Rannov Rodrigues**.
