Set shell = CreateObject("WScript.Shell")
shell.Run "powershell.exe -ExecutionPolicy Bypass -File C:\RannovControl\iniciar.ps1", 0, False
' v12.5: voz da Íris (XTTS, iris-voz). Sobe junto; se ficar 10 min sem falar, sai da placa de vídeo sozinha.
shell.Run "powershell.exe -ExecutionPolicy Bypass -File C:\RannovControl\iris-voz\iniciar-voz.ps1", 0, False
' v13.2: janela própria da Íris (só no monitor secundário, sem roubar o foco; começa escondida)
shell.Run """C:\RannovControl\iris-janela\.venv\Scripts\pythonw.exe"" ""C:\RannovControl\iris-janela\janela.py""", 0, False
