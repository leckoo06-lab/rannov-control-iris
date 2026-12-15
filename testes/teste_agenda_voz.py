r"""Bateria da agenda por voz (v13.3). Usa uma agenda TEMPORÁRIA — a agenda real não é tocada.
Rodar:  .venv\Scripts\python.exe -X utf8 testes\teste_agenda_voz.py"""
import os, sys, tempfile
from datetime import datetime, date, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import agenda, agenda_voz, eventos
agenda.ARQUIVO = os.path.join(tempfile.mkdtemp(), "agenda.json")
eventos.pedir_painel = lambda *a, **k: None
AGORA = datetime(2026, 12, 3, 22, 30)      # quinta-feira, 22h30
agenda_voz.date = type("D", (date,), {"today": classmethod(lambda c: AGORA.date())})

def itens():
    return sorted((i["titulo"], i["data"], i["hora"]) for i in agenda.listar_bruto())

falhas = 0
def caso(frase, espera_trecho=None, espera_item=None, nenhum=False):
    global falhas
    antes = set(itens())
    r = agenda_voz.responder(frase, agora=AGORA)
    depois = set(itens())
    novo = sorted(depois - antes)
    ok = True
    if nenhum:
        ok = r is None
    else:
        ok = r is not None and (espera_trecho is None or espera_trecho.lower() in r[0].lower())
        if espera_item is not None:
            ok = ok and novo == [espera_item]
    falhas += not ok
    print("%s  %-80s -> %s %s" % ("OK " if ok else "XX ", frase[:80], (r[0] if r else None), ("novo=%s" % novo) if novo else ""))

# marcar (as frases reais do teste de 03/12)
caso("Amanhã eu tenho uma instalação às 9h da manhã. Gostaria que você agendasse para mim, por favor.", "marquei", ("Instalação", "2026-12-04", "09:00"))
caso("Como me lembrar também que às 7 da manhã eu tenho Jiu Jitsu.", "marquei", ("Jiu Jitsu", "2026-12-04", "07:00"))
caso("Amanhã, eu tenho um compromisso à tarde. Coloca só o nome de compromisso à tarde, lá para as 5 horas.", "marquei", ("Compromisso à tarde", "2026-12-04", "17:00"))
caso("Eu tenho também uma audiência dia 11 às 2 horas da tarde.", "marquei", ("Audiência", "2026-12-11", "14:00"))
caso("Íris, marca dentista sexta às 3 da tarde", "marquei", ("Dentista", "2026-12-04", "15:00"))
caso("marca reunião com o contador dia 15 de dezembro às 10h30", "marquei", ("Reunião com o contador", "2026-12-15", "10:30"))
caso("agenda corte de cabelo segunda que vem às 18h", "marquei", ("Corte de cabelo", "2026-12-07", "18:00"))
caso("me lembra de pagar o boleto depois de amanhã às 10 da manhã", "marquei", ("Pagar o boleto", "2026-12-05", "10:00"))
caso("marca academia", "pra quando")
caso("sábado às 8 da manhã", "marquei", ("Academia", "2026-12-05", "08:00"))
# consultar
caso("me fala dos compromissos da semana que vem", "semana que vem")
caso("Você não me falou o que tem pra gente ir na semana que vem. Eu quero saber os meus compromissos da semana que vem.", "semana que vem")
caso("o que eu tenho amanhã?", "instalação")
caso("tenho algo marcado na sexta?", "jiu jitsu")
caso("quais são meus compromissos dia 11", "audiência")
# conferir
caso("Você agendou a reunião do dia 11?", "audiência")
caso("o jiu jitsu tá marcado?", "sim")
# desmarcar
caso("desmarca o dentista", "desmarquei")
caso("cancela o dentista", nenhum=True)   # já desmarcado e sem a palavra agenda: segue para a IA
# não é agenda (segue para a IA)
caso("quanto é 10 mais 10", nenhum=True)
caso("eu tenho uma ideia pra um jogo", nenhum=True)
caso("cancela o timer", nenhum=True)
caso("o que você acha de inteligência artificial", nenhum=True)
caso("Boa noite, você está bem?", nenhum=True)
caso("eu tenho que estudar hoje", nenhum=True)
print("\nFALHAS: %d" % falhas)

# v13.4: frases que falharam no teste real de 03/12 às 23h18
caso("Íris, o que tem na agenda para a semana que vem?", "semana que vem")
caso("o que tem na minha agenda amanhã?", "instalação")
caso("Sim, quero marcar dia 11. Se eu não engano, tenho evento dia 11.", "audiência")
caso("marca um compromisso amanhã às 10h", "qual o nome")
caso("agenda pra mim reunião com o cliente dia 20 às 15h", "marquei", ("Reunião com o cliente", "2026-12-20", "15:00"))

print("\nFALHAS:", falhas)
